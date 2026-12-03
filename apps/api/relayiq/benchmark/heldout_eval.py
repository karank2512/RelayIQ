"""Held-out replay eval: score a second, harder eval set with a frozen calibrator.

Deterministic offline eval; this module never makes a network call. It replays the
held-out eval set (data/heldout_eval_set.json) through the same four variants as
public_eval.py against its own recorded snapshot, and scores confidence two ways:

  before  raw rules-v1 confidence evaluated on the held-out pairs
  after   an IsotonicCalibrator fitted ONLY on the first eval set
          (data/company_eval_set.json + data/public_snapshot_20261203.json) and
          applied unchanged to the held-out pairs - that is the held-out number;
          it measures generalisation, not fit.

Every field emitted on the held-out set that misses the recorded truth, and every
wrong-company (WRONG_ENTITY) bind, is listed in the report with its reason.

Usage:
    python -m relayiq.benchmark.heldout_eval \
        --first-set data/company_eval_set.json \
        --first-snapshot data/public_snapshot_20261203.json \
        --eval-set data/heldout_eval_set.json \
        --snapshot data/heldout_snapshot_20261203.json \
        --out ../../docs/benchmarks/heldout_eval.json --as-of 2026-12-03
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from datetime import UTC, datetime
from pathlib import Path

from relayiq.benchmark.calibration import evaluate as evaluate_pairs
from relayiq.benchmark.public_eval import (
    PROVIDER_PRIORS,
    SOURCES,
    VARIANTS,
    _pairs_sha,
    replay,
    summarize,
)
from relayiq.benchmark.public_eval_data import load_eval_set
from relayiq.engines.calibrate import IsotonicCalibrator


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _collect_pairs(results: list[dict]) -> dict[str, list[tuple[float, bool]]]:
    out: dict[str, list[tuple[float, bool]]] = {v: [] for v in VARIANTS}
    for r in results:
        for variant in VARIANTS:
            for a in r["variants"][variant]["accepted"].values():
                out[variant].append((a["confidence"], a["correct"]))
    return out


def _field_source(variant_sources: dict, field: str) -> str | None:
    """Which bound record supplied a field value (for error reasons)."""
    for src, e in variant_sources.items():
        if field in (e.get("fields") or {}):
            return src
    return None


def collect_errors(results: list[dict], rows_by_id: dict[str, dict]) -> dict[str, list[dict]]:
    """Every wrong emitted field and every WRONG_ENTITY bind, per variant, with a reason."""
    errors: dict[str, list[dict]] = {v: [] for v in VARIANTS}
    for r in results:
        row = rows_by_id[r["id"]]
        case_type = r["case_type"]
        wc_desc = ((row.get("wrong_company") or {}).get("desc")
                   or "not flagged as a wrong-company trap")
        for variant in VARIANTS:
            rv = r["variants"][variant]
            for source, e in rv["sources"].items():
                if e.get("entity_check") != "WRONG_ENTITY":
                    continue
                asserted = (row.get("entity") or {}).get(
                    {"sec": "sec_cik", "gleif": "gleif_lei",
                     "wikidata": "wikidata_qid"}[source])
                emitted = e.get("fields") or {}
                errors[variant].append({
                    "row_id": r["id"], "input_name": r["input_name"],
                    "case_type": case_type, "kind": "wrong_entity", "source": source,
                    "bound_id": e.get("bound_id"), "asserted": asserted,
                    "emitted_fields": emitted,
                    "reason": (f"bound {source} record {e.get('bound_id')} but the row "
                               f"asserts {asserted}; emitted {sorted(emitted)} from the "
                               f"wrong company. trap: {wc_desc}"),
                })
            for f, a in rv["accepted"].items():
                if a["correct"]:
                    continue
                src = a.get("source") or _field_source(rv["sources"], f)
                bound = (rv["sources"].get(src) or {}).get("entity_check") if src else None
                note = ("this field came from a WRONG_ENTITY bind"
                        if bound == "WRONG_ENTITY" else f"entity check on source: {bound}")
                errors[variant].append({
                    "row_id": r["id"], "input_name": r["input_name"],
                    "case_type": case_type, "kind": "field_wrong", "field": f,
                    "emitted": a["value"], "truth": row["truth"].get(f, []),
                    "confidence": a["confidence"], "source": src,
                    "reason": (f"emitted {a['value']!r} from {src} "
                               f"(confidence {a['confidence']}); truth accepts "
                               f"{row['truth'].get(f, [])}; case {case_type}; {note}; "
                               f"trap: {wc_desc}"),
                })
    return errors


def _cal_block(train_pairs, test_pairs):
    """before = raw held-out metrics; after = first-set calibrator applied unchanged."""
    if not test_pairs:
        return {"n_pairs": 0}
    before = evaluate_pairs(test_pairs)
    block = {
        "n_pairs": len(test_pairs),
        "held_out_note": ("calibrator fitted on the FIRST eval set only and applied "
                          "unchanged here: 'after' measures held-out generalisation"),
        "before": {"ece": before["expected_calibration_error"],
                   "brier": before["brier_score"],
                   "mean_confidence": before["mean_confidence"],
                   "overall_accuracy": before["overall_accuracy"],
                   "reliability_table": before["reliability_table"]},
    }
    if train_pairs:
        cal = IsotonicCalibrator().fit(train_pairs)
        after_pairs = [(cal.predict(c), ok) for c, ok in test_pairs]
        after = evaluate_pairs(after_pairs)
        block["after"] = {"ece": after["expected_calibration_error"],
                          "brier": after["brier_score"],
                          "mean_confidence": after["mean_confidence"],
                          "overall_accuracy": after["overall_accuracy"],
                          "reliability_table": after["reliability_table"]}
        block["calibrator"] = cal.to_dict()
        block["calibrator_fitted_pairs"] = len(train_pairs)
    else:
        block["after"] = None
        block["calibrator"] = None
        block["calibrator_fitted_pairs"] = 0
    return block


def run(first_set_path: str, first_snap_path: str, eval_set_path: str,
        snapshot_path: str, as_of: str, out_path: str) -> dict:
    first_doc = load_eval_set(first_set_path)
    eval_doc = load_eval_set(eval_set_path)
    first_snap_p = Path(first_snap_path)
    snap_p = Path(snapshot_path)
    first_snapshot = json.loads(first_snap_p.read_text(encoding="utf-8"))
    snapshot = json.loads(snap_p.read_text(encoding="utf-8"))

    first_results = [replay(row, first_snapshot, as_of, first_snap_p.name,
                            str(first_snap_p.parent.resolve()))
                     for row in first_doc["rows"]]
    train_pairs = _collect_pairs(first_results)

    results = [replay(row, snapshot, as_of, snap_p.name, str(snap_p.parent.resolve()))
               for row in eval_doc["rows"]]
    again = [replay(row, snapshot, as_of, snap_p.name, str(snap_p.parent.resolve()))
             for row in eval_doc["rows"]]
    replay_hash = hashlib.sha256(
        json.dumps(results, sort_keys=True, default=str).encode()).hexdigest()
    deterministic = (json.dumps(results, sort_keys=True, default=str)
                     == json.dumps(again, sort_keys=True, default=str))

    summary = summarize(results)
    test_pairs = _collect_pairs(results)
    rows_by_id = {r["id"]: r for r in eval_doc["rows"]}
    errors = collect_errors(results, rows_by_id)

    per_variant = {}
    for variant, v in summary.items():
        v.pop("pairs", None)
        pairs = test_pairs[variant]
        per_variant[variant] = {
            **v,
            "field_precision": (round(v["fields_correct"] / v["fields_emitted"], 4)
                                if v["fields_emitted"] else None),
            "calibration": _cal_block(train_pairs[variant], pairs),
            "scored_rows_sha256": _pairs_sha(pairs),
            "errors": errors[variant],
        }
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "as_of": as_of,
        "held_out_eval_set": {"path": str(eval_set_path), "sha256": _sha(eval_set_path),
                              "rows": len(eval_doc["rows"]),
                              "wrong_company_flagged_rows": sum(
                                  1 for r in eval_doc["rows"] if r.get("wrong_company"))},
        "held_out_snapshot": {"path": str(snapshot_path), "sha256": _sha(snapshot_path)},
        "calibrator_fit": {"eval_set": str(first_set_path), "eval_set_sha256": _sha(first_set_path),
                           "snapshot": str(first_snap_path),
                           "snapshot_sha256": _sha(first_snap_path),
                           "note": ("isotonic calibrators fitted on the first eval set's "
                                    "scored pairs only; applied unchanged to held-out pairs")},
        "replay_deterministic": deterministic,
        "replay_output_sha256": replay_hash,
        "variants": per_variant,
        "environment": {"python": platform.python_version(), "system": platform.system()},
        "provider_priors": PROVIDER_PRIORS,
        "sources": list(SOURCES),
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
    es, snap = report["held_out_eval_set"], report["held_out_snapshot"]
    fit = report["calibrator_fit"]
    lines = [
        "# Held-out replay eval (harder set, frozen calibrator)",
        "",
        f"Generated: {report['generated_at']} - as_of {report['as_of']} - "
        f"replay deterministic: {report['replay_deterministic']}",
        "",
        f"- Held-out eval set: {es['rows']} rows "
        f"({es['wrong_company_flagged_rows']} flagged wrong-company risk), "
        f"sha256 `{es['sha256']}`",
        f"- Held-out snapshot: `{snap['path']}` sha256 `{snap['sha256']}`",
        f"- Calibrator fit: first eval set `{fit['eval_set']}` "
        f"(sha256 `{fit['eval_set_sha256']}`) + its snapshot "
        f"(sha256 `{fit['snapshot_sha256']}`); fitted there only, applied unchanged here",
        "- Sources: SEC EDGAR (US gov public data), GLEIF (public data), Wikidata (CC0); "
        "the snapshot is a one-time curated recording of the public registries (hand-authored "
        "like the first set's; several rows verified live on 2026-12-03, see _curation notes), "
        "everything replays offline",
        "",
        "| variant | answered | abstained | fields | correct | precision | wrong-company | "
        "ECE before | ECE after (held-out) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for v, d in report["variants"].items():
        cal = d["calibration"]
        after = cal.get("after") or {}
        lines.append(
            f"| {v} | {d['rows_answered']} | {d['rows_abstained']} | {d['fields_emitted']} "
            f"| {d['fields_correct']} | {d['field_precision']} | {d['wrong_company_events']} "
            f"| {cal.get('before', {}).get('ece')} | {after.get('ece')} |"
        )
    lines += [
        "",
        "Note: 'ECE before' is the raw (uncalibrated) rules-v1 score on held-out rows; "
        "'ECE after' is the first-set-fitted isotonic calibrator applied unchanged to the "
        "same held-out rows. No parameter was fitted on or tuned to this set.",
    ]
    for v, d in report["variants"].items():
        cal = d["calibration"]
        if not cal.get("n_pairs"):
            continue
        lines += ["", f"## {v} calibration ({cal['n_pairs']} scored fields)",
                  f"Note: {cal['held_out_note']} (fitted on {cal['calibrator_fitted_pairs']} "
                  f"first-set pairs)", "",
                  "### before (raw rules-v1)", _md_table(cal["before"])]
        if cal.get("after"):
            lines += ["### after (first-set calibrator, unchanged)", _md_table(cal["after"])]
    lines += ["", "## Every error, by variant"]
    any_err = False
    for v, d in report["variants"].items():
        errs = d.get("errors") or []
        lines += ["", f"### {v} ({len(errs)} errors)"]
        if not errs:
            lines.append("- none")
            continue
        any_err = True
        for e in errs:
            if e["kind"] == "wrong_entity":
                lines.append(f"- `{e['row_id']}` {e['input_name']}: wrong_entity on "
                             f"{e['source']} (bound {e['bound_id']}, asserted {e['asserted']}) - "
                             f"{e['reason']}")
            else:
                lines.append(f"- `{e['row_id']}` {e['input_name']}: {e['field']} wrong - "
                             f"emitted {e['emitted']!r}, truth {e['truth']} - {e['reason']}")
    if not any_err:
        lines.append("- no errors in any variant")
    lines += [
        "",
        "## Honest caveats",
        "",
        "- This set was curated by the same people who wrote the eval tooling; it is not an "
        "independent or blind benchmark and no outside raters reviewed the rows.",
        f"- n = {es['rows']} rows is small; a handful of companies can move precision/ECE "
        "by several points.",
        "- This is a replay of recorded public-registry snapshots, not a customer result and "
        "not evidence of performance on real traffic.",
        "- Expected answers were recorded from the public sources before the replay was run; "
        "several rows (very recent spins/mergers) may drift as registries update.",
        "- The 'entity' block per row is our own assertion of which record the row means; "
        "wrong-company counting depends on those assertions being right.",
        "- Reliability tables need spread-out confidence values to say much; if most scores "
        "sit in one bucket the table is mostly uninformative.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--first-set", default="data/company_eval_set.json")
    ap.add_argument("--first-snapshot", default="data/public_snapshot_20261203.json")
    ap.add_argument("--eval-set", default="data/heldout_eval_set.json")
    ap.add_argument("--snapshot", default="data/heldout_snapshot_20261203.json")
    ap.add_argument("--out", default="../../docs/benchmarks/heldout_eval.json")
    ap.add_argument("--as-of", default="2026-12-03")
    args = ap.parse_args()
    report = run(args.first_set, args.first_snapshot, args.eval_set,
                 args.snapshot, args.as_of, args.out)
    for v, d in report["variants"].items():
        cal = d["calibration"]
        after = cal.get("after") or {}
        print(f"{v}: answered={d['rows_answered']} fields={d['fields_emitted']} "  # noqa: T201
              f"correct={d['fields_correct']} wrong_entity={d['entity_wrong']} "
              f"errors={len(d.get('errors') or [])} "
              f"ece {cal.get('before', {}).get('ece')} -> {after.get('ece')}")


if __name__ == "__main__":
    main()
