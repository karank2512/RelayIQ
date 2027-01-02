"""The strategy benchmark counts usable leads two ways: per delivery and per contact.

A duplicate submission is one more delivery of a contact that was already answered. It may
cost nothing (a cache hit), but it is not a new lead, and a record that was held for review
the first time is still held the second time.
"""

import json
from pathlib import Path

import pytest

from relayiq.benchmark import runner
from relayiq.seed.worldgen import generate_world, write_world

SEED = 42
PUBLISHED = Path(__file__).resolve().parents[4] / "docs" / "benchmarks" / "results.json"

ALL = [runner._naive, runner._cache_only, runner._filter_cache,
       runner._static_routing, runner._relayiq_full, runner._dynamic]
CACHED = ALL[1:]
GATED = ALL[3:]  # the strategies that can hold a record for review


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    world = generate_world(seed=SEED, n_companies=200)
    path = tmp_path_factory.mktemp("bench") / "world.json"
    write_world(world, str(path))
    return world["contacts"], {c["world_id"]: c for c in world["companies"]}, str(path)


def _run(strategy, stream, bench) -> runner.StrategyResult:
    _, companies, world_path = bench
    return strategy(stream, companies, runner._mk_providers(world_path, SEED))


def _twice(contacts: list[dict]) -> list[dict]:
    """Every contact delivered a second time, after all the first deliveries."""
    return [*contacts, *contacts]


@pytest.mark.parametrize("strategy", GATED, ids=lambda f: f.__name__)
def test_a_record_held_for_review_stays_held_on_a_cache_hit(strategy, bench):
    contacts = bench[0]
    once = _run(strategy, contacts, bench)
    twice = _run(strategy, _twice(contacts), bench)

    assert once.review_records > 0, "the seeded world must hold some records for review"
    assert twice.review_records == once.review_records
    # Each usable record is delivered twice; a held record is usable neither time.
    assert twice.claimed_usable == 2 * once.claimed_usable
    assert twice.true_usable == 2 * once.true_usable


@pytest.mark.parametrize("strategy", ALL, ids=lambda f: f.__name__)
def test_duplicate_only_traffic_leaves_unique_yield_unchanged(strategy, bench):
    contacts = bench[0]
    once = _run(strategy, contacts, bench)
    twice = _run(strategy, _twice(contacts), bench)

    assert twice.eligible_deliveries == 2 * once.eligible_deliveries
    assert twice.eligible_contacts == once.eligible_contacts
    assert twice.claimed_usable_contacts == once.claimed_usable_contacts
    assert twice.true_usable_contacts == once.true_usable_contacts
    assert twice.true_usable_contacts  # not vacuous


@pytest.mark.parametrize("strategy", CACHED, ids=lambda f: f.__name__)
def test_free_repeats_halve_cost_per_delivery_but_not_cost_per_contact(strategy, bench):
    contacts = bench[0]
    once = _run(strategy, contacts, bench).summary()
    twice = _run(strategy, _twice(contacts), bench).summary()

    assert twice["cost_credits"] == once["cost_credits"]
    assert twice["provider_calls"] == once["provider_calls"]
    assert twice["cost_per_unique_true_usable"] == once["cost_per_unique_true_usable"]
    assert twice["cost_per_true_usable"] == pytest.approx(once["cost_per_true_usable"] / 2, abs=1e-3)


def test_one_delivery_per_contact_makes_both_counts_agree(bench):
    row = _run(runner._relayiq_full, bench[0], bench).summary()
    assert row["unique_true_usable"] == row["true_usable_leads"]
    assert row["cost_per_unique_true_usable"] == row["cost_per_true_usable"]


def test_unique_yield_is_the_same_at_every_duplicate_rate():
    reports = [runner.run_benchmark(seed=SEED, duplicate_submission_rate=rate) for rate in (0.0, 1.0)]
    by_rate = [{r["strategy"]: r for r in rep["results"]} for rep in reports]
    # dynamic_routing is left out: it draws its warmup sample in arrival order, so reshuffling
    # the stream changes what it learns. That is an order effect, not a duplicate effect;
    # test_duplicate_only_traffic_leaves_unique_yield_unchanged covers it with order kept.
    for name in ("naive", "cache_only", "filter_cache", "static_routing", "relayiq_full"):
        assert len({rows[name]["unique_true_usable"] for rows in by_rate}) == 1, name
        assert len({rows[name]["unique_claimed_usable"] for rows in by_rate}) == 1, name
    assert by_rate[1]["relayiq_full"]["true_usable_leads"] > by_rate[0]["relayiq_full"]["true_usable_leads"]


def test_ratios_name_their_strategy():
    report = runner.run_benchmark(seed=SEED)
    rows = {r["strategy"]: r for r in report["results"]}
    ratios = report["ratios_vs_naive"]

    assert list(ratios) == [r["strategy"] for r in report["results"][1:]]
    for name, ratio in ratios.items():
        assert ratio["per_usable_delivery"] == round(
            rows["naive"]["cost_per_true_usable"] / rows[name]["cost_per_true_usable"], 2)
        assert ratio["per_unique_usable_contact"] == round(
            rows["naive"]["cost_per_unique_true_usable"] / rows[name]["cost_per_unique_true_usable"], 2)
    assert ratios["static_routing"] != ratios["relayiq_full"]


@pytest.mark.skipif(not PUBLISHED.exists(), reason="docs/ is not part of this checkout")
def test_published_results_match_a_fresh_run():
    """docs/benchmarks/results.json is the output of `make benchmark`, never edited by hand."""
    published = json.loads(PUBLISHED.read_text())
    fresh = runner.run_benchmark(**{k: published["config"][k] for k in ("seed", "n_companies")},
                                 duplicate_submission_rate=published["config"]["duplicate_submission_rate"])

    def measured(report: dict) -> list[dict]:
        return [{k: v for k, v in row.items() if k != "wall_seconds"} for row in report["results"]]

    assert fresh["config"] == published["config"]
    assert measured(fresh) == measured(published)
    assert fresh["ratios_vs_naive"] == published["ratios_vs_naive"]
    assert fresh["measurement_basis"] == published["measurement_basis"]
