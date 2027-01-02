# RelayIQ — Enrichment Control Plane

RelayIQ is middleware that sits **between** your GTM stack (Clay-style workflows, webhooks,
CSV batches) and your CRM (HubSpot-style), and decides — per record, per field — whether to
spend enrichment credits at all, which provider should answer each field, whether the
answers can be trusted, and whether they're good enough to write into the CRM.

**Status:** the benchmark and calibration results below come from seeded synthetic data with
simulated providers. Separately from the benchmark, the Clay integration has been tested with
Clay and the HubSpot adapter against a HubSpot developer test portal (see [integration status](#integration-status-no-fake-claims)
and [limitations](#limitations-read-before-citing-this-project)).

It does **not** replace Clay, HubSpot, Salesforce, or data providers. It is:

1. a **pre-enrichment decision endpoint** (reject/skip/cache/enrich before any credit is spent),
2. a **field-level enrichment router** (company domain from the cheap firmographics provider,
   job title from the fresh-people provider),
3. a **post-enrichment quality layer** (normalization, conflict reconciliation, confidence),
4. a **human-review workflow** (audited, reversible),
5. a **CRM synchronization gate** (low-confidence data never silently overwrites your CRM),
6. a **cost, decision, and lineage ledger** (every credit and every decision is queryable).

## Who it's for and why it exists

RevOps teams, growth agencies, and GTM engineers running Clay + HubSpot/Salesforce + multiple
data providers routinely pay for: duplicate enrichment (replayed webhooks, re-run tables),
enrichment of records that campaign filters would have rejected anyway, re-buying data they
already own, and conflicting provider answers that quietly overwrite good CRM data. RelayIQ
makes each of those a **measured, controlled decision** instead of an accident.

### Measured impact (seeded synthetic benchmark — see honesty notes below)

Same 495 submissions (431 unique contacts + 15% duplicate deliveries), same simulated
providers, same ground truth. A contact submitted twice is two deliveries and one contact, so
usable leads are counted both ways:

| Strategy | Cost (credits) | Field precision | Usable deliveries | Unique usable contacts | Cost / usable delivery | Cost / unique usable contact |
|---|---|---|---|---|---|---|
| Naive (all providers, every record) | 2,886.8 | 0.682 | 218 | 193 | 13.24 | 14.96 |
| + cache | 2,514.6 | 0.682 | 218 | 193 | 11.54 | 13.03 |
| + pre-filters | 1,318.6 | 0.682 | 218 | 193 | 6.05 | 6.83 |
| + static field-level routing | 987.8 | 0.773 | 243 | 212 | **4.07** | **4.66** |
| Full RelayIQ (+ staleness cross-check + confidence gating) | 1,097.8 | **0.784** | 236 | 205 | 4.65 | 5.36 |
| Dynamic routing (learned) | 1,329.8 | 0.728 | 224 | 198 | 5.94 | 6.72 |

Reproduce with `make benchmark` (`docs/benchmarks/results.md` is regenerated from your run).
Two ratios against naive, for two different strategies: static routing (on top of the cache and
pre-filters) is 3.26× cheaper per usable delivery (13.24 → 4.07) and 3.21× per unique usable
contact (14.96 → 4.66). The full pipeline is 2.85× (13.24 → 4.65) and 2.79× (14.96 → 5.36): it
buys second opinions and holds more records for review, which costs yield on this workload.
Notable honest findings: field-level routing improved **both** cost and quality (it asks the
fresh-titles provider first for the four contact fields benchmarked; no company fields are); dynamic
routing **lost** to a well-tuned static policy at 2-provider scale because its warmup spend
wasn't recouped; the full pipeline costs slightly more than static routing because it buys
second opinions on stale answers and routes ~5% of eligible contacts to human review
(conservatively excluded from its usable counts, including when a repeat is served from cache).

**What "measured" means here:** provider costs, latencies, and error behavior are **simulated**
(two deterministic provider personalities reading a synthetic world with known ground truth).
Normalization, reconciliation, confidence scoring, and the staleness thresholds are the
production code. The cache, pre-filters, and route table are benchmark-local equivalents that
mirror the production rules without running those services; idempotency, the API, the database,
and the CRM gate are not exercised. The benchmark makes no live Clay, HubSpot, or
commercial-provider calls; Clay and HubSpot were tested separately. See `docs/architecture/provider-sdk.md` (ADR-009).

## Architecture

```mermaid
flowchart LR
    Clay[Clay / webhook / batch / UI] -->|"HMAC-signed webhooks, idempotent REST"| API
    subgraph RelayIQ
      API[FastAPI] --> Decide[Pre-enrichment decision engine]
      Decide --> Router[Field-level router]
      Router --> Cache[(Redis cache)]
      Router --> Providers[Provider adapters: Alpha and Beta simulators]
      Providers --> Recon[Reconciliation + confidence]
      Recon --> Review[Review queue]
      Recon --> Gate[CRM sync gate]
      Review --> Gate
      API --> PG[(PostgreSQL: source of truth, 32 tables)]
      Worker[Celery worker] --> Providers
    end
    Gate --> CRM[CRM simulator or HubSpot adapter]
    API --> Obs[Prometheus + OpenTelemetry + Grafana]
```

The full workflow per request: authenticate → validate → resolve tenant/campaign → **idempotency
claim** → match/create canonical entity → **pre-enrichment checks** (identifiers, domain/email
validity, suppression, duplicates, existing fresh fields, campaign filters, budget, provider
availability, permitted-use policy) → **field-level routing** → Redis cache check → **budget
reservation** (single guarded UPDATE — concurrency-safe) → provider calls with bounded retries,
circuit breakers, and per-field fallback → normalize → **persist every observation** (never
overwrite) → **reconcile conflicts** (grouped by value-equivalence, weighted by provider
reliability × freshness × format validity, human-readable reasoning) → **confidence scoring**
(documented rules-v1 formula) → auto-accept or review → **CRM gate** per field → sync → ledger,
lineage, audit, metrics.

## How the key mechanisms work

- **Field-level routing** (`relayiq/engines/routing.py`): a YAML/JSON policy maps
  `entity.field` → candidate providers + strategy (`cheapest_capable`, `quality_first`,
  `balanced`, `dynamic`). Every decision stores candidates, scores, rejections, and factors.
- **Confidence** (`relayiq/engines/confidence.py`): weighted mean of provider prior,
  freshness decay, cross-provider agreement, format validity, consistency, provider-native
  confidence, and review history, minus a conflict penalty. It is a **heuristic score, not a
  calibrated probability**: measured Brier 0.164, ECE 0.091 on synthetic truth — overconfident
  in the 0.8+ buckets. Full reliability table: `docs/benchmarks/calibration.md` (`make calibration`).
- **Reconciliation** (`relayiq/engines/reconciliation.py`): all observations are preserved;
  values are grouped by normalized equivalence ("Acme Inc." agrees with "Acme Corporation";
  `acme.com` conflicts with `getacme.com` at severity 0.9), groups are weighted, and the outcome
  (auto-accept / accept-with-warning / require-review / reject-all / retain-CRM) ships with
  prose reasoning you can read in the UI.
- **Idempotency** (`relayiq/services/idempotency.py`, ADR-007): a DB unique constraint on
  (tenant, scope, key) makes claims atomic; completed requests replay their stored response.
  A replayed webhook delivery (`X-Delivery-Id` dedup + HMAC) returns `duplicate: true` and
  spends **zero** credits — this is covered by tests.
- **Webhook security** (`relayiq/services/webhook_security.py`): Stripe-style
  `t=<ts>,v1=<hex>` HMAC-SHA256 over the raw body, `hmac.compare_digest` everywhere,
  ±replay window enforcement, secret rotation (multiple secrets tried), delivery-ID dedup.
- **CRM gate** (`relayiq/services/crm_gate.py`, ADR-008): per-field decisions —
  write / no-write / secondary property / require approval / preserve CRM / mark refresh —
  with stored reasons. A fresh CRM value is never overwritten by lower-confidence enrichment.
- **Cost ledger** (`relayiq/services/ledger.py`): one row per attempted cost-bearing
  operation, including cache hits with the avoided cost, later-acceptance flags, and
  stale-spend flags. Cost-per-usable-lead uses the configurable usable-lead definition
  (`relayiq/config.py`, `docs/benchmarks/metric-definitions.md`).

## Run it locally

```bash
git clone https://github.com/karank2512/RelayIQ.git && cd RelayIQ
cp .env.example .env          # dev defaults work out of the box
docker compose up --build     # API :8000, dashboard :5173, Grafana :3000, Prometheus :9090
```

The API container applies migrations and seeds a demo tenant (127 synthetic accounts,
236 contacts, all data 100% synthetic — `.test` domains, invented names). Log into the
dashboard at http://localhost:5173 with `operator@demo.relayiq.test` /
`relayiq-demo-password` (dev-only seed users; roles: admin, operator, reviewer, analyst).
API docs: http://localhost:8000/docs. A Bruno collection lives in `docs/api/bruno/`.
The dashboard container serves the UI and proxies `/v1` to the API on the same origin, so
no API URL needs configuring.

Host-based development (Postgres on :5433 + Redis via `make dev-deps`):

```bash
make setup && make dev-deps && make migrate && make seed
make api          # uvicorn on :8000
make dashboard    # vite dev server on :5173
make worker       # celery worker
```

## Tests, benchmarks, load

**302 backend tests pass** (259 unit; integration incl. role-matrix, cross-tenant isolation,
and concurrency races; all 12 required e2e scenarios), plus 6 Playwright UI flows.
Measured load (dev laptop, `docs/benchmarks/load-test-results.md`): 2,061 requests,
**0 failures**, 35 req/s sustained, p50 32 ms / p95 580 ms; idempotent replays p50 12 ms.

```bash
make test              # unit tests
make test-integration  # against real Postgres + Redis (make dev-deps first)
make test-e2e          # the 12 end-to-end scenarios (duplicate webhooks, budget blocks, reversals…)
cd apps/dashboard && npm run e2e   # Playwright UI flows (stack must be running)
make benchmark         # regenerates docs/benchmarks/results.{json,md}
make calibration       # regenerates docs/benchmarks/calibration.{json,md}
make load-test         # locust, 25 users / 60s — local-machine numbers only
```

## Integration status (no fake claims)

| Integration | Status |
|---|---|
| Provider Alpha / Beta | **Simulated** — deterministic personalities behind the real adapter SDK |
| Clay | **Tested with Clay** — sidecar HTTP contract matches Clay's generic HTTP-API column; see `docs/architecture/clay-integration.md` for unverified assumptions |
| HubSpot | **Adapter implemented, fixture-tested, and run end to end against a local fake HubSpot server** (v3 contacts API, rate-limit/retry handling, dry-run). **Verified against a HubSpot developer test portal on 2026-12-05:** the end-to-end harness below passed 5/5 checks there (contacts only; every created contact was deleted afterwards) |
| CRM simulator | **Fully working** — inspectable via API/UI, used by the e2e suite |
| SEC EDGAR / GLEIF / Wikidata snapshot replay | **Wired, off by default, synthetic-tested only**: operator-enabled `snapshot.*` provider rows answer from a local JSON snapshot; registry sources bind only on the account's exact website host (GLEIF abstains), no live calls and no real snapshot ships; see `docs/architecture/snapshot-replay-providers.md` |
| Salesforce | **Designed only** — interface parallel to HubSpot, see roadmap |

## HubSpot end-to-end harness

`apps/api/relayiq/scripts/hubspot_e2e.py` pushes 20 synthetic contacts through the real
sync path (`crm_sync.sync_entity`, the ADR-008 field gate, `HubSpotCrmAdapter`) into a
HubSpot account, checks the result, then deletes what it created. It checks:

- (a) idempotent writes: duplicate deliveries leave one HubSpot contact, including a
  redelivery after RelayIQ's own attempt rows were deleted;
- (b) retries: a forced transient failure (503, then 429) is retried to success on the
  same attempt row; an invalid email (400) fails once and is not retried;
- (c) hold-back: low-confidence records are never written;
- (d) ledger agreement: cost entries, sync decisions and field lineage match what HubSpot
  holds (ids, values, held fields absent);
- (e) cleanup: every contact the run created is deleted and verified gone.

Planted faults: duplicate deliveries, a forced HubSpot failure (injected client-side so it
also works against the real API), a stale answer, a conflicting answer with an open review
task, low-confidence and invalid-email records.

Safety rules: the token is read only from `HUBSPOT_TOKEN` and is never printed or written
to the ledger, report or logs; without it the harness exits 2 before any request. The
target comes from `HUBSPOT_BASE_URL` (default `https://api.hubapi.com`); anything other than
that host or the local fake server is refused, a live target also needs `--confirm-live`,
and the target is printed before any write. Contacts only, built-in properties only, emails
`relayiq-e2e-<run id>-NN@example.com`.

```bash
cd apps/api
# CI / local: the stdlib fake server in tests/fakes/ (covered by make test)
.venv/bin/python tests/fakes/hubspot_server.py --port 8765 &
HUBSPOT_TOKEN=local-fake HUBSPOT_BASE_URL=http://127.0.0.1:8765 .venv/bin/python -m relayiq.scripts.hubspot_e2e

# Live, against a HubSpot developer test account (private app token with
# crm.objects.contacts.read and crm.objects.contacts.write):
read -rs HUBSPOT_TOKEN && export HUBSPOT_TOKEN
.venv/bin/python -m relayiq.scripts.hubspot_e2e --confirm-live
# if a run is interrupted: .venv/bin/python -m relayiq.scripts.hubspot_e2e --confirm-live --cleanup-only <run id>
```

Status: all five checks pass against the fake server and, on 2026-12-05, against a HubSpot
developer test portal (20 contacts, 16 written, cleanup verified; the 503 and 429 were injected
by the harness, not real outages). This is one run on one test portal, not production use.
Known gaps in the fake: it does not
model HubSpot's search-index lag (the harness polls for it on a live run), its email
validation approximates HubSpot's, and HubSpot's real error bodies may differ. Delete is
HubSpot's archive call (archived contacts stay restorable for 90 days), not a GDPR delete.
Building the harness surfaced and fixed three sync bugs: retries of a transiently failed
write never reached the CRM (unique idempotency key collision), an open review task did
not hold back a field that already had a canonical value, and adapter reads did not
request the gated properties, so the gate compared against empty CRM values.

## Security

Threat model: `docs/security/threat-model.md`. Highlights: HMAC verification before any
webhook processing (constant-time, replay-windowed, rotation-aware), SSRF-guarded callback
URLs (private-network + metadata-endpoint blocking, DNS-rebinding conservative, re-validated
at send time), JWT auth with roles re-checked against the DB (never from request headers),
tenant scoping on every query, concurrency-safe budgets via guarded UPDATEs, bounded retries +
circuit breakers, structured logs with secret/PII redaction, dependency + secret + container
scanning in CI. Known gaps are listed in `SECURITY.md` — the dev JWT login is a documented
OAuth substitute and this build has **not** had an external security review.

## Limitations (read before citing this project)

- All provider economics are simulated; benchmark ratios depend on the synthetic world's
  conflict/staleness rates (configurable — rerun with your own assumptions).
- Confidence is a heuristic score, not a calibrated probability: on the synthetic seed-42 run it
  is measurably miscalibrated (ECE 0.091), and the published bucket table does not demonstrate
  useful ranking (accuracy is not monotone in confidence; AUC was not computed, so individual-level
  ranking is neither shown nor ruled out). Truth here is synthetic, not customer or production
  data. An in-sample constant baseline (always predict the observed 0.808 accuracy, Brier 0.1549)
  scores slightly better than rules-v1's raw Brier (0.1642); that baseline uses the outcomes it is
  scored on, so it is a leakage reference, not a deployable comparator
  ([details](docs/benchmarks/calibration.md)). The learned-model path is designed, not built.
- Salesforce and multi-region are not implemented. HubSpot was verified
  once, end to end, against a developer test portal (contacts only), not against production.
- Load-test numbers in `docs/benchmarks/` are from a development laptop.
- Auth is JWT + seeded users (a documented OAuth substitute) — wire your IdP before exposing
  this to an organization; no external security audit has been performed.

## Production hardening

With `RELAYIQ_ENV=production` the app **refuses to boot** on dev-default/weak secrets,
localhost/wildcard CORS, or an unprotected `/metrics`. Redis-backed rate limiting (login,
webhooks, API), shared circuit breakers, security headers + CSP, request-body caps,
per-tenant webhook secrets, and a production seed guard are built in — work through
[docs/production-checklist.md](docs/production-checklist.md) before deploying.

## Why this matters to a RevOps buyer

You can't manage what you can't see: RelayIQ turns enrichment from an invoice into a ledger.
Every credit maps to a field, a provider, a decision, and an outcome — so "cost per usable
lead" is a queryable number, not a quarterly guess. The benchmark shows the shape of the win:
filters stop paying for leads you'd throw away, caching stops paying twice for webhooks and
re-runs, and field-level routing buys each answer from whoever is actually good at it. (The CRM
gate, which keeps bad data from becoming permanent, is not part of the benchmark.) On the
synthetic workload the full pipeline is 2.79× cheaper per unique usable contact than calling
every provider for every record (14.96 → 5.36 credits). Stopping at static routing, without the
second opinions on stale answers, is 3.21× cheaper (14.96 → 4.66). Both come with **higher**
field accuracy than that baseline — your ratio will differ, which is exactly why the ledger
exists.

## More documentation

- `docs/architecture/` — overview + sequence diagrams, canonical schema, provider SDK,
  routing policies, Clay contract, tenancy
- `docs/adr/` — 13 architecture decision records
- `docs/benchmarks/` — metric definitions (with formulas), benchmark + calibration reports
- `docs/pilot/` — pilot recruitment kit (no pilots conducted yet — templates only)
- `docs/interview-guide.md` — implementation-grounded Q&A
- `docs/deployment.md`, `infrastructure/terraform/` — deployment paths (~$0–25/mo targets)
- `docs/roadmap.md`, `CONTRIBUTING.md`, `SECURITY.md`

## License

[MIT](LICENSE), Copyright (c) 2026 Karan Kapur. The grant covers this repository's original
source code and synthetic fixtures. It does not cover third-party dependencies, which keep
their own licenses, or any material separately credited to someone else. Background on the
choice: `docs/license-recommendation.md`.
