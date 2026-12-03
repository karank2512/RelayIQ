"""Held-out eval: calibrator fitted on the first set only, applied unchanged.

Inline synthetic fixtures only (Acme/Globex-style names, *.example hosts); no real
data, no network. The held-out 'delta' row's recorded SEC registrant is a different
legal entity than the account's domain implies, so the replay produces a real
wrong-company error for the error listing.
"""

import json
from pathlib import Path

import pytest

from relayiq.benchmark.heldout_eval import _cal_block, _collect_pairs, collect_errors, run
from relayiq.benchmark.public_eval import replay

FIRST_SNAP = {
    "sec": {
        "Acme": {
            "chosen": {
                "cik": "0000000001", "name": "ACME INC.", "hq_city": "Somewhere",
                "hq_state": "CA", "website": "https://www.acme.example/",
                "state_of_incorporation": "CA", "latest_filing_date": "2026-01-01",
            },
            "candidates": [],
        },
    },
    "wikidata": {
        "Acme": {
            "details": [
                {"id": "Q1", "label": "Acme", "desc": "software company",
                 "website": "https://acme.example/", "hq_city": "Somewhere",
                 "hq_state": "California", "founded_year": 2001},
            ],
            "chosen": None,
        },
    },
}
HELD_SNAP = {
    "sec": {
        "Delta": {
            "chosen": {
                "cik": "0000000099", "name": "DELTA AIRLINES INC.", "hq_city": "Atlanta",
                "hq_state": "GA", "website": "https://delta.example/",
                "state_of_incorporation": "DE", "latest_filing_date": "2026-01-01",
            },
            "candidates": [],
        },
    },
    "wikidata": {
        "Delta": {
            "details": [
                {"id": "Q9", "label": "Delta Airlines", "desc": "American airline",
                 "website": "https://delta.example/", "hq_city": "Atlanta",
                 "hq_state": "Georgia", "founded_year": 1924},
            ],
            "chosen": None,
        },
    },
}
FIRST_ROW = {
    "id": "acme", "input_name": "Acme", "input_domain": "acme.example",
    "case_type": "clean", "sec_cik": "0000000001",
    "truth": {"hq_city": ["Somewhere"], "hq_state": ["CA", "California"],
              "root_domain": ["acme.example"], "founded_year": [2001]},
    "entity": {"sec_cik": "0000000001", "wikidata_qid": "Q1",
               "legal_name": "ACME INC.", "jurisdiction": "US-STATE:CA",
               "hq_country": "US"},
    "wrong_company": None,
    "sources": [{"name": "fixture", "licence": "synthetic"}],
}
HELD_ROW = {
    "id": "delta-trap", "input_name": "Delta", "input_domain": "delta.example",
    "case_type": "same_name", "sec_cik": None,
    "truth": {"hq_city": ["Indianapolis"], "hq_state": ["IN", "Indiana"],
              "root_domain": ["deltafaucet.example"], "founded_year": [1954]},
    "entity": {"sec_cik": "0000012345", "wikidata_qid": "Q99",
               "legal_name": "DELTA FAUCET COMPANY", "jurisdiction": "US-STATE:IN",
               "hq_country": "US"},
    "wrong_company": {"desc": "snapshot's SEC record is Delta Airlines, not the faucet co"},
    "sources": [{"name": "fixture", "licence": "synthetic"}],
}


@pytest.fixture
def held_snap_path(tmp_path):
    p = tmp_path / "snap.json"
    p.write_text(json.dumps(HELD_SNAP))
    return p.name, str(tmp_path)


def _replay_held(snap_name, snap_root):
    return [replay(HELD_ROW, HELD_SNAP, "2026-12-03", snap_name, snap_root)]


def test_collect_pairs_groups_by_variant(held_snap_path):
    pairs = _collect_pairs(_replay_held(*held_snap_path))
    assert set(pairs) == {"naive_name", "product", "offline_domain", "offline_facts"}
    assert pairs["product"], "the fixture must emit fields on the product path"


def test_calibrator_fitted_on_first_set_applied_unchanged():
    """'after' must use the first-set fit, not a refit on held-out pairs: a first-set
    calibrator that maps every score to 1.0 must leave the held-out accuracy visible
    (calibration changes confidence, never correctness)."""
    train = [(0.9, True)] * 20                      # first set: all right at 0.9
    test = [(0.9, True)] * 8 + [(0.9, False)] * 2   # held-out: 80% right at 0.9
    block = _cal_block(train, test)
    assert block["calibrator_fitted_pairs"] == 20
    assert block["after"]["overall_accuracy"] == pytest.approx(0.8)
    # every held-out prediction was mapped by the frozen first-set block to ~1.0
    assert block["after"]["mean_confidence"] == pytest.approx(1.0)


def test_collect_errors_lists_wrong_entity_and_wrong_fields(held_snap_path):
    results = _replay_held(*held_snap_path)
    errors = collect_errors(results, {HELD_ROW["id"]: HELD_ROW})
    prod = errors["product"]
    assert any(e["kind"] == "wrong_entity" for e in prod)
    assert any(e["kind"] == "field_wrong" for e in prod)
    we = next(e for e in prod if e["kind"] == "wrong_entity")
    assert we["bound_id"] == "0000000099"
    assert we["asserted"] == "0000012345"
    assert "Delta Airlines" in we["reason"]
    wf = next(e for e in prod if e["kind"] == "field_wrong")
    assert wf["truth"] == HELD_ROW["truth"][wf["field"]]


def test_run_writes_report_and_markdown(tmp_path):
    first_set = tmp_path / "first.json"
    first_snap = tmp_path / "first_snap.json"
    held_set = tmp_path / "held.json"
    held_snap = tmp_path / "held_snap.json"
    first_set.write_text(json.dumps({"rows": [FIRST_ROW]}))
    first_snap.write_text(json.dumps(FIRST_SNAP))
    held_set.write_text(json.dumps({"rows": [HELD_ROW]}))
    held_snap.write_text(json.dumps(HELD_SNAP))
    out = tmp_path / "heldout_eval.json"

    rep = run(str(first_set), str(first_snap), str(held_set), str(held_snap),
              "2026-12-03", str(out))
    assert out.exists() and out.with_suffix(".md").exists()
    import hashlib
    assert rep["held_out_eval_set"]["sha256"] == hashlib.sha256(
        held_set.read_bytes()).hexdigest()
    assert rep["held_out_snapshot"]["sha256"] == hashlib.sha256(
        held_snap.read_bytes()).hexdigest()
    assert rep["calibrator_fit"]["eval_set_sha256"] == hashlib.sha256(
        first_set.read_bytes()).hexdigest()
    assert rep["replay_deterministic"] is True
    prod = rep["variants"]["product"]
    assert prod["wrong_company_events"] >= 1
    assert prod["errors"], "the wrong-company bind must be listed"
    assert prod["calibration"]["calibrator_fitted_pairs"] > 0


def test_shipped_heldout_artifacts_exist():
    """The committed held-out set + snapshot pair must exist and cover every row."""
    data = Path(__file__).resolve().parents[2] / "data"
    doc = json.loads((data / "heldout_eval_set.json").read_text())
    snap = json.loads((data / "heldout_snapshot_20261203.json").read_text())
    assert len(doc["rows"]) >= 50
    for row in doc["rows"]:
        assert row["input_name"] in snap["wikidata"], row["id"]
