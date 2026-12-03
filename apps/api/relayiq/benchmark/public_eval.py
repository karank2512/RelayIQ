"""Replay the recorded public-source snapshot over the eval set and score the answers.

Deterministic offline eval: this module never makes a network call. It loads the
eval set (data/company_eval_set.json) and a recorded snapshot
(data/public_snapshot_*.json), then for every row answers company fields through
four replay variants:

  naive_name     SnapshotProvider variant A: no domains, no entity check, no facts.
                 Registry sources (SEC/GLEIF) have no naive path - they always go
                 through identity binding, so they abstain; Wikidata uses the
                 collector-recorded "chosen" item, which a curated/no-selection
                 snapshot leaves unbound.
  product        SnapshotReplayAdapter: the shipped product path. SEC/GLEIF bind
                 only on the registrant's exact website host equal to the account
                 domain (GLEIF has no website: always abstains); Wikidata binds on
                 exact host.
  offline_domain SnapshotProvider variant D: the account domain is a binding target;
                 for Wikidata a candidate's official site root-matching the domain
                 binds it (looser than exact host); registry sources still need a
                 website match (no other corroboration is given).
  offline_facts  asserted-verified identity facts built from the row's own entity
                 block (marked SYNTHETIC in emitted provenance) + Wikidata variant
                 C (name equality after generic-word dropping + org-like
                 description). Registry sources bind on exact legal name +
                 jurisdiction / HQ country; a website-matched record whose asserted
                 legal name contradicts the registrant is vetoed.

Every emitted field value goes through the real reconciliation + rules-v1 confidence
code against all sources that answered, producing (confidence, correct) pairs. The
report gives per-variant outcome counts, wrong-company events, and calibration
before/after an isotonic post-hoc fit (reliability table + ECE).

Usage:
    python -m relayiq.benchmark.public_eval \
        --eval-set data/company_eval_set.json \
        --snapshot data/public_snapshot_20261203.json \
        --out ../../docs/benchmarks/public_eval.json --as-of 2026-12-03
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from relayiq.benchmark.calibration import evaluate as evaluate_pairs
from relayiq.benchmark.public_eval_data import load_eval_set
from relayiq.canonical.normalize import normalize_value, values_equivalent
from relayiq.engines.calibrate import IsotonicCalibrator
from relayiq.engines.confidence import FieldConfidenceInput, score_field
from relayiq.engines.reconciliation import reconcile_field
from relayiq.enums import ProviderOutcome, ReconciliationOutcome
from relayiq.models import FieldObservation
from relayiq.providers.public_sources import ACCOUNT_FIELDS_BY_SOURCE, SnapshotProvider
from relayiq.providers.snapshot_adapter import SnapshotReplayAdapter
from relayiq.services.staleness import DEFAULTS, FALLBACK, freshness_factor

FIELDS = ["hq_city", "hq_state", "root_domain", "founded_year"]
PROVIDER_PRIORS = {"sec": 0.90, "gleif": 0.92, "wikidata": 0.80}
SOURCES = ("sec", "gleif", "wikidata")
VARIANTS = ("naive_name", "product", "offline_domain", "offline_facts")


def _thresholds(field_name: str):
    return DEFAULTS.get(("account", field_name), FALLBACK)


def _truth_match(field_name: str, emitted, variants: list) -> bool:
    for v in variants:
        if values_equivalent(field_name, str(emitted), str(v)):
            return True
    return False


def _facts_for(row: dict) -> dict:
    """Asserted-verified identity facts for variant C, built from the row's own entity
    block (synthetic assertion, flagged 'synthetic' so emitted provenance is labelled)."""
    ent = row.get("entity") or {}
    fields: dict[str, dict] = {}
    if ent.get("legal_name"):
        fields["legal_name"] = ent["legal_name"]
    if ent.get("jurisdiction"):
        fields["jurisdiction"] = ent["jurisdiction"]
    if ent.get("hq_country"):
        fields["country"] = ent["hq_country"]
    fields["website"] = row["input_domain"]
    wrapped = {
        k: {"value": v, "source": "verified", "as_of": "2026-12-03",
            "ref": f"eval-set row {row['id']} (synthetic assertion, not proof)"}
        for k, v in fields.items()
    }
    return {row["input_name"]: {"fields": wrapped, "_unverified": [], "synthetic": True}}


def _make_providers(row: dict, snapshot: dict, as_of: str, snap_file: str, snap_root: str) -> dict:
    """{variant: {source: callable(name, domain, fields) -> EnrichmentCallResult}}"""
    name, domain = row["input_name"], row["input_domain"]
    facts = _facts_for(row)
    out: dict[str, dict] = {v: {} for v in VARIANTS}
    for source in SOURCES:
        if name not in (snapshot.get(source) or {}):
            continue
        rec = snapshot[source][name]

        adapter = SnapshotReplayAdapter(
            source, snapshot_file=snap_file, as_of=as_of, snapshot_root=snap_root,
        )
        out["product"][source] = lambda n, d, f, a=adapter: a.enrich(
            "account", {"company_name": n, "root_domain": d}, f)

        naive = SnapshotProvider(source, f"Naive {source}", None, as_of, records={name: rec})
        out["naive_name"][source] = lambda n, d, f, p=naive: (
            p.enrich("account", {"company_name": n}, f), p)

        dom = SnapshotProvider(
            source, f"Offline {source} (domain)", None, as_of,
            input_domains={name: domain}, records={name: rec},
        )
        out["offline_domain"][source] = lambda n, d, f, p=dom: (
            p.enrich("account", {"company_name": n}, f), p)

        fct = SnapshotProvider(
            source, f"Offline {source} (facts)", None, as_of,
            entity_check=True, identity_facts=facts, records={name: rec},
        )
        out["offline_facts"][source] = lambda n, d, f, p=fct: (
            p.enrich("account", {"company_name": n}, f), p)
    return out


def _bound_id(source: str, chosen: dict | None, product_binding: dict | None) -> str | None:
    if source == "sec":
        if chosen is not None:
            return chosen.get("cik")
        return (product_binding or {}).get("cik")
    if source == "gleif":
        if chosen is not None:
            return chosen.get("lei")
        return (product_binding or {}).get("lei")
    if source == "wikidata":
        if chosen is not None:
            return chosen.get("id")
        return (product_binding or {}).get("id")
    return None


def _entity_check(row: dict, source: str, bound_id: str | None, answered: bool) -> str:
    """bound_id vs the row's asserted entity ids; 'unverified' when nothing was asserted."""
    if not answered:
        return "n/a"
    if bound_id is None:
        return "unverified"
    key = {"sec": "sec_cik", "gleif": "gleif_lei", "wikidata": "wikidata_qid"}[source]
    asserted = (row.get("entity") or {}).get(key)
    if asserted is None:
        return "unverified"
    if source == "sec":
        return "match" if str(bound_id).zfill(10) == str(asserted).zfill(10) else "WRONG_ENTITY"
    return "match" if str(bound_id) == str(asserted) else "WRONG_ENTITY"


def _obs_for(field: str, value, source: str, as_of_dt: datetime, row_id: str) -> FieldObservation:
    age = value.source_age_days or 0
    return FieldObservation(
        tenant_id="eval", entity_type="account", entity_id=row_id, field_name=field,
        raw_value=str(value.value),
        normalized_value=normalize_value(field, str(value.value)),
        provider_key=source,
        source_timestamp=as_of_dt - timedelta(days=age),
        retrieved_at=as_of_dt,
        provider_confidence=value.provider_confidence,
        cost_credits=0,
        validation_results={},
    )


def replay(row: dict, snapshot: dict, as_of: str, snap_file: str, snap_root: str) -> dict:
    """One eval row -> per-variant results. Pure function of (row, snapshot, as_of)."""
    as_of_dt = datetime.fromisoformat(as_of).replace(tzinfo=UTC)
    providers = _make_providers(row, snapshot, as_of, snap_file, snap_root)
    truth = row["truth"]
    row_out: dict = {"id": row["id"], "input_name": row["input_name"],
                     "input_domain": row["input_domain"], "case_type": row["case_type"],
                     "variants": {}}
    for variant in VARIANTS:
        sources = providers[variant]
        field_obs: dict[str, list[FieldObservation]] = {}
        per_source: dict[str, dict] = {}
        for source, call in sources.items():
            wanted = [f for f in FIELDS if f in ACCOUNT_FIELDS_BY_SOURCE[source]]
            res = call(row["input_name"], row["input_domain"], wanted)
            if isinstance(res, tuple):  # offline variants return (result, provider)
                result, prov = res
                binding = prov.binding_log.get(row["input_name"])
                chosen = prov._chosen(row["input_name"])  # bound record, if any
            else:
                result, prov = res, None
                binding = (result.raw_payload or {}).get("identity_binding")
                chosen = None
            entry = {
                "outcome": result.outcome.value,
                "error": result.error,
                "fields": {f: v.value for f, v in (result.fields or {}).items()},
                "binding": binding,
                "bound_id": _bound_id(source, chosen, binding),
            }
            if result.outcome == ProviderOutcome.SUCCESS:
                for f, v in result.fields.items():
                    field_obs.setdefault(f, []).append(
                        _obs_for(f, v, source, as_of_dt, row["id"]))
            entry["entity_check"] = _entity_check(
                row, source, entry["bound_id"], bool(result.fields))
            per_source[source] = entry
        for source in SOURCES:
            per_source.setdefault(source, {"outcome": "no_record", "error": None,
                                           "fields": {}, "binding": None,
                                           "bound_id": None, "entity_check": "n/a"})

        accepted: dict[str, dict] = {}
        for f, obs in field_obs.items():
            recon = reconcile_field("account", f, obs, provider_priors=PROVIDER_PRIORS,
                                    thresholds=_thresholds(f))
            if recon.outcome not in (ReconciliationOutcome.AUTO_ACCEPT,
                                     ReconciliationOutcome.ACCEPT_WITH_WARNING) or not recon.chosen:
                continue
            chosen = recon.chosen
            age = (as_of_dt - chosen.source_timestamp).days if chosen.source_timestamp else 0
            conf = score_field(FieldConfidenceInput(
                provider_reliability_prior=PROVIDER_PRIORS.get(chosen.provider_key, 0.8),
                field_quality_prior=0.85,
                freshness_factor=freshness_factor(age, _thresholds(f)),
                agreement=recon.agreement,
                format_valid=True,
                provider_native_confidence=chosen.provider_confidence,
                conflict_severity=recon.conflict_severity,
            )).score
            emitted = chosen.normalized_value or chosen.raw_value
            accepted[f] = {"value": emitted, "confidence": conf,
                           "correct": _truth_match(f, emitted, truth.get(f, [])),
                           "source": chosen.provider_key}
        row_out["variants"][variant] = {"sources": per_source, "accepted": accepted}
    return row_out


def summarize(results: list[dict]) -> dict:
    """Per-variant outcome counts + wrong-company tallies + calibration pairs."""
    out: dict[str, dict] = {}
    for variant in VARIANTS:
        v: dict[str, Any] = {
            "rows_answered": 0, "rows_abstained": 0, "fields_emitted": 0,
            "fields_correct": 0, "fields_wrong": 0, "wrong_company_events": 0,
            "entity_match": 0, "entity_wrong": 0, "entity_unverified": 0,
            "pairs": [],
        }
        for r in results:
            rv = r["variants"][variant]
            for e in rv["sources"].values():
                if e["entity_check"] == "WRONG_ENTITY":
                    v["wrong_company_events"] += 1
                    v["entity_wrong"] += 1
                elif e["entity_check"] == "match":
                    v["entity_match"] += 1
                elif e["entity_check"] == "unverified":
                    v["entity_unverified"] += 1
            if rv["accepted"]:
                v["rows_answered"] += 1
            else:
                v["rows_abstained"] += 1
            for _f, a in rv["accepted"].items():
                v["fields_emitted"] += 1
                if a["correct"]:
                    v["fields_correct"] += 1
                else:
                    v["fields_wrong"] += 1
                v["pairs"].append((a["confidence"], a["correct"]))
        out[variant] = v
    return out


def calibration_block(pairs: list[tuple[float, bool]]) -> dict:
    """Before/after numbers: raw rules-v1 ECE vs isotonic-calibrated ECE."""
    if not pairs:
        return {"n_pairs": 0}
    before = evaluate_pairs(pairs)
    cal = IsotonicCalibrator().fit(pairs)
    after_pairs = [(cal.predict(c), ok) for c, ok in pairs]
    after = evaluate_pairs(after_pairs)
    return {
        "n_pairs": len(pairs),
        "in_sample_note": ("calibrator fitted and scored on the same eval set: "
                           "after numbers measure fit, not held-out generalisation"),
        "before": {"ece": before["expected_calibration_error"],
                   "brier": before["brier_score"],
                   "mean_confidence": before["mean_confidence"],
                   "overall_accuracy": before["overall_accuracy"],
                   "reliability_table": before["reliability_table"]},
        "after": {"ece": after["expected_calibration_error"],
                  "brier": after["brier_score"],
                  "mean_confidence": after["mean_confidence"],
                  "overall_accuracy": after["overall_accuracy"],
                  "reliability_table": after["reliability_table"]},
        "calibrator": cal.to_dict(),
    }


def _pairs_sha(pairs: list[tuple[float, bool]]) -> str:
    h = hashlib.sha256()
    for c, ok in pairs:
        h.update(f"{c!r},{int(bool(ok))}\n".encode())
    return h.hexdigest()


def run(eval_set_path: str, snapshot_path: str, as_of: str, out_path: str) -> dict:
    eval_doc = load_eval_set(eval_set_path)
    snap_path = Path(snapshot_path)
    snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
    snap_file, snap_root = snap_path.name, str(snap_path.parent.resolve())
    snap_sha = hashlib.sha256(snap_path.read_bytes()).hexdigest()
    eval_sha = hashlib.sha256(Path(eval_set_path).read_bytes()).hexdigest()

    results = [replay(row, snapshot, as_of, snap_file, snap_root) for row in eval_doc["rows"]]
    # Determinism proof: identical replay produces identical results.
    again = [replay(row, snapshot, as_of, snap_file, snap_root) for row in eval_doc["rows"]]
    replay_hash = hashlib.sha256(
        json.dumps(results, sort_keys=True, default=str).encode()).hexdigest()
    deterministic = (json.dumps(results, sort_keys=True, default=str)
                     == json.dumps(again, sort_keys=True, default=str))

    summary = summarize(results)
    per_variant = {}
    for variant, v in summary.items():
        pairs = v.pop("pairs")
        per_variant[variant] = {
            **v,
            "field_precision": (round(v["fields_correct"] / v["fields_emitted"], 4)
                                if v["fields_emitted"] else None),
            "calibration": calibration_block(pairs),
            "scored_rows_sha256": _pairs_sha(pairs),
        }
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "as_of": as_of,
        "eval_set": {"path": str(eval_set_path), "sha256": eval_sha,
                     "rows": len(eval_doc["rows"]),
                     "wrong_company_flagged_rows": sum(
                         1 for r in eval_doc["rows"] if r.get("wrong_company"))},
        "snapshot": {"path": str(snapshot_path), "sha256": snap_sha},
        "replay_deterministic": deterministic,
        "replay_output_sha256": replay_hash,
        "variants": per_variant,
        "environment": {"python": platform.python_version(), "system": platform.system()},
        "rows": results,
    }
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    return report


def _md_table(pairs_block: dict) -> str:
    rows = "\n".join(
        f"| {b['bucket']} | {b['n']} | {b['mean_confidence']} | {b['accuracy']} |"
        for b in pairs_block["reliability_table"])
    return "| bucket | n | mean confidence | accuracy |\n|---|---|---|---|\n" + rows + "\n"


def render_markdown(report: dict) -> str:
    lines = [
        "# Public-source replay eval (recorded once, replayed offline)",
        "",
        f"Generated: {report['generated_at']} - as_of {report['as_of']} - "
        f"replay deterministic: {report['replay_deterministic']}",
        "",
        f"- Eval set: {report['eval_set']['rows']} rows "
        f"({report['eval_set']['wrong_company_flagged_rows']} flagged wrong-company risk), "
        f"sha256 `{report['eval_set']['sha256'][:16]}...`",
        f"- Snapshot: `{report['snapshot']['path']}` sha256 `{report['snapshot']['sha256'][:16]}...`",
        "- Sources: SEC EDGAR (US gov public data), GLEIF (public data), Wikidata (CC0)",
        "",
        "| variant | answered | abstained | fields | correct | precision | wrong-company | "
        "ECE before | ECE after |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for v, d in report["variants"].items():
        cal = d["calibration"]
        lines.append(
            f"| {v} | {d['rows_answered']} | {d['rows_abstained']} | {d['fields_emitted']} "
            f"| {d['fields_correct']} | {d['field_precision']} | {d['wrong_company_events']} "
            f"| {cal.get('before', {}).get('ece')} | {cal.get('after', {}).get('ece')} |"
        )
    for v, d in report["variants"].items():
        cal = d["calibration"]
        if not cal.get("n_pairs"):
            continue
        lines += ["", f"## {v} calibration ({cal['n_pairs']} scored fields)",
                  f"Note: {cal['in_sample_note']}", "",
                  "### before (raw rules-v1)", _md_table(cal["before"]),
                  "### after (isotonic fit)", _md_table(cal["after"])]
    wrong = [r["id"] for r in report["rows"]
             if any(e["entity_check"] == "WRONG_ENTITY"
                    for v in r["variants"].values() for e in v["sources"].values())]
    lines += ["", f"Rows with a WRONG_ENTITY bind in any variant: {len(wrong)}"]
    for rid in wrong:
        lines.append(f"- `{rid}`")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-set", default="data/company_eval_set.json")
    ap.add_argument("--snapshot", default="data/public_snapshot_20261203.json")
    ap.add_argument("--out", default="../../docs/benchmarks/public_eval.json")
    ap.add_argument("--as-of", default="2026-12-03")
    args = ap.parse_args()
    report = run(args.eval_set, args.snapshot, args.as_of, args.out)
    for v, d in report["variants"].items():
        cal = d["calibration"]
        print(f"{v}: answered={d['rows_answered']} fields={d['fields_emitted']} "  # noqa: T201
              f"correct={d['fields_correct']} wrong_entity={d['entity_wrong']} "
              f"ece {cal.get('before', {}).get('ece')} -> {cal.get('after', {}).get('ece')}")
    print(f"deterministic={report['replay_deterministic']} wrote {args.out}")  # noqa: T201


if __name__ == "__main__":
    main()
