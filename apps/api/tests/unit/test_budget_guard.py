"""The pipeline under a budget, end to end but hermetic (SQLite, fakeredis, simulators).

Nico Ellery is the worked example from ADR-014. With seed 42, Beta sells a 200-day-old job
title for 2.0 credits; that is past the freshness window, so the pipeline wants a second
opinion from Alpha for another 1.0. All amounts are simulator credits.
"""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from relayiq.engines import orchestrator, routing
from relayiq.engines.orchestrator import run_enrichment_job
from relayiq.enums import ProviderOutcome
from relayiq.models import (
    Budget,
    Campaign,
    Contact,
    CostLedgerEntry,
    EnrichmentJob,
    FieldObservation,
    ProviderConfig,
    ProviderRequest,
    RoutingDecision,
    RoutingPolicy,
)
from relayiq.providers.base import EnrichmentCallResult, ProviderFieldValue
from relayiq.providers.registry import reset_registry
from relayiq.providers.simulators import SimulatedProvider, make_alpha, make_beta
from relayiq.services.cache import FieldCache

WORLD = str(Path(__file__).resolve().parents[2] / "data" / "synthetic_world.json")

ALPHA_FIRST = {
    "version": 1,
    "defaults": {"strategy": "balanced", "fallback": True, "max_candidates": 3},
    "fields": {"contact.job_title": {"providers": ["alpha", "beta"], "strategy": "cheapest_capable"}},
}


@pytest.fixture(autouse=True)
def _fresh_registry():
    reset_registry()
    yield
    reset_registry()


@pytest.fixture()
def pipeline(session, tenant, redis_client):
    """Build one Nico job, run it, and check the accounting every budgeted run must satisfy."""

    def build(*, cap=None, kind="hard", per_record=None, alpha=None, beta=None, policy=None):
        for key, prior, config in (("alpha", 0.86, alpha), ("beta", 0.9, beta)):
            session.add(ProviderConfig(
                key=key, display_name=key.title(), adapter=f"simulator.{key}", reliability_prior=prior,
                config={"world_path": WORLD, "seed": 42, **(config or {})},
            ))
        if policy:
            session.add(RoutingPolicy(tenant_id=tenant.id, name="test", document=policy, is_active=True))
        campaign = Campaign(tenant_id=tenant.id, name="Capped", filters={}, required_fields=[])
        contact = Contact(
            tenant_id=tenant.id, work_email="nico.ellery@larkspursecurity.test",
            full_name="Nico Ellery", company_domain="larkspursecurity.test",
        )
        session.add_all([campaign, contact])
        session.flush()
        budget = None
        if cap is not None:
            budget = Budget(tenant_id=tenant.id, campaign_id=campaign.id, name="Cap", kind=kind,
                            period="lifetime", limit_credits=cap, per_record_max=per_record)
            session.add(budget)
        job = EnrichmentJob(
            tenant_id=tenant.id, campaign_id=campaign.id, entity_type="contact", entity_id=contact.id,
            requested_fields=["job_title"], status="received",
        )
        session.add(job)
        session.commit()
        return job, budget

    def observe(job, budget):
        session.rollback()  # what counts is what was committed
        session.refresh(job)
        paid = [
            (e.provider_key, float(e.actual_cost_credits))
            for e in session.execute(
                select(CostLedgerEntry).where(CostLedgerEntry.job_id == job.id)
            ).scalars()
            if e.provider_key and float(e.actual_cost_credits)
        ]
        spent = None
        if budget is not None:
            session.refresh(budget)
            spent, reserved = float(budget.spent_credits), float(budget.reserved_credits)
            if budget.kind == "hard":
                assert spent + reserved <= float(budget.limit_credits)
            assert reserved == 0
            assert spent == sum(c for _, c in paid) == float(job.actual_cost_credits)
        return SimpleNamespace(
            job=job, spent=spent, paid=sorted(paid), actual=float(job.actual_cost_credits),
            summary=job.result_summary, skips=job.result_summary.get("budget_skips"),
        )

    def run(**setup):
        job, budget = build(**setup)
        run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
        return observe(job, budget)

    return SimpleNamespace(build=build, observe=observe, run=run)


def test_nico_hard_cap_2_stops_at_the_cap(session, pipeline):
    r = pipeline.run(cap=2)
    skip = {"kind": "stale_cross_check", "provider": "alpha", "fields": ["job_title"],
            "needed_credits": 1.0, "reason": "hard budget exceeded"}
    assert r.spent == r.actual == 2.0
    assert r.paid == [("beta", 2.0)]
    assert r.skips == [skip]
    assert r.summary["authorized_max_credits"] == 2.0
    assert r.summary["providers_used"] == ["beta"]
    assert any("stale cross-check to alpha" in reason for reason in r.job.decision_reasons)
    route = session.execute(
        select(RoutingDecision).where(RoutingDecision.job_id == r.job.id)
    ).scalar_one()
    assert route.fallback_detail["stale_cross_check_skipped"] == skip


def test_nico_hard_cap_3_buys_the_second_opinion(pipeline):
    r = pipeline.run(cap=3)
    assert r.spent == r.actual == 3.0
    assert r.paid == [("alpha", 1.0), ("beta", 2.0)]
    assert r.skips is None
    assert r.summary["authorized_max_credits"] == 3.0


def test_fallback_reuses_credits_already_held(pipeline):
    """Beta is down. Its 2.0 hold pays for Alpha; the second opinion from Beta does not fit."""
    r = pipeline.run(cap=2, beta={"outage": True})
    assert r.spent == 1.0
    assert r.paid == [("alpha", 1.0)]
    assert [(s["kind"], s["provider"], s["needed_credits"]) for s in r.skips] == [
        ("stale_cross_check", "beta", 2.0)
    ]


@pytest.mark.parametrize(("cap", "paid", "skipped"), [
    (1.5, [], ("fallback", "beta", 2.0)),
    (2, [("beta", 2.0)], ("stale_cross_check", "alpha", 1.0)),
])
def test_pricier_fallback_needs_an_incremental_hold(pipeline, redis_client, cap, paid, skipped):
    """Alpha is planned (1.0) but down; falling back to Beta costs more than was held."""
    r = pipeline.run(cap=cap, policy=ALPHA_FIRST, alpha={"outage": True})
    assert r.paid == paid
    assert [(s["kind"], s["provider"], s["needed_credits"]) for s in r.skips] == [skipped]
    # Unaffordable is not the same as known-empty: the lookup must stay possible later.
    assert not list(redis_client.scan_iter("*:neg:*"))


def _no_price(*args):
    raise ValueError("no price list")


NO_USABLE_PRICE = [
    pytest.param(_no_price, id="raises"),
    pytest.param(lambda *args: float("inf"), id="inf"),
    pytest.param(lambda *args: float("nan"), id="nan"),
    pytest.param(lambda *args: -1.0, id="negative"),
]


@pytest.fixture()
def unpriced_beta(monkeypatch):
    """Break Beta's price list only: a call to Beta still answers and bills as usual."""
    field_cost, enrich = SimulatedProvider.field_cost, SimulatedProvider.enrich

    def install(price):
        def broken(self, *args):
            return price(*args) if self.key == "beta" else field_cost(self, *args)

        def enrich_at_real_prices(self, *args, **kwargs):
            with monkeypatch.context() as m:
                m.setattr(SimulatedProvider, "field_cost", field_cost)
                return enrich(self, *args, **kwargs)

        monkeypatch.setattr(SimulatedProvider, "field_cost", broken)
        monkeypatch.setattr(SimulatedProvider, "enrich", enrich_at_real_prices)

    return install


@pytest.mark.parametrize("price", NO_USABLE_PRICE)
def test_unpriced_call_is_refused_under_a_hard_cap(session, pipeline, unpriced_beta, price):
    unpriced_beta(price)
    r = pipeline.run(cap=3)
    assert r.job.status == "completed"
    assert session.execute(select(ProviderRequest.provider_key)).scalars().all() == ["alpha"]
    assert r.paid == [("alpha", 1.0)]
    reason = "no declared price under a hard budget"
    assert r.skips == [
        {"kind": kind, "provider": "beta", "fields": ["job_title"], "needed_credits": None, "reason": reason}
        for kind in ("primary", "stale_cross_check")
    ]
    route = session.execute(select(RoutingDecision)).scalar_one()
    json.dumps(route.candidates, allow_nan=False)
    beta = next(c for c in route.candidates if c["provider"] == "beta")
    assert beta["cost"] is None and beta["unpriced"] is True
    assert float(r.job.estimated_cost_credits) == 1.0


@pytest.mark.parametrize("price", NO_USABLE_PRICE)
def test_unpriced_call_is_booked_at_its_bill_under_a_soft_budget(session, pipeline, unpriced_beta, price):
    unpriced_beta(price)
    r = pipeline.run(cap=10, kind="soft")
    assert r.spent == 3.0
    assert r.paid == [("alpha", 1.0), ("beta", 2.0)]
    observed = session.execute(
        select(FieldObservation.cost_credits).where(FieldObservation.provider_key == "beta")
    ).scalar_one()
    assert float(observed) == 2.0
    assert float(session.execute(select(RoutingDecision.actual_cost_credits)).scalar_one()) == 2.0


@pytest.mark.parametrize("price", NO_USABLE_PRICE)
@pytest.mark.parametrize("strategy", ["cheapest_capable", "quality_first", "balanced", "dynamic"])
def test_unpriced_candidate_scores_finite_and_never_wins_on_cost(unpriced_beta, strategy, price):
    unpriced_beta(price)
    alpha, beta = (
        routing.score_candidate(strategy, a.key, a, "contact", "job_title")
        for a in (make_alpha(seed=42, world_path=WORLD), make_beta(seed=42, world_path=WORLD))
    )
    assert beta.cost == 0.0 and math.isfinite(beta.score)
    assert "unpriced" not in alpha.factors
    if strategy != "quality_first":
        assert alpha.score > beta.score


def test_unpriced_fields_share_what_the_bill_leaves(unpriced_beta):
    beta = make_beta(seed=42, world_path=WORLD)
    fields = ("job_title", "seniority", "department")
    result = EnrichmentCallResult(
        provider_key="beta", entity_type="contact", outcome=ProviderOutcome.SUCCESS,
        fields={f: ProviderFieldValue(f, "x") for f in fields}, cost_credits=4.0,
    )
    costs = orchestrator._field_costs(beta, "contact", result)
    assert costs == {"job_title": 2.0, "seniority": 1.2, "department": 1.0}
    unpriced_beta(lambda entity_type, field: 2.0 if field == "job_title" else float("nan"))
    costs = orchestrator._field_costs(beta, "contact", result)
    assert costs == {"job_title": 2.0, "seniority": 1.0, "department": 1.0}


def test_soft_budget_is_not_capped(pipeline):
    r = pipeline.run(cap=2, kind="soft")
    assert r.spent == 3.0
    assert r.skips is None


def test_per_record_max_covers_the_whole_job(pipeline):
    r = pipeline.run(cap=10, per_record=2)
    assert r.spent == 2.0
    assert len(r.skips) == 1 and "per-record" in r.skips[0]["reason"]


def test_no_budget_is_unrestricted(pipeline):
    r = pipeline.run()
    assert r.actual == 3.0
    assert r.skips is None
    assert "authorized_max_credits" not in r.summary


def test_bill_above_the_declared_price_is_reported(session, pipeline, redis_client, monkeypatch):
    """Spent credits are recorded even when a provider ignores its own price list, and the part
    past the cap is called out. Nothing further is bought."""
    original = SimulatedProvider.enrich

    def overbill(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        result.cost_credits += 0.5
        return result

    monkeypatch.setattr(SimulatedProvider, "enrich", overbill)
    job, budget = pipeline.build(cap=2)
    summary = run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
    session.refresh(budget)
    assert (float(budget.spent_credits), float(budget.reserved_credits)) == (2.5, 0.0)
    assert float(job.actual_cost_credits) == 2.5
    assert summary["budget_overrun_credits"] == 0.5
    assert summary["authorized_max_credits"] == 2.0
    assert summary["providers_used"] == ["beta"]
    assert [s["reason"] for s in summary["budget_skips"]] == ["budget overrun recorded"]


def test_overrun_also_stops_unpriced_calls(session, pipeline, redis_client, monkeypatch):
    """A soft budget lets unpriced calls through, but not once the job passed its per-record
    maximum: Beta declares 1.0 and bills 2.0, so Alpha is not asked for a second opinion."""
    original = SimulatedProvider.enrich

    def fixed_bill(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        result.cost_credits = {"alpha": 1.0, "beta": 2.0}[self.key]
        return result

    monkeypatch.setattr(SimulatedProvider, "enrich", fixed_bill)
    job, budget = pipeline.build(
        cap=10, kind="soft", per_record=1,
        alpha={"field_costs": {"job_title": -1.0}}, beta={"field_costs": {"job_title": 1.0}},
    )
    summary = run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
    session.refresh(budget)
    assert session.execute(select(ProviderRequest.provider_key)).scalars().all() == ["beta"]
    assert (float(budget.spent_credits), float(budget.reserved_credits)) == (2.0, 0.0)
    assert summary["budget_overrun_credits"] == 1.0
    assert summary["authorized_max_credits"] == 1.0
    assert summary["budget_skips"] == [
        {"kind": "stale_cross_check", "provider": "alpha", "fields": ["job_title"],
         "needed_credits": None, "reason": "budget overrun recorded"},
    ]


def _raise(*args, **kwargs):
    raise RuntimeError("injected failure")


def test_failed_step_releases_holds_and_fails_the_job(session, pipeline, redis_client, monkeypatch):
    """Both calls were bought and settled before the step that raises."""
    monkeypatch.setattr("relayiq.engines.orchestrator.reconcile_field", _raise)
    job, budget = pipeline.build(cap=3)
    with pytest.raises(RuntimeError, match="injected failure"):
        run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
    r = pipeline.observe(job, budget)
    assert r.spent == r.actual == 3.0
    assert r.job.status == "failed"
    assert "injected failure" in r.job.error
    assert r.job.finished_at is not None


def test_failed_job_still_reports_its_overrun(session, pipeline, redis_client, monkeypatch):
    original = SimulatedProvider.enrich

    def overbill(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        result.cost_credits += 1.0
        return result

    monkeypatch.setattr(SimulatedProvider, "enrich", overbill)
    monkeypatch.setattr("relayiq.engines.orchestrator.reconcile_field", _raise)
    job, budget = pipeline.build(cap=2)
    with pytest.raises(RuntimeError, match="injected failure"):
        run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
    session.rollback()
    session.refresh(job)
    session.refresh(budget)
    assert job.status == "failed"
    assert (float(budget.spent_credits), float(budget.reserved_credits)) == (3.0, 0.0)
    assert float(job.actual_cost_credits) == 3.0
    assert job.result_summary == {"authorized_max_credits": 2.0, "budget_overrun_credits": 1.0}


def test_failed_call_releases_its_hold(session, pipeline, redis_client, monkeypatch):
    """The first call dies with its credits still held: nothing was settled, nothing stays held."""
    monkeypatch.setattr("relayiq.engines.orchestrator.execute_with_retries", _raise)
    job, budget = pipeline.build(cap=3)
    with pytest.raises(RuntimeError, match="injected failure"):
        run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
    r = pipeline.observe(job, budget)
    assert r.spent == r.actual == 0.0
    assert r.job.status == "failed"


@pytest.mark.parametrize("call_fails", [True, False])
def test_hold_survives_a_failed_read_back(session, pipeline, redis_client, monkeypatch, call_fails):
    """The hold is committed, then re-reading the budget row fails. The job must still know that
    it holds credits: it carries on, and gives them back if a later step raises."""
    job, budget = pipeline.build(cap=2)
    refresh = session.refresh

    def refresh_all_but_budgets(obj, *args, **kwargs):
        if isinstance(obj, Budget):
            raise RuntimeError("connection lost")
        refresh(obj, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(session, "refresh", refresh_all_but_budgets)
        if call_fails:
            m.setattr("relayiq.engines.orchestrator.execute_with_retries", _raise)
            with pytest.raises(RuntimeError, match="injected failure"):
                run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
        else:
            run_enrichment_job(session, job.id, cache=FieldCache(client=redis_client))
    r = pipeline.observe(job, budget)  # asserts reserved == 0
    assert r.spent == (0.0 if call_fails else 2.0)
    assert r.job.status == ("failed" if call_fails else "completed")
