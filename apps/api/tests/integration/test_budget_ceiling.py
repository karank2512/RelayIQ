"""Hard budgets through the public API, against real Postgres/Redis (ADR-014): the cap holds
for one job that wants a second opinion and for several jobs racing for the same credits.
All amounts are simulator credits."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from relayiq.models import Budget, CostLedgerEntry, ProviderHealthWindow
from relayiq.providers.registry import get_registry
from relayiq.providers.simulators import make_alpha, make_beta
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


def _capped_campaign(client, env, limit: float) -> str:
    r = client.post("/v1/admin/campaigns", json={"name": "Capped"}, headers=env.headers("operator"))
    assert r.status_code == 201, r.text
    campaign_id = r.json()["id"]
    r = client.post(
        "/v1/admin/budgets",
        json={"campaign_id": campaign_id, "name": "Hard cap", "kind": "hard", "limit_credits": limit},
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
