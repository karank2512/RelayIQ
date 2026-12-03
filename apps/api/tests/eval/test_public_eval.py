"""Snapshot replay eval: determinism, wrong-company traps, variant behaviour.

Inline synthetic fixtures only (Acme/Globex-style names, *.example hosts); no real
data, no network. The 'delta' row is the trap: the recorded SEC registrant for the
name is a different legal entity than the account's domain implies.
"""

import json

import pytest

from relayiq.benchmark.public_eval import _facts_for, replay, summarize

SNAP = {
    "sec": {
        "Acme": {
            "chosen": {
                "cik": "0000000001", "name": "ACME INC.", "hq_city": "Somewhere",
                "hq_state": "CA", "website": "https://www.acme.example/",
                "state_of_incorporation": "CA", "latest_filing_date": "2026-01-01",
            },
            "candidates": [],
        },
        "Delta": {
            "chosen": {
                "cik": "0000000099", "name": "DELTA AIRLINES INC.", "hq_city": "Atlanta",
                "hq_state": "GA", "website": "https://delta.example/",
                "state_of_incorporation": "DE", "latest_filing_date": "2026-01-01",
            },
            "candidates": [],
        },
    },
    "gleif": {
        "Acme": {
            "candidates": [
                {"lei": "LEI-ACME", "name": "ACME INC.", "status": "ACTIVE",
                 "last_update": "2026-01-01", "hq": {"city": "Somewhere",
                 "region": "US-CA", "country": "US", "addressLines": []}},
            ],
            "chosen": None,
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

ACME_ROW = {
    "id": "acme", "input_name": "Acme", "input_domain": "acme.example",
    "case_type": "clean", "sec_cik": "0000000001",
    "truth": {"hq_city": ["Somewhere"], "hq_state": ["CA", "California"],
              "root_domain": ["acme.example"], "founded_year": [2001]},
    "entity": {"sec_cik": "0000000001", "gleif_lei": "LEI-ACME", "wikidata_qid": "Q1",
               "legal_name": "ACME INC.", "jurisdiction": "US-STATE:CA",
               "hq_country": "US"},
    "wrong_company": None,
    "sources": [{"name": "fixture", "licence": "synthetic"}],
}
DELTA_TRAP_ROW = {
    "id": "delta-trap", "input_name": "Delta", "input_domain": "delta.example",
    "case_type": "same_name", "sec_cik": None,
    "truth": {"hq_city": ["Indianapolis"], "hq_state": ["IN", "Indiana"],
              "root_domain": ["deltafaucet.example"], "founded_year": [1954]},
    "entity": {"sec_cik": "0000012345", "legal_name": "DELTA FAUCET COMPANY",
               "jurisdiction": "US-STATE:IN", "hq_country": "US"},
    "wrong_company": {"desc": "snapshot's SEC record is Delta Airlines, not the faucet co"},
    "sources": [{"name": "fixture", "licence": "synthetic"}],
}


@pytest.fixture
def snap(tmp_path):
    p = tmp_path / "snap.json"
    p.write_text(json.dumps(SNAP))
    return p.name, str(tmp_path)


def _run(row, snap):
    f, root = snap
    return replay(row, SNAP, "2026-12-03", f, root)


def test_replay_is_deterministic(snap):
    a = _run(ACME_ROW, snap)
    b = _run(ACME_ROW, snap)
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def test_product_path_binds_sec_on_exact_host(snap):
    out = _run(ACME_ROW, snap)
    sec = out["variants"]["product"]["sources"]["sec"]
    assert sec["fields"]["hq_city"] == "Somewhere"
    assert sec["entity_check"] == "match"


def test_wrong_company_trap_product_binds_but_is_flagged(snap):
    """The recorded registrant's website host equals the input domain, so the product
    path binds it and emits - but the asserted sec_cik differs, so the eval flags
    WRONG_ENTITY and the emitted values score wrong against faucet truth."""
    out = _run(DELTA_TRAP_ROW, snap)
    prod = out["variants"]["product"]
    sec = prod["sources"]["sec"]
    assert sec["fields"].get("hq_city") == "Atlanta"  # emitted, but for the wrong entity
    assert sec["entity_check"] == "WRONG_ENTITY"
    assert prod["accepted"].get("hq_city", {}).get("correct") is False


def test_domain_variant_emits_wrong_company_and_is_flagged(snap):
    """Same domain-bound emit through the offline provider."""
    out = _run(DELTA_TRAP_ROW, snap)
    sec = out["variants"]["offline_domain"]["sources"]["sec"]
    assert sec["fields"].get("hq_city") == "Atlanta"  # emitted, but wrong
    assert sec["entity_check"] == "WRONG_ENTITY"


def test_facts_variant_vetoes_website_match_on_legal_name(snap):
    """offline_facts: the website host matches, but the asserted legal name
    contradicts the registrant, so binding is vetoed - identity facts catch what
    domain-only binding misses."""
    out = _run(DELTA_TRAP_ROW, snap)
    sec = out["variants"]["offline_facts"]["sources"]["sec"]
    assert sec["fields"] == {}
    assert "legal name" in (sec["binding"] or {}).get("reason", "")


def test_naive_variant_never_binds_registry(snap):
    """Variant A: SEC/GLEIF have no naive path - identity binding always applies,
    so without domains or facts they abstain."""
    out = _run(DELTA_TRAP_ROW, snap)
    naive = out["variants"]["naive_name"]
    assert naive["sources"]["sec"]["fields"] == {}
    assert naive["sources"]["sec"]["outcome"] in ("perm_fail", "no_record")


def test_facts_for_row_shape():
    f = _facts_for(ACME_ROW)["Acme"]
    assert f["fields"]["legal_name"]["value"] == "ACME INC."
    assert f["fields"]["website"]["value"] == "acme.example"
    assert f["synthetic"] is True
    for v in f["fields"].values():
        assert v["source"] == "verified" and v["as_of"] and v["ref"]


def test_summarize_counts_wrong_company(snap):
    results = [_run(ACME_ROW, snap), _run(DELTA_TRAP_ROW, snap)]
    s = summarize(results)
    for v in ("product", "offline_domain"):
        assert s[v]["entity_wrong"] >= 1 and s[v]["wrong_company_events"] >= 1
    assert s["offline_facts"]["entity_wrong"] == 0  # facts vetoed the bad bind
    prod = s["product"]
    assert prod["fields_emitted"] >= 2  # acme fields through the product path
    assert prod["pairs"], "accepted fields must produce (confidence, correct) pairs"


def test_wikidata_abstains_on_domain_mismatch(snap):
    row = dict(ACME_ROW, input_domain="not-acme.example")
    out = _run(row, snap)
    wd = out["variants"]["product"]["sources"]["wikidata"]
    assert wd["fields"] == {}
