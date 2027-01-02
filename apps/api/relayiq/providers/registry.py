"""Provider registry: builds adapter instances from DB ProviderConfig rows.

Adapter construction is data-driven so operators can tune simulator knobs (or swap in a
real adapter) without code changes. Circuit-breaker state lives here too.
"""

import os
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from relayiq.logging_setup import get_logger
from relayiq.models import ProviderCapability, ProviderConfig
from relayiq.providers.base import ProviderAdapter
from relayiq.providers.simulators import make_alpha, make_beta
from relayiq.providers.snapshot_adapter import (
    SnapshotConfigError,
    make_snapshot_gleif,
    make_snapshot_sec,
    make_snapshot_wikidata,
)

log = get_logger("providers.registry")

_FACTORIES = {
    "simulator.alpha": make_alpha,
    "simulator.beta": make_beta,
}
# Factories that take the registry row's key (their adapter key must equal it: breakers are keyed on it).
_KEYED_FACTORIES = {
    "snapshot.sec": make_snapshot_sec,
    "snapshot.gleif": make_snapshot_gleif,
    "snapshot.wikidata": make_snapshot_wikidata,
}


class CircuitBreaker:
    """Failure-threshold breaker: opens after `threshold` consecutive retryable failures,
    half-opens after `cooldown_seconds`. Prevents retry storms (threat model §11).

    State is shared across API processes and Celery workers via Redis (one worker's
    failures protect every process). Falls back to in-process state when Redis is
    unavailable — the breaker must never itself become an outage amplifier."""

    def __init__(self, threshold: int = 5, cooldown_seconds: float = 30.0,
                 provider_key: str = "", use_redis: bool = True):
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self.provider_key = provider_key
        self.use_redis = use_redis and bool(provider_key)
        self._failures = 0
        self._opened_at: float | None = None
        self._lock = threading.Lock()

    def _redis(self):
        from relayiq.services.cache import get_redis

        return get_redis()

    @property
    def _fail_key(self) -> str:
        return f"riq:cb:{self.provider_key}:failures"

    @property
    def _open_key(self) -> str:
        return f"riq:cb:{self.provider_key}:opened_at"

    @property
    def _probe_key(self) -> str:
        return f"riq:cb:{self.provider_key}:probe"

    def _local_state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if time.monotonic() - self._opened_at >= self.cooldown_seconds:
                return "half_open"
            return "open"

    @property
    def state(self) -> str:
        if self.use_redis:
            try:
                opened_at = self._redis().get(self._open_key)
                if opened_at is None:
                    return "closed"
                if time.time() - float(opened_at) >= self.cooldown_seconds:
                    return "half_open"
                return "open"
            except Exception:  # noqa: BLE001, S110 — degrade to last-known in-process state
                pass
        return self._local_state()

    def allow(self) -> bool:
        """Closed/half-open allow. In half-open, only ONE probe per cooldown window is
        admitted (a Redis SET NX token) so a still-down provider is not re-flooded (M5).
        On Redis failure the local mirror keeps the last-known open/closed decision (M4)."""
        state = self.state
        if state == "open":
            return False
        if state == "closed":
            return True
        # half_open: admit a single probe per window.
        if self.use_redis:
            try:
                window = int(time.time() // max(1, self.cooldown_seconds))
                token = self._redis().set(
                    f"{self._probe_key}:{window}", "1", nx=True, ex=int(self.cooldown_seconds) + 1
                )
                return bool(token)
            except Exception:  # noqa: BLE001, S110 — degrade to local single-probe gate
                pass
        # Local half-open probe gate: allow once, then re-arm the open window.
        with self._lock:
            if self._opened_at is not None:
                self._opened_at = time.monotonic()  # consume the probe; next call is "open"
            return True

    def record_success(self) -> None:
        # Always clear the local mirror so the Redis-flap fallback is not stale (M4).
        with self._lock:
            self._failures = 0
            self._opened_at = None
        if self.use_redis:
            try:
                self._redis().delete(self._fail_key, self._open_key)
            except Exception:  # noqa: BLE001, S110 — local mirror already cleared
                pass

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            local_tripped = self._failures >= self.threshold
            if local_tripped:
                self._opened_at = time.monotonic()  # mirror keeps last-known open state (M4)
        if self.use_redis:
            try:
                r = self._redis()
                pipe = r.pipeline()
                pipe.incr(self._fail_key)
                pipe.expire(self._fail_key, int(self.cooldown_seconds * 4))
                failures, _ = pipe.execute()
                if int(failures) >= self.threshold:
                    r.set(self._open_key, str(time.time()), ex=int(self.cooldown_seconds * 4))
            except Exception:  # noqa: BLE001, S110 — local mirror already updated
                pass


def _make_breaker(provider_key: str) -> CircuitBreaker:
    # RELAYIQ_SHARED_BREAKER=0 keeps breaker state in-process (hermetic unit tests);
    # the default shares state across processes/workers via Redis.
    shared = os.environ.get("RELAYIQ_SHARED_BREAKER", "1") != "0"
    return CircuitBreaker(provider_key=provider_key, use_redis=shared)


class ProviderRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, ProviderAdapter] = {}
        self._configs: dict[str, ProviderConfig] = {}
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = threading.Lock()

    def load(self, session: Session) -> None:
        rows = session.execute(select(ProviderConfig).where(ProviderConfig.enabled.is_(True))).scalars()
        with self._lock:
            self._adapters.clear()
            self._configs.clear()
            for cfg in rows:
                factory = _FACTORIES.get(cfg.adapter) or _KEYED_FACTORIES.get(cfg.adapter)
                if factory is None:
                    continue
                caps = session.execute(
                    select(ProviderCapability).where(ProviderCapability.provider_id == cfg.id)
                ).scalars().all()
                overrides = dict(cfg.config or {})
                field_costs: dict[str, float] | None = None
                capabilities: dict[str, set[str]] | None = None
                if caps:
                    field_costs = {c.field_name: float(c.cost_credits) for c in caps}
                    capabilities = {}
                    for c in caps:
                        capabilities.setdefault(c.entity_type, set()).add(c.field_name)
                    overrides.setdefault("field_costs", field_costs)
                    overrides.setdefault("capabilities", capabilities)
                try:
                    if cfg.adapter in _KEYED_FACTORIES:
                        # Admin-editable config and registry-owned values travel separately, so config can
                        # never supply capabilities, costs or the key.
                        adapter = _KEYED_FACTORIES[cfg.adapter](
                            dict(cfg.config or {}),
                            provider_key=cfg.key,
                            capabilities=capabilities,
                            field_costs=field_costs,
                        )
                    else:
                        adapter = factory(**overrides)
                except Exception as exc:  # noqa: BLE001 - one bad row must not disable every provider
                    # Key, adapter and error type only; SnapshotConfigError messages are written to carry no
                    # file contents or paths. Other exceptions are not echoed (config may name private files).
                    log.warning(
                        "provider_load_failed",
                        provider=cfg.key,
                        adapter=cfg.adapter,
                        error=type(exc).__name__,
                        reason=str(exc) if isinstance(exc, SnapshotConfigError) else None,
                    )
                    continue
                self._adapters[cfg.key] = adapter
                self._configs[cfg.key] = cfg
                self._breakers.setdefault(cfg.key, _make_breaker(cfg.key))

    def get(self, key: str) -> ProviderAdapter | None:
        with self._lock:
            return self._adapters.get(key)

    def config(self, key: str) -> ProviderConfig | None:
        with self._lock:
            return self._configs.get(key)

    def breaker(self, key: str) -> CircuitBreaker:
        with self._lock:
            return self._breakers.setdefault(key, _make_breaker(key))

    def all(self) -> dict[str, ProviderAdapter]:
        with self._lock:
            return dict(self._adapters)

    def available(self, key: str) -> bool:
        return self.get(key) is not None and self.breaker(key).allow()

    def reachable(self, key: str) -> bool:
        """Like available(), for callers that will not call the provider: it only looks at the
        breaker, so the single half-open probe stays free for a real call."""
        return self.get(key) is not None and self.breaker(key).state != "open"


_registry: ProviderRegistry | None = None
_registry_lock = threading.Lock()


def get_registry(session: Session | None = None, refresh: bool = False) -> ProviderRegistry:
    global _registry
    with _registry_lock:
        if _registry is None:
            _registry = ProviderRegistry()
            refresh = True
    if refresh and session is not None:
        _registry.load(session)
    return _registry


def reset_registry() -> None:
    global _registry
    with _registry_lock:
        _registry = None
