"""Concurrency-safe campaign budgets.

Reservation pattern: reserve() atomically holds credits before provider calls via a single
guarded UPDATE (spent + reserved + X <= limit evaluated in the database, not in Python),
then commit_spend() converts the hold into actual spend and releases the remainder.
JobBudget applies that pattern to every provider call of one job: hold first, settle right
after the call, give back the rest (ADR-014).
Soft budgets never block but flip into a degradation mode past the warning threshold.
"""

import math
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from relayiq.enums import BudgetKind, BudgetPeriod
from relayiq.logging_setup import get_logger
from relayiq.models import Budget
from relayiq.observability.metrics import BUDGET_BLOCKS

log = get_logger("budget")


@dataclass
class BudgetState:
    budget: Budget | None
    allowed: bool
    warning: bool = False
    degradation_mode: str | None = None
    reason: str = ""

    @property
    def remaining(self) -> Decimal:
        if self.budget is None:
            return Decimal("Infinity")
        return (
            Decimal(str(self.budget.limit_credits))
            - Decimal(str(self.budget.spent_credits))
            - Decimal(str(self.budget.reserved_credits))
        )


def get_active_budget(session: Session, tenant_id: str, campaign_id: str | None) -> Budget | None:
    q = select(Budget).where(Budget.tenant_id == tenant_id, Budget.is_active.is_(True))
    if campaign_id:
        q = q.where(Budget.campaign_id == campaign_id)
    else:
        q = q.where(Budget.campaign_id.is_(None))
    return session.execute(q.order_by(Budget.created_at)).scalars().first()


def _rollover_if_needed(session: Session, budget: Budget) -> None:
    """Daily budgets reset spent when the UTC day rolls over. Holds stay: they belong to jobs
    that are still running and will settle against the new day."""
    if budget.period != BudgetPeriod.DAILY.value:
        return
    now = datetime.now(UTC)
    start = budget.period_start
    if start is not None and start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if start is None or now - start >= timedelta(days=1):
        session.execute(
            update(Budget)
            .where(Budget.id == budget.id, Budget.period_start == budget.period_start)
            .values(spent_credits=0, period_start=now.replace(hour=0, minute=0, second=0, microsecond=0))
        )
        session.commit()
        session.refresh(budget)


def _rollover_due(budget: Budget) -> bool:
    """Whether a daily budget is past its day, without resetting it."""
    if budget.period != BudgetPeriod.DAILY.value:
        return False
    start = budget.period_start
    if start is None:
        return True
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return datetime.now(UTC) - start >= timedelta(days=1)


def check(session: Session, budget: Budget | None, amount: float, *,
          apply_rollover: bool = True) -> BudgetState:
    """Non-reserving availability check. With `apply_rollover=False` it writes nothing: when a
    daily reset is due it answers as if the reset had happened (spent back to zero, active holds
    still counted), and leaves the reset itself to the next job."""
    if budget is None:
        return BudgetState(None, allowed=True)
    if apply_rollover:
        _rollover_if_needed(session, budget)
    limit = Decimal(str(budget.limit_credits))
    used = Decimal(str(budget.spent_credits)) + Decimal(str(budget.reserved_credits))
    if not apply_rollover and _rollover_due(budget):
        used = Decimal(str(budget.reserved_credits))  # what _rollover_if_needed() would leave
    would = used + Decimal(str(amount))
    warning = limit > 0 and (would / limit) >= Decimal(str(budget.warning_threshold))
    if would > limit and budget.kind == BudgetKind.HARD.value:
        return BudgetState(budget, allowed=False, warning=True,
                           degradation_mode=budget.degradation_mode, reason="hard budget exceeded")
    if budget.per_record_max is not None and Decimal(str(amount)) > Decimal(str(budget.per_record_max)):
        return BudgetState(budget, allowed=False, warning=warning,
                           degradation_mode=budget.degradation_mode, reason="per-record maximum exceeded")
    return BudgetState(budget, allowed=True, warning=warning,
                       degradation_mode=budget.degradation_mode if warning else None)


def reserve(session: Session, budget: Budget | None, amount: float, *,
            already_authorized: float = 0.0) -> BudgetState:
    """Atomically hold `amount` credits. The guard runs inside one UPDATE statement, so
    concurrent reservations can never jointly exceed a hard limit. `already_authorized` is
    what the same record has already spent or holds, so the per-record maximum covers the
    whole record and not each hold on its own.

    Everything the answer needs is read before the commit. Once credits are held, nothing may
    raise any more, or the caller would never learn that it has something to give back."""
    if budget is None:
        return BudgetState(None, allowed=True)
    _rollover_if_needed(session, budget)
    amt = Decimal(str(round(amount, 4)))
    record_total = amt + Decimal(str(round(already_authorized, 4)))
    if budget.per_record_max is not None and record_total > Decimal(str(budget.per_record_max)):
        BUDGET_BLOCKS.labels(kind="per_record_max").inc()
        return BudgetState(budget, allowed=False, reason="per-record maximum exceeded",
                           degradation_mode=budget.degradation_mode)

    degradation_mode = budget.degradation_mode
    warning_threshold = Decimal(str(budget.warning_threshold))
    stmt = (
        update(Budget)
        .where(Budget.id == budget.id)
        .values(reserved_credits=Budget.reserved_credits + amt)
        .returning(Budget.spent_credits, Budget.reserved_credits, Budget.limit_credits)
    )
    if budget.kind == BudgetKind.HARD.value:
        stmt = stmt.where(
            Budget.spent_credits + Budget.reserved_credits + amt <= Budget.limit_credits
        )
    row = session.execute(stmt).one_or_none()
    session.commit()
    _refresh_after_commit(session, budget)
    if row is None:
        BUDGET_BLOCKS.labels(kind="hard").inc()
        return BudgetState(budget, allowed=False, warning=True, reason="hard budget exceeded",
                           degradation_mode=degradation_mode)
    spent, reserved, limit = (Decimal(str(v)) for v in row)
    warning = limit > 0 and ((spent + reserved) / limit) >= warning_threshold
    return BudgetState(budget, allowed=True, warning=warning,
                       degradation_mode=degradation_mode if warning else None)


def _refresh_after_commit(session: Session, budget: Budget) -> None:
    """Bring the in-memory row up to date. Only a convenience: the outcome is already committed,
    so a failure is logged and the row is left to load again on next use."""
    try:
        session.refresh(budget)
    except Exception:  # noqa: BLE001 - must not hide a committed hold from the caller
        log.warning("budget row not refreshed after commit", exc_info=True)
        with suppress(Exception):
            session.rollback()  # nothing is pending; this expires the row and frees the connection


def commit_spend(session: Session, budget: Budget | None, reserved: float, actual: float) -> None:
    """Convert a hold into actual spend; release the unspent remainder."""
    _commit_spend(session, budget, reserved, actual)


def _commit_spend(session: Session, budget: Budget | None, reserved: float,
                  actual: float) -> tuple[Decimal, Decimal] | None:
    """commit_spend() that also tells what its UPDATE left behind, as (spent, reserved). The
    figures come from the statement itself, so no other session can have changed them yet."""
    if budget is None:
        return None
    res = Decimal(str(round(reserved, 4)))
    act = Decimal(str(round(actual, 4)))
    row = session.execute(
        update(Budget)
        .where(Budget.id == budget.id)
        .values(
            spent_credits=Budget.spent_credits + act,
            # Clamp at zero defensively (double release under crash-retry).
            reserved_credits=case(
                (Budget.reserved_credits < res, Decimal(0)), else_=Budget.reserved_credits - res
            ),
        )
        .returning(Budget.spent_credits, Budget.reserved_credits)
    ).one_or_none()
    session.commit()
    return None if row is None else (Decimal(str(row[0])), Decimal(str(row[1])))


def release(session: Session, budget: Budget | None, reserved: float) -> None:
    commit_spend(session, budget, reserved, 0.0)


def _credits(amount: float) -> Decimal:
    return Decimal(str(round(float(amount), 4)))


class JobBudget:
    """One job's running account against its budget (ADR-014).

    `ensure(x)` holds whatever is missing so that at least `x` unspent credits are held,
    `charge(actual)` turns held credits into spend once a provider call has finished, and
    `release()` gives back the rest. Under a hard budget, spent + reserved therefore only
    grows through the guarded UPDATE in `reserve()` and cannot pass the limit, as long as a
    call never bills more than was held for it. Once one has (`overrun`), the job gets no
    further holds, whatever room other jobs leave.
    """

    def __init__(self, session: Session, budget: Budget | None = None):
        self.session = session
        self.budget = budget
        self.held = Decimal(0)
        self.spent = Decimal(0)
        self.authorized = Decimal(0)  # the most this job was ever allowed to cost
        self.overrun = Decimal(0)     # billed beyond the hold and past a limit

    def bind(self, budget: Budget | None) -> None:
        self.budget = budget

    @property
    def hard(self) -> bool:
        return self.budget is not None and self.budget.kind == BudgetKind.HARD.value

    def ensure(self, amount: float) -> BudgetState:
        """Hold at least `amount` unspent credits. A refusal changes nothing."""
        if self.budget is not None and self.overrun > 0:
            BUDGET_BLOCKS.labels(kind="hard" if self.hard else "per_record_max").inc()
            return BudgetState(self.budget, allowed=False, warning=True, reason="budget overrun recorded",
                               degradation_mode=self.budget.degradation_mode)
        need = _credits(amount) - self.held
        if self.budget is None or need <= 0:
            return BudgetState(self.budget, allowed=True)
        state = reserve(self.session, self.budget, float(need),
                        already_authorized=float(self.spent + self.held))
        if state.allowed:
            self.held += need
            self.authorized = max(self.authorized, self.spent + self.held)
        return state

    def charge(self, actual: float) -> None:
        """Settle one finished call. The budget row is committed together with everything the
        caller has pending (ledger rows, provider request, job cost), in one transaction.

        A bill above the hold means the provider broke its own price list. The credits are
        gone, so they are recorded as spent; whatever does not fit the limits is counted in
        `overrun`. A bill that is no amount at all (negative, infinite, NaN) is an error: it
        would hand out credits or poison the balance."""
        if not (math.isfinite(actual) and actual >= 0):
            raise ValueError(f"provider billed an unusable amount: {actual}")
        act = _credits(actual)
        if self.budget is None:
            self.session.commit()
            self.spent += act
            return
        limit = Decimal(str(self.budget.limit_credits)) if self.hard else None
        record_max = self.budget.per_record_max
        from_hold = min(act, self.held)
        settled = _commit_spend(self.session, self.budget, float(from_hold), float(act))
        self.held -= from_hold
        self.spent += act
        beyond_hold = act - from_hold
        if beyond_hold > 0:
            over = Decimal(0)  # how far the budget or this record is past its limit
            if limit is not None and settled is not None:
                over = max(over, sum(settled) - limit)
            if record_max is not None:
                over = max(over, self.spent + self.held - Decimal(str(record_max)))
            self.overrun += min(beyond_hold, over)
            self.authorized = max(self.authorized, self.spent + self.held - self.overrun)

    def release(self) -> None:
        """Give back whatever is still held. Safe to call more than once."""
        if self.budget is not None and self.held > 0:
            commit_spend(self.session, self.budget, float(self.held), 0.0)
        self.held = Decimal(0)
