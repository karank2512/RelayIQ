"""Loader + schema checks for the public-source company eval set.

The eval set is a hand-curated JSON document of public companies and known
wrong-company traps (same or similar names, subsidiaries, rebrands, splits,
mergers, abbreviations, domain collisions). Every row must carry its source list
with a licence per source, a truth block of acceptable values, and optional
entity assertions used for wrong-company checks. Stdlib only.
"""

from __future__ import annotations

import json
from pathlib import Path

REQUIRED_ROW_KEYS = {"id", "input_name", "input_domain", "case_type", "truth", "sources"}
CASE_TYPES = {"clean", "same_name", "subsidiary", "rebrand", "split",
              "domain_collision", "merged", "abbreviation"}
TRUTH_FIELDS = {"hq_city", "hq_state", "root_domain", "founded_year"}
ENTITY_KEYS = {"sec_cik", "gleif_lei", "wikidata_qid", "legal_name",
               "jurisdiction", "hq_country", "legal_name_note"}


class EvalSetError(ValueError):
    pass


def _err(row_id: str, msg: str) -> EvalSetError:
    return EvalSetError(f"row {row_id!r}: {msg}")


def validate_row(row: dict, i: int) -> None:
    rid = row.get("id") or f"<index {i}>"
    missing = REQUIRED_ROW_KEYS - set(row)
    if missing:
        raise _err(rid, f"missing keys {sorted(missing)}")
    if row["case_type"] not in CASE_TYPES:
        raise _err(rid, f"unknown case_type {row['case_type']!r}")
    if not isinstance(row["input_name"], str) or not row["input_name"].strip():
        raise _err(rid, "input_name must be a non-empty string")
    if not isinstance(row["input_domain"], str) or "." not in row["input_domain"]:
        raise _err(rid, "input_domain must look like a domain")
    truth = row["truth"]
    if not isinstance(truth, dict) or not truth:
        raise _err(rid, "truth must be a non-empty object of field -> acceptable values")
    for f, vals in truth.items():
        if f not in TRUTH_FIELDS:
            raise _err(rid, f"unknown truth field {f!r} (allowed {sorted(TRUTH_FIELDS)})")
        if not isinstance(vals, list) or not vals:
            raise _err(rid, f"truth[{f!r}] must be a non-empty list of acceptable values")
    ent = row.get("entity")
    if ent is not None:
        if not isinstance(ent, dict):
            raise _err(rid, "entity must be an object")
        extra = set(ent) - ENTITY_KEYS
        if extra:
            raise _err(rid, f"unknown entity keys {sorted(extra)}")
    if row.get("sec_cik") is not None and not isinstance(row["sec_cik"], str):
        raise _err(rid, "sec_cik must be a 10-digit string or null")
    sources = row["sources"]
    if not isinstance(sources, list) or not sources:
        raise _err(rid, "every row must record at least one source")
    for j, s in enumerate(sources):
        if not isinstance(s, dict) or not s.get("name") or not s.get("licence"):
            raise _err(rid, f"sources[{j}] needs 'name' and 'licence'")


def load_eval_set(path: str | Path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list) or not doc["rows"]:
        raise EvalSetError("eval set must be a JSON object with a non-empty 'rows' list")
    seen: set[str] = set()
    for i, row in enumerate(doc["rows"]):
        if not isinstance(row, dict):
            raise EvalSetError(f"row {i}: not an object")
        validate_row(row, i)
        if row["id"] in seen:
            raise EvalSetError(f"duplicate row id {row['id']!r}")
        seen.add(row["id"])
    names = [r["input_name"] for r in doc["rows"]]
    if len(names) != len(set(names)):
        raise EvalSetError("input_name values must be unique (snapshot records are keyed by name)")
    return doc
