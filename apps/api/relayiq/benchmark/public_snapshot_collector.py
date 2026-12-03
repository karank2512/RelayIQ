"""Record public-source lookups (SEC EDGAR, GLEIF, Wikidata) for the eval set, once.

Writes a dated JSON snapshot in the format `providers/public_sources.py` and
`providers/snapshot_adapter.py` replay: {sec|gleif|wikidata: {company name: record}}.
After this single recording step every eval replays the file offline - the replay
path never makes a network call.

Only free, keyless public APIs are used:
- SEC EDGAR company_tickers.json + data.sec.gov submissions (US government data;
  a declared User-Agent is required by SEC fair-access policy)
- GLEIF api.gleif.org/api/v1/lei-records (free, no key)
- Wikidata w/api.php wbsearchentities + wbgetentities (CC0)

Determinism: candidates are sorted by stable keys, call order is the eval-set order,
and the file content is the fixture - re-running the collector refreshes it but the
committed file is what evals replay.

Usage:
    python -m relayiq.benchmark.public_snapshot_collector \
        --eval-set data/company_eval_set.json --out data/public_snapshot_20261203.json
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

from relayiq.providers.entity_match import gnorm

# SEC fair-access requires a declared User-Agent; example.com is the RFC 2606
# placeholder domain used because this collector has no real admin contact.
UA = "RelayIQ eval research admin@example.com"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"
GLEIF_SEARCH = "https://api.gleif.org/api/v1/lei-records?filter[entity.names]={q}&page[size]=8"
WD_SEARCH = (
    "https://www.wikidata.org/w/api.php?action=wbsearchentities"
    "&search={q}&language=en&format=json&limit=8"
)
WD_ENTITIES = (
    "https://www.wikidata.org/w/api.php?action=wbgetentities"
    "&ids={ids}&props=claims&format=json"
)
WD_LABELS = (
    "https://www.wikidata.org/w/api.php?action=wbgetentities"
    "&ids={ids}&props=labels&languages=en&format=json"
)
WD_ITEMS_FULL = (
    "https://www.wikidata.org/w/api.php?action=wbgetentities"
    "&ids={ids}&props=claims%7Clabels&languages=en&format=json"
)
MAX_SEC_FETCHES_PER_ROW = 6


class Collector:
    def __init__(self, delay: float = 0.25, retries: int = 5, timeout: float = 20.0):
        self.delay = delay
        self.retries = retries
        self.timeout = timeout
        self.calls: list[str] = []

    def get_json(self, url: str) -> dict:
        if urllib.parse.urlparse(url).scheme != "https":
            raise ValueError(f"collector only opens https URLs: {url}")
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})  # noqa: S310 - https only
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 - https only
                    self.calls.append(url)
                    data = resp.read().decode("utf-8")
                    time.sleep(self.delay)
                    return json.loads(data)
            except urllib.error.HTTPError as exc:
                last = exc
                wait = self.delay * (attempt + 2)
                if exc.code == 429:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        wait = max(wait, float(retry_after)) if retry_after else max(wait, 15.0)
                    except ValueError:
                        wait = max(wait, 15.0)
                time.sleep(wait)
            except Exception as exc:  # noqa: BLE001 - retries then re-raises typed error
                last = exc
                time.sleep(self.delay * (attempt + 2))
        raise RuntimeError(f"GET failed after {self.retries + 1} tries: {url} ({last})")


def _cik10(cik) -> str:
    return str(int(str(cik).strip())).zfill(10)


# ---------------------------------------------------------------- SEC EDGAR
def _sec_record(sub: dict) -> dict:
    biz = (sub.get("addresses") or {}).get("business") or {}
    recent = ((sub.get("filings") or {}).get("recent") or {})
    filing_dates = recent.get("filingDate") or []
    return {
        "cik": str(sub.get("cik") or "").zfill(10) if sub.get("cik") is not None else None,
        "name": sub.get("name"),
        "website": sub.get("website") or None,
        "hq_city": (biz.get("city") or "").title() or None,
        "hq_state": biz.get("stateOrCountryDescription") or biz.get("stateOrCountry") or None,
        "state_of_incorporation": sub.get("stateOfIncorporation") or None,
        "sic": str(sub.get("sic")) if sub.get("sic") is not None else None,
        "tickers": sub.get("tickers") or [],
        "latest_filing_date": filing_dates[0] if filing_dates else None,
    }


def collect_sec(col: Collector, row: dict, tickers: dict) -> dict:
    """Deterministic registrant pick: the row's sec_cik hint when given, else the
    lowest-CIK ticker-listed company whose title normalizes to the input name."""
    want = gnorm(row["input_name"])
    ciks: list[str] = []
    if row.get("sec_cik"):
        ciks.append(_cik10(row["sec_cik"]))
    matches = sorted(
        str(e["cik_str"]).zfill(10)
        for e in tickers.values()
        if gnorm(e.get("title")) == want
    )
    for c in matches:
        if c not in ciks:
            ciks.append(c)
    candidates = []
    errors = []
    for cik in ciks[:MAX_SEC_FETCHES_PER_ROW]:
        try:
            candidates.append(_sec_record(col.get_json(SEC_SUBMISSIONS.format(cik=cik))))
        except Exception as exc:  # noqa: BLE001 - one missing/dead CIK must not kill a run
            errors.append({"cik": cik, "error": str(exc)})
    chosen: dict | None
    if row.get("sec_cik") and candidates and candidates[0]["cik"] == _cik10(row["sec_cik"]):
        chosen = candidates[0]
    else:
        named = [c for c in candidates if gnorm(c.get("name")) == want]
        chosen = min(named, key=lambda c: c["cik"]) if named else None
    out = {"chosen": chosen, "candidates": candidates}
    if errors:
        out["errors"] = errors
    return out


# ---------------------------------------------------------------- GLEIF
def collect_gleif(col: Collector, row: dict) -> dict:
    q = urllib.parse.quote(row["input_name"])
    doc = col.get_json(GLEIF_SEARCH.format(q=q))
    cands = []
    for rec in doc.get("data") or []:
        a = rec.get("attributes") or {}
        ent = a.get("entity") or {}
        hq = ent.get("headquartersAddress") or {}
        reg = a.get("registration") or {}
        cands.append({
            "lei": a.get("lei") or rec.get("id"),
            "name": (ent.get("legalName") or {}).get("name"),
            "status": ent.get("status"),
            "jurisdiction": ent.get("jurisdiction"),
            "last_update": (reg.get("lastUpdateDate") or "")[:10] or None,
            "hq": {
                "city": hq.get("city"),
                "region": hq.get("region"),
                "country": hq.get("country"),
                "addressLines": hq.get("addressLines") or [],
            },
        })
    cands.sort(key=lambda c: (c.get("lei") or ""))
    return {"candidates": cands, "chosen": None}


# ---------------------------------------------------------------- Wikidata
def _claim_vals(claims: dict, prop: str) -> list:
    out = []
    for c in claims.get(prop) or []:
        dv = (c.get("mainsnak") or {}).get("datavalue") or {}
        if "value" in dv:
            out.append(dv["value"])
    return out


def collect_wikidata(col: Collector, row: dict) -> dict:
    q = urllib.parse.quote(row["input_name"])
    hits = col.get_json(WD_SEARCH.format(q=q)).get("search") or []
    hits = hits[:8]
    if not hits:
        return {"details": [], "chosen": None}
    ids = "|".join(h["id"] for h in hits)
    entities = (col.get_json(WD_ENTITIES.format(ids=ids)).get("entities")) or {}
    hq_item_ids: list[str] = []
    for h in hits:
        claims = (entities.get(h["id"]) or {}).get("claims") or {}
        for v in _claim_vals(claims, "P159"):
            if isinstance(v, dict) and v.get("id") and v["id"] not in hq_item_ids:
                hq_item_ids.append(v["id"])
    # One batch call for every HQ item's claims + label; P131 (admin territory) ids
    # get one labels call of their own.
    hq_items = (col.get_json(WD_ITEMS_FULL.format(ids="|".join(hq_item_ids))).get("entities")
                if hq_item_ids else {}) or {}
    admin_ids: list[str] = []
    for qid in hq_item_ids:
        for v in _claim_vals(((hq_items.get(qid) or {}).get("claims") or {}), "P131"):
            if isinstance(v, dict) and v.get("id") and v["id"] not in admin_ids:
                admin_ids.append(v["id"])
    admin_labels = (col.get_json(WD_LABELS.format(ids="|".join(admin_ids))).get("entities")
                    if admin_ids else {}) or {}

    details = []
    for h in hits:
        claims = (entities.get(h["id"]) or {}).get("claims") or {}
        websites = [str(v) for v in _claim_vals(claims, "P856")]
        founded = None
        for v in _claim_vals(claims, "P571"):
            if isinstance(v, dict) and str(v.get("time", "")).startswith("+"):
                try:
                    founded = int(str(v["time"]).lstrip("+").split("-")[0])
                except ValueError:
                    founded = None
                break
        hq_city = hq_state = None
        for v in _claim_vals(claims, "P159"):
            if isinstance(v, dict) and v.get("id") in hq_items:
                item = hq_items[v["id"]]
                hq_city = ((item.get("labels") or {}).get("en") or {}).get("value") or hq_city
                hclaims = (item.get("claims") or {})
                for pv in _claim_vals(hclaims, "P131"):
                    if isinstance(pv, dict) and pv.get("id") in admin_labels:
                        ait = admin_labels[pv["id"]]
                        hq_state = ((ait.get("labels") or {}).get("en") or {}).get("value")
                        break
                break
        details.append({
            "id": h["id"],
            "label": h.get("label"),
            "desc": h.get("description"),
            "website": websites[0] if websites else None,
            "websites": websites,
            "hq_city": hq_city,
            "hq_state": hq_state,
            "founded_year": founded,
        })
    return {"details": details, "chosen": None}


def collect(eval_set_path: str | Path, out_path: str | Path, *, delay: float = 0.25) -> dict:
    from relayiq.benchmark.public_eval_data import load_eval_set

    doc = load_eval_set(eval_set_path)
    col = Collector(delay=delay)
    tickers = col.get_json(SEC_TICKERS)
    snapshot: dict[str, dict] = {"sec": {}, "gleif": {}, "wikidata": {}}
    for row in doc["rows"]:
        name = row["input_name"]
        snapshot["sec"][name] = collect_sec(col, row, tickers)
        snapshot["gleif"][name] = collect_gleif(col, row)
        snapshot["wikidata"][name] = collect_wikidata(col, row)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    meta = {
        "collected_from": str(eval_set_path),
        "snapshot": out.name,
        "rows": len(doc["rows"]),
        "api_calls": len(col.calls),
        "endpoints": sorted({u.split("?")[0] for u in col.calls}),
        "note": "one-time recording of free public APIs; evals replay this file offline",
        "licences": {
            "sec": "US government public data (sec.gov terms)",
            "gleif": "GLEIF public data (api.gleif.org terms)",
            "wikidata": "CC0 1.0",
        },
    }
    out.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-set", default="data/company_eval_set.json")
    ap.add_argument("--out", default="data/public_snapshot_20261203.json")
    ap.add_argument("--delay", type=float, default=0.25)
    args = ap.parse_args()
    meta = collect(args.eval_set, args.out, delay=args.delay)
    print(json.dumps({k: meta[k] for k in ("snapshot", "rows", "api_calls")}))  # noqa: T201


if __name__ == "__main__":
    main()
