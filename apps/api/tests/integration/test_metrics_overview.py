"""Integration: the Overview rates through the API. A cache hit is not a redundant call."""

from sqlalchemy import select

from relayiq.models import CostLedgerEntry

FIELDS = ["job_title", "seniority"]


def _overview(client, env) -> dict:
    r = client.get("/v1/metrics/overview", headers=env.headers("analyst"))
    assert r.status_code == 200, r.text
    return r.json()


def _field_entries(helpers, tenant_id: str) -> list[CostLedgerEntry]:
    session = helpers.session()
    try:
        return list(session.execute(
            select(CostLedgerEntry).where(CostLedgerEntry.tenant_id == tenant_id,
                                          CostLedgerEntry.operation == "enrich_field")
        ).scalars())
    finally:
        session.close()


def test_overview_separates_cache_hits_from_redundant_calls(client, make_env, helpers, contact_pool):
    env = make_env("metrics")

    empty = _overview(client, env)
    assert empty["cache_hit_rate"] is None
    assert empty["redundant_call_rate"] is None

    _, contact = helpers.enrich_until(
        client, env, contact_pool, FIELDS,
        lambda j: j["status"] == "completed" and j["result_summary"].get("fields_filled") == len(FIELDS),
    )
    bought = _overview(client, env)
    assert bought["cache_hit_rate"] == 0.0
    assert bought["redundant_call_rate"] == 0.0

    again = helpers.enrich(client, env, helpers.contact_payload(contact), FIELDS)
    assert again.status_code == 201, again.text
    assert again.json()["pre_decision"] == "use_cache"

    entries = _field_entries(helpers, env.tenant_id)
    hits = [e for e in entries if e.cache_status in ("hit", "stale_hit")]
    assert len(hits) == len(FIELDS)
    assert all(e.provider_key is None and not e.was_redundant for e in hits)

    served = _overview(client, env)
    assert served["cache_hit_rate"] == round(len(hits) / len(entries), 4)
    assert served["cache_hit_rate"] > 0
    assert served["redundant_call_rate"] == 0.0
