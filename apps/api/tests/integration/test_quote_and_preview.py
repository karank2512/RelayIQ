"""Quote, CRM preview and execution are three different things. Through the public API on real
Postgres/Redis: a quote leaves no trace and bounds what the job costs, and a CRM preview does
not stand in for the real sync. All amounts are simulator credits."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from relayiq.models import (
    Account,
    Budget,
    CanonicalFieldValue,
    Contact,
    CostLedgerEntry,
    CrmSyncAttempt,
    EnrichmentJob,
    PolicyDecision,
    ProviderRequest,
    RoutingDecision,
)
from relayiq.providers.registry import get_registry
from relayiq.services.cache import get_redis

NICO = {
    "work_email": "nico.ellery@larkspursecurity.test",
    "full_name": "Nico Ellery",
    "company_domain": "larkspursecurity.test",
}
TENANT_TABLES = (
    Contact, Account, EnrichmentJob, PolicyDecision, CostLedgerEntry, ProviderRequest,
    RoutingDecision, CanonicalFieldValue, CrmSyncAttempt,
)


@pytest.fixture(autouse=True)
def _closed_breakers():
    """Breaker state is shared through Redis; one left open by another test would reroute us."""
    for key in ("alpha", "beta"):
        get_registry().breaker(key).record_success()


@pytest.fixture()
def fresh_env(make_env):
    """A tenant of its own, so nothing is in the canonical store or the cache yet."""
    return make_env("quote")


def _footprint(helpers, tenant_id: str) -> dict:
    """Everything the tenant has stored: row counts per table and its Redis keys."""
    with helpers.session() as session:
        rows = {
            m.__tablename__: session.scalar(
                select(func.count()).select_from(m).where(m.tenant_id == tenant_id)
            )
            for m in TENANT_TABLES
        }
    return rows | {"redis": sorted(get_redis().scan_iter(f"riq:*:{tenant_id}:*"))}


def _quote(client, env, entity: dict, fields: list[str], entity_type: str = "contact", **extra) -> dict:
    r = client.post(
        "/v1/enrichment/decide",
        json={"entity_type": entity_type, "entity": entity, "requested_fields": fields, **extra},
        headers=env.headers("operator"),
    )
    assert r.status_code == 200, r.text
    return r.json()


def _sync(client, env, contact_id: str, *, dry_run: bool) -> dict:
    r = client.post(
        "/v1/crm/sync",
        json={"entity_type": "contact", "entity_id": contact_id, "dry_run": dry_run},
        headers=env.headers("operator"),
    )
    assert r.status_code == 201, r.text
    return r.json()


def _crm_records(client, env) -> list[dict]:
    r = client.get("/v1/crm/simulator/records", headers=env.headers("analyst"))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_quote_for_an_unknown_contact_changes_nothing(client, fresh_env, helpers):
    before = _footprint(helpers, fresh_env.tenant_id)
    quote = _quote(client, fresh_env, {"work_email": "never.seen@nowhere.test"}, ["job_title"])
    assert _footprint(helpers, fresh_env.tenant_id) == before
    assert quote["decision"] == "enrich"
    assert quote["fields_to_enrich"] == ["job_title"]
    assert quote["entity_known"] is False
    assert (quote["quote_min_credits"], quote["quote_max_credits"]) == (1.0, 3.0)
    assert quote["estimated_cost_credits"] == 1.0


def test_quote_for_an_unknown_account_changes_nothing(client, fresh_env, helpers):
    before = _footprint(helpers, fresh_env.tenant_id)
    quote = _quote(client, fresh_env, {"root_domain": "nowhere.test"}, ["industry"], "account")
    assert _footprint(helpers, fresh_env.tenant_id) == before
    assert (quote["decision"], quote["entity_known"]) == ("enrich", False)


@pytest.mark.parametrize("spent,reserved,decision,quoted,status,cost", [
    (9, 0, "enrich", (1.0, 3.0), "completed", 3.0),              # yesterday's spend is gone
    (0, 10, "budget_block", (0.0, 0.0), "blocked_budget", 0.0),  # running jobs keep their holds
])
def test_quote_leaves_a_due_budget_reset_to_the_next_job(
    client, fresh_env, helpers, spent, reserved, decision, quoted, status, cost
):
    headers = fresh_env.headers("admin")
    campaign = client.post("/v1/admin/campaigns", json={"name": "Daily"}, headers=headers).json()
    day = (datetime.now(UTC) - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
    with helpers.session() as session:
        budget = Budget(
            tenant_id=fresh_env.tenant_id, campaign_id=campaign["id"], name="Daily cap", kind="hard",
            period="daily", period_start=day, limit_credits=10, spent_credits=spent,
            reserved_credits=reserved,
        )
        session.add(budget)
        session.commit()
        before = _footprint(helpers, fresh_env.tenant_id)
        quote = _quote(client, fresh_env, NICO, ["job_title"], campaign_id=campaign["id"])
        assert quote["decision"] == decision
        assert (quote["quote_min_credits"], quote["quote_max_credits"]) == quoted
        assert _footprint(helpers, fresh_env.tenant_id) == before
        session.refresh(budget)
        stored = (float(budget.spent_credits), float(budget.reserved_credits), budget.period_start)
        assert stored == (spent, reserved, day)

        r = helpers.enrich(client, fresh_env, NICO, ["job_title"], campaign_id=campaign["id"])
        assert r.status_code == 201, r.text
        assert (r.json()["status"], r.json()["actual_cost_credits"]) == (status, cost)
        session.refresh(budget)  # the job did reset the day, and only the spent credits
        assert (float(budget.spent_credits), float(budget.reserved_credits)) == (cost, reserved)
        assert budget.period_start > day


def test_quote_keeps_the_shared_provider_rows_usable(client, fresh_env):
    """A job in another thread may be reading the provider rows this quote just loaded."""
    _quote(client, fresh_env, NICO, ["job_title"])
    config = get_registry().config("beta")
    assert config is not None and config.reliability_prior > 0


def test_execute_stays_inside_the_quoted_range(client, fresh_env, helpers):
    quote = _quote(client, fresh_env, NICO, ["job_title"])
    assert (quote["quote_min_credits"], quote["quote_max_credits"]) == (1.0, 3.0)

    r = helpers.enrich(client, fresh_env, NICO, ["job_title"])
    assert r.status_code == 201, r.text
    assert r.json()["actual_cost_credits"] == 3.0  # Beta 2.0, then Alpha 1.0 as second opinion

    again = _quote(client, fresh_env, NICO, ["job_title"])
    assert (again["decision"], again["entity_known"]) == ("use_cache", True)
    assert (again["quote_min_credits"], again["quote_max_credits"]) == (0.0, 0.0)


def test_quote_leaves_out_the_second_opinion_a_policy_rules_out(client, fresh_env, helpers):
    policy = {
        "version": 1,
        "defaults": {"max_candidates": 1},
        "fields": {"contact.job_title": {"providers": ["beta", "alpha"], "strategy": "quality_first"}},
    }
    r = client.post(
        "/v1/admin/routing-policies", json={"name": "single", "document": policy, "activate": True},
        headers=fresh_env.headers("operator"),
    )
    assert r.status_code == 201, r.text
    quote = _quote(client, fresh_env, NICO, ["job_title"])
    assert (quote["quote_min_credits"], quote["quote_max_credits"]) == (1.0, 2.0)

    r = helpers.enrich(client, fresh_env, NICO, ["job_title"])
    assert r.status_code == 201, r.text
    assert r.json()["actual_cost_credits"] == 2.0  # Beta's answer is stale, but nobody else is asked


def test_crm_preview_does_not_suppress_the_real_sync(client, fresh_env, helpers, contact_pool):
    for _ in range(30):
        payload = helpers.contact_payload(next(contact_pool))
        r = helpers.enrich(client, fresh_env, payload, ["job_title", "seniority"], dry_run=True)
        assert r.status_code == 201, r.text
        job = r.json()
        if job["result_summary"].get("crm_sync") == "skipped" and job["result_summary"]["accepted"]:
            break
    else:
        pytest.fail("no accepted job with a CRM preview within 30 contacts")
    assert job["actual_cost_credits"] > 0  # a CRM preview is not a free run
    assert _crm_records(client, fresh_env) == []

    real = _sync(client, fresh_env, job["entity_id"], dry_run=False)
    assert (real["status"], real["dry_run"]) == ("success", False)
    (record,) = _crm_records(client, fresh_env)
    assert record["properties"]["email"] == payload["work_email"]

    repeated = _sync(client, fresh_env, job["entity_id"], dry_run=False)
    assert (repeated["id"], repeated["status"]) == (real["id"], "success")
    assert len(_crm_records(client, fresh_env)) == 1

    preview = _sync(client, fresh_env, job["entity_id"], dry_run=True)
    assert preview["dry_run"] is True
    assert preview["id"] != real["id"]
    assert len(_crm_records(client, fresh_env)) == 1
