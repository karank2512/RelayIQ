# ADR-014: A hard budget is a ceiling for the whole job

## Status

Accepted

## Date

2027-01-02

## Context

A hard budget promises that a campaign never spends past its limit. The guarded `UPDATE` in
`relayiq/services/budget.py::reserve` (ADR-002) kept that promise for the routed plan only.
The pipeline reserved the price of the selected providers once, then made every later call
(fallback rounds, and the second opinion bought when the only answer is stale) without any
further hold, and settled the total at the very end with no guard.

The reproducible example is the synthetic contact Nico Ellery with `job_title` requested and a
lifetime hard budget of 2. All numbers here are simulator credits (ADR-009), not money.

| Step | Credits | Spent after |
|---|---|---|
| Reserve the plan: Beta | 2.0 held | 0 |
| Beta answers with a 200-day-old title | 2.0 | 2.0 |
| The title is past its 30-day fresh window, so Alpha is asked too | 1.0 | **3.0** |

The job finished at 3.0 credits under a cap of 2. A second gap sat next to it: when a step
raised after the reservation, nothing gave the hold back, so those credits stayed in
`reserved_credits` and the job stayed `running`.

## Decision

Each job keeps one account against its budget (`relayiq/services/budget.py::JobBudget`), and
the orchestrator follows three rules.

1. **Hold before every billable call.** Before a provider call the job must hold at least the
   call's ceiling: the sum of the adapter's declared `field_cost` for the requested fields.
   Only the shortfall is reserved, through the same guarded `UPDATE`. Credits held for a call
   that returned nothing pay for its fallback. If the hold is refused, the call is not made.
2. **Settle per call.** Once a call's ledger rows are written, the billed amount moves from
   reserved to spent. The budget row, ledger rows, `provider_requests` row and
   `actual_cost_credits` of the job commit in one transaction.
3. **Always give back.** After the last possible call the remaining hold is released. If a step
   raises, the hold is released as well and the job is parked as `failed` with the error.

For a hard budget, `spent + reserved` therefore grows only inside the guarded `UPDATE`.
Settling moves credits between the two columns and releasing lowers the sum.

A daily budget starts each UTC day with `spent_credits` at zero, but keeps `reserved_credits`.
Those holds belong to jobs that are still running, so a job that started before midnight takes
its share of the new day's limit until it settles or gives the credits back. The first budget
check or hold after midnight starts the new day; a call settled before that counts toward the
day that reserved it. Either way every credit counts in exactly one day, and no day passes the
limit.

Refused calls are part of the decision trail. `result_summary.budget_skips` lists what was
skipped (`primary`, `fallback` or `stale_cross_check`), the provider, the fields, the credits
needed and the reason. Each skip also adds a line to `decision_reasons`, and a skipped second
opinion is noted on the field's `routing_decisions` row. `result_summary.authorized_max_credits`
is the most the job was ever allowed to cost.

Two details follow from the rules:

- `per_record_max` covers everything a job spends, not each hold on its own. This applies to
  soft budgets too.
- A call without a usable declared price (unsupported field, a price lookup that raises, a
  negative or non-finite price) cannot be held for, so a hard budget refuses it and the field
  goes to the next candidate. Soft budgets and jobs without a budget make the call and record
  what the provider bills. Routing marks such a provider `unpriced` and scores it as very
  expensive, so it never wins on cost.

With the cap of 2, Nico's job now buys Beta's answer, skips Alpha and reports why. With a cap
of 3 it buys both.

## Alternatives considered

- **Reserve the worst case up front** (plan, every fallback and every second opinion). Simple,
  but it blocks jobs the budget can afford and ties up credits that parallel jobs could use.
- **Keep settling once at the end.** Needs no extra commits, but a failure in between loses the
  link between ledger and budget, and holds leak.
- **A database `CHECK (spent + reserved <= limit)`.** Soft budgets exceed their limit by design,
  existing rows may already violate it, and it needs a migration. It would also turn a refusal
  into an exception after the provider was already paid.
- **Never buy a second opinion under a hard budget.** Gives up cross-provider evidence that the
  budget can often afford.

## Consequences

- Concurrent jobs on one campaign cannot jointly pass a hard limit, including their fallbacks.
- Budget, ledger and job cost agree after every call billed at its declared price, also when
  the job fails later on.
- A tight cap can leave a stale answer without a second opinion, or a field unfilled. Such a
  field is not cached as known-empty, so a later job with more budget can still buy it.
- More commits per job: one per hold that needs new credits and one per call.
- Jobs running across midnight leave less of a daily budget for the jobs after them.
- No schema change. Soft budgets are still not capped.

## Risks

- **A provider that bills more than it declares.** The credits are gone, so they are recorded
  as spent even past the cap. The part that does not fit is measured by the statement that
  settles the call and reported in `result_summary.budget_overrun_credits`, also when the job
  fails later on. The job buys nothing after that, even if other jobs free up credits. Ledger
  rows keep the declared price per field, so for such a provider they read lower than the
  budget. This is the one way past a hard limit. None of the built-in adapters does it. A bill
  that is no amount at all (negative, infinite or NaN) fails the job instead: it would hand out
  credits.
- **A process killed between a hold and its release** leaves credits in `reserved_credits`, on
  daily and lifetime budgets alike. They shrink the usable limit until someone corrects the
  row: the rollover cannot tell a leaked hold from a running job. Cleaning up automatically
  needs holds that are persisted per job.
- **An interrupted call.** If the process or the transaction dies after the provider answered
  but before the call is settled, its rows roll back together. The records agree with each
  other but miss a charge the provider may have made (see ADR-001).
- **Prices finer than four decimals.** Each ledger row stores its field price rounded to four
  decimals, while job and budget round the total of a call, so such prices can add up to
  differences of 0.0001 per rounding. This was already the case before this decision.

## Revisit conditions

- The first adapter with usage-based billing, where a declared per-field price is no upper
  bound.
- Crash recovery for jobs or holds (persisted holds plus a reaper).
