"""The HubSpot end-to-end harness (relayiq.scripts.hubspot_e2e), run against the loopback
fake HubSpot server. Nothing here reaches HubSpot."""

import io
import json
from pathlib import Path

import httpx
import pytest

from relayiq.scripts import hubspot_e2e
from tests.fakes.hubspot_server import FakeHubSpot

TOKEN = "fake-token-for-local-server-0123456789"


@pytest.fixture()
def fake():
    with FakeHubSpot(expected_token=TOKEN) as server:
        yield server


def _client(fake: FakeHubSpot, token: str | None = TOKEN) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=fake.base_url, headers=headers, timeout=5.0)


# --- the harness ---

def _run(argv: list[str], env: dict[str, str]) -> tuple[int, str]:
    buf = io.StringIO()
    rc = hubspot_e2e.main(argv, environ=env, stream=buf)
    return rc, buf.getvalue()


class TestHarness:
    def test_full_run_against_fake_passes_and_cleans_up(self, fake, tmp_path):
        rc, out = _run(["--out-dir", str(tmp_path)],
                       {"HUBSPOT_TOKEN": TOKEN, "HUBSPOT_BASE_URL": fake.base_url})
        assert rc == 0, out
        assert out.index("Target: ") < out.index("Writing through")
        assert "(local fake HubSpot server)" in out
        for key in "abcde":
            assert f"[PASS] ({key})" in out
        assert fake.live_contacts() == []
        created = fake.all_contacts()
        assert len(created) == 16 and all(c["archived"] for c in created)
        assert all(c["properties"]["email"].startswith("relayiq-e2e-") and
                   c["properties"]["email"].endswith("@example.com") for c in created)
        assert all(r["path"].startswith("/crm/v3/objects/contacts") for r in fake.requests())
        # the token appears nowhere: stdout, the report, the ledger, the fake's log
        assert TOKEN not in out
        for f in Path(tmp_path).iterdir():
            assert TOKEN.encode() not in f.read_bytes(), f.name
        report = json.loads(next(tmp_path.glob("report-*.json")).read_text())
        assert report["passed"] is True and report["target_kind"] == "fake"
        assert report["http"]["injected_failures"] == 2

    def test_missing_token_fails_closed_before_any_request(self, fake):
        for env in ({"HUBSPOT_BASE_URL": fake.base_url},
                    {"HUBSPOT_TOKEN": "   ", "HUBSPOT_BASE_URL": fake.base_url}):
            rc, out = _run([], env)
            assert rc == hubspot_e2e.EXIT_REFUSED and "HUBSPOT_TOKEN is not set" in out
        assert fake.requests() == []

    @pytest.mark.parametrize("url", [
        "https://example.com",
        "http://api.hubapi.com",
        "https://api.hubapi.com.evil.test",
        "https://api.hubapi.com/crm",
        "http://10.0.0.5:8765",
        "http://127.0.0.1",
    ])
    def test_refuses_unknown_targets(self, url):
        rc, out = _run([], {"HUBSPOT_TOKEN": TOKEN, "HUBSPOT_BASE_URL": url})
        assert rc == hubspot_e2e.EXIT_REFUSED and "REFUSED" in out
        assert TOKEN not in out

    def test_refuses_loopback_that_is_not_the_fake(self):
        rc, out = _run([], {"HUBSPOT_TOKEN": TOKEN, "HUBSPOT_BASE_URL": "http://127.0.0.1:9"})
        assert rc == hubspot_e2e.EXIT_REFUSED and "does not answer as the RelayIQ fake" in out

    def test_live_target_needs_confirmation_and_sends_nothing(self, monkeypatch):
        def no_network(*a, **k):
            raise AssertionError("no request may be built for an unconfirmed live run")

        monkeypatch.setattr(hubspot_e2e, "_build_client", no_network)
        rc, out = _run([], {"HUBSPOT_TOKEN": TOKEN})  # default base URL is api.hubapi.com
        assert rc == hubspot_e2e.EXIT_REFUSED
        assert out.startswith("Target: https://api.hubapi.com (LIVE HubSpot account)")
        assert "--confirm-live" in out and TOKEN not in out

    def test_harness_detects_a_gate_that_lets_low_confidence_through(self, fake, tmp_path, monkeypatch):
        real = hubspot_e2e.sync_entity

        def leaky_sync(*args, **kwargs):
            kwargs["min_confidence"] = 0.0
            return real(*args, **kwargs)

        monkeypatch.setattr(hubspot_e2e, "sync_entity", leaky_sync)
        rc, out = _run(["--out-dir", str(tmp_path)],
                       {"HUBSPOT_TOKEN": TOKEN, "HUBSPOT_BASE_URL": fake.base_url})
        assert rc == hubspot_e2e.EXIT_CHECKS_FAILED
        assert "[FAIL] (c)" in out and "[FAIL] (d)" in out
        assert "[PASS] (e)" in out and fake.live_contacts() == []  # cleanup still ran

    def test_cleanup_only_sweeps_a_previous_run(self, fake):
        run_id = "20261205000000abcd"
        c = _client(fake)
        for i in (0, 5, 19):
            c.post("/crm/v3/objects/contacts", json={"properties": {
                "email": hubspot_e2e.email_for(run_id, i)}})
        c.post("/crm/v3/objects/contacts", json={"properties": {"email": "someone-else@example.com"}})
        rc, out = _run(["--cleanup-only", run_id],
                       {"HUBSPOT_TOKEN": TOKEN, "HUBSPOT_BASE_URL": fake.base_url})
        assert rc == 0, out
        assert [x["properties"]["email"] for x in fake.live_contacts()] == ["someone-else@example.com"]

    def test_harness_reads_retry_on_rate_limit(self, fake, monkeypatch):
        monkeypatch.setattr(hubspot_e2e, "HTTP_RETRY_SLEEP", 0.0)
        fake.inject(429, count=2, method="POST")
        assert hubspot_e2e.hs_search_email(_client(fake), "nobody@example.com") == []
        assert [r["status"] for r in fake.requests()] == [429, 429, 200]

    def test_output_scrubs_the_token(self):
        buf = io.StringIO()
        hubspot_e2e.Output(TOKEN, buf).say(f"oops {TOKEN} leaked")
        assert TOKEN not in buf.getvalue() and "[redacted]" in buf.getvalue()

    def test_plan_shape(self):
        plan = hubspot_e2e.build_plan("20261205000000abcd", 20)
        assert len(plan) == 20
        assert sum(r.expect == "written" for r in plan) == 16
        assert sum(r.expect == "held_back" for r in plan) == 3
        assert all(r.email.endswith("@example.com") and r.email.startswith("relayiq-e2e-") for r in plan)
        with pytest.raises(hubspot_e2e.HarnessRefusal):
            hubspot_e2e.build_plan("x", 5)
