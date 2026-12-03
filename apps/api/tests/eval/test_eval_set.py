"""Eval-set schema checks: every row has source + licence, truth, valid case_type."""

import json
from pathlib import Path

import pytest

from relayiq.benchmark.public_eval_data import EvalSetError, load_eval_set, validate_row

DATA = Path(__file__).resolve().parents[2] / "data" / "company_eval_set.json"
HELDOUT = Path(__file__).resolve().parents[2] / "data" / "heldout_eval_set.json"


def _base_row(**kw):
    row = {
        "id": "r1",
        "input_name": "Acme",
        "input_domain": "acme.example",
        "case_type": "clean",
        "truth": {"hq_city": ["Somewhere"]},
        "sources": [{"name": "Wikidata", "ref": "Q1", "licence": "CC0 1.0"}],
    }
    row.update(kw)
    return row


def test_shipped_eval_set_is_valid():
    doc = load_eval_set(DATA)
    assert len(doc["rows"]) >= 40
    flagged = [r for r in doc["rows"] if r.get("wrong_company")]
    assert len(flagged) >= 10, "the set must include a real wrong-company slice"


def test_every_row_has_source_and_licence():
    doc = load_eval_set(DATA)
    for r in doc["rows"]:
        assert r["sources"], r["id"]
        for s in r["sources"]:
            assert s["name"] and s["licence"], (r["id"], s)


def test_required_keys(tmp_path):
    bad = _base_row()
    del bad["input_domain"]
    with pytest.raises(EvalSetError):
        validate_row(bad, 0)


def test_source_without_licence_rejected():
    bad = _base_row(sources=[{"name": "Wikidata", "ref": "Q1"}])
    with pytest.raises(EvalSetError):
        validate_row(bad, 0)


def test_unknown_case_type_rejected():
    with pytest.raises(EvalSetError):
        validate_row(_base_row(case_type="mystery"), 0)


def test_truth_must_be_nonempty_list_values():
    with pytest.raises(EvalSetError):
        validate_row(_base_row(truth={"hq_city": "Somewhere"}), 0)
    with pytest.raises(EvalSetError):
        validate_row(_base_row(truth={"hq_city": []}), 0)
    with pytest.raises(EvalSetError):
        validate_row(_base_row(truth={"bogus_field": ["x"]}), 0)


def test_duplicate_ids_rejected(tmp_path):
    doc = {"rows": [_base_row(), _base_row()]}
    p = tmp_path / "dup.json"
    p.write_text(json.dumps(doc))
    with pytest.raises(EvalSetError):
        load_eval_set(p)


def test_merged_and_abbreviation_case_types_accepted():
    validate_row(_base_row(case_type="merged"), 0)
    validate_row(_base_row(case_type="abbreviation"), 0)


def test_heldout_eval_set_is_valid_and_hard():
    doc = load_eval_set(HELDOUT)
    assert len(doc["rows"]) >= 50
    flagged = [r for r in doc["rows"] if r.get("wrong_company")]
    assert len(flagged) / len(doc["rows"]) >= 0.5, \
        "the held-out set must keep the wrong-company slice large"


def test_heldout_set_disjoint_from_first_set():
    first = load_eval_set(DATA)
    held = load_eval_set(HELDOUT)
    first_names = {r["input_name"].casefold() for r in first["rows"]}
    first_domains = {r["input_domain"].casefold() for r in first["rows"]}
    for r in held["rows"]:
        assert r["input_name"].casefold() not in first_names, r["id"]
        assert r["input_domain"].casefold() not in first_domains, r["id"]
