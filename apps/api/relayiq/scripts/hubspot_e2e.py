"""HubSpot end-to-end verification harness.

Pushes a batch of synthetic contacts through the real RelayIQ sync path
(`relayiq.services.crm_sync.sync_entity`, the ADR-008 field gate, and
`relayiq.services.crm.HubSpotCrmAdapter`) into a HubSpot account, checks the result, and
deletes everything the run created.

Checks:
  a. idempotent writes: a duplicate delivery produces one HubSpot contact, not two
  b. retry: a forced transient failure (503, then 429) is retried to success on the same
     attempt row; a permanent 400 (invalid email) is not retried
  c. hold-back: low-confidence records are never written
  d. ledger agreement: cost, sync-decision and lineage rows match what HubSpot holds
  e. cleanup: every contact the run created is deleted and verified gone

Planted faults: duplicate deliveries, a forced provider (HubSpot) failure, a stale
answer, a conflicting answer, plus low-confidence and invalid-email records.

Safety:
  - The token comes only from the HUBSPOT_TOKEN environment variable. It is never
    printed, logged, or written to the ledger or the report. Missing token: exit 2.
  - The target comes from HUBSPOT_BASE_URL (default https://api.hubapi.com). Only that
    host or a loopback fake HubSpot server (identified by its health marker) is allowed.
    A live run also needs --confirm-live. The target is printed before any write.
  - Contacts only, standard properties only, emails at example.com with a run prefix.

Usage:
  HUBSPOT_TOKEN=... python -m relayiq.scripts.hubspot_e2e --confirm-live
  HUBSPOT_TOKEN=... HUBSPOT_BASE_URL=http://127.0.0.1:8765 python -m relayiq.scripts.hubspot_e2e
  HUBSPOT_TOKEN=... python -m relayiq.scripts.hubspot_e2e --confirm-live --cleanup-only RUN_ID
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from relayiq.enums import GateOutcome, StalenessState, SyncStatus
from relayiq.models import (
    Base,
    CanonicalFieldValue,
    Contact,
    CostLedgerEntry,
    CrmConnection,
    CrmSyncAttempt,
    ExternalIdentifier,
    FieldObservation,
    ReconciliationDecision,
    ReviewTask,
    Tenant,
)
from relayiq.services import ledger as ledger_service
from relayiq.services.crm import HUBSPOT_CONTACT_PROPERTIES, HubSpotCrmAdapter
from relayiq.services.crm_sync import sync_entity
from relayiq.services.lineage import field_lineage

LIVE_BASE_URL = "https://api.hubapi.com"
FAKE_HEALTH_PATH = "/__fake_hubspot__/health"
FAKE_MARKER = "relayiq-fake-hubspot"
EMAIL_PREFIX = "relayiq-e2e"
EMAIL_DOMAIN = "example.com"
CONTACTS_PATH = "/crm/v3/objects/contacts"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

# Canonical fields the harness syncs. All map to built-in HubSpot contact properties;
# nothing here needs a custom property.
SYNC_FIELDS = ("first_name", "last_name", "job_title", "company_name", "country")
STANDARD_PROPERTIES = frozenset({HUBSPOT_CONTACT_PROPERTIES[f] for f in SYNC_FIELDS} | {"email"})
ALPHA_COST = Decimal("1.0")
BETA_COST = Decimal("0.5")
MIN_RECORDS = 12

EXIT_OK = 0
EXIT_CHECKS_FAILED = 1
EXIT_REFUSED = 2


class HarnessRefusal(Exception):
    """Configuration that the harness refuses to run with (exit code 2)."""


# --- output with a token scrubber ---

class Output:
    def __init__(self, secret: str | None, stream: Any = None) -> None:
        self._secret = secret
        self._stream = stream or sys.stdout

    def scrub(self, text: str) -> str:
        if self._secret and self._secret in text:
            text = text.replace(self._secret, "[redacted]")
        return text

    def say(self, text: str = "") -> None:
        print(self.scrub(text), file=self._stream, flush=True)


# --- token and target ---

def read_token(environ: dict[str, str] | os._Environ[str]) -> str:
    token = (environ.get("HUBSPOT_TOKEN") or "").strip()
    if not token:
        raise HarnessRefusal("HUBSPOT_TOKEN is not set; refusing to run (the harness fails closed)")
    return token


@dataclass(frozen=True)
class Target:
    kind: str  # "live" | "fake"
    base_url: str


def resolve_target(base_url: str, probe: Callable[[str], bool] | None = None) -> Target:
    url = (base_url or LIVE_BASE_URL).strip().rstrip("/")
    if url == LIVE_BASE_URL:
        return Target("live", url)
    parts = urlsplit(url)
    if (
        parts.scheme == "http"
        and parts.hostname in LOOPBACK_HOSTS
        and parts.port is not None
        and parts.path in ("", "/")
        and not parts.query
        and not parts.username
    ):
        if (probe or _probe_fake)(url):
            return Target("fake", url)
        raise HarnessRefusal(
            f"{url} is a loopback address but does not answer as the RelayIQ fake HubSpot server; refusing"
        )
    raise HarnessRefusal(
        f"refusing to run against {url}: only {LIVE_BASE_URL} or the local fake HubSpot server is allowed"
    )


def _probe_fake(url: str) -> bool:
    try:
        resp = httpx.get(f"{url}{FAKE_HEALTH_PATH}", timeout=3.0)
        return resp.status_code == 200 and resp.json().get("service") == FAKE_MARKER
    except (httpx.HTTPError, ValueError):
        return False


# --- HTTP transport: request log, fault injection, pacing ---

@dataclass
class LoggedRequest:
    method: str
    path: str
    status: int
    email: str | None
    props: list[str]
    injected: bool = False
    created_id: str | None = None


class HarnessTransport(httpx.BaseTransport):
    """Wraps the real HTTP transport. Records method/path/status/email (never headers),
    injects planned transient failures for chosen emails before they reach the network,
    and paces requests so a live run stays under HubSpot rate limits."""

    def __init__(self, inner: httpx.BaseTransport, min_interval: float = 0.0) -> None:
        self.inner = inner
        self.min_interval = min_interval
        self.log: list[LoggedRequest] = []
        self.create_faults: dict[str, list[int]] = {}
        self._last = 0.0

    def plan_create_failures(self, email: str, statuses: list[int]) -> None:
        self.create_faults[email.lower()] = list(statuses)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        email, props = _request_email_and_props(request)
        is_create = request.method == "POST" and path.rstrip("/") == CONTACTS_PATH
        queued = self.create_faults.get((email or "").lower()) if is_create else None
        if queued:
            status = queued.pop(0)
            self.log.append(LoggedRequest(request.method, path, status, email, props, injected=True))
            headers = {"Retry-After": "1"} if status == 429 else {}
            return httpx.Response(status, json={"status": "error", "message": f"harness-injected {status}"},
                                  headers=headers, request=request)
        if self.min_interval:
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
        self._last = time.monotonic()
        resp = self.inner.handle_request(request)
        created_id = None
        if is_create and resp.status_code == 201:
            resp.read()
            try:
                created_id = str(json.loads(resp.content).get("id") or "") or None
            except ValueError:
                created_id = None
        self.log.append(LoggedRequest(request.method, path, resp.status_code, email, props,
                                      created_id=created_id))
        return resp

    def close(self) -> None:
        self.inner.close()


def _request_email_and_props(request: httpx.Request) -> tuple[str | None, list[str]]:
    if not request.content:
        return None, []
    try:
        body = json.loads(request.content)
    except ValueError:
        return None, []
    if not isinstance(body, dict):
        return None, []
    props = body.get("properties")
    if isinstance(props, dict):
        return (str(props["email"]) if props.get("email") else None), sorted(props)
    for group in body.get("filterGroups") or []:
        for flt in group.get("filters") or []:
            if flt.get("propertyName") == "email":
                return str(flt.get("value")), []
    return None, []


# --- the synthetic plan ---

FIRST = ["Ada", "Ben", "Cleo", "Dev", "Eli", "Fay", "Gus", "Hana", "Ivo", "Jun"]
LAST = ["Archer", "Bloom", "Cruz", "Dale", "Ennis", "Ford", "Gray", "Hale", "Ito", "Joss"]
TITLES = ["Head of RevOps", "VP Sales", "Growth Lead", "Marketing Ops Manager", "CRO"]


@dataclass
class RecordPlan:
    idx: int
    email: str
    values: dict[str, str]
    scenario: str
    confidence: dict[str, float]
    staleness: dict[str, str]
    expect: str  # "written" | "held_back" | "rejected"
    held_fields: set[str] = field(default_factory=set)  # fields that must NOT reach HubSpot
    contact_id: str | None = None

    @property
    def label(self) -> str:
        return f"r{self.idx:02d}"


def email_for(run_id: str, idx: int, invalid: bool = False) -> str:
    local = f"{EMAIL_PREFIX}-{run_id}-{idx:02d}"
    return f"{local} invalid@{EMAIL_DOMAIN}" if invalid else f"{local}@{EMAIL_DOMAIN}"


def planned_emails(run_id: str, count: int) -> list[str]:
    out = [email_for(run_id, i) for i in range(count)]
    out.append(email_for(run_id, 11, invalid=True))
    return out


def build_plan(run_id: str, count: int = 20) -> list[RecordPlan]:
    if count < MIN_RECORDS:
        raise HarnessRefusal(f"--records must be at least {MIN_RECORDS}")
    plan = []
    for i in range(count):
        values = {
            "first_name": FIRST[i % len(FIRST)],
            "last_name": f"{LAST[i % len(LAST)]} E2E{run_id[-6:]}",
            "job_title": TITLES[i % len(TITLES)],
            "company_name": f"Example Co {i:02d}",
            "country": "United States",
        }
        conf = dict.fromkeys(SYNC_FIELDS, 0.92)
        stale = dict.fromkeys(SYNC_FIELDS, StalenessState.FRESH.value)
        scenario, expect, held = "clean", "written", set()
        if i in (0, 1):
            scenario = "duplicate_delivery"
        elif i == 2:
            scenario = "duplicate_after_ledger_loss"
        elif i == 3:
            scenario = "transient_failure"
        elif i == 4:
            scenario, held = "stale_answer", {"job_title"}
            stale["job_title"] = StalenessState.STALE.value
        elif i == 6:
            scenario, held = "conflicting_answer", {"job_title"}
            conf["job_title"] = 0.82
        elif i in (7, 8, 9):
            scenario, expect, held = "low_confidence", "held_back", set(SYNC_FIELDS)
            conf = {f: 0.35 + 0.05 * k for k, f in enumerate(SYNC_FIELDS)}
        elif i == 10:
            scenario, held = "mixed_confidence", {"job_title"}
            conf["job_title"] = 0.45
        elif i == 11:
            scenario, expect = "invalid_email", "rejected"
        email = email_for(run_id, i, invalid=(i == 11))
        plan.append(RecordPlan(i, email, values, scenario, conf, stale, expect, held))
    return plan


def expected_spend(plan: list[RecordPlan]) -> Decimal:
    return sum((ALPHA_COST * len(SYNC_FIELDS) + BETA_COST for _ in plan), Decimal(0))


# --- ledger seeding (what the enrichment pipeline would have produced) ---

def seed_ledger(session: Session, tenant_id: str, plan: list[RecordPlan], run_id: str) -> None:
    now = datetime.now(UTC)
    for rec in plan:
        contact = Contact(
            tenant_id=tenant_id, first_name=rec.values["first_name"], last_name=rec.values["last_name"],
            full_name=f"{rec.values['first_name']} {rec.values['last_name']}", work_email=rec.email,
            job_title=rec.values["job_title"], company_name=rec.values["company_name"],
            country=rec.values["country"],
        )
        session.add(contact)
        session.flush()
        rec.contact_id = contact.id
        for f in SYNC_FIELDS:
            value = rec.values[f]
            alpha = FieldObservation(
                tenant_id=tenant_id, entity_type="contact", entity_id=contact.id, field_name=f,
                raw_value=value, normalized_value=value, provider_key="alpha",
                retrieved_at=now, source_timestamp=now, cost_credits=ALPHA_COST,
                provider_confidence=rec.confidence[f], internal_confidence=rec.confidence[f],
                staleness_state=rec.staleness[f], is_selected=True, workflow_id=None,
                trace_id=f"e2e-{run_id}",
            )
            session.add(alpha)
            observations = [alpha]
            if f == "job_title":
                conflicting = rec.scenario == "conflicting_answer"
                beta = FieldObservation(
                    tenant_id=tenant_id, entity_type="contact", entity_id=contact.id, field_name=f,
                    raw_value="Head of Partnerships" if conflicting else value,
                    normalized_value="Head of Partnerships" if conflicting else value,
                    provider_key="beta", retrieved_at=now, source_timestamp=now, cost_credits=BETA_COST,
                    provider_confidence=0.8, internal_confidence=0.8,
                    staleness_state=StalenessState.FRESH.value, trace_id=f"e2e-{run_id}",
                )
                session.add(beta)
                observations.append(beta)
            session.flush()
            for obs in observations:
                ledger_service.record_entry(
                    session, tenant_id=tenant_id, operation="enrich_field", entity_type="contact",
                    entity_id=contact.id, provider_key=obs.provider_key, fields_requested=[f],
                    estimated_cost=float(obs.cost_credits), actual_cost=float(obs.cost_credits),
                    outcome="success", spent_on_stale=obs.staleness_state == StalenessState.STALE.value,
                    trace_id=f"e2e-{run_id}",
                )
            accepted = ReconciliationDecision(
                tenant_id=tenant_id, entity_type="contact", entity_id=contact.id, field_name=f,
                observation_ids=[alpha.id], outcome="auto_accept", chosen_observation_id=alpha.id,
                chosen_value=value, reasoning="harness seed: single corroborated provider answer",
            )
            session.add(accepted)
            session.flush()
            session.add(CanonicalFieldValue(
                tenant_id=tenant_id, entity_type="contact", entity_id=contact.id, field_name=f,
                value=value, normalized_value=value, confidence=rec.confidence[f],
                selected_observation_id=alpha.id, reconciliation_decision_id=accepted.id,
                staleness_state=rec.staleness[f], source_kind="provider", last_verified_at=now,
            ))
            if f == "job_title" and rec.scenario == "conflicting_answer":
                conflict = ReconciliationDecision(
                    tenant_id=tenant_id, entity_type="contact", entity_id=contact.id, field_name=f,
                    observation_ids=[o.id for o in observations], outcome="require_review",
                    chosen_observation_id=None, chosen_value=None, conflict_severity=0.9,
                    reasoning="harness planted fault: providers disagree on job_title",
                )
                session.add(conflict)
                session.flush()
                session.add(ReviewTask(
                    tenant_id=tenant_id, entity_type="contact", entity_id=contact.id, field_name=f,
                    reason="providers disagree on job_title", reconciliation_decision_id=conflict.id,
                    status="pending", confidence=0.5, suggested_value=value,
                ))
    session.flush()


# --- the run ---

@dataclass
class Check:
    key: str
    name: str
    passed: bool
    detail: str


@dataclass
class RunContext:
    run_id: str
    target: Target
    plan: list[RecordPlan]
    session: Session
    tenant_id: str
    adapter: HubSpotCrmAdapter
    client: httpx.Client
    transport: HarnessTransport
    backoff: float
    max_retries: int
    first_attempt_ids: dict[str, str] = field(default_factory=dict)
    duplicate_attempt_ids: dict[str, str] = field(default_factory=dict)


def _sync(ctx: RunContext, rec: RecordPlan) -> CrmSyncAttempt | None:
    contact = ctx.session.get(Contact, rec.contact_id)
    attempt = sync_entity(ctx.session, ctx.tenant_id, "contact", contact, adapter=ctx.adapter,
                          trace_id=f"e2e-{ctx.run_id}")
    ctx.session.commit()
    return attempt


def _retry_until_settled(ctx: RunContext, rec: RecordPlan, attempt: CrmSyncAttempt | None) -> None:
    """Mirror of workers.tasks.retry_crm_sync_task without Celery: re-drive the same
    entity while the attempt is RETRYING, with exponential backoff."""
    tries = 0
    while attempt is not None and attempt.status == SyncStatus.RETRYING.value and tries < ctx.max_retries:
        time.sleep(ctx.backoff * (2 ** tries))
        tries += 1
        attempt = _sync(ctx, rec)


def run_deliveries(ctx: RunContext) -> None:
    by_scenario = {r.idx: r for r in ctx.plan}
    ctx.transport.plan_create_failures(by_scenario[3].email, [503, 429])
    for rec in ctx.plan:
        attempt = _sync(ctx, rec)
        if attempt is not None:
            ctx.first_attempt_ids[rec.label] = attempt.id
        _retry_until_settled(ctx, rec, attempt)
    # Planted fault: exact duplicate deliveries of the same value-set.
    for idx in (0, 1):
        rec = by_scenario[idx]
        again = _sync(ctx, rec)
        if again is not None:
            ctx.duplicate_attempt_ids[rec.label] = again.id
    # Planted fault: duplicate delivery after RelayIQ lost its own record of the first
    # write (no attempt row, no external id). HubSpot must still end with one contact.
    rec = by_scenario[2]
    ctx.session.execute(delete(ExternalIdentifier).where(ExternalIdentifier.entity_id == rec.contact_id))
    ctx.session.execute(delete(CrmSyncAttempt).where(CrmSyncAttempt.entity_id == rec.contact_id))
    ctx.session.commit()
    again = _sync(ctx, rec)
    _retry_until_settled(ctx, rec, again)


# --- HubSpot reads used by the checks and cleanup ---

# Seconds to wait before re-trying a 429/5xx on the harness's own reads and deletes
# (run() sets it: 1.0 live, 0 against the fake). The adapter keeps its own semantics.
HTTP_RETRY_SLEEP = 1.0
HTTP_RETRIES = 4


def _call(client: httpx.Client, method: str, url: str, **kwargs: Any) -> httpx.Response:
    resp = client.request(method, url, **kwargs)
    for attempt in range(HTTP_RETRIES):
        if resp.status_code != 429 and resp.status_code < 500:
            break
        retry_after = resp.headers.get("Retry-After", "")
        wait = float(retry_after) if retry_after.isdigit() else HTTP_RETRY_SLEEP * (2 ** attempt)
        time.sleep(wait if HTTP_RETRY_SLEEP else 0.0)
        resp = client.request(method, url, **kwargs)
    return resp


def hs_search_email(client: httpx.Client, email: str) -> list[dict[str, Any]]:
    props = sorted(STANDARD_PROPERTIES)
    resp = _call(client, "POST", f"{CONTACTS_PATH}/search", json={
        "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}],
        "properties": props, "limit": 10,
    })
    if resp.status_code == 400:
        return []  # HubSpot rejects some malformed filter values; nothing can match them
    resp.raise_for_status()
    return list(resp.json().get("results", []))


def hs_get(client: httpx.Client, contact_id: str) -> dict[str, Any] | None:
    resp = _call(client, "GET", f"{CONTACTS_PATH}/{contact_id}",
                 params={"properties": ",".join(sorted(STANDARD_PROPERTIES))})
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return dict(resp.json())


def hs_delete(client: httpx.Client, contact_id: str) -> int:
    return _call(client, "DELETE", f"{CONTACTS_PATH}/{contact_id}").status_code


# --- checks ---

def _attempts(ctx: RunContext, rec: RecordPlan) -> list[CrmSyncAttempt]:
    return list(ctx.session.execute(
        select(CrmSyncAttempt).where(CrmSyncAttempt.entity_id == rec.contact_id)
    ).scalars().all())


def _writes_for(ctx: RunContext, email: str, injected: bool | None = None) -> list[LoggedRequest]:
    out = [
        r for r in ctx.transport.log
        if r.method in ("POST", "PATCH") and not r.path.endswith("/search")
        and (r.email or "").lower() == email.lower()
    ]
    if injected is not None:
        out = [r for r in out if r.injected == injected]
    return out


def check_idempotency(ctx: RunContext, hub: dict[str, list[dict[str, Any]]]) -> Check:
    problems = []
    for idx in (0, 1):
        rec = ctx.plan[idx]
        first, dup = ctx.first_attempt_ids.get(rec.label), ctx.duplicate_attempt_ids.get(rec.label)
        if not first or first != dup:
            problems.append(f"{rec.label}: duplicate delivery made a new attempt ({first} vs {dup})")
        creates = [r for r in _writes_for(ctx, rec.email) if r.method == "POST"]
        if len(creates) != 1:
            problems.append(f"{rec.label}: {len(creates)} create calls, expected 1")
    rec2 = ctx.plan[2]
    writes2 = _writes_for(ctx, rec2.email)
    if [(w.method, w.status) for w in writes2] != [("POST", 201)]:
        problems.append(f"{rec2.label}: writes after ledger loss {[(w.method, w.status) for w in writes2]}, "
                        "expected only the original create")
    redo = _attempts(ctx, rec2)
    if [a.status for a in redo] != [SyncStatus.SKIPPED.value]:
        problems.append(f"{rec2.label}: redelivery attempts {[a.status for a in redo]}, "
                        "expected one skipped row")
    for rec in ctx.plan:
        if rec.expect == "written" and len(hub.get(rec.email, [])) != 1:
            problems.append(f"{rec.label}: HubSpot holds {len(hub.get(rec.email, []))} contacts "
                            "for its email")
    detail = "; ".join(problems) or (
        "r00/r01 redelivered: same attempt row, 1 create each; r02 redelivered after its ledger rows "
        "were deleted: found by email search, gate saw equal values, no second write; every written "
        "record has exactly 1 HubSpot contact"
    )
    return Check("a", "idempotent writes", not problems, detail)


def check_retry(ctx: RunContext, hub: dict[str, list[dict[str, Any]]]) -> Check:
    problems = []
    rec = ctx.plan[3]
    attempts = _attempts(ctx, rec)
    statuses = [r.status for r in _writes_for(ctx, rec.email) if r.method == "POST"]
    if statuses != [503, 429, 201]:
        problems.append(f"{rec.label}: create statuses {statuses}, expected [503, 429, 201]")
    if len(attempts) != 1 or attempts[0].status != SyncStatus.SUCCESS.value:
        problems.append(f"{rec.label}: attempts {[a.status for a in attempts]}, expected one success row")
    elif int((attempts[0].gate_summary or {}).get("attempt_number", 0)) != 3:
        n_try = attempts[0].gate_summary.get("attempt_number")
        problems.append(f"{rec.label}: attempt_number {n_try}, expected 3")
    if len(hub.get(rec.email, [])) != 1:
        problems.append(f"{rec.label}: HubSpot holds {len(hub.get(rec.email, []))} contacts")
    bad = ctx.plan[11]
    bad_attempts = _attempts(ctx, bad)
    bad_writes = _writes_for(ctx, bad.email)
    if [w.status for w in bad_writes] != [400]:
        problems.append(f"{bad.label}: invalid-email write statuses {[w.status for w in bad_writes]}, "
                        "expected [400]")
    if [a.status for a in bad_attempts] != [SyncStatus.FAILED.value]:
        problems.append(f"{bad.label}: attempts {[a.status for a in bad_attempts]}, expected one failed row")
    if hub.get(bad.email):
        problems.append(f"{bad.label}: invalid-email contact exists in HubSpot")
    detail = "; ".join(problems) or (
        "r03: injected 503 then 429, retried on the same attempt row to success (attempt 3), 1 contact; "
        "r11: invalid email got one 400, marked failed, not retried, not in HubSpot"
    )
    return Check("b", "retry on transient failure", not problems, detail)


def check_held_back(ctx: RunContext, hub: dict[str, list[dict[str, Any]]]) -> Check:
    problems = []
    for rec in ctx.plan:
        if rec.expect != "held_back":
            continue
        attempts = _attempts(ctx, rec)
        if [a.status for a in attempts] != [SyncStatus.SKIPPED.value]:
            problems.append(f"{rec.label}: attempts {[a.status for a in attempts]}, expected one skipped row")
        else:
            blocked = (attempts[0].gate_summary or {}).get("blocked", {})
            outcomes = set(blocked.values())
            if set(blocked) != set(SYNC_FIELDS) or outcomes != {GateOutcome.REQUIRE_APPROVAL.value}:
                problems.append(f"{rec.label}: gate blocked {blocked}")
        if _writes_for(ctx, rec.email):
            problems.append(f"{rec.label}: {len(_writes_for(ctx, rec.email))} write calls reached HubSpot")
        if hub.get(rec.email):
            problems.append(f"{rec.label}: contact exists in HubSpot")
    n = sum(1 for r in ctx.plan if r.expect == "held_back")
    detail = "; ".join(problems) or (
        f"{n} low-confidence records: gate require_approval on every field, 0 write calls, "
        "absent from HubSpot"
    )
    return Check("c", "low-confidence records held back", not problems, detail)


def check_ledger_matches(ctx: RunContext, hub: dict[str, list[dict[str, Any]]]) -> Check:
    problems = []
    s, tid = ctx.session, ctx.tenant_id
    # Cost: the ledger, the observations and the plan agree.
    ledger_total = sum((Decimal(str(e.actual_cost_credits)) for e in s.execute(
        select(CostLedgerEntry).where(CostLedgerEntry.tenant_id == tid)).scalars()), Decimal(0))
    obs_total = sum((Decimal(str(o.cost_credits)) for o in s.execute(
        select(FieldObservation).where(FieldObservation.tenant_id == tid)).scalars()), Decimal(0))
    if not (ledger_total == obs_total == expected_spend(ctx.plan)):
        problems.append(f"spend mismatch: ledger {ledger_total}, observations {obs_total}, "
                        f"plan {expected_spend(ctx.plan)}")
    success_ids = set()
    for rec in ctx.plan:
        attempts = _attempts(ctx, rec)
        success = [a for a in attempts if a.status == SyncStatus.SUCCESS.value]
        held = hub.get(rec.email, [])
        if rec.expect != "written":
            if success or held:
                problems.append(f"{rec.label}: expected no HubSpot write, ledger success={len(success)} "
                                f"HubSpot={len(held)}")
            continue
        # The deciding row is the success row, or (r02, after ledger loss) the skipped row
        # whose gate found HubSpot already equal.
        deciding = success or [a for a in attempts if a.status == SyncStatus.SKIPPED.value]
        if len(deciding) != 1 or len(held) != 1:
            problems.append(f"{rec.label}: ledger rows {[a.status for a in attempts]}, "
                            f"HubSpot contacts {len(held)}")
            continue
        attempt, contact = deciding[0], held[0]
        success_ids.add(contact["id"])
        ext = s.execute(select(ExternalIdentifier).where(
            ExternalIdentifier.entity_id == rec.contact_id, ExternalIdentifier.system == "hubspot")
        ).scalars().all()
        ext_ids = {e.external_id for e in ext}
        if attempt.external_id != contact["id"] or ext_ids != {contact["id"]}:
            problems.append(f"{rec.label}: id mismatch ledger={attempt.external_id} ext={ext_ids} "
                            f"hubspot={contact['id']}")
        fresh = hs_get(ctx.client, contact["id"]) or {}
        props = fresh.get("properties", {})
        for f in SYNC_FIELDS:
            prop = HUBSPOT_CONTACT_PROPERTIES[f]
            change = (attempt.field_changes or {}).get(f, {})
            gate = change.get("gate")
            actual = props.get(prop) or None
            if f in rec.held_fields:
                if gate == GateOutcome.WRITE.value or actual is not None:
                    problems.append(f"{rec.label}.{f}: should be held (gate={gate}) "
                                    f"but HubSpot has {actual!r}")
                continue
            already_equal = gate == GateOutcome.NO_WRITE.value and any(
                "equivalent" in why for why in change.get("reasons", []))
            if not (gate == GateOutcome.WRITE.value or already_equal) or actual != rec.values[f]:
                problems.append(f"{rec.label}.{f}: gate={gate} HubSpot={actual!r} expected {rec.values[f]!r}")
                continue
            lin = field_lineage(s, tid, "contact", str(rec.contact_id), f)
            canonical = lin.get("canonical") or {}
            selected = next((o for o in lin.get("observations", [])
                             if o.get("id") == canonical.get("selected_observation_id")), None)
            if selected is None or (selected.get("normalized_value") or selected.get("raw_value")) != actual:
                problems.append(f"{rec.label}.{f}: lineage does not lead to the HubSpot value")
            if not any(sy.get("id") == attempt.id for sy in lin.get("crm_syncs", [])):
                problems.append(f"{rec.label}.{f}: lineage is missing the sync attempt")
            spent = s.execute(select(CostLedgerEntry).where(
                CostLedgerEntry.entity_id == rec.contact_id,
                CostLedgerEntry.provider_key == (selected or {}).get("provider"),
            )).scalars().all()
            if not any(f in (e.fields_requested or []) for e in spent):
                problems.append(f"{rec.label}.{f}: no cost ledger entry for the selected provider answer")
        if rec.email.lower() != str(props.get("email", "")).lower():
            problems.append(f"{rec.label}: HubSpot email {props.get('email')!r} != {rec.email!r}")
    stray = [r for r in ctx.transport.log if not r.path.startswith(CONTACTS_PATH)]
    if stray:
        problems.append(f"{len(stray)} requests outside the contacts API")
    custom = sorted({p for r in ctx.transport.log for p in r.props if p not in STANDARD_PROPERTIES})
    if custom:
        problems.append(f"non-standard properties sent: {custom}")
    n_written = sum(1 for r in ctx.plan if r.expect == "written")
    if len(success_ids) != n_written:
        problems.append(f"{len(success_ids)} distinct HubSpot contacts for {n_written} written records")
    detail = "; ".join(problems) or (
        f"spend {ledger_total} credits = observations = plan; {n_written} sync decisions map 1:1 to "
        "HubSpot contacts by id; every written property equals the canonical value and its lineage "
        "(selected observation, cost entry, sync attempt); held fields absent; contacts API and "
        "standard properties only"
    )
    return Check("d", "ledger rows match HubSpot", not problems, detail)


def collect_hubspot_view(ctx: RunContext, polls: int, poll_sleep: float,
                         out: Output) -> dict[str, list[dict[str, Any]]]:
    """HubSpot search is eventually consistent: poll until every record the ledger says
    was written is searchable (one pass against the fake)."""
    view: dict[str, list[dict[str, Any]]] = {}
    for poll in range(max(1, polls)):
        view = {rec.email: hs_search_email(ctx.client, rec.email) for rec in ctx.plan}
        missing = [r.label for r in ctx.plan if r.expect == "written" and not view[r.email]]
        if not missing:
            break
        if poll + 1 < polls:
            out.say(f"  search does not show {len(missing)} written records yet (index lag?), re-checking")
            time.sleep(poll_sleep)
    return view


# --- cleanup ---

def cleanup(client: httpx.Client, emails: list[str], known_ids: set[str], verify_polls: int,
            poll_sleep: float, out: Output) -> Check:
    ids = set(known_ids)
    for email in emails:
        ids.update(c["id"] for c in hs_search_email(client, email))
    statuses = {cid: hs_delete(client, cid) for cid in sorted(ids, key=lambda x: (len(x), x))}
    bad_delete = {cid: st for cid, st in statuses.items() if st not in (204, 404)}
    still_there = [cid for cid in ids if hs_get(client, cid) is not None]
    leftover: list[str] = []
    for poll in range(max(1, verify_polls)):
        leftover = [e for e in emails if hs_search_email(client, e)]
        if not leftover:
            break
        if poll + 1 < verify_polls:
            out.say(f"  search still shows {len(leftover)} emails (index lag?), re-checking")
            time.sleep(poll_sleep)
    problems = []
    if bad_delete:
        problems.append(f"delete failed: {bad_delete}")
    if still_there:
        problems.append(f"still readable by id after delete: {sorted(still_there)}")
    if leftover:
        problems.append(f"search still finds {len(leftover)} run emails")
    detail = "; ".join(problems) or (
        f"deleted {len(ids)} contacts (ledger ids + create responses + email sweep); "
        f"GET by id is 404 for all; search finds none of {len(emails)} run emails"
    )
    return Check("e", "cleanup deletes and verifies", not problems, detail)


# --- entry points ---

def _build_client(target: Target, token: str, pacing: float) -> tuple[httpx.Client, HarnessTransport]:
    transport = HarnessTransport(httpx.HTTPTransport(retries=0), min_interval=pacing)
    client = httpx.Client(base_url=target.base_url, headers={"Authorization": f"Bearer {token}"},
                          transport=transport, timeout=15.0)
    return client, transport


def _new_ledger(path: Path) -> Session:
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def run(args: argparse.Namespace, environ: dict[str, str] | os._Environ[str], out: Output,
        probe: Callable[[str], bool] | None = None) -> int:
    token = read_token(environ)
    out._secret = token
    target = resolve_target(environ.get("HUBSPOT_BASE_URL") or LIVE_BASE_URL, probe)
    kind = "LIVE HubSpot account" if target.kind == "live" else "local fake HubSpot server"
    out.say(f"Target: {target.base_url} ({kind})")
    if target.kind == "live" and not args.confirm_live:
        raise HarnessRefusal("live target needs --confirm-live; nothing was written")
    live = target.kind == "live"
    pacing = args.pacing if args.pacing is not None else (0.25 if live else 0.0)
    backoff = args.retry_backoff if args.retry_backoff is not None else (1.0 if live else 0.0)
    verify_polls = args.verify_polls if args.verify_polls is not None else (6 if live else 1)
    poll_sleep = 5.0 if live else 0.0
    global HTTP_RETRY_SLEEP
    HTTP_RETRY_SLEEP = 1.0 if live else 0.0
    client, transport = _build_client(target, token, pacing)

    if args.cleanup_only:
        run_id = args.cleanup_only
        out.say(f"Cleanup only for run {run_id}: sweeping {EMAIL_PREFIX}-{run_id}-NN@{EMAIL_DOMAIN}")
        chk = cleanup(client, planned_emails(run_id, args.records), set(), verify_polls, poll_sleep, out)
        out.say(f"[{'PASS' if chk.passed else 'FAIL'}] ({chk.key}) {chk.name}: {chk.detail}")
        client.close()
        return EXIT_OK if chk.passed else EXIT_CHECKS_FAILED

    run_id = datetime.now(UTC).strftime("%Y%m%d%H%M%S") + secrets.token_hex(2)
    out_dir = Path(args.out_dir) if args.out_dir else Path(tempfile.mkdtemp(prefix="relayiq-hubspot-e2e-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = out_dir / f"ledger-{run_id}.sqlite"
    plan = build_plan(run_id, args.records)
    out.say(f"Run {run_id}: {len(plan)} contacts, emails {EMAIL_PREFIX}-{run_id}-NN@{EMAIL_DOMAIN}")
    out.say(f"Ledger: {ledger_path}")

    session = _new_ledger(ledger_path)
    tenant = Tenant(name=f"HubSpot e2e {run_id}", slug=f"hubspot-e2e-{run_id}", settings={})
    session.add(tenant)
    session.flush()
    session.add(CrmConnection(tenant_id=tenant.id, system="hubspot", mode="live",
                              display_name=f"HubSpot e2e ({target.kind})"))
    seed_ledger(session, tenant.id, plan, run_id)
    session.commit()

    adapter = HubSpotCrmAdapter(access_token=token, base_url=target.base_url, client=client)
    ctx = RunContext(run_id, target, plan, session, tenant.id, adapter, client, transport,
                     backoff=backoff, max_retries=args.max_retries)
    checks: list[Check] = []
    try:
        out.say("Writing through sync_entity -> HubSpotCrmAdapter ...")
        run_deliveries(ctx)
        hub = collect_hubspot_view(ctx, verify_polls, poll_sleep, out)
        checks = [check_idempotency(ctx, hub), check_retry(ctx, hub), check_held_back(ctx, hub),
                  check_ledger_matches(ctx, hub)]
    except httpx.HTTPError as exc:
        checks.append(Check("run", "run completed", False, f"HTTP error during run: {type(exc).__name__}"))
    finally:
        attempts_all = session.execute(select(CrmSyncAttempt)).scalars().all()
        known = {str(a.external_id) for a in attempts_all if a.external_id}
        known |= {e.external_id for e in session.execute(select(ExternalIdentifier)).scalars()}
        known |= {r.created_id for r in transport.log if r.created_id}
        out.say("Cleaning up ...")
        try:
            checks.append(cleanup(client, [r.email for r in plan], known, verify_polls, poll_sleep, out))
        except httpx.HTTPError as exc:
            checks.append(Check("e", "cleanup deletes and verifies", False,
                                f"HTTP error during cleanup: {type(exc).__name__}"))
        client.close()

    for c in checks:
        out.say(f"[{'PASS' if c.passed else 'FAIL'}] ({c.key}) {c.name}: {c.detail}")
    summary = {
        "run_id": run_id, "target": target.base_url, "target_kind": target.kind,
        "records": len(plan),
        "scenarios": {r.label: {"scenario": r.scenario, "expect": r.expect} for r in plan},
        "http": {"requests": len(transport.log),
                 "injected_failures": sum(1 for r in transport.log if r.injected),
                 "creates": sum(1 for r in transport.log if r.created_id)},
        "checks": [c.__dict__ for c in checks],
        "passed": all(c.passed for c in checks),
        "ledger_path": str(ledger_path),
    }
    report_path = out_dir / f"report-{run_id}.json"
    report_path.write_text(out.scrub(json.dumps(summary, indent=2, sort_keys=True)))
    out.say(f"Report: {report_path}")
    passed = sum(1 for c in checks if c.passed)
    out.say(f"Result: {passed}/{len(checks)} checks passed")
    if not all(c.passed for c in checks if c.key == "e"):
        out.say(f"Cleanup incomplete: rerun with --cleanup-only {run_id} (same target and token)")
    session.close()
    return EXIT_OK if summary["passed"] else EXIT_CHECKS_FAILED


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="RelayIQ HubSpot end-to-end verification harness")
    ap.add_argument("--confirm-live", action="store_true",
                    help=f"required to write to {LIVE_BASE_URL}")
    ap.add_argument("--records", type=int, default=20)
    ap.add_argument("--out-dir", default=None, help="where the ledger and report go (default: a temp dir)")
    ap.add_argument("--cleanup-only", metavar="RUN_ID", default=None,
                    help="only delete contacts left behind by an earlier run")
    ap.add_argument("--max-retries", type=int, default=5)
    ap.add_argument("--retry-backoff", type=float, default=None, help="base seconds (live 1.0, fake 0)")
    ap.add_argument("--pacing", type=float, default=None, help="min seconds between requests (live 0.25)")
    ap.add_argument("--verify-polls", type=int, default=None, help="search polls after delete (live 6)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None, environ: dict[str, str] | None = None,
         stream: Any = None, probe: Callable[[str], bool] | None = None) -> int:
    env = environ if environ is not None else os.environ
    out = Output(None, stream)
    try:
        args = parse_args(argv)
        return run(args, env, out, probe)
    except HarnessRefusal as exc:
        out.say(f"REFUSED: {exc}")
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
