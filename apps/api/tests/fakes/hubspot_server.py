"""A local fake of the HubSpot CRM v3 contacts API, standard library only.

It mimics the parts of the API the RelayIQ HubSpot adapter and the end-to-end harness
use, with the behaviour that matters for those checks:

- POST   /crm/v3/objects/contacts            create (201); 400 on an invalid email or an
                                             unknown property; 409 on a duplicate email
- GET    /crm/v3/objects/contacts/{id}       read (200) or 404 when missing or archived;
                                             only default properties unless ?properties= names more
- PATCH  /crm/v3/objects/contacts/{id}       update (200), same validation as create
- DELETE /crm/v3/objects/contacts/{id}       archive (204)
- POST   /crm/v3/objects/contacts/search     EQ filters, returns {"total", "results"}

Every CRM call needs an `Authorization: Bearer <token>` header (401 otherwise). When the
server is started with an expected token it must match. The token is never stored or
logged: the request log keeps only method, path and status.

Test-only control endpoints (no auth, loopback only):

- GET  /__fake_hubspot__/health   marker the harness checks before it writes anything
- POST /__fake_hubspot__/faults   {"status": 429|5xx, "count": n, "method": "POST",
                                   "path_prefix": "/crm/v3/objects/contacts"} queues failures
- GET  /__fake_hubspot__/state    contacts (including archived) and the request log
- POST /__fake_hubspot__/reset    clears everything

Objects other than contacts (companies, custom objects, property definitions) answer 404,
so a harness that strays outside contacts fails loudly.

Run standalone:  python tests/fakes/hubspot_server.py --port 8765
"""

from __future__ import annotations

import argparse
import json
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

HEALTH_MARKER = "relayiq-fake-hubspot"
CONTACTS = "/crm/v3/objects/contacts"
CONTROL = "/__fake_hubspot__"

# Standard (built-in) contact properties the fake accepts. Anything else is treated the
# way HubSpot treats a property that does not exist in the portal: 400.
KNOWN_CONTACT_PROPERTIES = frozenset({
    "email", "firstname", "lastname", "jobtitle", "company", "country", "city", "state",
    "phone", "website", "lifecyclestage", "hs_lead_status",
})
DEFAULT_READ_PROPERTIES = ("email", "firstname", "lastname")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class Fault:
    status: int
    count: int
    method: str | None = None
    path_prefix: str = CONTACTS


@dataclass
class FakeState:
    expected_token: str | None = None
    contacts: dict[str, dict[str, Any]] = field(default_factory=dict)
    request_log: list[dict[str, Any]] = field(default_factory=list)
    faults: list[Fault] = field(default_factory=list)
    next_id: int = 1001
    lock: threading.Lock = field(default_factory=threading.Lock)

    def reset(self) -> None:
        self.contacts.clear()
        self.request_log.clear()
        self.faults.clear()
        self.next_id = 1001

    def take_fault(self, method: str, path: str) -> Fault | None:
        for f in self.faults:
            if f.count > 0 and (f.method is None or f.method == method) and path.startswith(f.path_prefix):
                f.count -= 1
                return f
        return None

    def live_by_email(self, email: str) -> list[dict[str, Any]]:
        e = email.strip().lower()
        return [
            c for c in self.contacts.values()
            if not c["archived"] and str(c["properties"].get("email", "")).lower() == e
        ]


def _validate(props: Any) -> tuple[int, dict[str, Any]] | None:
    if not isinstance(props, dict):
        return 400, {"status": "error", "category": "VALIDATION_ERROR",
                     "message": "properties must be an object"}
    unknown = sorted(k for k in props if k not in KNOWN_CONTACT_PROPERTIES)
    if unknown:
        return 400, {"status": "error", "category": "VALIDATION_ERROR",
                     "message": f"Property values were not valid: {unknown} do not exist"}
    email = props.get("email")
    if email is not None and not _EMAIL_RE.match(str(email)):
        return 400, {"status": "error", "category": "VALIDATION_ERROR",
                     "message": "Property values were not valid: INVALID_EMAIL"}
    return None


def _view(contact: dict[str, Any], requested: list[str]) -> dict[str, Any]:
    names = set(DEFAULT_READ_PROPERTIES) | set(requested)
    props = {k: v for k, v in contact["properties"].items() if k in names}
    props["hs_object_id"] = contact["id"]
    props["createdate"] = contact["createdAt"]
    props["lastmodifieddate"] = contact["updatedAt"]
    return {"id": contact["id"], "properties": props, "createdAt": contact["createdAt"],
            "updatedAt": contact["updatedAt"], "archived": contact["archived"]}


def _matches(contact: dict[str, Any], filters: list[dict[str, Any]]) -> bool:
    for flt in filters:
        name = flt.get("propertyName")
        op = flt.get("operator", "EQ")
        if name == "hs_object_id":
            actual = contact["id"]
        else:
            actual = str(contact["properties"].get(name, ""))
        if op != "EQ" or actual.lower() != str(flt.get("value", "")).lower():
            return False
    return True


def make_handler(state: FakeState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "FakeHubSpot/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # keep test output quiet; the request log lives in state

        def _send(self, status: int, body: Any = None, headers: dict[str, str] | None = None) -> None:
            payload = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def _body(self) -> Any:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return None

        def _handle(self, method: str) -> None:
            parts = urlsplit(self.path)
            path = parts.path.rstrip("/") or "/"
            query = parse_qs(parts.query)
            body = self._body() if method in ("POST", "PATCH", "PUT") else {}
            with state.lock:
                status, resp, headers = self._route(method, path, query, body)
                if not path.startswith(CONTROL):
                    state.request_log.append({"method": method, "path": path, "status": status})
            self._send(status, resp, headers)

        def _route(self, method: str, path: str, query: dict[str, list[str]],
                   body: Any) -> tuple[int, Any, dict[str, str] | None]:
            if path.startswith(CONTROL):
                return self._control(method, path, body)
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            if not token or (state.expected_token is not None and token != state.expected_token):
                return 401, {"status": "error", "category": "INVALID_AUTHENTICATION",
                             "message": "Authentication credentials not found."}, None
            if body is None:
                return 400, {"status": "error", "message": "Invalid JSON"}, None
            fault = state.take_fault(method, path)
            if fault is not None:
                hdrs = {"Retry-After": "1"} if fault.status == 429 else None
                return fault.status, {"status": "error", "category": "FAULT_INJECTED",
                                      "message": f"injected {fault.status}"}, hdrs
            if not (path == CONTACTS or path.startswith(CONTACTS + "/")):
                return 404, {"status": "error", "message": "only contacts are faked"}, None
            rest = path[len(CONTACTS):].strip("/")
            requested = [p for v in query.get("properties", []) for p in v.split(",") if p]

            if rest == "" and method == "POST":
                props = body.get("properties")
                err = _validate(props)
                if err:
                    return err[0], err[1], None
                if props.get("email") and state.live_by_email(props["email"]):
                    existing = state.live_by_email(props["email"])[0]["id"]
                    return 409, {"status": "error", "category": "CONFLICT",
                                 "message": f"Contact already exists. Existing ID: {existing}"}, None
                cid = str(state.next_id)
                state.next_id += 1
                ts = _now()
                state.contacts[cid] = {"id": cid, "properties": dict(props), "createdAt": ts,
                                       "updatedAt": ts, "archived": False}
                return 201, _view(state.contacts[cid], list(props)), None

            if rest == "search" and method == "POST":
                groups = body.get("filterGroups") or []
                hits = [
                    c for c in state.contacts.values()
                    if not c["archived"] and (not groups or any(_matches(c, g.get("filters", []))
                                                                 for g in groups))
                ]
                hits.sort(key=lambda c: int(c["id"]))
                limit = int(body.get("limit") or 10)
                props_req = list(body.get("properties") or [])
                return 200, {"total": len(hits),
                             "results": [_view(c, props_req) for c in hits[:limit]]}, None

            if "/" in rest or not rest:
                return 404, {"status": "error", "message": "not found"}, None
            contact = state.contacts.get(rest)
            if method == "DELETE":
                if contact is not None:
                    contact["archived"] = True
                return 204, None, None
            if contact is None or contact["archived"]:
                return 404, {"status": "error", "category": "OBJECT_NOT_FOUND",
                             "message": "resource not found"}, None
            if method == "GET":
                return 200, _view(contact, requested), None
            if method == "PATCH":
                props = body.get("properties")
                err = _validate(props)
                if err:
                    return err[0], err[1], None
                new_email = props.get("email")
                if new_email and any(c["id"] != contact["id"] for c in state.live_by_email(new_email)):
                    return 409, {"status": "error", "category": "CONFLICT",
                                 "message": "Contact already exists."}, None
                contact["properties"].update(props)
                contact["updatedAt"] = _now()
                return 200, _view(contact, list(props)), None
            return 405, {"status": "error", "message": "method not allowed"}, None

        def _control(self, method: str, path: str, body: Any) -> tuple[int, Any, dict[str, str] | None]:
            if path == f"{CONTROL}/health" and method == "GET":
                return 200, {"service": HEALTH_MARKER}, None
            if path == f"{CONTROL}/state" and method == "GET":
                return 200, {"contacts": list(state.contacts.values()),
                             "requests": list(state.request_log)}, None
            if path == f"{CONTROL}/reset" and method == "POST":
                state.reset()
                return 200, {"ok": True}, None
            if path == f"{CONTROL}/faults" and method == "POST" and isinstance(body, dict):
                state.faults.append(Fault(
                    status=int(body["status"]), count=int(body.get("count", 1)),
                    method=body.get("method"), path_prefix=body.get("path_prefix", CONTACTS),
                ))
                return 200, {"ok": True}, None
            return 404, {"status": "error", "message": "unknown control endpoint"}, None

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PATCH(self) -> None:  # noqa: N802
            self._handle("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

        def do_PUT(self) -> None:  # noqa: N802
            self._handle("PUT")

    return Handler


class FakeHubSpot:
    """Start/stop wrapper: `with FakeHubSpot() as fake: fake.base_url ...`."""

    def __init__(self, port: int = 0, expected_token: str | None = None) -> None:
        self.state = FakeState(expected_token=expected_token)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(self.state))
        self.httpd.daemon_threads = True
        self._thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05},
                                        daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def start(self) -> FakeHubSpot:
        self._thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self) -> FakeHubSpot:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # convenience for tests (direct state access, no HTTP)
    def inject(self, status: int, count: int = 1, method: str | None = None,
               path_prefix: str = CONTACTS) -> None:
        with self.state.lock:
            self.state.faults.append(Fault(status, count, method, path_prefix))

    def live_contacts(self) -> list[dict[str, Any]]:
        with self.state.lock:
            return [dict(c) for c in self.state.contacts.values() if not c["archived"]]

    def all_contacts(self) -> list[dict[str, Any]]:
        with self.state.lock:
            return [dict(c) for c in self.state.contacts.values()]

    def requests(self) -> list[dict[str, Any]]:
        with self.state.lock:
            return list(self.state.request_log)


def main() -> None:
    ap = argparse.ArgumentParser(description="Local fake HubSpot contacts API (testing only)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--expected-token-env", default=None,
                    help="name of an env var whose value the fake requires as the bearer token")
    args = ap.parse_args()
    expected = None
    if args.expected_token_env:
        import os

        expected = os.environ.get(args.expected_token_env) or None
    fake = FakeHubSpot(port=args.port, expected_token=expected)
    print(f"fake HubSpot listening on {fake.base_url}", flush=True)
    try:
        fake.httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        fake.httpd.server_close()


if __name__ == "__main__":
    main()
