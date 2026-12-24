"""Supervisor: N slots, one state machine each, self-healing.

The target handle is the durable setting; config and counters are
persisted atomically under ``<home>/data/webgames/state.json`` so a
restart resumes instead of restarting the counter.  A slot that
fails is recycled; a wall is met by a fresh mint on a fresh profile
and a rotated proxy; a run that loses every slot backs off rather
than spinning.

Lifecycle discipline (the old shape resurrected stopped slots):
each :meth:`Runner.start` mints a fresh stop-event *generation*;
slot threads capture their generation's event, so a stop→start can
never revive the previous generation's threads, and dead threads
are pruned so ``status`` never reports a finished run as running.
Stats mutate only under the lock; the daily cap is claimed
atomically before a gift so parallel slots cannot overshoot it,
and it resets on a new day instead of bricking the runner at the
lifetime count.  Every cycle stage records success AND failure
into department learning under its true label (fail-open;
``NM_WEBGAMES_LEARNING=off`` is the owner override).
"""
from __future__ import annotations

import json
import os
import random
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from . import life_sim
from .driver import Wall, mint  # noqa: F401  (mint: driver surface)

_log = get_logger(__name__)
__all__ = ["RunConfig", "Runner", "get_runner", "max_slots_setting"]


# Registration only (slice 33): max_slots_setting() already reads
# this knob at call time; 0 (the default) = no slot ceiling.
register_cap("NM_WEBGAMES_MAX_SLOTS", 0, area="webgames",
             what="most concurrent webgame run slots (0 = unlimited)")


def max_slots_setting() -> int:
    """Configured slot ceiling: ``NM_WEBGAMES_MAX_SLOTS``, 0 = unlimited.

    The old 1–8 clamp was a hard constant; the ceiling is now a setting
    with unlimited as the default, per the no-caps rule.  A value of 0
    means the owner never set a ceiling.
    """
    try:
        return max(0, int(os.environ.get("NM_WEBGAMES_MAX_SLOTS", "0") or 0))
    except ValueError:
        return 0


@dataclass
class RunConfig:
    target: str = "death4all"
    amount: int = life_sim.GIFT_AMOUNT
    slots: int = 2
    headless: bool = True
    daily_cap: int = 0            # 0 = unlimited
    delay: tuple[float, float] = (2.0, 5.0)
    max_slots: int = 0            # 0 = unlimited (see max_slots_setting)
    keep_profiles: bool = False   # remove per-account browser profiles

    def __post_init__(self) -> None:
        if not self.max_slots:
            self.max_slots = max_slots_setting()
        self.target = str(self.target or "").strip().lstrip("@") \
            or "death4all"
        self.amount = max(1, int(self.amount))
        self.slots = max(1, int(self.slots))
        self.daily_cap = max(0, int(self.daily_cap))
        lo, hi = self.delay
        self.delay = (max(0.0, float(lo)), max(float(lo), float(hi)))

    def slots_allowed(self, wanted: int) -> int:
        """Clamp a requested slot count to the configured ceiling."""
        wanted = max(1, int(wanted))
        if self.max_slots:
            return min(wanted, self.max_slots)
        return wanted

    def to_dict(self) -> dict[str, Any]:
        return {"target": self.target, "amount": self.amount,
                "slots": self.slots, "headless": self.headless,
                "daily_cap": self.daily_cap,
                "delay": list(self.delay), "max_slots": self.max_slots,
                "keep_profiles": self.keep_profiles}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RunConfig":
        known = {k: raw[k] for k in (
            "target", "amount", "slots", "headless", "daily_cap",
            "max_slots", "keep_profiles") if k in raw}
        delay = raw.get("delay")
        if isinstance(delay, (list, tuple)) and len(delay) == 2:
            known["delay"] = (float(delay[0]), float(delay[1]))
        return cls(**known)


def _record(action: str, success: bool, *, detail: str = "",
            status: str | None = None,
            latency_ms: float | None = None) -> None:
    """Department-learning record, fail-open (never breaks a cycle)."""
    if (os.environ.get("NM_WEBGAMES_LEARNING") or "").strip().lower() \
            in ("off", "0", "false", "no"):
        return
    try:
        from ..core.department_learning import record_outcome

        record_outcome("webgames", action, bool(success),
                       detail=detail, latency_ms=latency_ms,
                       status=status)
    except Exception:  # noqa: BLE001 - learning never breaks work
        _log.debug("webgames learning record failed", exc_info=True)


class Runner:
    def __init__(self, home: Path,
                 config: Optional[RunConfig] = None) -> None:
        self.home = Path(home)
        self.root = self.home / "data" / "webgames"
        self.root.mkdir(parents=True, exist_ok=True)
        self.cache = self.root / "save_payload.json"
        self._lock = threading.Lock()
        self._pool_lock = threading.Lock()
        self._target_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._stop.set()  # idle until start() mints a generation
        self._generation = 0
        self._stats: dict[str, Any] = {
            "created": 0, "gifted": 0, "failed": 0, "walls": 0,
            "value": 0, "target_id": "", "gifted_today": 0,
            "gifted_day": date.today().isoformat(),
            "gift_reserved": 0}
        self._pool: Any = None
        persisted = self._load_state()
        if config is not None:
            self.config = config
        elif persisted is not None:
            self.config = persisted
        else:
            self.config = RunConfig()

    # ── persistence ─────────────────────────────────────────────────
    @property
    def _state_path(self) -> Path:
        return self.root / "state.json"

    def _load_state(self) -> Optional[RunConfig]:
        """Restore config + counters; corrupt state is named, not fatal."""
        try:
            raw = json.loads(self._state_path.read_text(
                encoding="utf-8"))
        except FileNotFoundError:
            return None
        except Exception as exc:  # noqa: BLE001 - fresh start, logged
            _log.warning("webgames state unreadable (%s); starting "
                         "fresh", exc)
            return None
        stats = raw.get("stats") or {}
        for key in ("created", "gifted", "failed", "walls", "value",
                    "gifted_today"):
            if isinstance(stats.get(key), int):
                self._stats[key] = stats[key]
        if isinstance(stats.get("gifted_day"), str):
            self._stats["gifted_day"] = stats["gifted_day"]
        # target_id is deliberately not restored: handles can be
        # re-registered to a different id while we were down.
        self._roll_day_locked()
        cfg = raw.get("config")
        return RunConfig.from_dict(cfg) if isinstance(cfg, dict) else None

    def _persist_state(self) -> None:
        """Atomic config+stats write (unique tmp, replace)."""
        with self._lock:
            payload = {"config": self.config.to_dict(),
                       "stats": {k: v for k, v in self._stats.items()
                                 if k not in ("target_id",
                                              "gift_reserved")}}
        tmp = self.root / f".state.{os.getpid()}." \
            f"{threading.get_ident()}.tmp"
        try:
            tmp.write_text(json.dumps(payload, indent=1),
                           encoding="utf-8")
            tmp.replace(self._state_path)
        except OSError as exc:
            _log.warning("webgames state persist failed: %s", exc)
            try:
                tmp.unlink()
            except OSError:
                pass

    def configure(self, **changes: Any) -> dict[str, Any]:
        """Apply config changes durably (chat/tool/CLI surface).

        A target change invalidates the resolved target id.
        Unknown keys raise — a typo must not silently no-op.
        """
        known = {"target", "amount", "slots", "headless",
                 "daily_cap", "delay", "max_slots", "keep_profiles"}
        unknown = set(changes) - known
        if unknown:
            raise ValueError(
                f"unknown webgames config keys: {sorted(unknown)}")
        with self._lock:
            if "target" in changes:
                target = str(changes["target"] or "").strip().lstrip("@")
                if not target:
                    raise ValueError("target handle required")
                changes["target"] = target
                self._stats["target_id"] = ""
            if "amount" in changes:
                changes["amount"] = max(1, int(changes["amount"]))
            if "slots" in changes:
                changes["slots"] = self.config.slots_allowed(
                    int(changes["slots"]))
            if "daily_cap" in changes:
                changes["daily_cap"] = max(0, int(changes["daily_cap"]))
            if "max_slots" in changes:
                changes["max_slots"] = max(0, int(changes["max_slots"]))
                if changes["max_slots"] and \
                        self.config.slots > changes["max_slots"]:
                    self.config.slots = changes["max_slots"]
            for key, value in changes.items():
                setattr(self.config, key, value)
        self._persist_state()
        return self.status()

    # ── stats helpers (lock-held mutation only) ─────────────────────
    def _bump(self, key: str, by: int = 1) -> None:
        with self._lock:
            self._stats[key] = int(self._stats.get(key, 0)) + by

    def _roll_day_locked(self) -> None:
        today = date.today().isoformat()
        if self._stats.get("gifted_day") != today:
            self._stats["gifted_day"] = today
            self._stats["gifted_today"] = 0

    def _cap_reached(self) -> bool:
        with self._lock:
            self._roll_day_locked()
            cap = self.config.daily_cap
            return bool(cap) and (
                int(self._stats["gifted_today"])
                + int(self._stats["gift_reserved"]) >= cap)

    def _claim_gift(self) -> bool:
        """Atomically reserve one daily-cap gift slot."""
        with self._lock:
            self._roll_day_locked()
            cap = self.config.daily_cap
            if cap and int(self._stats["gifted_today"]) \
                    + int(self._stats["gift_reserved"]) >= cap:
                return False
            self._stats["gift_reserved"] = \
                int(self._stats["gift_reserved"]) + 1
            return True

    def _release_gift(self, *, gifted: bool) -> None:
        with self._lock:
            self._stats["gift_reserved"] = max(
                0, int(self._stats["gift_reserved"]) - 1)
            if gifted:
                self._roll_day_locked()
                self._stats["gifted"] = int(self._stats["gifted"]) + 1
                self._stats["gifted_today"] = \
                    int(self._stats["gifted_today"]) + 1
                self._stats["value"] = int(self._stats["value"]) \
                    + self.config.amount

    # ── proxy pool, optional ────────────────────────────────────────
    def _acquire(self) -> str:
        if self._pool is None:
            with self._pool_lock:
                if self._pool is None:
                    try:
                        # The rotation pool lives in
                        # tools.proxy_rotation (the old import named
                        # a module that does not exist, which
                        # silently disabled every proxy).
                        from ..tools.proxy_rotation import \
                            pool_from_context

                        class _Ctx:
                            home = self.home

                        pool = pool_from_context(_Ctx())
                        pool.probe_all()
                        self._pool = pool
                    except Exception:  # noqa: BLE001
                        self._pool = False
        return self._pool.acquire() or "" if self._pool else ""

    def _target_id(self) -> str:
        with self._lock:
            cached = str(self._stats["target_id"] or "")
        if cached:
            return cached
        with self._target_lock:
            with self._lock:
                cached = str(self._stats["target_id"] or "")
            if cached:
                return cached
            for attempt in range(3):
                found = life_sim.resolve_target(
                    self.config.target, proxy=self._acquire())
                if found:
                    with self._lock:
                        # Only cache if the target did not change
                        # while we were resolving.
                        self._stats["target_id"] = found
                    return found
                if attempt < 2:
                    time.sleep(3)
            return ""

    # ── one slot ────────────────────────────────────────────────────
    def _slot(self, index: int, stop: threading.Event) -> None:
        while not stop.is_set():
            if self._cap_reached():
                return
            started = time.perf_counter()
            try:
                self._cycle(index)
                _record("cycle", True,
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
            except Wall as wall:
                self._bump("walls")
                _record("cycle", False, detail=f"wall:{wall.kind}",
                        status="errored",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                _log.info("slot %s hit %s", index, wall.kind)
                stop.wait(5 + random.random() * 10)
            except Exception as exc:  # noqa: BLE001
                self._bump("failed")
                _record("cycle", False,
                        detail=f"{type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(time.perf_counter() - started)
                        * 1000)
                _log.info("slot %s error: %s", index, exc)
                stop.wait(4)
            if stop.is_set():
                return
            stop.wait(random.uniform(*self.config.delay))

    def _cycle(self, index: int) -> None:
        target_id = self._target_id()
        if not target_id:
            raise RuntimeError("target handle not resolvable")
        proxy = self._acquire()
        account = life_sim._random_account()
        # One browser profile per account: register→capture share
        # the session, the next account never inherits cookies or
        # storage fingerprints from the previous one.
        profile_key = f"{index}-{account.username}"
        try:
            life_sim.register(account, root=self.root / "profiles",
                           slot=index, proxy=proxy,
                           headless=self.config.headless,
                           profile_key=profile_key)
            if account.state != "registered":
                self._bump("failed")
                _record("register", False,
                        detail=account.note or account.state)
                return
            self._bump("created")
            _record("register", True)

            payload = life_sim.capture_payload(
                account, root=self.root / "profiles", slot=index,
                cache=self.cache, proxy=proxy,
                headless=self.config.headless,
                profile_key=profile_key)
            if not payload:
                self._bump("failed")
                _record("capture_payload", False,
                        detail="no save payload captured")
                return
            _record("capture_payload", True)
            if not life_sim.qualify(account, payload, proxy=proxy):
                self._bump("failed")
                _record("qualify", False,
                        detail=account.note or "save rejected")
                return
            _record("qualify", True)
            if not self._claim_gift():
                _record("gift", False,
                        detail="daily cap reached", status="denied")
                return
            gifted = False
            try:
                result = life_sim.gift(account, target_id,
                                    self.config.amount, proxy=proxy)
                gifted = bool(result.get("ok"))
            finally:
                self._release_gift(gifted=gifted)
            if gifted:
                self._persist(account)
                self._persist_state()
                _record("gift", True)
            else:
                self._bump("failed")
                _record("gift", False,
                        detail=str(result.get("reason", "gift failed")))
        finally:
            if not self.config.keep_profiles:
                shutil.rmtree(
                    self.root / "profiles" / f"slot-{profile_key}",
                    ignore_errors=True)

    def _persist(self, account: life_sim.Account) -> None:
        path = self.root / "accounts.jsonl"
        with self._lock:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(account.as_dict()) + "\n")

    # ── control ─────────────────────────────────────────────────────
    def _prune_threads_locked(self) -> None:
        self._threads = [t for t in self._threads if t.is_alive()]

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._prune_threads_locked()
            if self._threads:
                return {"already": True, "slots": len(self._threads)}
            self._generation += 1
            stop = threading.Event()
            self._stop = stop
            wanted = self.config.slots_allowed(self.config.slots)
            threads = []
            for i in range(max(1, wanted)):
                thread = threading.Thread(
                    target=self._slot, args=(i, stop), daemon=True,
                    name=f"nm-webgames-slot-{self._generation}-{i}")
                threads.append(thread)
            self._threads = threads
            for thread in threads:
                thread.start()
            return {"started": True, "slots": len(threads),
                    "target": self.config.target,
                    "generation": self._generation}

    def stop(self, timeout: float = 0.0) -> dict[str, Any]:
        """Stop the current generation.  ``timeout`` > 0 joins."""
        with self._lock:
            self._prune_threads_locked()
            threads = list(self._threads)
            self._stop.set()
            self._threads = []
        if timeout > 0:
            deadline = time.monotonic() + timeout
            for thread in threads:
                thread.join(max(0.0, deadline - time.monotonic()))
        self._persist_state()
        _record("stop", True)
        return {"stopped": True, "slots": len(threads),
                "alive": sum(1 for t in threads if t.is_alive())}

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._prune_threads_locked()
            self._roll_day_locked()
            running = len(self._threads)
            stats = {k: v for k, v in self._stats.items()
                     if k != "gift_reserved"}
        return {"running": bool(running), "slots_running": running,
                "target": self.config.target,
                "amount": self.config.amount,
                "slots": self.config.slots,
                "max_slots": self.config.max_slots,
                "daily_cap": self.config.daily_cap,
                "generation": self._generation,
                **stats}


_RUNNERS: dict[str, Runner] = {}
_RUNNERS_LOCK = threading.Lock()


def get_runner(home: Path,
               config: Optional[RunConfig] = None) -> Runner:
    key = str(home)
    with _RUNNERS_LOCK:
        runner = _RUNNERS.get(key)
        if runner is None:
            runner = Runner(home, config)
            _RUNNERS[key] = runner
        elif config is not None:
            runner.config = config
        return runner
