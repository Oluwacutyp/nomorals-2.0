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
import math
import os
import random
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from . import life_sim
from .driver import Wall, mint  # noqa: F401  (mint: driver surface)

_log = get_logger(__name__)
__all__ = ["RunConfig", "Runner", "clean_handle", "get_runner",
           "max_slots_setting"]


# Registration only (slice 33): max_slots_setting() already reads
# this knob at call time; 0 (the default) = no slot ceiling.
register_cap("NM_WEBGAMES_MAX_SLOTS", 0, area="webgames",
             what="most concurrent webgame run slots (0 = unlimited)")


def max_slots_setting() -> int:
    """Configured slot ceiling: ``NM_WEBGAMES_MAX_SLOTS``, 0 = unlimited.

    The old 1–8 clamp was a hard constant; the ceiling is now a setting
    with unlimited as the default, per the no-caps rule.  A value of 0
    means the owner never set a ceiling.  A garbage or negative
    setting raises instead of silently becoming 0 — that laundering
    removed the owner's ceiling without a word (wave 221).
    """
    raw = (os.environ.get("NM_WEBGAMES_MAX_SLOTS") or "").strip()
    if not raw:
        return 0
    if not re.fullmatch(r"\+?\d+", raw):
        raise ValueError(
            "NM_WEBGAMES_MAX_SLOTS must be a whole number >= 0 "
            "(0 = unlimited)")
    return int(raw)


_HANDLE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def clean_handle(value: Any) -> str:
    """A target handle, strictly: one optional ``@``, no spaces,
    slashes or control characters — never ``str()``-laundered."""
    if not isinstance(value, str):
        raise ValueError("target needs a handle")
    handle = value.strip()
    if handle.startswith("@"):
        handle = handle[1:]
    if not handle or not _HANDLE_RE.match(handle):
        raise ValueError("target needs a handle")
    return handle


def _strict_int(name: str, value: Any, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) \
            or value < minimum:
        raise ValueError(f"{name} must be a whole number >= {minimum}")
    return value


def _strict_bool(name: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


def _strict_delay(value: Any) -> tuple[float, float]:
    if isinstance(value, (str, bytes)) \
            or not isinstance(value, (list, tuple)) \
            or len(value) != 2:
        raise ValueError("delay must be a (low, high) pair")
    lo, hi = value
    for part in (lo, hi):
        if isinstance(part, bool) \
                or not isinstance(part, (int, float)) \
                or not math.isfinite(float(part)) or float(part) < 0:
            raise ValueError("delay bounds must be finite numbers >= 0")
    if float(hi) < float(lo):
        raise ValueError("delay high bound must be >= the low bound")
    return (float(lo), float(hi))


@dataclass
class RunConfig:
    target: str = "death4all"
    amount: int = life_sim.GIFT_AMOUNT
    slots: int = 2
    headless: bool = True
    daily_cap: int = 0            # 0 = unlimited
    delay: tuple[float, float] = (2.0, 5.0)
    # None = take NM_WEBGAMES_MAX_SLOTS; an explicit 0 is the
    # owner's "unlimited" and is never overridden by the setting
    # (the falsy-zero laundering wave 221 root-fixed).
    max_slots: int | None = None
    keep_profiles: bool = False   # remove per-account browser profiles

    def __post_init__(self) -> None:
        if self.max_slots is None:
            self.max_slots = max_slots_setting()
        self.max_slots = _strict_int("max_slots", self.max_slots, 0)
        self.target = clean_handle(self.target)
        self.amount = _strict_int("amount", self.amount, 1)
        self.slots = _strict_int("slots", self.slots, 1)
        self.daily_cap = _strict_int("daily_cap", self.daily_cap, 0)
        self.headless = _strict_bool("headless", self.headless)
        self.keep_profiles = _strict_bool(
            "keep_profiles", self.keep_profiles)
        self.delay = _strict_delay(self.delay)

    def slots_allowed(self, wanted: int) -> int:
        """Clamp a requested slot count to the configured ceiling."""
        wanted = _strict_int("slots", wanted, 1)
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
        if not isinstance(raw, dict):
            raise ValueError("webgames config must be an object")
        keys = ("target", "amount", "slots", "headless",
                "daily_cap", "delay", "max_slots", "keep_profiles")
        unknown = sorted(set(raw) - set(keys))
        if unknown:
            raise ValueError(
                f"unknown webgames config keys: {unknown}")
        return cls(**{k: raw[k] for k in keys if k in raw})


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
                 config: RunConfig | None = None) -> None:
        if not isinstance(home, (str, os.PathLike)) \
                or not str(home).strip():
            raise ValueError("webgames home must be a non-blank path")
        if config is not None and not isinstance(config, RunConfig):
            raise ValueError("webgames config must be a RunConfig")
        self.home = Path(os.path.expanduser(os.fspath(home).strip()))
        self.root = self.home / "data" / "webgames"
        # Reads create nothing (wave 221): the old mkdir here made
        # every status read mint data/webgames/ on disk.  The root
        # is created by the first durable write instead.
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
        self.state_corrupt = False
        self.quarantined_name: str | None = None
        self._corrupt_bytes: bytes | None = None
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

    def _check_no_symlink(self) -> None:
        for part in (self.home / "data", self.root,
                     self._state_path, self.root / "accounts.jsonl"):
            if part.is_symlink():
                raise ValueError(
                    "webgames state path is a symlink; refusing "
                    "to follow it")

    def _load_state(self) -> RunConfig | None:
        """Restore config + counters.

        Corrupt state is named (``state_corrupt``), its bytes are
        kept for quarantine-by-name on the next save, and it is
        never silently emptied or overwritten (wave 221).  A
        symlinked state path is refused outright.
        """
        self._check_no_symlink()
        try:
            raw_bytes = self._state_path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            self.state_corrupt = True
            return None
        try:
            raw = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("state must be an object")
            unknown = sorted(set(raw) - {"config", "stats"})
            if unknown:
                raise ValueError(f"unknown state keys: {unknown}")
            stats = raw.get("stats", {})
            if not isinstance(stats, dict):
                raise ValueError("state stats must be an object")
            bad_stats = sorted(set(stats) - {
                "created", "gifted", "failed", "walls", "value",
                "gifted_today", "gifted_day"})
            if bad_stats:
                raise ValueError(f"unknown stat keys: {bad_stats}")
            for key in ("created", "gifted", "failed", "walls",
                        "value", "gifted_today"):
                if key in stats:
                    self._stats[key] = _strict_int(
                        key, stats[key], 0)
            if "gifted_day" in stats:
                day = stats["gifted_day"]
                if not isinstance(day, str):
                    raise ValueError("gifted_day must be a date")
                date.fromisoformat(day)
                self._stats["gifted_day"] = day
            cfg = raw.get("config")
            config = (RunConfig.from_dict(cfg)
                      if cfg is not None else None)
        except (ValueError, UnicodeDecodeError):
            self.state_corrupt = True
            self._corrupt_bytes = raw_bytes
            self._stats.update({
                "created": 0, "gifted": 0, "failed": 0, "walls": 0,
                "value": 0, "gifted_today": 0,
                "gifted_day": date.today().isoformat()})
            _log.warning("webgames state corrupt; named and kept "
                         "for quarantine on the next save")
            return None
        # target_id is deliberately not restored: handles can be
        # re-registered to a different id while we were down.
        self._roll_day_locked()
        return config

    def _quarantine_corrupt_locked(self) -> None:
        if self._corrupt_bytes is None:
            return
        for suffix in ("", "-1", "-2", "-3", "-4", "-5"):
            target = self.root / f"state.json.corrupt{suffix}"
            if target.is_symlink() or target.exists():
                continue
            fd = os.open(target, os.O_WRONLY | os.O_CREAT
                         | os.O_EXCL, 0o600)
            try:
                os.write(fd, self._corrupt_bytes)
                os.fsync(fd)
            finally:
                os.close(fd)
            self.quarantined_name = target.name
            self._corrupt_bytes = None
            self.state_corrupt = False
            return
        raise OSError("webgames corrupt state could not be "
                      "quarantined by name")

    def _persist_state(self) -> None:
        """Atomic config+stats write; raises on failure.

        The old shape swallowed OSError, so configure() claimed a
        durable change that never landed.  Corrupt bytes are
        quarantined by name first, never overwritten silently.
        """
        self._check_no_symlink()
        self.root.mkdir(parents=True, exist_ok=True)
        self._check_no_symlink()
        with self._lock:
            payload = {"config": self.config.to_dict(),
                       "stats": {k: v for k, v in self._stats.items()
                                 if k not in ("target_id",
                                              "gift_reserved")}}
            self._quarantine_corrupt_locked()
        fd, tmp_name = tempfile.mkstemp(
            dir=self.root, prefix=".state.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, indent=1))
                handle.flush()
                os.fsync(handle.fileno())
            tmp.replace(self._state_path)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

    def configure(self, **changes: Any) -> dict[str, Any]:
        """Apply config changes durably (chat/tool/CLI surface).

        Every change validates before anything mutates, and a
        failed persist rolls the whole change back — no partial
        config, no silent laundering of 0/negative/"false"
        (wave 221).  A target change invalidates the resolved
        target id.  Unknown keys raise.
        """
        known = {"target", "amount", "slots", "headless",
                 "daily_cap", "delay", "max_slots", "keep_profiles"}
        unknown = set(changes) - known
        if unknown:
            raise ValueError(
                f"unknown webgames config keys: {sorted(unknown)}")
        clean: dict[str, Any] = {}
        if "target" in changes:
            clean["target"] = clean_handle(changes["target"])
        if "amount" in changes:
            clean["amount"] = _strict_int("amount", changes["amount"], 1)
        if "slots" in changes:
            clean["slots"] = _strict_int("slots", changes["slots"], 1)
        if "daily_cap" in changes:
            clean["daily_cap"] = _strict_int(
                "daily_cap", changes["daily_cap"], 0)
        if "max_slots" in changes:
            clean["max_slots"] = _strict_int(
                "max_slots", changes["max_slots"], 0)
        if "headless" in changes:
            clean["headless"] = _strict_bool(
                "headless", changes["headless"])
        if "keep_profiles" in changes:
            clean["keep_profiles"] = _strict_bool(
                "keep_profiles", changes["keep_profiles"])
        if "delay" in changes:
            clean["delay"] = _strict_delay(changes["delay"])
        with self._lock:
            snapshot = self.config.to_dict()
            old_target_id = self._stats["target_id"]
            ceiling = clean.get("max_slots", self.config.max_slots)
            if "slots" in clean and ceiling:
                clean["slots"] = min(clean["slots"], ceiling)
            if ceiling and self.config.slots > ceiling \
                    and "slots" not in clean:
                clean["slots"] = ceiling
            for key, value in clean.items():
                setattr(self.config, key, value)
            if "target" in clean:
                self._stats["target_id"] = ""
        try:
            self._persist_state()
        except Exception:
            with self._lock:
                for key, value in snapshot.items():
                    if key == "delay":
                        value = tuple(value)
                    setattr(self.config, key, value)
                self._stats["target_id"] = old_target_id
            raise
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
                        from ..tools.proxy_rotation import pool_from_context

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
                gifted = result.get("ok") is True
            finally:
                self._release_gift(gifted=gifted)
            if gifted:
                try:
                    self._persist(account)
                    self._persist_state()
                except Exception:  # noqa: BLE001 - gift already moved
                    _log.warning("webgames gift persist failed",
                                 exc_info=True)
                _record("gift", True)
            else:
                self._bump("failed")
                _record("gift", False,
                        detail=str(result.get("reason", "gift failed")))
        finally:
            if not self.config.keep_profiles:
                profile = (self.root / "profiles"
                           / f"slot-{profile_key}")
                # Never rmtree through a symlink: that deletes
                # the link target's contents, not the profile.
                if not profile.is_symlink():
                    shutil.rmtree(profile, ignore_errors=True)

    def _persist(self, account: life_sim.Account) -> None:
        path = self.root / "accounts.jsonl"
        self._check_no_symlink()
        self.root.mkdir(parents=True, exist_ok=True)
        self._check_no_symlink()
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        with self._lock:
            fd = os.open(path, flags, 0o600)
            try:
                os.write(fd, (json.dumps(account.as_dict())
                              + "\n").encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)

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
        if isinstance(timeout, bool) \
                or not isinstance(timeout, (int, float)) \
                or not math.isfinite(float(timeout)) or timeout < 0:
            raise ValueError("stop timeout must be a finite number >= 0")
        with self._lock:
            self._prune_threads_locked()
            threads = list(self._threads)
            self._stop.set()
            self._threads = []
        if timeout > 0:
            deadline = time.monotonic() + timeout
            for thread in threads:
                thread.join(max(0.0, deadline - time.monotonic()))
        persisted = True
        try:
            self._persist_state()
        except Exception:  # noqa: BLE001 - stopped, but say so
            persisted = False
            _log.warning("webgames stop persist failed",
                         exc_info=True)
        _record("stop", True)
        return {"stopped": True, "slots": len(threads),
                "state_persisted": persisted,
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
                "headless": self.config.headless,
                "keep_profiles": self.config.keep_profiles,
                "delay": list(self.config.delay),
                "state_corrupt": self.state_corrupt,
                "quarantined": self.quarantined_name,
                "generation": self._generation,
                **stats}


_RUNNERS: dict[str, Runner] = {}
_RUNNERS_LOCK = threading.Lock()


def get_runner(home: Path,
               config: RunConfig | None = None) -> Runner:
    """The one runner per resolved home.

    Relative, ``~`` and symlinked spellings of the same home used
    to mint duplicate runners with split counters; the key is
    the resolved path now.  A config for a live runner applies
    through configure() (validated, persisted, rollback) instead
    of silently swapping the object (wave 221).
    """
    if not isinstance(home, (str, os.PathLike)) \
            or not str(home).strip():
        raise ValueError("webgames home must be a non-blank path")
    if config is not None and not isinstance(config, RunConfig):
        raise ValueError("webgames config must be a RunConfig")
    resolved = Path(os.path.expanduser(
        os.fspath(home).strip())).resolve(strict=False)
    key = str(resolved)
    with _RUNNERS_LOCK:
        runner = _RUNNERS.get(key)
        if runner is None:
            runner = Runner(resolved, config)
            _RUNNERS[key] = runner
        elif config is not None \
                and config.to_dict() != runner.config.to_dict():
            runner.configure(**config.to_dict())
        return runner
