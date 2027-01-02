"""Hard budgets through the public API, against real Postgres/Redis (ADR-014): the cap holds
for one job that wants a second opinion and for several jobs racing for the same credits.
All amounts are simulator credits."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from relayiq.models import (
    Budget,
    CostLedgerEntry,
    ProviderHealthWindow,
    ProviderRequest,
    RoutingDecision,
)
from relayiq.providers.registry import get_registry
from relayiq.providers.simulators import SimulatedProvider, make_alpha, make_beta
from relayiq.services import budget as budget_service
from relayiq.services.provider_exec import _window_start

NICO = {
    "work_email": "nico.ellery@larkspursecurity.test",
    "full_name": "Nico Ellery",
    "company_domain": "larkspursecurity.test",
}


@pytest.fixture(autouse=True)
def _closed_breakers():
    """Breaker state is shared through Redis; one left open by another test would reroute us."""
    for key in ("alpha", "beta"):
        get_registry().breaker(key).record_success()


@pytest.fixture()
def budget_env(make_env):
    """A tenant of its own, so nothing about Nico is in the canonical store or the cache."""
    return make_env("budget")


def _capped_campaign(client, env, limit: float, **budget) -> str:
    r = client.post("/v1/admin/campaigns", json={"name": "Capped"}, headers=env.headers("operator"))
    assert r.status_code == 201, r.text
    campaign_id = r.json()["id"]
    r = client.post(
        "/v1/admin/budgets",
        json={"campaign_id": campaign_id, "name": "Cap", "kind": "hard", "limit_credits": limit, **budget},
        headers=env.headers("admin"),
    )
    assert r.status_code == 201, r.text
    return campaign_id


def _budget(client, env, campaign_id: str) -> dict:
    r = client.get("/v1/admin/campaigns", headers=env.headers("analyst"))
    assert r.status_code == 200, r.text
    (budget,) = next(c for c in r.json() if c["id"] == campaign_id)["budgets"]
    return budget


def _reported_spend(client, env, campaign_id: str) -> float:
    r = client.get("/v1/metrics/cost", params={"campaign_id": campaign_id}, headers=env.headers("analyst"))
    assert r.status_code == 200, r.text
    return r.json()["total_spend_credits"]


def _paid(helpers, job_id: str) -> dict[str, float]:
    return {e["provider_key"]: e["actual"] for e in helpers.ledger_entries(job_id) if e["actual"]}


def test_nico_hard_cap_2(client, budget_env, helpers):
    campaign_id = _capped_campaign(client, budget_env, 2)
    r = helpers.enrich(client, budget_env, NICO, ["job_title"], campaign_id=campaign_id)
    assert r.status_code == 201, r.text
    job = r.json()
    budget = _budget(client, budget_env, campaign_id)
    assert job["actual_cost_credits"] == 2.0
    assert (budget["spent_credits"], budget["reserved_credits"]) == (2.0, 0.0)
    assert _paid(helpers, job["id"]) == {"beta": 2.0}
    assert _reported_spend(client, budget_env, campaign_id) == 2.0
    assert job["result_summary"]["providers_used"] == ["beta"]
    assert job["result_summary"]["budget_skips"][0]["kind"] == "stale_cross_check"


def test_nico_hard_cap_3(client, budget_env, helpers):
    campaign_id = _capped_campaign(client, budget_env, 3)
    r = helpers.enrich(client, budget_env, NICO, ["job_title"], campaign_id=campaign_id)
    assert r.status_code == 201, r.text
    job = r.json()
    budget = _budget(client, budget_env, campaign_id)
    assert job["actual_cost_credits"] == 3.0
    assert (budget["spent_credits"], budget["reserved_credits"]) == (3.0, 0.0)
    assert _paid(helpers, job["id"]) == {"alpha": 1.0, "beta": 2.0}
    assert _reported_spend(client, budget_env, campaign_id) == 3.0
    assert "budget_skips" not in job["result_summary"]


def _contacts_wanting_a_second_opinion(world: dict, count: int) -> list[dict]:
    """Contacts both simulators answer with a job title older than the 30-day fresh window.
    The simulators are pure and seeded, so asking them directly predicts the pipeline."""
    simulators = (make_alpha(), make_beta())
    found: list[dict] = []
    for contact in world["contacts"]:
        email = contact["truth"].get("work_email")
        if contact["tags"] or not email:
            continue
        titles = [
            s.enrich("contact", {"work_email": email}, ["job_title"]).fields.get("job_title")
            for s in simulators
        ]
        if all(t is not None and (t.source_age_days or 0) > 30 for t in titles):
            found.append(contact)
            if len(found) == count:
                return found
    pytest.fail(f"the synthetic world has only {len(found)} suitable contacts, need {count}")


def _open_health_windows(session) -> None:
    """The first call of a 5-minute window inserts the shared per-provider health row. Create it
    up front so four simultaneous first calls do not race on that unrelated unique index."""
    now = datetime.now(UTC)
    for start in (_window_start(now), _window_start(now + timedelta(minutes=5))):
        for key in ("alpha", "beta"):
            exists = session.execute(select(ProviderHealthWindow.id).where(
                ProviderHealthWindow.provider_key == key, ProviderHealthWindow.window_start == start,
            )).scalar_one_or_none()
            if exists is None:
                session.add(ProviderHealthWindow(provider_key=key, window_start=start))
    session.commit()


def test_parallel_jobs_never_exceed_the_hard_cap(client, budget_env, helpers, world):
    """Four jobs that each want 3.0 credits share a cap of 5. Who gets what depends on timing;
    the assertions hold for every interleaving."""
    cap = 5.0
    contacts = _contacts_wanting_a_second_opinion(world, 4)
    campaign_id = _capped_campaign(client, budget_env, cap)
    session = helpers.session()
    _open_health_windows(session)
    session.close()

    samples: list[float] = []
    stop = threading.Event()

    def sample() -> None:
        s = helpers.session()
        try:
            while not stop.is_set():
                spent, reserved = s.execute(
                    select(Budget.spent_credits, Budget.reserved_credits)
                    .where(Budget.campaign_id == campaign_id)
                ).one()
                samples.append(float(spent) + float(reserved))
                s.rollback()  # next read sees the latest commit
                time.sleep(0.002)
        finally:
            s.close()

    def submit(contact: dict):
        return helpers.enrich(client, budget_env, helpers.contact_payload(contact), ["job_title"],
                              campaign_id=campaign_id)

    sampler = threading.Thread(target=sample)
    sampler.start()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(submit, contacts))
    finally:
        stop.set()
        sampler.join()

    assert [r.status_code for r in responses] == [201] * 4, [r.text for r in responses]
    jobs = [r.json() for r in responses]
    budget = _budget(client, budget_env, campaign_id)
    spent = budget["spent_credits"]
    assert samples and max(samples) <= cap
    assert spent <= cap
    assert budget["reserved_credits"] == 0.0

    session = helpers.session()
    try:
        ledger = sum(float(a) for a in session.execute(
            select(CostLedgerEntry.actual_cost_credits).where(CostLedgerEntry.campaign_id == campaign_id)
        ).scalars())
    finally:
        session.close()
    assert sum(j["actual_cost_credits"] for j in jobs) == spent == ledger
    assert any(j["status"] == "blocked_budget" or j["result_summary"].get("budget_skips") for j in jobs)


@pytest.fixture()
def accounts(client, budget_env, helpers):
    """Factory for job accounts on one capped budget, each with a database session of its own."""
    sessions: list[Session] = []

    def open_accounts(count: int, limit: float, **budget_fields):
        campaign_id = _capped_campaign(client, budget_env, limit, **budget_fields)
        opened = []
        for _ in range(count):
            s = helpers.session()
            sessions.append(s)
            budget = s.execute(select(Budget).where(Budget.campaign_id == campaign_id)).scalar_one()
            s.commit()
            opened.append(budget_service.JobBudget(s, budget))
        return campaign_id, opened

    yield open_accounts
    for s in sessions:
        s.close()


def test_daily_cap_holds_across_midnight(client, budget_env, accounts, helpers):
    campaign_id, (before, after) = accounts(2, limit=2, period="daily")
    assert before.ensure(2).allowed

    s = helpers.session()  # midnight passes: the open day is now yesterday
    s.execute(select(Budget).where(Budget.campaign_id == campaign_id)).scalar_one().period_start -= (
        timedelta(days=1)
    )
    s.commit()
    s.close()

    after.session.refresh(after.budget)
    assert not after.ensure(2).allowed
    before.charge(2)
    assert not after.ensure(2).allowed
    budget = _budget(client, budget_env, campaign_id)
    assert (budget["spent_credits"], budget["reserved_credits"]) == (2.0, 0.0)


def test_overrun_is_measured_before_anyone_else_can_release(client, budget_env, accounts, monkeypatch):
    campaign_id, (overbilled, other, later) = accounts(3, limit=4)
    assert overbilled.ensure(2).allowed and other.ensure(2).allowed
    commit = overbilled.session.commit

    def commit_then_release_other():
        commit()
        other.release()

    with monkeypatch.context() as m:
        m.setattr(overbilled.session, "commit", commit_then_release_other)
        overbilled.charge(3)  # one credit above its hold, while the other job holds the rest
    assert overbilled.overrun == 1
    budget = _budget(client, budget_env, campaign_id)
    assert (budget["spent_credits"], budget["reserved_credits"]) == (3.0, 0.0)
    assert not overbilled.ensure(1).allowed
    assert later.ensure(1).allowed


def test_failed_read_back_does_not_leak_the_hold(client, budget_env, helpers, monkeypatch):
    """The hold commits, re-reading the budget row fails, and then the provider call fails."""
    campaign_id = _capped_campaign(client, budget_env, 2)
    refresh = Session.refresh

    def refresh_all_but_budgets(self, obj, *args, **kwargs):
        if isinstance(obj, Budget) and float(obj.reserved_credits):
            raise RuntimeError("connection lost")
        refresh(self, obj, *args, **kwargs)

    def failing_call(*args, **kwargs):
        raise RuntimeError("provider client crashed")

    with monkeypatch.context() as m:
        m.setattr(Session, "refresh", refresh_all_but_budgets)
        m.setattr("relayiq.engines.orchestrator.execute_with_retries", failing_call)
        r = helpers.enrich(client, budget_env, NICO, ["job_title"], campaign_id=campaign_id)
    assert r.status_code == 500
    budget = _budget(client, budget_env, campaign_id)
    assert (budget["spent_credits"], budget["reserved_credits"]) == (0.0, 0.0)
    (job,) = client.get("/v1/enrichment/jobs", headers=budget_env.headers("analyst")).json()["items"]
    assert (job["status"], job["error"]) == ("failed", "provider client crashed")


def _no_price(*args):
    raise ValueError("no price list")


@pytest.mark.parametrize("price", [
    pytest.param(_no_price, id="raises"),
    pytest.param(lambda *args: float("inf"), id="inf"),
    pytest.param(lambda *args: float("nan"), id="nan"),
])
def test_unpriced_provider_is_skipped_not_fatal(client, budget_env, helpers, monkeypatch, price):
    field_cost = SimulatedProvider.field_cost
    monkeypatch.setattr(
        SimulatedProvider, "field_cost",
        lambda self, *args: price(*args) if self.key == "beta" else field_cost(self, *args),
    )
    campaign_id = _capped_campaign(client, budget_env, 3)
    r = helpers.enrich(client, budget_env, NICO, ["job_title"], campaign_id=campaign_id)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "completed"
    assert job["result_summary"]["providers_used"] == ["alpha"]
    assert job["result_summary"]["budget_skips"][0] == {
        "kind": "primary", "provider": "beta", "fields": ["job_title"], "needed_credits": None,
        "reason": "no declared price under a hard budget",
    }
    assert _paid(helpers, job["id"]) == {"alpha": 1.0}
    budget = _budget(client, budget_env, campaign_id)
    assert (budget["spent_credits"], budget["reserved_credits"]) == (1.0, 0.0)

    session = helpers.session()
    try:
        called = session.execute(
            select(ProviderRequest.provider_key).where(ProviderRequest.workflow_id == job["id"])
        ).scalars().all()
        candidates = session.execute(
            select(RoutingDecision.candidates).where(RoutingDecision.job_id == job["id"])
        ).scalar_one()
    finally:
        session.close()
    assert called == ["alpha"]
    beta = next(c for c in candidates if c["provider"] == "beta")
    assert beta["cost"] is None and beta["unpriced"] is True


def _overbilling_beta(monkeypatch, *, declared: float, billed: float) -> None:
    """Beta bills more than its price list says. Alpha still answers, but has no usable price."""
    enrich = SimulatedProvider.enrich

    def enrich_at_fixed_bill(self, *args, **kwargs):
        result = enrich(self, *args, **kwargs)
        result.cost_credits = billed if self.key == "beta" else 1.0
        return result

    monkeypatch.setattr(SimulatedProvider, "field_cost",
                        lambda self, *args: declared if self.key == "beta" else float("nan"))
    monkeypatch.setattr(SimulatedProvider, "enrich", enrich_at_fixed_bill)


def test_overrun_also_stops_unpriced_calls(client, budget_env, helpers, monkeypatch):
    """Soft budget with a per-record maximum of 1: Beta overruns it, so the unpriced second
    opinion from Alpha is not bought."""
    _overbilling_beta(monkeypatch, declared=1.0, billed=2.0)
    campaign_id = _capped_campaign(client, budget_env, 10, kind="soft", per_record_max=1)
    r = helpers.enrich(client, budget_env, NICO, ["job_title"], campaign_id=campaign_id)
    assert r.status_code == 201, r.text
    job = r.json()
    summary = job["result_summary"]
    assert job["actual_cost_credits"] == 2.0
    assert summary["providers_used"] == ["beta"]
    assert (summary["authorized_max_credits"], summary["budget_overrun_credits"]) == (1.0, 1.0)
    assert [(s["provider"], s["needed_credits"], s["reason"]) for s in summary["budget_skips"]] == [
        ("alpha", None, "budget overrun recorded")
    ]
    budget = _budget(client, budget_env, campaign_id)
    assert (budget["spent_credits"], budget["reserved_credits"]) == (2.0, 0.0)


def test_failed_job_still_reports_its_overrun(client, budget_env, helpers, monkeypatch):
    def failing_step(*args, **kwargs):
        raise RuntimeError("reconciliation crashed")

    _overbilling_beta(monkeypatch, declared=2.0, billed=3.0)
    monkeypatch.setattr("relayiq.engines.orchestrator.reconcile_field", failing_step)
    campaign_id = _capped_campaign(client, budget_env, 2)
    r = helpers.enrich(client, budget_env, NICO, ["job_title"], campaign_id=campaign_id)
    assert r.status_code == 500
    budget = _budget(client, budget_env, campaign_id)
    assert (budget["spent_credits"], budget["reserved_credits"]) == (3.0, 0.0)
    (job,) = client.get("/v1/enrichment/jobs", headers=budget_env.headers("analyst")).json()["items"]
    assert (job["status"], job["error"]) == ("failed", "reconciliation crashed")
    assert job["actual_cost_credits"] == 3.0
    assert job["result_summary"] == {"authorized_max_credits": 2.0, "budget_overrun_credits": 1.0}
