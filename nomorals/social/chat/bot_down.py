"""Bot-first sender arbitration: is a Telegram BotFather bot REALLY down?

The rule (user, 2026-12-13): where the Telegram bots and the userbot
both exist in a chat, ONLY the bots reply. The userbot is a fallback
only — it answers only when the bots are genuinely unavailable, not
slow, not busy, not one missed reply — and it stands down again the
moment they recover.

"Really down" is a sustained, multi-signal verdict, not a single
timeout:

* each probe round checks TWO independent signals — the adapter's
  ``liveness()`` (a ``getUpdates`` completed in the last ~2 min) and
  a ``getMe`` round-trip (the Bot API answers for this token at all).
  A round fails only when BOTH signals fail. A slow or busy bot —
  polls completing, claims arriving late — never counts as down.
* DOWN requires ``probes`` (default 2) consecutive failed rounds,
  spaced at least ``probe_interval_s`` (default 30 s) apart. One
  failed round is "suspect", never down.
* ONE successful round flips the verdict back to UP immediately.
  Recovery is instant; there is no cooldown on coming back.

Boot-safe: an adapter whose thread never started and never gave up
yields "unknown" (not down) — the bot may just be starting. An
adapter that exhausted its crash budget (``_gave_up``) counts as a
failed signal: it will never come back on its own.

Every transition is logged loudly and recorded via ``record_failure``,
and :meth:`BotDownDetector.status` reports the per-bot verdict, so the
owner can always see which sender is authoritative and why.

The single-sender selection itself is the pure function
:func:`pick_telegram_targets`, used by the Notifier: given the
resolved owner targets for one publish, collapse each bare-source
Telegram-family group to one sender — ``telegram-bot`` first, then
``telegram-personal``, then the userbot only when no bot target
exists/running or the detector says the bots are really down.
Explicit ``platform:id`` targets pass through untouched (the owner's
deliberate choice), and non-Telegram families (Discord, WhatsApp,
SMS) are untouched — they are different conversations, not the
same chat answered twice.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

from ...core.logging_setup import get_logger
from .failures import record_failure

__all__ = [
    "BotDownDetector",
    "ProbeResult",
    "TELEGRAM_BOT_PLATFORMS",
    "TELEGRAM_BOT_PREFERENCE",
    "TELEGRAM_FAMILY",
    "TELEGRAM_USERBOT_PLATFORM",
    "pick_telegram_targets",
]

_log = get_logger(__name__)

#: The Telegram family, as in group_surface.TELEGRAM_FAMILY.
TELEGRAM_FAMILY = ("telegram", "telegram-bot", "telegram-personal")
#: The BotFather bots — the senders that own a shared chat.
TELEGRAM_BOT_PLATFORMS = ("telegram-bot", "telegram-personal")
#: The userbot: the owner's own account, fallback sender only.
TELEGRAM_USERBOT_PLATFORM = "telegram"
#: Preference order when several Telegram senders could carry a push.
TELEGRAM_BOT_PREFERENCE = ("telegram-bot", "telegram-personal",
                           "telegram")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() not in ("0", "false", "no", "off", "")


def _env_int(name: str, default: int) -> int:
    try:
        return int(str(os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(str(os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def bot_first_enabled() -> bool:
    """The user's rule, as a knob: bots own shared chats (default on)."""
    return _env_bool("NM_TELEGRAM_BOT_FIRST", True)


def userbot_fallback_enabled() -> bool:
    """The userbot may cover when the bots are really down (default on)."""
    return _env_bool("NM_TELEGRAM_USERBOT_FALLBACK", True)


class ProbeResult:
    """One probe round for one bot adapter."""

    def __init__(self, *, bot: str, ok: bool, reason: str,
                 liveness_ok: bool, getme_ok: bool | None,
                 getme_reason: str = "") -> None:
        self.bot = bot
        self.ok = ok
        self.reason = reason
        self.liveness_ok = liveness_ok
        self.getme_ok = getme_ok
        self.getme_reason = getme_reason
        self.at = time.time()

    def as_dict(self) -> dict[str, Any]:
        return {
            "bot": self.bot, "ok": self.ok, "reason": self.reason,
            "liveness_ok": self.liveness_ok,
            "getme_ok": self.getme_ok,
            "getme_reason": self.getme_reason, "at": self.at,
        }


class BotDownDetector:
    """Sustained down verdicts for the Telegram BotFather bots.

    ``adapters`` is a callable returning the live adapter map
    (the gateway's ``self.adapters`` — read fresh every probe so
    hot-started adapters are seen). Only adapters named
    ``telegram-bot`` / ``telegram-personal`` are probed; anything
    else is ignored.
    """

    def __init__(
        self,
        adapters: Callable[[], dict[str, Any]],
        *,
        probes: int | None = None,
        probe_interval_s: float | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._adapters_fn = adapters
        self.probes = max(1, int(
            probes if probes is not None
            else _env_int("NM_TELEGRAM_BOT_DOWN_PROBES", 2)))
        self.probe_interval_s = max(
            0.0, float(
                probe_interval_s if probe_interval_s is not None
                else _env_float(
                    "NM_TELEGRAM_BOT_DOWN_PROBE_INTERVAL_S", 30.0)))
        self._clock = clock
        self._lock = threading.Lock()
        # bot name -> {"verdict": str, "failures": int,
        #   "last_probe_at": float, "since": float, "reason": str,
        #   "last": ProbeResult|None}
        self._state: dict[str, dict[str, Any]] = {}

    # ── probing ──────────────────────────────────────────────────
    def _bot_adapters(self) -> dict[str, Any]:
        try:
            adapters = self._adapters_fn() or {}
        except Exception:  # noqa: BLE001 - a broken map is "no bots"
            return {}
        return {name: ad for name, ad in adapters.items()
                if name in TELEGRAM_BOT_PLATFORMS and ad is not None}

    def probe(self, bot_name: str) -> ProbeResult:
        """Run one probe round for ``bot_name``. Never raises.

        A round fails only when BOTH signals fail. An adapter that
        never started (and never gave up) yields an inconclusive
        round (``ok`` False, ``reason`` "not started") that counts
        toward neither down nor up — the bot may just be starting.
        """
        now = self._clock()
        with self._lock:
            st = self._state.setdefault(bot_name, {
                "verdict": "unknown", "failures": 0,
                "last_probe_at": 0.0, "since": now, "reason": "",
                "last": None})
            if now - float(st.get("last_probe_at") or 0.0) \
                    < self.probe_interval_s and st.get("last") is not None:
                return st["last"]
        adapter = self._bot_adapters().get(bot_name)
        if adapter is None:
            result = ProbeResult(
                bot=bot_name, ok=False, reason="bot not configured",
                liveness_ok=False, getme_ok=None,
                getme_reason="no adapter")
            self._record(bot_name, result, conclusive=False)
            return result
        # Signal A — poll activity. A gave-up adapter counts as
        # failed (it will never come back on its own); a thread
        # that never started is inconclusive, not down.
        liveness_ok = False
        liveness_reason = ""
        try:
            if bool(getattr(adapter, "_gave_up", False)):
                liveness_ok = False
                liveness_reason = "adapter gave up (crash budget exhausted)"
            elif getattr(adapter, "_thread", None) is None \
                    and not float(
                        getattr(adapter, "stats", {}).get(
                            "started_at", 0.0) or 0.0):
                result = ProbeResult(
                    bot=bot_name, ok=False,
                    reason="adapter never started",
                    liveness_ok=False, getme_ok=None,
                    getme_reason="not started")
                self._record(bot_name, result, conclusive=False)
                return result
            else:
                liveness_ok, liveness_reason = adapter.liveness()
        except Exception as exc:  # noqa: BLE001 - a broken probe is a failed signal
            liveness_ok = False
            liveness_reason = f"liveness probe failed: {exc}"
        # Signal B — a getMe round-trip. The adapter's own probe
        # (added by the duplicate-sends fix); adapters without it
        # report getMe as unknown rather than failing the round.
        getme_ok: bool | None = None
        getme_reason = ""
        probe_fn = getattr(adapter, "probe_get_me", None)
        if callable(probe_fn):
            try:
                getme_ok, getme_reason = probe_fn()
            except Exception as exc:  # noqa: BLE001 - probe never raises
                getme_ok = False
                getme_reason = f"getMe probe failed: {exc}"
        if getme_ok is None:
            # No getMe signal: the round rides on liveness alone.
            ok = bool(liveness_ok)
            reason = (liveness_reason if ok
                      else f"liveness failed: {liveness_reason}")
        else:
            ok = bool(liveness_ok or getme_ok)
            if ok:
                reason = ("polls completing" if liveness_ok
                          else f"getMe ok ({getme_reason})")
            else:
                reason = (f"liveness failed ({liveness_reason}); "
                          f"getMe failed ({getme_reason})")
        result = ProbeResult(
            bot=bot_name, ok=ok, reason=reason,
            liveness_ok=bool(liveness_ok), getme_ok=getme_ok,
            getme_reason=getme_reason)
        self._record(bot_name, result, conclusive=True)
        return result

    def _record(self, bot_name: str, result: ProbeResult,
                *, conclusive: bool) -> None:
        now = self._clock()
        with self._lock:
            st = self._state.setdefault(bot_name, {
                "verdict": "unknown", "failures": 0,
                "last_probe_at": 0.0, "since": now, "reason": "",
                "last": None})
            st["last_probe_at"] = now
            st["last"] = result
            if not conclusive:
                return
            old = str(st.get("verdict") or "unknown")
            if result.ok:
                st["failures"] = 0
                if old != "up":
                    st["verdict"] = "up"
                    st["since"] = now
                    st["reason"] = result.reason
                    _log.info("bot-down: %s is UP again (%s)",
                              bot_name, result.reason)
                return
            st["failures"] = int(st.get("failures") or 0) + 1
            if int(st["failures"]) >= self.probes:
                if old != "down":
                    st["verdict"] = "down"
                    st["since"] = now
                    st["reason"] = result.reason
                    _log.warning(
                        "bot-down: %s is DOWN — %s (%d consecutive "
                        "failed probe rounds; the userbot may now "
                        "cover its chats)", bot_name, result.reason,
                        int(st["failures"]))
                    try:
                        record_failure(
                            f"bot_down.{bot_name}",
                            RuntimeError(
                                f"{bot_name} really down: "
                                f"{result.reason}"))
                    except Exception:  # noqa: BLE001 - journaling never breaks probing
                        pass
            elif old not in ("suspect", "down"):
                st["verdict"] = "suspect"
                st["reason"] = result.reason
                _log.info("bot-down: %s suspect (%s) — %d/%d failed "
                          "rounds, not down yet",
                          bot_name, result.reason,
                          int(st["failures"]), self.probes)

    # ── verdicts ─────────────────────────────────────────────────
    def verdict(self, bot_name: str) -> str:
        """Current verdict: "up" | "suspect" | "down" | "unknown".

        Probes lazily (at most once per ``probe_interval_s``) so a
        verdict is never older than one interval. Never raises.
        """
        try:
            self.probe(bot_name)
        except Exception:  # noqa: BLE001 - verdicts never raise
            pass
        with self._lock:
            st = self._state.get(bot_name) or {}
            return str(st.get("verdict") or "unknown")

    def is_down(self, bot_name: str) -> bool:
        """True only when the bot is proven down (sustained verdict)."""
        return self.verdict(bot_name) == "down"

    def has_bots(self) -> bool:
        """True when at least one BotFather bot adapter is
        configured in this gateway's adapter map. False is the
        userbot-alone shape: there is no bot to wait on, so a
        secondary surface's failover cannot be a double. Never
        raises."""
        try:
            return bool(self._bot_adapters())
        except Exception:  # noqa: BLE001 - unknown is "no bots"
            return False

    def bots_down(self) -> bool:
        """True when every configured BotFather bot is proven down.

        False when no bot is configured at all (there is nothing to
        be down — the "no bot" case is decided by the target list,
        not by this verdict) and false while any bot is up, suspect,
        or unknown. Never raises.
        """
        try:
            bots = self._bot_adapters()
            if not bots:
                return False
            return all(self.is_down(name) for name in bots)
        except Exception:  # noqa: BLE001 - unknown is not down
            return False

    def status(self) -> dict[str, Any]:
        """Per-bot verdicts for logs / ``gateway.status()``."""
        out: dict[str, Any] = {}
        try:
            for name in sorted(self._bot_adapters()):
                with self._lock:
                    st = dict(self._state.get(name) or {})
                last = st.get("last")
                out[name] = {
                    "verdict": str(st.get("verdict") or "unknown"),
                    "failures": int(st.get("failures") or 0),
                    "probes_needed": self.probes,
                    "since": float(st.get("since") or 0.0),
                    "reason": str(st.get("reason") or ""),
                    "last_probe_at": float(
                        st.get("last_probe_at") or 0.0),
                    "last": (last.as_dict() if last is not None
                             else None),
                }
        except Exception:  # noqa: BLE001 - status never raises
            pass
        return out


def pick_telegram_targets(
    targets: list[Any],
    *,
    running: set[str] | None = None,
    bots_down: bool = False,
) -> list[Any]:
    """Collapse each bare-source Telegram-family group to ONE sender.

    ``targets`` are :class:`OwnerTarget`-shaped rows (``.platform``,
    ``.chat_id``, ``.source``, ``.note``). For every group of targets
    that came from one bare owner id (``source`` has no ``:``) and
    names the same chat, keep exactly one Telegram sender, in
    preference order ``telegram-bot`` → ``telegram-personal`` →
    ``telegram`` — skipping senders not in ``running`` when a running
    set is given. The userbot (``telegram``) is picked only when no
    bot sender exists or is running in the group, or when
    ``bots_down`` says the bots are really down. Explicit
    ``platform:id`` targets pass through untouched (the owner's
    deliberate choice), and every non-Telegram target passes through
    untouched. Pure function — no I/O, no gateway needed.
    """
    running_set = ({str(r) for r in (running or ())}
                   if running is not None else None)

    def _is_running(plat: str) -> bool:
        return running_set is None or plat in running_set

    def _pref_rank(plat: str) -> int:
        try:
            return TELEGRAM_BOT_PREFERENCE.index(plat)
        except ValueError:
            return len(TELEGRAM_BOT_PREFERENCE)

    # Group bare-source Telegram-family targets by (chat, source):
    # one bare owner id resolving to several Telegram senders is
    # one group; explicit "platform:id" targets are not grouped.
    groups: dict[tuple[str, str], list[Any]] = {}
    order: list[tuple[str, str]] = []
    for target in targets:
        plat = str(getattr(target, "platform", "") or "")
        cid = str(getattr(target, "chat_id", "") or "")
        source = str(getattr(target, "source", "") or "")
        if plat in TELEGRAM_FAMILY and ":" not in source:
            key = (cid, source)
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(target)
    # Preserve the original relative order: each bare group
    # contributes its picked sender at the position of the group's
    # first member; explicit/other targets keep their positions.
    picked_by_group: dict[tuple[str, str], Any] = {}
    for key in order:
        members = groups[key]
        ranked = sorted(members, key=lambda t: _pref_rank(
            str(getattr(t, "platform", "") or "")))
        pick = None
        for candidate in ranked:
            plat = str(getattr(candidate, "platform", "") or "")
            if not _is_running(plat):
                continue
            if plat in TELEGRAM_BOT_PLATFORMS and bots_down:
                # The bots are proven really down — a dead bot
                # cannot carry the push; skip to the userbot.
                continue
            if plat == TELEGRAM_USERBOT_PLATFORM:
                # The userbot carries the group only when no bot
                # sender exists/running in it, or the bots are
                # really down. Otherwise it stands down.
                has_bot = any(
                    str(getattr(m, "platform", "") or "")
                    in TELEGRAM_BOT_PLATFORMS
                    and _is_running(
                        str(getattr(m, "platform", "") or ""))
                    for m in members)
                if has_bot and not bots_down:
                    continue
            pick = candidate
            break
        if pick is None:
            # Nothing running in the group (or only a stood-down
            # userbot): keep the first member so the caller can
            # record the honest "not running" skip for it instead
            # of silently dropping the push.
            pick = members[0]
        picked_by_group[key] = pick
    out: list[Any] = []
    seen_groups: set[tuple[str, str]] = set()
    for target in targets:
        plat = str(getattr(target, "platform", "") or "")
        cid = str(getattr(target, "chat_id", "") or "")
        source = str(getattr(target, "source", "") or "")
        if plat in TELEGRAM_FAMILY and ":" not in source:
            key = (cid, source)
            if key in seen_groups:
                continue
            seen_groups.add(key)
            out.append(picked_by_group[key])
            continue
        out.append(target)
    return out
