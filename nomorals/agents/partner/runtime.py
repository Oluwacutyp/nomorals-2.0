"""PartnerRuntime: the loop that keeps the partner alive."""

from __future__ import annotations

import contextlib
import contextvars
import inspect
import os
import re
import sys
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime
from typing import Any

from ...core.logging_setup import get_logger
from ...core.lanes import work_kind
from ...core.turn_extras import begin_turn as _begin_turn_extras
from ...core.turn_extras import end_turn as _end_turn_extras
from ...llm.brain import brain_for
from ...partner.chat_modes import feature_disabled_reply as _chat_modes_disabled_reply
from ...partner.chat_modes import feature_for_command as _chat_modes_feature_for
from ...partner.chat_modes import game_disabled_reply as _chat_modes_game_disabled_reply
from ...partner.chat_modes import is_feature_disabled as _chat_modes_is_feature_disabled
from ...partner.chat_modes import is_game_disabled as _chat_modes_is_game_disabled
from ...partner.chat_modes import is_games_disabled as _chat_modes_is_games_disabled
from ...partner.chat_modes import is_games_only as _chat_modes_is_games_only
from ...partner.gating import is_owner_chat
from ...partner.presence import Presence, human_typing_seconds
from ...social.chat.base import ChatKind, ChatMessage, ChatRef
from ...social.chat.gateway import ChatGateway
from ...social.chat.typography import apply_stamp, escape_unknown_html_tags
from ...storage.kv import KVStore
from .approvals import _direct_approve, _direct_deny, _key_set
from .brain import PartnerBrain
from .brain_gate import BrainGate, is_personal_platform
from .chat_jobs import (
    LONG_CHAT_VERBS, maybe_async_chat_job, strip_sync_flag)
from .runtime_live import RuntimeLiveMixin
from .runtime_meta import RuntimeMetaMixin
from .runtime_mission import RuntimeMissionMixin
from .runtime_cognition import RuntimeCognitionMixin
from .runtime_build import RuntimeBuildMixin
from .runtime_schedule import RuntimeScheduleMixin
from .runtime_storage import RuntimeStorageMixin
from .runtime_voice import RuntimeVoiceMixin
from .runtime_mocap import RuntimeMocapMixin
from .runtime_smarthome import RuntimeSmarthomeMixin
from .runtime_camwall import RuntimeCamwallMixin
from .runtime_env import RuntimeEnvMixin
from .runtime_robot import RuntimeRobotMixin
from .runtime_hardware_mesh import RuntimeHardwareMeshMixin
from .runtime_memory import RuntimeMemoryMixin
from .runtime_games import RuntimeGamesMixin
from .runtime_provision import RuntimeProvisionMixin
from .runtime_group import RuntimeGroupMixin
from .runtime_expression import RuntimeExpressionMixin
from .runtime_fun import RuntimeFunMixin
from .runtime_system import RuntimeSystemMixin
from .runtime_media import RuntimeMediaMixin, play_claim_var, play_owner_var
from .runtime_intel import RuntimeIntelMixin
from .runtime_search import RuntimeSearchMixin
from .runtime_wisdom import RuntimeWisdomMixin
from .runtime_reach import RuntimeReachMixin
from .runtime_anime import RuntimeAnimeMixin
from .runtime_chatops import RuntimeChatOpsMixin
from .runtime_makers import RuntimeMakersMixin
from .runtime_mock_screens import RuntimeMockScreensMixin
from .runtime_fonts import RuntimeFontsMixin
from .runtime_workflow import RuntimeWorkflowMixin
from .runtime_plan import RuntimePlanMixin
from .runtime_grill import RuntimeGrillMixin
from .failures import failure_count, recent_failures, record_failure
from .reply_guard import (
    deliberation_reason,
    guard_deliberation_parts,
    guard_reply_parts,
    scrub_narration,
)
from .runtime_anime import RuntimeAnimeMixin
from .runtime_build import RuntimeBuildMixin
from .runtime_camwall import RuntimeCamwallMixin
from .runtime_chatops import RuntimeChatOpsMixin
from .runtime_env import RuntimeEnvMixin
from .runtime_expression import RuntimeExpressionMixin
from .runtime_fonts import RuntimeFontsMixin
from .runtime_fun import RuntimeFunMixin
from .runtime_games import RuntimeGamesMixin
from .runtime_grill import RuntimeGrillMixin
from .runtime_group import RuntimeGroupMixin
from .runtime_intel import RuntimeIntelMixin
from .runtime_live import RuntimeLiveMixin
from .runtime_makers import RuntimeMakersMixin
from .runtime_media import RuntimeMediaMixin, play_claim_var, play_owner_var
from .runtime_memory import RuntimeMemoryMixin
from .runtime_meta import RuntimeMetaMixin
from .runtime_mission import RuntimeMissionMixin
from .runtime_mocap import RuntimeMocapMixin
from .runtime_mock_screens import RuntimeMockScreensMixin
from .runtime_plan import RuntimePlanMixin
from .runtime_provision import RuntimeProvisionMixin
from .runtime_reach import RuntimeReachMixin
from .runtime_robot import RuntimeRobotMixin
from .runtime_schedule import RuntimeScheduleMixin
from .runtime_search import RuntimeSearchMixin
from .runtime_smarthome import RuntimeSmarthomeMixin
from .runtime_system import RuntimeSystemMixin
from .runtime_voice import RuntimeVoiceMixin
from .runtime_wisdom import RuntimeWisdomMixin
from .runtime_workflow import RuntimeWorkflowMixin

_log = get_logger(__name__)

#: How long a failed shared-claims open waits before the next
#: attempt (dupfix4 fix 5). A transient first-open failure used
#: to degrade the runtime to its home ledger for its whole life;
#: the open is now retried, bounded, instead.
_SHARED_CLAIMS_RETRY_S = 60.0

#: Floor on the proven-down gate's re-arm step (double-send-still):
#: a deferral held because the bot is not proven down is re-armed
#: to the next detector probe, at least this far out — so a zero
#: probe interval (tests, or a knob set to 0) cannot spin the
#: sweeper thread into a tight probe loop. A timing floor, not a
#: cap on anything user-facing.
_PROBE_REARM_MIN_S = 5.0

#: Living-card tap stamp (Living Chat P2): a card button's
#: callback payload — "cardtap <card_id> <revision> <index>" —
#: resolved against the durable card before anything executes.
_CARD_TAP_RE = re.compile(r"^/cardtap ([0-9A-Za-z_-]+) (\d+) (\d+)$")

#: Draft-review button taps (social/drafts.py): a review card's
#: buttons carry ``draft:<action>:<id>`` callback data, which the
#: adapters re-enter as the text ``/draft:<action>:<id>`` — routed
#: to :func:`...social.drafts.handle_draft_callback`, the same
#: pre-catalog interception shape as cardtap (the payload is a
#: button stamp, not a catalog command).
_DRAFT_CALLBACK_RE = re.compile(
    r"^/draft:(post|schedule|discard|edit|variants):([0-9A-Za-z_-]+)$")

#: /proposals subcommands (show / approve / deny <id>): the
#: catalog spec for "proposals" is (0, None) — parse_control
#: admits the args — but the parse dispatch hands the branch
#: only the tail's FIRST word (the verb), losing the id and
#: deny's free-text reason.  The full tail rides this pre-parse
#: interception instead, like the draft taps above, owner-gated
#: the same way, and routed to PartnerRuntime._proposals_command
#: (the one implementation the branch also uses).
_PROPOSALS_SUB_RE = re.compile(r"^/proposals\s+(.+)$", re.IGNORECASE)
_PROPOSALS_VERBS = frozenset({"show", "inspect", "view",
                              "approve", "deny"})


def _reexec_or_exit() -> None:
    """Re-exec this process, or exit if the re-exec fails.

    Called after `PartnerRuntime.stop()` has already run (database
    closed, gateway stopped): a failed `execv` must never leave a
    half-stopped process serving with a closed database — the exact
    shape behind the 2026-12-04 `core.trust` "database is closed"
    errors repeating every second while the process lived on. Exit
    instead; the supervisor (or the owner) restarts a clean process.

    The exit itself is LOUD, never silent (2026-12-13: a failed
    re-exec once closed the database and stopped the process with
    no logged reason — the terminal just froze). The failure is
    logged at ERROR, recorded on the failure ledger, and the logging
    subsystem is flushed before `_exit`, so the owner can see why
    the process died instead of finding a frozen terminal.
    """
    import logging as _logging
    import os as _os
    import sys as _sys

    try:
        _os.execv(_sys.executable, [_sys.executable, *_sys.argv])
    except BaseException as exc:  # noqa: BLE001 - a failed re-exec exits, always
        try:
            _log.error(
                "restart re-exec failed (%s) — exiting instead of "
                "serving with a closed database. Restart Devon "
                "manually; the database was closed cleanly by stop().",
                exc)
            record_failure("runtime.PartnerRuntime.reexec",
                           RuntimeError(f"re-exec failed: {exc}"))
        except Exception:  # noqa: BLE001 - the exit must not fail on logging
            pass
        try:
            _logging.shutdown()
        except Exception:  # noqa: BLE001 - best-effort flush
            pass
        _os._exit(1)


def _update_recovery_notice(receipt: dict) -> tuple[str, str]:
    """Owner-facing (title, body) for an update crash recovery that acted.

    Only called when the receipt says the recovery DID something
    (``recovered`` is true); a clean boot never reaches this, so the
    text can state plainly what happened and what state Devon is
    running on now.
    """
    action = str(receipt.get("action", ""))
    snap = str(receipt.get("restored_snapshot")
               or receipt.get("snapshot") or "")
    if action == "rolled_back":
        return (
            "interrupted update rolled back at startup",
            "Devon restarted while a self-update was mid-flight — it "
            "died during or after migrations, so at startup I rolled "
            f"it back: restored the pre-update snapshot ({snap}) and "
            "put the code tree back to the pre-update version. You "
            "are running the state from before that update. The "
            "interrupted run is closed out and will not retry on its "
            "own — run /update when you're ready.",
        )
    if action == "rolled_back_state_only":
        return (
            "interrupted update: state restored, code NOT restored",
            "Devon restarted while a self-update was mid-flight. At "
            f"startup I restored the pre-update snapshot ({snap}), "
            "but the code tree could not be put back "
            f"({receipt.get('code_restore_error') or 'unknown error'})"
            " — the code may still be the interrupted update's. "
            "Check the install before relying on it.",
        )
    if action == "rollback_failed":
        return (
            "interrupted update recovery FAILED at startup",
            "Devon restarted while a self-update was mid-flight, and "
            "the startup recovery could not restore the pre-update "
            f"state ({receipt.get('error') or 'unknown error'}). "
            "Devon is booting on the possibly half-updated state — "
            "database and/or code from an update that never finished. "
            "Check the install before trusting it; a manual snapshot "
            "restore may be needed.",
        )
    if action == "pending_restore_applied":
        return (
            "deferred database restore applied at startup",
            "A failed self-update could not restore the database "
            "while Devon was running (the running process holds the "
            "database open), so the restore was deferred. At this "
            f"startup I applied it: the database is back to the "
            f"pre-update snapshot ({snap}). Nothing else is pending "
            "from that update.",
        )
    if action == "pending_restore_failed":
        # The receipt carries the ACTUAL state (which update the
        # deferred restore belongs to, which version is running, and
        # whether that code is the rolled-back version) — state it,
        # never assert a pairing the facts don't support. The static
        # fallback covers receipts from older builds that carry no
        # state note.
        state = str(receipt.get("state_note") or "")
        if state:
            state_line = f"Actual state: {state}. "
        else:
            state_line = ("Devon is booting on the post-update "
                          "database paired with rolled-back code. ")
        return (
            "deferred database restore FAILED at startup",
            "A failed self-update deferred its database restore to "
            "this startup because the database was locked while Devon "
            f"ran, and the restore still could not be applied "
            f"({receipt.get('error') or 'unknown error'}). "
            f"{state_line}"
            "Check the install before trusting it; a manual "
            "snapshot restore may be needed.",
        )
    if action == "pending_restore_discarded":
        # The marker's premise was provably gone (the running code
        # is not the rolled-back version the deferred restore pairs
        # with), so recovery discarded it BEFORE attempting the
        # restore. Information, not a failure: the live database —
        # the correct state — was kept untouched. The receipt's
        # state note carries the facts, as on the failure notice.
        state = str(receipt.get("state_note") or "")
        state_line = f"Actual state: {state}. " if state else ""
        return (
            "stale deferred database restore discarded at startup",
            "A failed self-update left a database restore pending, "
            "but that rollback no longer applies — the code Devon "
            f"is running is not the version it was meant to pair "
            f"with. {state_line}"
            "At this startup I discarded the pending restore "
            "instead of applying it: the live database is kept, "
            "exactly as it is, and nothing is pending from that "
            "update. No action needed.",
        )
    if action == "pending_restore_unfulfillable":
        # The marker's snapshot was deleted after the restore was
        # deferred, so the restore can never be applied and the
        # marker was discarded. The live database was kept — but
        # unlike the premise-gone discard, the rollback's database
        # half is unrecoverable, so no "no action needed": state
        # the pairing the facts support (via the state note) and
        # name the consequence.
        state = str(receipt.get("state_note") or "")
        state_line = f"Actual state: {state}. " if state else ""
        return (
            "deferred database restore can no longer be applied",
            "A failed self-update deferred its database restore to "
            "this startup, but the snapshot it would restore "
            f"({receipt.get('snapshot') or 'unknown'}) no longer "
            "exists — it was deleted after the restore was "
            "deferred. There is nothing left to apply, so at this "
            "startup I discarded the pending restore and kept the "
            f"live database exactly as it is. {state_line}"
            "The rollback that update performed is complete in "
            "code; only its database half is unrecoverable. If the "
            "database misbehaves under the rolled-back code, "
            "restore a snapshot manually.",
        )
    if action == "restart_confirmed":
        return (
            "update restart confirmed — running the new version",
            "Devon restarted into the self-update and this process "
            "is back up on version "
            f"{str(receipt.get('running_sha') or '?')[:12]} — the "
            "version the update landed. The restart is confirmed "
            "by the process that actually came up, not assumed by "
            "the one that went down.",
        )
    if action == "restart_unconfirmed":
        return (
            "update restart NOT confirmed",
            "Devon was restarted for a self-update, but the "
            "version now running is "
            f"{str(receipt.get('running_sha') or 'unreadable')[:12]}, "
            "not the version the update landed "
            f"({str(receipt.get('to_sha') or '?')[:12]}). The new "
            "code may not be running — check the install before "
            "trusting it, and run /update again when ready.",
        )
    if action == "tree_restored":
        return (
            "interrupted update: half-applied pull put back at startup",
            "Devon restarted while a self-update was mid-pull. A "
            "pull writes the new code file by file, so the tree "
            "may have been half-written; at startup I put the "
            "working tree back to exactly its pre-update state "
            "(verified against the status the update recorded "
            "before pulling). The database was never touched — "
            "the update died before migrations — and your local "
            "changes are untouched. Run /update when you're ready.",
        )
    if action == "tree_restore_failed":
        return (
            "interrupted update: code tree could NOT be put back",
            "Devon restarted while a self-update was mid-pull, "
            "and the startup recovery could not restore the "
            f"working tree ({receipt.get('tree_restore') or receipt.get('error') or 'unknown error'}). "
            "The code on disk may be a half-written mix of the "
            "old and new versions — check the install (git status "
            "in the repo) before trusting it.",
        )
    # aborted (and any future close-out action): died before the
    # dangerous steps, so nothing was changed and nothing restored.
    return (
        "interrupted update closed out at startup",
        "A self-update was interrupted by a restart before it "
        "changed anything (it died before migrations), so at "
        "startup I marked it aborted. Nothing was restored and "
        "nothing is pending — no action needed.",
    )


class _VoiceUnavailable(Exception):
    """Voice synthesis degraded (the voice ladder's silent rung served).

    Carries the ladder's honesty clause in ``honesty_note`` so the text
    fallback can tell the chat why the reply is text, not voice.
    """

    def __init__(self, note: str = "") -> None:
        super().__init__(note or "voice synthesis unavailable")
        self.honesty_note = note


class _NeedsBrain(Exception):
    """Escalation signal: a control-command handler needs judgment
    the cheap (deterministic) path cannot supply.

    The command router has two paths — deterministic commands
    answer from the registry/data directly, commands needing
    judgment call the brain — and the cheap path can escalate
    mid-command: a handler raises this, ``_run_control_command``
    stands down WITHOUT sending anything, and the dispatch falls
    through to the brain turn. The brain is a tool commands can
    call, not a gate they pass through. The cheap path is only
    for answers fully determined by data; anything uncertain
    escalates instead of giving a thin answer."""

    def __init__(self, reason: str = "") -> None:
        super().__init__(reason or "needs brain judgment")
        self.reason = reason or "needs brain judgment"

#: Honest denial for a NON-owner asking for a personal control, on
#: any surface. Identity authorizes personal controls (the owner
#: runs them on the public bot and in groups too, 2026-12-22); this
#: text is only ever for strangers, and it names the real reason —
#: the command is the owner's — never a surface refusal.
_PUBLIC_BOT_NOT_AVAILABLE = (
    "that one's just for the owner — public commands and games "
    "work here: /help shows what's on, or just talk to me."
)


def _partner_failures_status(limit: int = 5) -> dict[str, Any]:
    """Ledger snapshot for :meth:`PartnerRuntime.status`.

    Total ever recorded plus the newest entries (site, type, message).
    The ledger's accessors only lock and read, so this never raises.
    """
    return {
        "total": failure_count(),
        "recent": [
            {"site": f.site, "exc_type": f.exc_type,
             "message": f.message}
            for f in recent_failures(limit)
        ],
    }


def _partner_department_status() -> dict[str, Any]:
    """Department-organ snapshot for status; never raises."""
    try:
        from .department import department_status
        return department_status()
    except Exception as exc:  # noqa: BLE001 - status never breaks
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}



_BUTTON_CLAIM_RE = re.compile(
    r"tap (?:a )?(?:button|tool) below|buttons? (?:are|on each screen)"
    r"|tap (?:the )?\S+ to run",
    re.IGNORECASE)


def _claims_buttons(text: str) -> bool:
    """True when reply copy tells the reader to tap buttons."""
    return bool(_BUTTON_CLAIM_RE.search(str(text or "")))


def _strip_button_claims(text: str) -> str:
    """Remove button-claim lines (platform takes no buttons and
    none were authored): the actions stay named in the body copy,
    the false instruction goes."""
    kept = [ln for ln in str(text or "").split("\n")
            if not _BUTTON_CLAIM_RE.search(ln)]
    return "\n".join(kept).strip("\n")


def _pick_owner_key(message: Any) -> str:
    """The operation-slot owner for a message's cards: the stable
    sender id when the adapter provides one, else the display
    sender, else "" (the chat's shared slot).

    WhatsApp reports one human two ways — the phone JID and the
    privacy LID — "in either order, depending on the account's
    addressing migration" (register #29). The raw form is folded
    to the canonical phone form here, so a pick-list offered on
    one form still resolves when the reply arrives on the other;
    without the fold the slot lookup misses with a live pick
    sitting in the cache and the bare-number reply meets silence
    (2026-11-12 /play pick-list). The fold is the same one the
    game identity resolution already applies.
    """
    from ...games.players import canonical_whatsapp_sender_id

    sender_id = str(getattr(message, "sender_id", "") or "")
    sender = str(getattr(message, "sender", "") or "")
    meta = getattr(message, "meta", None)
    alt_id = ""
    if isinstance(meta, dict):
        alt_id = str(meta.get("sender_alt_id") or "").strip()
    return canonical_whatsapp_sender_id(sender_id, alt_id) or sender


def _numbered_button_fallback(runtime: Any, message: Any, text: str,
                              rows: list) -> str:
    """Rewrite a button claim into a numbered action list.

    The authored buttons become ``reply 1 — <label>`` lines; the
    picks are registered on the runtime so the owner's bare-number
    reply runs the same command a tap would have (register #27:
    the fallback must actually execute, not just describe).
    """
    flat = [pair for row in rows for pair in row]
    lines = [ln for ln in str(text or "").split("\n")
             if not _BUTTON_CLAIM_RE.search(ln)]
    body = "\n".join(lines).rstrip("\n")
    picks: list[str] = []
    rendered = []
    for i, (label, data) in enumerate(flat, start=1):
        rendered.append(f"{i} — {label}")
        picks.append(str(data))
    register = getattr(runtime, "_register_button_picks", None)
    if callable(register):
        try:
            register(message.chat.key, picks,
                     owner_key=_pick_owner_key(message))
        except Exception as exc:  # noqa: BLE001 - the list still reads honestly
            _log.debug("button pick registration failed: %s", exc)
    return (body + "\n\nno buttons on this surface — reply with a "
            "number:\n" + "\n".join(rendered))


#: Delivery mark for the #32 no-empty wrapper in handle_control:
#: _send_long bumps this whenever it actually delivers chunks, so a
#: handler that answered by SENDING (the _send_long_checked
#: discipline — "" means delivered; a failed delivery returns its
#: own ⚠️ note instead) is never mistaken for a silent handler and
#: followed by a false "bug on my end" message. A ContextVar, so
#: concurrent dispatches each see only their own deliveries.
_control_deliveries: contextvars.ContextVar[int] = (
    contextvars.ContextVar("nm_control_deliveries", default=0))

#: True-label mark for the living-learning journal: set by the
#: grant gate when a dispatch is DENIED (stranger + personal
#: scope), read by handle_control's wrapper so the denial is
#: recorded as an access-path slice — never as a competence
#: success just because the refusal text is non-empty.
_control_denied: contextvars.ContextVar[bool] = (
    contextvars.ContextVar("nm_control_denied", default=False))

#: Wave19 parity dispatcher recursion guard (pending-input funnel).
_parity_inside: contextvars.ContextVar[bool] = (
    contextvars.ContextVar("nm_parity_inside", default=False))


def _env_float(name: str, default: float) -> float:
    """Env knob as a float; a bad value falls back to the default."""
    try:
        raw = os.environ.get(name, "")
        return float(raw) if str(raw).strip() else default
    except (TypeError, ValueError):
        return default


# ── pump watchdog (hang-fix 2026-12-13) ──────────────────────────────────
#: Seconds a pump may spend on one message (or queued behind a starved
#: pool) before the watchdog declares it stuck, dumps its stack and
#: spawns a replacement pump. Env NM_PUMP_STALL_S; 0 disables the
#: watchdog. Default 600: the tool loop alone may run 300 s, and a
#: legit long turn (media, downloads) runs longer — the threshold is
#: for a pump that never comes back, not a slow one.
PUMP_STALL_S = _env_float("NM_PUMP_STALL_S", 600.0)
#: Watchdog sweep cadence. Env NM_PUMP_WATCHDOG_INTERVAL_S.
PUMP_WATCHDOG_INTERVAL_S = _env_float("NM_PUMP_WATCHDOG_INTERVAL_S", 10.0)


class PartnerRuntime(
    RuntimeLiveMixin,
    RuntimeMetaMixin,
    RuntimeMissionMixin,
    RuntimeCognitionMixin,
    RuntimeBuildMixin,
    RuntimeScheduleMixin,
    RuntimeStorageMixin,
    RuntimeVoiceMixin,
    RuntimeMocapMixin,
    RuntimeSmarthomeMixin,
    RuntimeCamwallMixin,
    RuntimeEnvMixin,
    RuntimeRobotMixin,
    RuntimeHardwareMeshMixin,
    RuntimeMemoryMixin,
    RuntimeGamesMixin,
    RuntimeSystemMixin,
    RuntimeProvisionMixin,
    RuntimeGroupMixin,
    RuntimeExpressionMixin,
    RuntimeFunMixin,
    RuntimeMediaMixin,
    RuntimeIntelMixin,
    RuntimeSearchMixin,
    RuntimeWisdomMixin,
    RuntimeReachMixin,
    RuntimeAnimeMixin,
    RuntimeMakersMixin,
    RuntimeMockScreensMixin,
    RuntimeFontsMixin,
    RuntimeChatOpsMixin,
    RuntimeWorkflowMixin,
    RuntimePlanMixin,
    RuntimeGrillMixin,
):
    """Runs the partner across all configured platforms, at the same time."""

    @staticmethod
    def _control_output_kind(command: Any) -> tuple[str | None,
                                                    dict[str, Any] | None]:
        """The adaptive-buttons output kind a control reply carries,
        derived from the PARSED command that produced it — producer
        data, never a guess from the reply text (buttons completion
        repair, 2026-11-11: the Telegram send path derived keyboards
        without output_kind, so the kind keyboards — a search result's
        deepen/save/re-run row, a game's rematch row, the memory
        system's recall/memories row — were unreachable on ordinary
        command replies).

        Only kinds whose keyboards are real operations on THIS output
        map: ``search`` (payload = the query the caller actually ran),
        ``game`` (payload = the game actually being played — the
        ``/game`` verb's argument, or the direct game command's own
        kind), ``memory`` (the recall/memories commands). Everything
        else returns (None, None) and keeps the existing derivation:
        inventing a kind for an unrelated reply would paste the same
        strip onto everything, which is filler, not buttons.
        """
        if command is None:
            return None, None
        kind = str(getattr(command, "kind", "") or "").strip().lower()
        arg = str(getattr(command, "arg", "") or "").strip()
        tail = str(getattr(command, "tail", "") or "").strip()
        if kind in ("search", "searchdeep"):
            # The handlers read the query from the tail (the arg slot
            # holds at most the first token for free-text kinds).
            query = tail or arg
            return ("search", {"query": query}) if query else (None, None)
        if kind == "game":
            verb = tail or arg
            game = verb.split(None, 1)[0] if verb else ""
            return ("game", {"game": game}) if game else (None, None)
        if kind in ("recall", "memories"):
            return "memory", None
        if kind in ("browser", "takeover"):
            return "browser", None
        try:
            from ...social.chat.control import GAME_COMMANDS
        except Exception:  # noqa: BLE001 - a missing table maps nothing
            GAME_COMMANDS = ()
        if kind in GAME_COMMANDS:
            # A direct game command (/trivia, /digits, …): the kind
            # itself names the game this output belongs to.
            return "game", {"game": kind}
        return None, None

    def __init__(
        self,
        context: Any,
        *,
        gateway: ChatGateway | None = None,
        brain: PartnerBrain | None = None,
        dry_run: bool = False,
        session_bridge: Any = None,
        resource_advisor: Callable[[], Any] | None = None,
        cli_commands: Iterable[str] | None = None,
    ) -> None:
        """Create the runtime.

        ``session_bridge`` is an optional ``os.SessionBridge`` (injected —
        this module is L5 and must not import ``os``/L6). When present it is
        passed to the ChatGateway so every inbound message is attached to
        its OS Session before the brain runs.

        ``resource_advisor`` is an optional factory returning the resource
        manager (``os.resources.default_manager``, injected for the same
        layering reason). When None, the scheduler runs ungated — the
        same fallback as a missing advisor.

        ``cli_commands`` is the optional set of CLI verb names (``nm
        <verb>``, the keys of ``cmdline.dispatch._COMMANDS`` — injected
        for the same layering reason: this module is L5 and must not
        import ``cmdline``/L7). The ``/core audit`` handler classifies
        CLI vs chat commands from it. When None, the audit says the CLI
        side is not wired instead of inventing one (slice 114).
        """
        self.context = context
        self.settings = context.settings
        # Slice 76: warm the brain gate's shared one-time build (the
        # live AST parse of this file) at construction, so the first
        # chat turn never pays it in front of a reply — the cold gate
        # cost a first /tour ack 10.5s under load. Best-effort, like
        # the cognitive-import warm below: a failed warm-up only
        # means the gate builds lazily on first use, as before.
        try:
            from .brain_dispatch import warm_brain_gate

            warm_brain_gate()
        except Exception as exc:  # noqa: BLE001 - warm-up never breaks boot
            record_failure("runtime.PartnerRuntime.warm_brain_gate", exc)
        self.brain = brain or PartnerBrain(context)
        # Register #28: the brain consults the SAME owner-replied
        # ledger the runtime feeds from adapter own-echoes.
        try:
            self.brain._owner_reply_ledger_obj = self._owner_reply_ledger()
        except Exception as exc:  # noqa: BLE001 - the brain forms its own ledger then
            record_failure("runtime.PartnerRuntime.brain_ledger", exc)
        # World model feed (2026-11-10): the plan seam's settlements
        # and failures land as observed facts on the shared world
        # model at its persistent board.  Injection, not coupling:
        # plan_contracts behaves byte-for-byte as before wherever no
        # sink is installed, and the feed itself is fail-open.
        try:
            from ..plan_contracts import install_world_sink
            from ..worldmodel import default_world, plan_event_sink

            install_world_sink(
                plan_event_sink(default_world(context)))
        except Exception as exc:  # noqa: BLE001 - the seam runs unsunk
            record_failure("runtime.PartnerRuntime.world_sink", exc)
        #: Two-tier memory (build-map #36): lazy, opt-in via
        #: memory.two_tier_enabled. None until the first observed exchange.
        self._two_tier: Any = None
        #: Monotonic boot time — drives the console dashboard uptime.
        import time as _time

        self._boot_mono = _time.monotonic()
        # wave 87: the Core Mind — the always-on layer that routes a
        # natural-language goal to the right organ (owner DMs only;
        # commands remain the manual override everywhere).
        from ..coremind import CoreMind

        self.mind = CoreMind(context, runtime=self)
        self.gateway = gateway
        self.dry_run = dry_run
        #: Published on context.extras so the tool loop can reach the
        #: runtime (the run_command bridge, braindispatch F3) — the
        #: same pattern as session_bridge below. The bridge tool reads
        #: it duck-typed (``handle_control``) and never imports this
        #: module, so the tools layer stays below the runtime.
        try:
            context.extras["partner_runtime"] = self
        except Exception as exc:  # noqa: BLE001 - publication never breaks boot
            record_failure("runtime.PartnerRuntime.__init__", exc)
        #: Optional resource-advisor factory (os.resources, L5), injected
        #: to keep layering clean. None means the scheduler runs ungated.
        self._resource_advisor = resource_advisor
        #: Optional CLI verb names (cmdline.dispatch._COMMANDS keys, L7),
        #: injected to keep layering clean (slice 114). None means the
        #: /core audit reports the CLI side as not wired, honestly.
        self._cli_commands = (set(cli_commands)
                              if cli_commands is not None else None)
        #: Optional os.SessionBridge (L6), injected to keep layering clean.
        #: Also published on context.extras so CLI/tools can reach it.
        #: (Restored: the resource_advisor commit accidentally replaced
        #: this assignment instead of adding alongside it, breaking
        #: gateway construction with a bridge + the bridge tests.)
        self._session_bridge = session_bridge
        if session_bridge is not None:
            try:
                context.extras["session_bridge"] = session_bridge
            except Exception as e:
                record_failure("runtime.PartnerRuntime.__init__", e)
        partner_cfg = self.settings.partner

        # Profile-aware: the chat pool follows the runtime tune (phone →
        # 2 parallel chats, desktop → 4). An explicit partner.max_parallel_chats
        # in settings already won inside the tune.  Nobody published
        # context.extras["tune"] in production, so this composition
        # point builds and publishes it — every organ (provider gate,
        # group actors, outbox lanes, context snapshot) sizes from
        # the one envelope.  Capability is invariant; only
        # scheduling widths adapt.
        tune = context.extras.get("tune")
        if tune is None:
            try:
                from ...core.runtune import build_tune

                tune = build_tune(self.settings)
                context.extras["tune"] = tune
            except Exception as exc:  # noqa: BLE001 — tune is sizing
                record_failure("runtime.PartnerRuntime.tune_build", exc)
                tune = None
        self._tune = tune
        if tune is not None:
            for _organ in (getattr(self, "gateway", None),
                           getattr(context, "router", None)):
                _set_tune = getattr(_organ, "set_tune", None)
                if callable(_set_tune):
                    try:
                        _set_tune(tune)
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "runtime.PartnerRuntime.tune_adopt", exc)
        max_chats = partner_cfg.max_parallel_chats if tune is None else tune.max_parallel_chats
        # Wave 20 work-kind: chat pumps are io physics (declared on
        # _pump/_greet_discord_newcomer).  These two pools stay
        # stdlib on purpose for now: a pump is a long-lived
        # per-chat drain loop, and moving it onto the shared farm
        # changes occupancy/watchdog semantics — that migration
        # needs its own live proof, not a declaration drive-by.
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, int(max_chats)),
            thread_name_prefix="partner-chat",
        )
        # Owner-priority lane (2026-11-16, widened wave-9): workers
        # reserved for the owner's own chats. The main pool above caps
        # how many chats run at once, so when every worker is busy
        # answering groups the owner's own command would queue behind
        # them; this pool is the guarantee it never does. It was fixed
        # at 1 ("the owner is one person") — but the owner is one
        # person with MANY surfaces (multiple Telegram groups, multiple
        # WhatsApp groups, DMs, console), so one slow owner turn
        # starved every other owner chat/command behind it: the owner
        # lane itself was a serial queue. Width now comes from the
        # department sizing (profile-aware, floor 2, owner pin
        # NM_PARTNER_OWNER_WORKERS unlimited; a pin of 1 is honoured).
        # Capability never adapts, only scheduling width. Routing is
        # in _is_owner_pump; shutdown is in stop().
        from .department import owner_workers as _owner_workers
        self._owner_pool = ThreadPoolExecutor(
            max_workers=_owner_workers(max_chats),
            thread_name_prefix="partner-owner",
        )
        #: Conversation router (vCPU-spawn round, phase 2): routes chat
        #: turns onto the EXISTING Workspace farm (the in-process
        #: vCPUs that served only /workspace before — the chat path
        #: never used them) with per-(chat, sender) serialisation +
        #: owner-command priority. Built lazily by
        #: :meth:`_conversation_router` on first inbound; None means
        #: "pool path" (flag off or build failed). The old pool path
        #: stays the fallback, always.
        self._router: Any = None
        #: Group lanes (multi-group round): public group/channel turns
        #: ride GroupTurnRuntime — per-group FIFO, parallel across
        #: groups/platforms, dedupe, per-group fairness bound — instead
        #: of the per-(chat, sender) router lanes where one noisy group
        #: takes many farm workers and replies can cross. Built lazily
        #: by :meth:`_group_turn_runtime`; ``NM_GROUP_LANES=0`` disables
        #: and group turns fall back to the router/pool paths.
        self._group_runtime: Any = None
        #: Command lanes (wave-3): deterministic slash commands run
        #: on their own fast department, needs-brain commands on a
        #: fair brain department, owner commands on the reserved
        #: interactive lane in either — never queued behind group
        #: turns, missions, scheduler jobs or brain turns.  Built
        #: lazily by :meth:`_command_lane_dispatcher`, sized from
        #: the RuntimeTune; ``NM_COMMAND_LANES=0`` disables and
        #: commands fall back to the group/router/pool paths.
        self._command_lanes: Any = None
        self._metrics_exporter: Any = None
        self._queues: dict[str, deque[ChatMessage]] = {}
        self._draining: dict[str, bool] = {}
        self._queue_guard = threading.Lock()
        self._stopped = threading.Event()
        #: In-flight chat-pool futures (per-chat pumps + discord greeters).
        #: Drained (bounded) in stop() so the context's Database is never
        #: closed while a worker is mid-write — the "database is closed"
        #: shutdown race seen on the phone gateway.
        self._inflight: set[Future] = set()
        self._inflight_guard = threading.Lock()
        #: Pump watchdog state (hang-fix 2026-12-13). One pump per
        #: chat drains that chat's queue on a pool worker; a pump
        #: stuck on one message holds its worker forever and, with
        #: only 2–4 workers, a few stuck pumps silence the whole
        #: bot. ``_pump_gen`` is the pump generation owning each
        #: chat; ``_pump_state`` is the live pump's liveness record
        #: (generation, submit/start/message timestamps, thread
        #: ident, stuck flag). The watchdog (started in start())
        #: bumps the generation and spawns a replacement pump on a
        #: dedicated daemon thread when a pump stalls; the old pump
        #: exits on its next loop iteration by the generation check.
        self._pump_gen: dict[str, int] = {}
        self._pump_state: dict[str, dict[str, Any]] = {}
        self._pump_threads: set[threading.Thread] = set()
        self._pump_watchdog_thread: threading.Thread | None = None
        self._pump_watchdog_stop = threading.Event()
        self._pump_stall_s = PUMP_STALL_S
        self._pump_watchdog_interval_s = PUMP_WATCHDOG_INTERVAL_S
        #: Last inbound / last fully processed message (epoch s) —
        #: the "where did it hang?" timestamps the system never had.
        self._last_inbound_at: float | None = None
        self._last_processed_at: float | None = None
        self._autonomy: Any = None
        #: The download swarm's shared pool (daemon pump over the
        #: durable queue).  Built in start(), torn down in stop();
        #: None until the first boot.
        self._swarm_pool: Any = None
        #: THE autonomy side-ledger handle (idle clock + pattern /
        #: interest writers). One lazily-opened Database for the whole
        #: process, via autonomy.idle.workspace_db — never a fresh
        #: Database per message (see _autonomy_db for the failure
        #: history that rule comes from).
        self._autonomy_db_handle: Any = None
        self._autonomy_db_guard = threading.Lock()
        #: Monotonic deadline before which a failed ledger open/write
        #: is not retried: one journal entry per outage episode.
        self._autonomy_db_retry_at: float = 0.0
        self._autonomy_db_episode: bool = False
        #: Boot mission-resumption thread (see _start_boot_mission_resume).
        self._boot_resume_thread: Any = None
        self.stats = {"messages": 0, "replies": 0, "errors": 0, "controls": 0}
        #: Guards ``stats``: the counters are bumped from every chat-pool
        #: worker, the delayed-reply threads, and the control path. ``+=``
        #: on a dict value is a read-modify-write and lost increments
        #: otherwise (silent undercounting in /status).
        self._stats_lock = threading.Lock()
        #: Competence gate state (brain_gate): degraded-episode
        #: bookkeeping for personal-surface reply holds.
        self._brain_gate = BrainGate()
        #: Offline fallback host (audit gap R2-42): one shared host for
        #: the process — this runtime's send observations, the email
        #: seam's enqueue, and the reconnect tick all share its queue
        #: file and offline flag.
        from ..offline_host import get_offline_host

        self._offline_host = get_offline_host()
        self._owner_chats = _key_set(partner_cfg.owner_chats)
        # Sender-id allowlist (NM_PARTNER_OWNER_SENDER_IDS): the owner's
        # Telegram user id. The chat-key test above fails when the owner
        # configured a bare id; the sender id is platform-independent,
        # so it also covers the personal bot and userbot DMs where the
        # chat key carries the adapter prefix.
        self._owner_sender_ids = {
            s.strip()
            for s in str(getattr(partner_cfg, "owner_sender_ids", "") or "").split(",")
            if s.strip()
        }
        self._book_busy: set[str] = set()  # slugs with a book pipeline running
        self._apply_persisted_mode()

        if self.gateway is None:
            from ...social.chat import build_adapters
            from ...social.identity import IdentityStore

            adapters, skipped = build_adapters(
                self.settings, on_new_member=self._on_new_discord_member,
                db=getattr(self.context, "db", None))
            if skipped:
                _log.warning("skipped chat adapters: %s", skipped)
            if not adapters:
                from ...social.chat.local import LocalAdapter

                adapters = {"local": LocalAdapter(mood_label_provider=lambda: self.brain.mood.current().label)}
            owner_chats = _key_set(partner_cfg.owner_chats)
            us_chats = _key_set(partner_cfg.us_chats)
            # Inbound-file artifact registration (WS1-P6): the same
            # store construction /artifact uses (context db + blobs
            # beside the db file + the documents body-text
            # extractor), injected into the gateway so every file a
            # chat surface saves also lands in the ArtifactStore.
            # Fail-open: without a store the gateway simply does
            # not register, exactly as before.
            artifact_store = None
            try:
                from pathlib import Path as _ArtPath

                from ...documents import artifact_body_text as _abt
                from ...storage.artifacts import ArtifactStore as _AS
                from ...storage.blob import BlobStore as _BS

                _db = getattr(self.context, "db", None)
                if _db is not None:
                    _db_path = getattr(_db, "path", None)
                    _blob_dir = (_ArtPath(_db_path).parent / "blobs"
                                 if _db_path else _ArtPath("data/blobs"))
                    artifact_store = _AS(_db, _BS(_db, _blob_dir),
                                         text_extractor=_abt)
            except Exception as exc:  # noqa: BLE001 — never blocks boot
                _log.warning("chat gateway: artifact store "
                             f"unavailable: {exc}")
            self.gateway = ChatGateway(
                adapters,
                db=context.db,
                dry_run=dry_run,
                owner_chats=owner_chats,
                owner_sender_ids=self._owner_sender_ids,
                us_chats=us_chats,
                adapter_builder=self._build_adapter,
                session_bridge=self._session_bridge,
                # Bot-first sender arbitration (duplicate-sends
                # fix): the Telegram bots own a shared chat; the
                # userbot covers only when the bots are proven
                # really down. Read from ChatSettings so the owner
                # can flip it; a missing settings tree keeps the
                # gateway's env-knob defaults.
                bot_first=getattr(
                    getattr(self.settings, "chat", None),
                    "telegram_bot_first", None),
                userbot_fallback=getattr(
                    getattr(self.settings, "chat", None),
                    "telegram_userbot_fallback", None),
                bot_down_probes=getattr(
                    getattr(self.settings, "chat", None),
                    "telegram_bot_down_probes", None),
                bot_down_probe_interval_s=getattr(
                    getattr(self.settings, "chat", None),
                    "telegram_bot_down_probe_interval_s", None),
                # Cross-platform identity: inbound senders register in
                # the store and carry a unified person_id downstream.
                identity_store=IdentityStore(),
                artifact_store=artifact_store,
                # WS3-P7: a GoldenSwing desk bundle arriving as a
                # chat file lands its one review draft (recognition
                # rides the bundle contract, in agents/desk_drafts).
                inbound_artifact_hook=self._desk_bundle_hook(),
                # Ordinary chat path gets durable delivery (row first,
                # receipt after) whenever a db exists; without a db the
                # gateway reports durable-requested-unavailable and each
                # send carries delivery_degraded=True (seam A).
                durable_outbox=True,
            )

        # Tools that deliver files into chats (file_send, report_publish)
        # reach the live gateway through the context, not a second wire.
        try:
            self.gateway.memory_settings = getattr(
                getattr(self.context, "settings", None), "memory", None)
        except Exception:  # noqa: BLE001
            pass
        context.extras["gateway"] = self.gateway
        # In-text custom-emoji weaving (F4): the telegram bot
        # adapters consult her custom-emoji registry per send;
        # stamp the provider now the gateway is final.
        try:
            self._wire_custom_emoji_weaving()
        except Exception as exc:  # noqa: BLE001 - never blocks boot
            record_failure("runtime.PartnerRuntime.weave_wire", exc)
        # Unsolicited-send paths that deliver outside a live turn (the
        # Notifier above all) consult the competence gate through the
        # context the same way — one gate instance, the runtime's own.
        context.extras["brain_gate"] = self._get_brain_gate()
        # Brain tools that act through the group's own command
        # methods (group_cleanup) resolve the live runtime through
        # the context the same way — one runtime, no second wire,
        # no import of the runtime from the tool layer.
        context.extras["partner_runtime"] = self
        # Degradation-ladder drain: messages the telegram ladder queued
        # into the KV store while no gateway existed (gateway-less
        # processes) move into this gateway's durable outbox now that a
        # gateway DOES exist — the outbox's own drain delivers them.
        try:
            from ...core.error_system import drain_tg_retry_queue
            from ...storage.kv import KVStore

            drained = drain_tg_retry_queue(
                context, self.gateway, kv_factory=lambda db: KVStore(db))
            if drained:
                _log.info("drained %d ladder-queued message(s) into the "
                          "durable outbox", drained)
        except Exception as exc:  # noqa: BLE001 — drain is best-effort
            _log.debug("tg_retry drain skipped: %s", exc)
        # The spine's social tools (social_send, social_history, …) reach
        # the same live gateway. Bound once here so the brain's hands are
        # live on every platform from boot.
        try:
            from ...tools.social import set_gateway as _bind_social_gateway
            _bind_social_gateway(self.gateway)
            from ...tools.whatsapp import set_gateway as _bind_wa_gateway
            from ...tools.whatsapp import set_pairing_supervisor_factory as _bind_wa_pairing
            _bind_wa_gateway(self.gateway)
            # D5: the brain's account-label tool reaches the pool
            # through this runtime's pairing supervisor.
            _bind_wa_pairing(lambda: self._pairing_supervisor())
        except Exception as e:
            record_failure("runtime.PartnerRuntime.__init__:329", e)

        # Console-only commands (dashboard, status, jobs, …) for the local
        # terminal adapter. Wired here — not just in run_chat_bot.py — so
        # EVERY entrypoint gets a working `dashboard --watch`, not only the
        # one script that remembered to set the hook.
        self._wire_console_commands()

        # Power mode persists across restarts: re-widen on boot if unlocked.
        # Runs AFTER the gateway exists — calling it earlier hit
        # `'NoneType' object has no attribute 'set_rate_limit'` on boots
        # where no gateway was injected.
        self._adopt_power_mode()

    # ── Console commands: `dashboard`, `dashboard --watch`, `status`… ─────
    def _wire_console_commands(self) -> None:
        """Attach the console command handler to the local adapter.

        This is what makes `dashboard --watch` enter the live GodScreen.
        It lives on the runtime (not just run_chat_bot.py) so every
        entrypoint gets it. Best-effort: never breaks boot.
        """
        try:
            from ...console import ConsoleCommands

            local = None
            try:
                local = self.gateway.adapters.get("local")
            except Exception as e:
                record_failure("runtime.PartnerRuntime._wire_console_commands", e)
                local = None
            if local is None:
                return
            # Don't clobber a hook an entrypoint set deliberately (e.g.
            # run_chat_bot.py wires its own richer snapshot with history).
            if getattr(local, "command_hook", None) is not None:
                return
            local.command_hook = ConsoleCommands(self.console_snapshot).handle
        except Exception as e:
            record_failure("runtime.PartnerRuntime._wire_console_commands:367", e)
            _log.debug("console commands unavailable", exc_info=True)

    def console_snapshot(self) -> dict:
        """Live-status snapshot for the console dashboard / GodScreen.

        Same shape as scripts/run_chat_bot.py's provider (all keys
        optional — the renderers degrade gracefully).
        """
        import os
        import time as _time

        snap: dict = {}
        snap["uptime_s"] = _time.monotonic() - getattr(self, "_boot_mono", _time.monotonic())
        # ── adapters ──
        adapters: dict = {}
        try:
            status = self.gateway.status()
            for name, info in status.items():
                if str(name).startswith("_"):
                    continue
                adapters[str(name)] = {
                    "running": bool(info.get("running_in_session", True)),
                    "received": info.get("received", "—"),
                    "sent": info.get("sent", "—"),
                }
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot", e)
        snap["adapters"] = adapters
        # ── traffic ──
        try:
            with self._stats_lock:
                snap["traffic"] = dict(self.stats)
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot:400", e)
            snap["traffic"] = dict(getattr(self, "stats", {}))
        # ── scheduler ──
        try:
            sched = getattr(self, "_scheduler", None)
            jobs = []
            running = False
            if sched is not None:
                running = bool(sched.running())
                for job in sched.list_jobs():
                    jobs.append(
                        {
                            "name": job.get("name") or job.get("id"),
                            "spec": job.get("spec") or job.get("schedule") or "",
                            "enabled": job.get("enabled", True),
                            "routine": bool(job.get("routine")),
                            "next_run": job.get("next_run"),
                        }
                    )
            snap["scheduler"] = {"running": running, "jobs": jobs}
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot:420", e)
            snap["scheduler"] = {}
        # ── games ──
        try:
            row = self.context.db.query_one("SELECT COUNT(*) AS n FROM game_players")
            players = (row or {}).get("n", "—")
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot:426", e)
            players = "—"
        snap["games"] = {"players": players}
        # ── brain (LLM router health) ──
        try:
            router = getattr(getattr(self, "_brain", None), "router", None) or getattr(
                self, "_router", None
            )
            if router is not None and hasattr(router, "stats_snapshot"):
                snap["llm"] = router.stats_snapshot()
            else:
                snap["llm"] = {}
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot:438", e)
            snap["llm"] = {}
        # ── theme ──
        snap["theme"] = os.environ.get("NM_CONSOLE_THEME", "ocean")
        # ── extras ──
        extras: dict = {}
        try:
            extras["autonomy"] = "on" if getattr(self, "_autonomy", None) else "off"
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot:446", e)
        try:
            extras["arena"] = "on" if getattr(self, "_arena", None) else "off"
        except Exception as e:
            record_failure("runtime.PartnerRuntime.console_snapshot:450", e)
        snap["extras"] = extras
        return snap

    def _tuned_autonomy_caps(self) -> tuple[int, int]:
        """Daily proactive-volume caps, scaled by the profile's mission
        aggressiveness. A phone (0.5) gets half the background volume of a
        workstation (1.0). Explicit 0 (unlimited) and non-default configured
        caps are respected as-is — the tune only scales the defaults.
        """
        import math

        partner_cfg = self.settings.partner
        tune = self.context.extras.get("tune")
        scale = float(getattr(tune, "mission_autonomy", 1.0) or 1.0)
        out: list[int] = []
        # Defaults must match core/config.py (10 / 5): the tune only
        # scales when the configured value IS the default, so a stale
        # default here silently treated the real default as a
        # deliberate owner choice and never scaled it.
        for value, default in (
            (partner_cfg.max_proactive_dm_per_day, 10),
            (partner_cfg.max_group_posts_per_day, 5),
        ):
            if value == 0 or value != default or scale >= 1.0:
                out.append(int(value))
            else:
                out.append(max(1, math.ceil(value * scale)))
        return out[0], out[1]

    # ── Discord: say hi first when someone new joins a server ──────────────
    def _on_new_discord_member(self, guild_name: str, member: dict) -> None:
        """Adapter hook (already deduped per person): decide on a first DM.

        Runs on the chat pool — a brain call must not block the adapter.
        """
        if self._stopped.is_set() or self.dry_run:
            return
        try:
            self._track_inflight(
                self._pool.submit(self._greet_discord_newcomer, guild_name, member)
            )
        except RuntimeError:
            _log.debug("discord greeter dropped: pool shut down")

    @work_kind("io")
    def _greet_discord_newcomer(self, guild_name: str, member: dict) -> None:
        from ...social.chat.base import ChatMessage

        adapter = self.gateway.adapters.get("discord")
        if adapter is None:
            return
        try:
            chat: ChatRef | None = adapter.start_dm(str(member.get("id", "")))
        except Exception as exc:  # noqa: BLE001
            _log.debug("discord newcomer DM open failed: %s", exc)
            return
        if chat is None:
            return  # DMs closed or unresolved — nothing to say first
        prompt = (
            f"[a new person just joined your Discord server {guild_name!r}: "
            f"{member.get('name', 'someone')} ({member.get('tag', '')}). "
            "You could say a short, friendly hi so they know who you are — "
            "but only if it feels right; staying quiet is fine too.]"
        )
        message = ChatMessage(chat=chat, incoming=True, text=prompt,
                              sender=str(member.get("name", "")), ts=time.time())
        try:
            outcome = self.brain.handle_message(message)
        except Exception as exc:  # noqa: BLE001
            _log.exception("discord newcomer greeting failed: %s", exc)
            return
        if outcome.parts:
            self._bump("replies")
            # A first-DM greeting is an UNSOLICITED send — Devon
            # speaks first, from a synthetic turn. Its degraded
            # state rides through like any other outcome's, so the
            # competence gate judges it by the same provenance as a
            # live reply (before this, the flag was dropped here and
            # a fallback greeting could go out ungated).
            self._send_reply(message, outcome.parts,
                             degraded=outcome.degraded,
                             degraded_note=outcome.degraded_note)

    # ── inbound fan-in: per-chat FIFO, cross-chat parallel ──────────────────
    def _bump(self, key: str, amount: int = 1) -> None:
        """Thread-safe stats increment (see ``_stats_lock``). A
        partial construction (``__new__`` test doubles that never
        ran ``__init__``) has no lock and no counters — the bump
        is a no-op there, never a crash inside a reply send
        (_send_control_reply bumps "replies" on every control
        reply, and a stats crash must not eat the answer)."""
        stats = getattr(self, "stats", None)
        if stats is None:
            return
        lock = getattr(self, "_stats_lock", None)
        if lock is None:
            stats[key] = stats.get(key, 0) + amount
            return
        with lock:
            stats[key] = stats.get(key, 0) + amount

    def _stats_snapshot(self) -> dict[str, int]:
        """A consistent copy of the counters for status/log lines.
        A partial construction reports the zero counters."""
        stats = getattr(self, "stats", None)
        if stats is None:
            return {"messages": 0, "replies": 0, "errors": 0,
                    "controls": 0}
        lock = getattr(self, "_stats_lock", None)
        if lock is None:
            snapshot = dict(stats)
        else:
            with lock:
                snapshot = dict(stats)
        # The group lanes hold redeliveries at intake, before any
        # runtime counter moves — surface their counters here or
        # the hold is invisible to status/doctor.
        group_runtime = getattr(self, "_group_runtime", None)
        if group_runtime is not None:
            try:
                for key, value in (group_runtime.stats()
                                   .get("stats") or {}).items():
                    snapshot[f"group_{key}"] = int(value)
            except Exception:  # noqa: BLE001 - stats never break status
                pass
        return snapshot

    def _bump_arbitration(self, key: str, amount: int = 1) -> None:
        """Count one double-send arbitration event
        (double-send-still): on this runtime's stats — the surface
        the status card reads — and, best-effort, on the gateway's
        stats, so ``gateway.status()["_stats"]`` carries it next
        to ``_bot_down``. The counters: ``deferral_rearm`` (every
        sweep re-arm — each re-arm IS a wait, so this is the
        deferral-waits count too), ``deferral_failover``,
        ``deferral_honest_failure``, ``control_reply_stood_down``,
        ``preferred_sender_redirect``. Never raises: metrics must
        never eat a turn or a reply."""
        try:
            self._bump(key, amount)
        except Exception:  # noqa: BLE001 - metrics never break a turn
            pass
        try:
            gateway = getattr(self, "gateway", None)
            if gateway is not None:
                bump = getattr(gateway, "_bump", None)
                if callable(bump):
                    bump(key, amount)
        except Exception:  # noqa: BLE001 - metrics never break a turn
            pass

    def _release_db_thread(self) -> None:
        """Drop the calling thread's DB connection (see
        ``Database.release_thread``): one-shot workers (typing keepalive,
        delayed replies, book builds) each open a per-thread sqlite
        connection, and without this every such thread leaks one fd until
        process exit. Long-lived pool threads never call this."""
        from ...storage.db import release_thread_connection

        release_thread_connection(getattr(self.context, "db", None))

    def _is_owner_pump(self, message: ChatMessage) -> bool:
        """True when this message's pump rides the reserved owner pool.

        The owner chat is a DM with the owner, judged by the runtime's
        own operator test (:meth:`_is_operator`) — the gateway's
        ``is_owner`` verdict (including DB-registered owner chats), the
        WhatsApp self-chat stamp, the sender-id allowlist, and the
        configured ``partner.owner_chats`` keys. That keeps one owner
        definition for queueing, gating and command power.

        One deliberate exclusion: groups are never owner pumps, even
        when the owner is the one speaking in them. A pump drains its
        whole chat queue, so a group pump parked on the owner pool
        would let that group's other members ride it — and a busy
        group could park the one owner worker, which is the exact
        failure this lane fixes. The owner's DM is an owner pump on
        every surface, public bot included (identity rule,
        2026-12-22).
        """
        chat = getattr(message, "chat", None)
        if chat is None or str(getattr(chat, "kind", "") or "") != ChatKind.DM:
            return False
        return self._is_operator(message)

    #: Slash commands whose reply is built entirely from the command
    #: registry (no brain turn, no LLM) — answering one is identical
    #: whether it runs on the fast lane or the serial pump, so they
    #: may overtake queued turns from any sender. Verified against
    #: the serial path by test (byte-identical reply).
    _CHEAP_COMMAND_KINDS = frozenset({"help", "ping", "list"})

    def _is_owner_sender(self, message: ChatMessage) -> bool:
        """True when the SENDER is the owner, by identity alone —
        the same proofs as :meth:`_is_operator` (identity authorizes
        on every surface; there is no surface veto to subtract)."""
        meta = getattr(message, "meta", None)
        if isinstance(meta, dict) and meta.get("is_owner") is True:
            return True
        if isinstance(meta, dict) and meta.get("self_chat") is True:
            return True
        if isinstance(meta, dict) and meta.get("owner_command") is True:
            return True
        sender_id = str(getattr(message, "sender_id", "") or "").strip()
        if sender_id and sender_id in getattr(self, "_owner_sender_ids", set()):
            return True
        # Chat-key proof only in a DM: in a group the sender is the
        # identity, never the room.
        chat = getattr(message, "chat", None)
        if str(getattr(chat, "kind", "") or "") not in ("", ChatKind.DM):
            return False
        return is_owner_chat(chat, owner_chats=self._owner_chats)

    def _parsed_command(self, message: ChatMessage) -> Any | None:
        """The parsed control command for a slash message, or None.

        A draft-callback stamp returns the sentinel ``"draft-stamp"``
        (a command, but with no catalog kind). A parse failure is not
        a command."""
        text = (getattr(message, "text", "") or "").strip()
        if not text.startswith("/"):
            return None
        if _DRAFT_CALLBACK_RE.match(text):
            return "draft-stamp"
        try:
            from ...social.chat.control import parse_control
            return parse_control(text)
        except Exception:  # noqa: BLE001 - a parse failure is not a command
            return None

    def _is_command_message(self, message: ChatMessage) -> bool:
        """True when this message parses as a control command (or a
        button stamp, which re-enters as one)."""
        return self._parsed_command(message) is not None

    def _is_cheap_command(self, message: ChatMessage) -> bool:
        """True when this message is a cheap deterministic command
        (``/help``, ``/ping``, ``/list``): its reply is built entirely
        from the command registry with no brain turn, so the answer is
        identical on any lane and it may overtake queued turns."""
        cmd = self._parsed_command(message)
        return cmd is not None and cmd != "draft-stamp" \
            and str(getattr(cmd, "kind", "")) in self._CHEAP_COMMAND_KINDS

    def _is_owner_command(self, message: ChatMessage) -> bool:
        """True when the OWNER issued a slash command, on any surface.
        Owner commands carry priority 10 on the farm so they overtake
        queued non-command work farm-wide."""
        return self._is_owner_sender(message) \
            and self._is_command_message(message)

    def _turn_kind(self, message: ChatMessage) -> str:
        """Turn kind for metrics: \"command\" / \"media\" / \"text\". A
        media message WITH a caption counts as text (the caption is
        the message); only a captionless media message is \"media\"."""
        if self._is_command_message(message):
            return "command"
        if getattr(message, "media", None) \
                and not (getattr(message, "text", "") or "").strip():
            return "media"
        return "text"

    def _router_enabled(self) -> bool:
        """Whether chat turns route via the ConversationRouter.

        Env ``NM_VCPU_ROUTER`` (default on; 0/off/no/false disables).
        Off means the old pool path, byte-for-byte as before.
        """
        return os.environ.get("NM_VCPU_ROUTER", "1").strip().lower() \
            not in {"0", "off", "no", "false"}

    def _conversation_router(self) -> Any | None:
        """The chat-turn router over the EXISTING Workspace farm.

        Lazy + cached + fail-open: any build failure returns None
        and the caller falls back to the pool path. The router's
        callable mode runs turns on the Workspace's own vCPUs
        (``Workspace.submit``) — no new thread machinery for chat;
        the router serialises per (chat, sender) lane and prioritises
        owner commands farm-wide. Per-lane FIFO, the owner lane, and
        the pump watchdog all compose: the pump still drains its own
        queue on the pool path, the watchdog still tracks its
        generation there; on the router path each message is its own
        turn and lane-stall visibility comes from the router status.
        """
        router = getattr(self, "_router", None)
        if router is not None:
            return router
        try:
            ws = getattr(self.context, "workspace", None)
            if ws is None:
                from ...workspace import Workspace

                ws = Workspace(self.context)
                try:
                    setattr(self.context, "workspace", ws)
                except Exception:  # noqa: BLE001 - cache is best-effort
                    pass
            from ...workspace.spawn import ConversationRouter

            owner_keys: set[str] = set()
            try:
                owner_keys = set(_key_set(
                    self.settings.partner.owner_chats))
            except Exception:  # noqa: BLE001 - owner lane degrades to per-turn flag
                pass
            router = ConversationRouter(workspace=ws,
                                        owner_chat_keys=owner_keys)
            self._router = router
            _log.info("chat turns route via ConversationRouter over "
                      "the Workspace farm (%d vcpus)",
                      len(ws.vcpus()))
            return router
        except Exception as exc:  # noqa: BLE001 - router is optional
            record_failure("runtime.PartnerRuntime.router_build", exc)
            return None

    def _group_turn_runtime(self) -> Any | None:
        """Lazy GroupTurnRuntime for public group/channel turns.

        ``NM_GROUP_LANES`` (default on; 0/off/no/false disables).
        Fail-open: any build failure returns None and the caller
        falls back to the router/pool paths."""
        if os.environ.get("NM_GROUP_LANES", "1").strip().lower() \
                in {"0", "off", "no", "false"}:
            return None
        runtime = getattr(self, "_group_runtime", None)
        if runtime is not None:
            return runtime
        try:
            from .group_runtime import GroupTurnRuntime

            inbox_path = None
            home = getattr(getattr(self, "settings", None), "home", None)
            if home:
                inbox_path = str(home) + "/group_inbox.sqlite3"
            _tune = getattr(self, "_tune", None)
            if _tune is None:
                _ctx = getattr(self, "context", None)
                _tune = (getattr(_ctx, "extras", None) or {}).get(
                    "tune")
            runtime = GroupTurnRuntime(inbox_path=inbox_path,
                                       tune=_tune)
            self._group_runtime = runtime
            # Crash recovery: replay durable pending group events.
            try:
                replayed = runtime.replay_pending(self._process)
                if replayed:
                    _log.info("group lanes replayed %d pending turns",
                              replayed)
            except Exception as exc:  # noqa: BLE001 - replay is best-effort
                record_failure(
                    "runtime.PartnerRuntime.group_lanes_replay", exc)
            return runtime
        except Exception as exc:  # noqa: BLE001 - lanes are optional
            record_failure("runtime.PartnerRuntime.group_lanes_build", exc)
            return None

    def _command_lane_dispatcher(self) -> Any | None:
        """Lazy CommandLaneDispatcher, profile-sized, fail-open.

        ``NM_COMMAND_LANES`` (default on; 0/off/no/false disables).
        Sizing comes from the RuntimeTune (context extras when the
        boot path stashed one, else ``build_tune(settings)``) —
        width only; the command surface is identical on every
        profile.  Any build failure returns None and intake falls
        back to the group/router/pool paths unchanged.
        """
        if os.environ.get("NM_COMMAND_LANES", "1").strip().lower() \
                in {"0", "off", "no", "false"}:
            return None
        dispatcher = getattr(self, "_command_lanes", None)
        if dispatcher is not None:
            return dispatcher
        try:
            from .command_lanes import CommandLaneDispatcher
            tune = None
            extras = getattr(self.context, "extras", None)
            if isinstance(extras, dict):
                tune = extras.get("tune") or extras.get("runtime_tune")
            dispatcher = CommandLaneDispatcher(
                settings=self.settings, tune=tune)
            self._command_lanes = dispatcher
            _log.info("command lanes up: %s",
                      dispatcher.sizing.to_dict())
            return dispatcher
        except Exception as exc:  # noqa: BLE001 - lanes are optional
            record_failure(
                "runtime.PartnerRuntime.command_lanes_build", exc)
            return None

    def _submit_command_lane(self, message: ChatMessage) -> bool:
        """Route a slash command onto the command lanes.

        True when the command was taken.  The whole ``_process``
        turn runs on the lane, so every gate inside it (stale,
        games-only, brain gate, digest pass) behaves exactly as
        before — only the queue changes: deterministic commands
        never wait behind group/brain/mission backlog, brain
        commands get their fair department, owner commands ride
        the reserve.  Per-conversation keying preserves
        command-vs-command order.  Stale-replay commands stay on
        the backlog paths (they must not jump live work).
        """
        cmd = self._parsed_command(message)
        if cmd is None:
            return False
        if bool((getattr(message, "meta", None) or {})
                .get("stale_replay")):
            return False
        dispatcher = self._command_lane_dispatcher()
        if dispatcher is None:
            return False
        kind = "" if cmd == "draft-stamp" else str(
            getattr(cmd, "kind", "") or "")
        try:
            fut = dispatcher.submit(
                self._process, message, kind=kind,
                owner=self._is_owner_sender(message),
                chat_key=message.chat.key,
                registry=getattr(self.context, "tools", None))
        except Exception as exc:  # noqa: BLE001 - fall back to old paths
            record_failure(
                "runtime.PartnerRuntime.command_lanes_submit", exc)
            return False
        self._track_inflight(fut)
        return True

    def _group_slow_ack(self, message: ChatMessage,
                        reason: str) -> None:
        """Fast ack for an offloaded heavy group turn, sent in
        actor order before the background work starts; the handler's
        own reply is the completion post.  Command-shaped work gets
        a words ack; natural-language heavy turns get a typing
        indicator (no noise).  Never raises."""
        try:
            message.meta["slow_offloaded"] = True
            message.meta["slow_reason"] = reason
        except Exception:  # noqa: BLE001
            pass
        try:
            gateway = getattr(self, "gateway", None)
            if gateway is None:
                return
            if reason.startswith("command:") or \
                    reason.startswith("meta:") or \
                    reason.startswith("kind:"):
                gateway.send(
                    message.chat.platform, message.chat,
                    "Working on it — I'll post here when it's done.",
                    reply_to=str(getattr(message, "message_id", "")
                                 or ""),
                    system=True)
            else:
                gateway.typing(message.chat.platform, message.chat)
        except Exception as exc:  # noqa: BLE001 — ack never blocks work
            record_failure("runtime.PartnerRuntime.group_slow_ack", exc)

    def _group_slow_error(self, message: ChatMessage,
                          exc: BaseException) -> None:
        """An offloaded heavy turn failed in the background: the
        group hears about it instead of silence.  Never raises."""
        record_failure("runtime.PartnerRuntime.group_slow_error", exc)
        try:
            gateway = getattr(self, "gateway", None)
            if gateway is not None:
                gateway.send(
                    message.chat.platform, message.chat,
                    "That ran into a problem in the background — "
                    "ask me again and I'll retry it.",
                    reply_to=str(getattr(message, "message_id", "")
                                 or ""),
                    system=True)
        except Exception as send_exc:  # noqa: BLE001
            record_failure(
                "runtime.PartnerRuntime.group_slow_error_send",
                send_exc)

    def on_message(self, message: ChatMessage) -> None:
        # /ping stage stamp: the moment the runtime took this message
        # in (receipt). The platform's own timestamp on the message is
        # the arrival stage; _process stamps the processing stage.
        try:
            message.meta["received_at"] = time.time()
        except Exception as e:  # noqa: BLE001 - a stamp must never break intake
            record_failure("runtime.PartnerRuntime.on_message:stamp", e)
        # Visual idle trigger (scout 17, A9): an owner DM is user
        # activity — stamp it so the breakpoint detector can fire at
        # the next natural pause. Groups never stamp (the detector is
        # about the owner's own pauses, not group traffic). Best
        # effort; a stamp must never break intake.
        try:
            if self._is_owner_pump(message):
                from ...visuals.idle import get_idle_trigger

                settings = getattr(self.context, "settings", None)
                home = (getattr(settings, "home", None)
                        if settings is not None else None)
                get_idle_trigger(home).note_activity()
        except Exception:  # noqa: BLE001 - stamping never breaks intake
            pass
        key = message.chat.key
        self._last_inbound_at = time.time()
        # Understand step: record this message in the store NOW, in
        # arrival order, with its original timestamp — before the
        # reply turn is queued. (See _record_inbound.)
        self._record_inbound(message)
        # Command lanes (wave-3): a slash command never queues
        # behind a group turn, a brain turn, a mission or a
        # scheduler job.  Deterministic commands run on the fast
        # department, needs-brain commands on the fair brain
        # department, owner commands on the reserved lane — in
        # groups and DMs alike.  Non-commands keep the paths below.
        if self._submit_command_lane(message):
            return
        # Multi-group round: group/channel turns ride the group lanes
        # — per-group FIFO (replies never cross inside a room),
        # parallel across groups and platforms, platform-redelivery
        # dedupe, per-group fairness bound. DMs keep the router/pool
        # paths (owner reserve lives there and in the lanes' owner
        # lane). A lanes failure falls through to those paths; a
        # backpressure rejection is honest and final for this turn
        # (the message is already recorded above — understood, not
        # answered, never silently queued forever).
        _chat_kind = str(getattr(message.chat, "kind", "") or "")
        if _chat_kind in (ChatKind.GROUP, ChatKind.CHANNEL):
            _group_runtime = self._group_turn_runtime()
            if _group_runtime is not None:
                try:
                    from .group_runtime import GroupBackpressure

                    try:
                        _fut = _group_runtime.submit(
                            message, self._process,
                            owner_command=self._is_owner_command(message),
                            stale=bool((getattr(message, "meta", None)
                                        or {}).get("stale_replay")),
                            # slow=None: auto-classify heavy turns
                            # (mission/research/tool/long) and
                            # offload with an in-order ack; the
                            # owner forces inline via meta.
                            force_inline=bool(
                                (getattr(message, "meta", None)
                                 or {}).get("force_inline")),
                            ack=self._group_slow_ack,
                            on_slow_error=lambda exc, m=message:
                                self._group_slow_error(m, exc))
                    except GroupBackpressure as exc:
                        _log.warning("group lanes backpressure: %s", exc)
                        return
                    self._track_inflight(_fut)
                    return
                except Exception as exc:  # noqa: BLE001 - fall back
                    record_failure(
                        "runtime.PartnerRuntime.group_lanes_submit", exc)
        # vCPU-spawn round, phase 2 (revised — concurrency fix): when
        # the router is enabled, EACH message is its own router turn,
        # serialised per (chat, sender) lane — different chats and
        # different users in one group run in parallel; the same
        # sender in one chat stays ordered. The turn carries the
        # message's own kind + owner-command priority, so an owner
        # command overtakes queued non-command work farm-wide instead
        # of waiting behind a whole chat's pump drain. The serial
        # pump below is the fallback when the router is off or its
        # submit fails — and the whole behaviour when the router is
        # disabled (byte-for-byte the old path). A router submit that
        # fails after enqueueing is covered by the idempotency scope
        # in _process, which replays recorded results instead of
        # re-applying effects.
        if self._router_enabled():
            try:
                router = self._conversation_router()
                if router is not None:
                    # Honest backpressure (defect (d)): when the
                    # router queue is past the knobbed depth, slow
                    # INTAKE (this thread waits briefly) instead of
                    # dropping anything. 0 = unlimited/off (default).
                    self._intake_backpressure(router)
                    # Reply generation, live-first: a stale backlog
                    # turn rides priority 0, a live turn 1, an owner
                    # command 10. Backlog is still fully handled —
                    # understood + stored above — only its reply
                    # generation yields to live work.
                    stale = bool(
                        (getattr(message, "meta", None) or {}).get(
                            "stale_replay"))
                    priority = 10 if self._is_owner_command(message) \
                        else (0 if stale else 1)
                    fut = router.submit_turn(
                        key, self._process, message,
                        sender=str(getattr(message, "sender_id", "") or ""),
                        command=self._is_command_message(message),
                        cheap=self._is_cheap_command(message),
                        kind=self._turn_kind(message),
                        owner=self._is_owner_pump(message),
                        coalesce=self._turn_kind(message) in ("text", "media"),
                        priority=priority)
                    self._track_inflight(fut)
                    return
            except Exception as exc:  # noqa: BLE001 - fall back to the pump
                record_failure("runtime.PartnerRuntime.router_submit", exc)
        with self._queue_guard:
            queue = self._queues.setdefault(key, deque())
            queue.append(message)
            draining = self._draining.get(key, False)
            self._draining[key] = True
        if draining:
            return  # a pump is already working this chat; it will pick the message up
        # New pump for this chat: advance the generation (the watchdog
        # and the pump itself use it to tell a live pump from a
        # superseded one) and record its liveness state. A message
        # arriving while a pump drains must NOT touch either — the
        # running pump owns them.
        with self._queue_guard:
            gen = self._pump_gen.get(key, 0) + 1
            self._pump_gen[key] = gen
            self._pump_state[key] = {
                "gen": gen,
                "submitted_at": time.time(),
                "started_at": None,
                "msg_started_at": None,
                "msg_id": None,
                "thread_ident": None,
                "stuck": False,
                "via": "pool",
            }
        # Owner chats ride the reserved owner pool (see _is_owner_pump);
        # everything else rides the main pool. One _pump, one queue per
        # chat either way — per-chat FIFO is unchanged on this path.
        # The pump watchdog tracks the pump the same way as before.
        pool = self._owner_pool if self._is_owner_pump(message) else self._pool
        try:
            self._track_inflight(pool.submit(self._pump, key, gen))
        except RuntimeError:
            # The pool is shut down (runtime stopping): reset the flag or
            # the queued message is orphaned — no pump will ever pick it up.
            _log.warning("on_message: pool shut down, dropping inbound for %s", key)
            with self._queue_guard:
                self._draining[key] = False
                if self._pump_state.get(key, {}).get("gen") == gen:
                    self._pump_state.pop(key, None)

    def _track_inflight(self, fut: Future) -> None:
        """Remember a chat-pool future so stop() can drain it."""
        with self._inflight_guard:
            self._inflight.add(fut)
        fut.add_done_callback(self._untrack_inflight)

    def _untrack_inflight(self, fut: Future) -> None:
        with self._inflight_guard:
            self._inflight.discard(fut)

    def _drain_chat_pool(self, timeout: float = 30.0) -> None:
        """Bounded wait for in-flight chat handlers before teardown.

        stop() runs while the AgentContext (and its Database) is still
        alive; the context closes right after. A pump mid-reply holds no
        lock the closer needs, but it *writes* — closing the DB first
        turns its persist tail into StorageError("database is closed").
        The timeout covers one interactive reply budget (25s); stragglers
        past it are left to the brain's shutdown-tolerant persist tail.
        """
        with self._inflight_guard:
            pending = [f for f in self._inflight if not f.done()]
        if not pending:
            return
        _log.info("draining %d in-flight chat handler(s) (%.0fs max)",
                  len(pending), timeout)
        _done, not_done = wait(pending, timeout=timeout)
        if not_done:
            _log.warning("%d chat handler(s) still running after %.0fs drain; "
                         "continuing shutdown", len(not_done), timeout)
        # Dedicated watchdog replacement pumps are daemon threads, not
        # pool futures: give them a short bounded join too, so a
        # replacement pump mid-reply is not cut off by the DB close.
        with self._queue_guard:
            dedicated = [t for t in self._pump_threads if t.is_alive()]
        for thread in dedicated:
            thread.join(timeout=2.0)
            if thread.is_alive():
                _log.warning("dedicated pump thread %s still running after drain",
                             thread.name)

    @work_kind("io")
    def _pump(self, key: str, gen: int = 0, *, dedicated: bool = False) -> None:
        """Drain one chat's queue, FIFO, until empty.

        ``gen`` is the pump generation owning this chat: the watchdog
        bumps it when it replaces a stuck pump, and a superseded pump
        exits at its next loop iteration instead of draining — exactly
        one pump ever drains a chat (hang-fix 2026-12-13). ``dedicated``
        marks a watchdog replacement pump (its own daemon thread, not
        a pool worker); the thread is tracked so stop() can join it.
        """
        if dedicated:
            with self._queue_guard:
                self._pump_threads.add(threading.current_thread())
        try:
            with self._queue_guard:
                state = self._pump_state.get(key)
                if state is not None and state.get("gen") == gen:
                    state["started_at"] = time.time()
                    state["thread_ident"] = threading.get_ident()
            while not self._stopped.is_set():
                with self._queue_guard:
                    if self._pump_gen.get(key, 0) != gen:
                        return  # superseded by a watchdog replacement pump
                    queue = self._queues.get(key)
                    message = queue.popleft() if queue else None
                    if message is None:
                        # Queue drained: drop the entries. A long-lived
                        # runtime otherwise keeps one dict slot per chat it
                        # ever saw, forever. Safe under the guard: a racing
                        # on_message setdefaults a fresh queue and (seeing
                        # no _draining entry) submits a new pump.
                        self._queues.pop(key, None)
                        self._draining.pop(key, None)
                        if self._pump_state.get(key, {}).get("gen") == gen:
                            self._pump_state.pop(key, None)
                        break
                    state = self._pump_state.get(key)
                    if state is not None and state.get("gen") == gen:
                        state["msg_started_at"] = time.time()
                        state["msg_id"] = str(
                            getattr(message, "message_id", "") or "")
                self._process(message)
                self._last_processed_at = time.time()
                with self._queue_guard:
                    state = self._pump_state.get(key)
                    if state is not None and state.get("gen") == gen:
                        state["msg_started_at"] = None
                        state["msg_id"] = None
        except Exception as exc:  # noqa: BLE001 - a bad chat must not kill the pool
            _log.exception("pump for %s crashed: %s", key, exc)
            with self._queue_guard:
                # Only the owning generation may clear the flag: a
                # superseded pump must not resurrect itself over the
                # replacement that already owns this chat.
                if self._pump_gen.get(key, 0) == gen:
                    self._draining[key] = False
        finally:
            if dedicated:
                with self._queue_guard:
                    self._pump_threads.discard(threading.current_thread())

    # ── pump watchdog (hang-fix 2026-12-13) ──────────────────────────
    def _start_pump_watchdog(self) -> None:
        """Start the stuck-pump watchdog thread. Idempotent; a
        non-positive stall threshold disables it entirely."""
        if self._pump_stall_s <= 0:
            return
        if (self._pump_watchdog_thread is not None
                and self._pump_watchdog_thread.is_alive()):
            return
        self._pump_watchdog_stop.clear()
        thread = threading.Thread(
            target=self._pump_watchdog_loop, daemon=True,
            name="pump-watchdog")
        self._pump_watchdog_thread = thread
        thread.start()

    def _stop_pump_watchdog(self) -> None:
        """Stop the watchdog (called from stop(), before draining)."""
        self._pump_watchdog_stop.set()
        thread = self._pump_watchdog_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)

    def _pump_watchdog_loop(self) -> None:
        """Sweep every interval; a failed sweep never kills the watch."""
        while not self._pump_watchdog_stop.is_set():
            try:
                self._pump_watchdog_once()
            except Exception as exc:  # noqa: BLE001 - the watch must not die
                _log.debug("pump watchdog sweep failed: %s", exc)
            self._pump_watchdog_stop.wait(
                max(0.5, float(self._pump_watchdog_interval_s)))

    def _pump_watchdog_once(self) -> None:
        """One sweep: rescue every pump stalled past the threshold."""
        now = time.time()
        with self._queue_guard:
            draining = [(key, dict(state))
                        for key, state in self._pump_state.items()
                        if self._draining.get(key)]
        for key, state in draining:
            if self._stopped.is_set():
                return
            if state.get("stuck"):
                continue
            started_at = state.get("started_at")
            msg_started_at = state.get("msg_started_at")
            if started_at is None:
                # Submitted but never started: every pool worker is
                # stuck behind another chat's wedged turn.
                if now - float(state["submitted_at"]) > self._pump_stall_s:
                    self._rescue_pump(
                        key, state, "queued behind a starved pool")
            elif (msg_started_at is not None
                    and now - float(msg_started_at) > self._pump_stall_s):
                self._rescue_pump(key, state, "stuck on one message")

    def _rescue_pump(self, key: str, state: dict[str, Any],
                     reason: str) -> None:
        """Replace a stuck pump: stack-dump it, then spawn a fresh one.

        The stuck thread cannot be killed (Python has no safe
        kill), so it is abandoned: its stack is captured for the
        failure ledger — the "what was stuck, where" the system
        never had — the generation is bumped so the old pump exits
        the moment its current message returns, and a replacement
        pump on a dedicated daemon thread drains the chat from
        there. Re-validates staleness under the guard: the pump
        may have recovered between the sweep snapshot and now.
        """
        ident = state.get("thread_ident")
        stack = ""
        if self._stopped.is_set():
            return  # shutting down: no replacement pump is wanted
        if ident:
            try:
                frame = sys._current_frames().get(int(ident))
                if frame is not None:
                    stack = "".join(
                        traceback.format_stack(frame))[-4000:]
            except Exception:  # noqa: BLE001 - stack capture is best-effort
                stack = ""
        age = time.time() - float(
            state.get("msg_started_at") or state.get("submitted_at") or 0.0)
        detail = (f"pump for chat {key} {reason} for {age:.0f}s "
                  f"(message {state.get('msg_id') or '?'}, "
                  f"via {state.get('via')}); replacing it")
        _log.warning("pump watchdog: %s", detail)
        if stack:
            _log.warning("pump watchdog: stuck stack for %s:\n%s",
                         key, stack)
        try:
            record_failure("runtime.PartnerRuntime.pump_watchdog",
                           RuntimeError(detail + ("\n" + stack if stack else "")))
        except Exception:  # noqa: BLE001 - journaling never breaks rescue
            pass
        with self._queue_guard:
            cur = self._pump_state.get(key)
            if cur is None or cur.get("gen") != state.get("gen"):
                return  # already replaced or drained
            if cur.get("stuck"):
                return
            # Re-validate: recovered since the snapshot?
            now = time.time()
            started_at = cur.get("started_at")
            msg_started_at = cur.get("msg_started_at")
            if started_at is None:
                if now - float(cur["submitted_at"]) <= self._pump_stall_s:
                    return
            elif (msg_started_at is None
                    or now - float(msg_started_at) <= self._pump_stall_s):
                return
            cur["stuck"] = True
            new_gen = self._pump_gen.get(key, 0) + 1
            self._pump_gen[key] = new_gen
            self._draining[key] = True
            self._pump_state[key] = {
                "gen": new_gen,
                "submitted_at": now,
                "started_at": None,
                "msg_started_at": None,
                "msg_id": None,
                "thread_ident": None,
                "stuck": False,
                "via": "watchdog",
            }
        thread = threading.Thread(
            target=self._pump, args=(key, new_gen),
            kwargs={"dedicated": True}, daemon=True,
            name=f"partner-pump-{key}")
        thread.start()

    def pump_liveness(self) -> dict[str, Any]:
        """Pump liveness snapshot for status/beacon surfaces."""
        with self._queue_guard:
            pumps = {key: {
                "gen": state.get("gen"),
                "via": state.get("via"),
                "stuck": bool(state.get("stuck")),
                "msg_age_s": (
                    None if state.get("msg_started_at") is None
                    else round(time.time()
                               - float(state["msg_started_at"]), 1)),
                "queued_age_s": (
                    None if state.get("started_at") is not None
                    else round(time.time()
                               - float(state["submitted_at"]), 1)),
            } for key, state in self._pump_state.items()
            if self._draining.get(key)}
        return {
            "last_inbound_at": self._last_inbound_at,
            "last_processed_at": self._last_processed_at,
            "stall_s": self._pump_stall_s,
            "watchdog_running": (
                self._pump_watchdog_thread is not None
                and self._pump_watchdog_thread.is_alive()),
            "router": (
                self._router.status()
                if getattr(self, "_router", None) is not None else None),
            "pumps": pumps,
        }

    def _handle_user_update(self, message: ChatMessage) -> None:
        """Fan a live identity change out to the group surface
        (member intel): the userbot saw a username or display
        name change while the member sent no message.  Silent —
        no reply, no narration; the surface journals the change
        per group it touches."""
        meta = message.meta or {}
        user_id = str(meta.get("user_id") or message.sender_id or "")
        if not user_id:
            return
        surface = self._group_surface()
        platform = str(getattr(message.chat, "platform", "") or "")
        surface.note_user_update(
            platform, user_id,
            username=str(meta.get("username") or ""),
            name=str(meta.get("name") or ""),
            photo_id=str(meta.get("photo_id") or ""))
        # Presence watch (census §6 #4): a UserUpdate that carries a
        # presence transition (Telegram only — WhatsApp never forwards
        # contact presence) runs the watch check for this contact.
        # Silent like the fan-out above: the check never raises, and
        # a delivered alert goes to the owner's DM via the notifier.
        # Guarded: a slim host has no reach mixin.
        presence = str(meta.get("online") or "")
        if presence in ("online", "offline"):
            watch_event = getattr(self, "_presence_watch_event", None)
            if watch_event is not None:
                watch_event(
                    platform, "online", user_id=user_id,
                    username=str(meta.get("username") or ""),
                    name=str(meta.get("name") or ""),
                    online=(presence == "online"))

    def _passes_games_only(self, message: ChatMessage) -> bool:
        """Does this message pass a games-only chat? Game moves were
        already handled by the game router above; this decides the rest.

        Passes: owner control commands (any registered kind — so the
        owner can /chatmode normal), and game commands the sender's
        grant allows. Everything else (plain chat, non-game slashes,
        owner-only commands from non-owners) drops silently.
        """
        from ...social.chat.control import (
            CONTROL_COMMANDS,
            GAME_COMMANDS,
            caller_may_run,
            parse_control,
        )

        text = (message.text or "").strip()
        if not text.startswith("/"):
            return False
        command = parse_control(text)
        if command is None or command.kind == "error":
            return False
        is_operator = self._is_operator(message)
        if is_operator and command.kind in CONTROL_COMMANDS:
            return True
        # The games-only pass set: the game hub, every direct game
        # command (from the registry, never a pasted list), plus /arena
        # and /play (the owner's games-adjacent commands — /arena stays
        # owner-only via caller_may_run, /play is public).
        games_only_pass = (
            frozenset({"game", "arena", "play"}) | frozenset(GAME_COMMANDS))
        if command.kind in games_only_pass and caller_may_run(
                command.kind, is_operator):
            return True
        return False

    def _handle_music_voice_note(self, message: ChatMessage) -> bool:
        """Music voice-note intercept. Returns True when consumed.

        A bare voice note whose transcription already failed may have
        failed because it contains MUSIC, not speech — STT on a song
        returns an empty transcript. The caller runs this before the
        honest STT-failure reply, or a music note would get "couldn't
        transcribe" and never reach the ask.

        * Music + OWNER → send the Find/Create ask with inline
          buttons, remember the clip as this chat's pending music
          note, consume the message (no brain turn, no STT reply).
          The ask IS the gate: no production runs until the owner
          taps Create.
        * Music + NON-OWNER DM → NO ask, NO buttons. The note is
          re-presented to the brain as music context and the message
          falls through to normal conversation — Devon decides her
          own reply (voice or text) from there.
        * Not music → False: the STT-failure reply below runs as usual.

        Owner gating uses :meth:`_is_operator` (owner identity —
        meta / sender-id allowlist / owner chats), never chat type
        alone. Never raises; any failure means "not music".
        """
        try:
            from ...voice import music_note as _music_note
            from ...voice.pingpong import has_voice_media as _has_voice
        except Exception as e:  # noqa: never fatal
            record_failure("runtime.PartnerRuntime._handle_music_voice_note", e)
            return False
        try:
            if not _has_voice(message):
                return False
            # Only notes transcription already failed on: a transcribed
            # note is speech by definition, and this hook must never
            # re-examine (or delay) the normal speech path.
            if not (message.meta or {}).get("stt_failure_reason"):
                return False
            path = ""
            for media in message.media or []:
                kind = str(getattr(media, "kind", "") or "")
                mime = str(getattr(media, "mime", "") or "")
                if (kind in ("audio", "voice") or mime.startswith("audio")) \
                        and getattr(media, "path", ""):
                    path = str(media.path)
                    break
            if not path:
                return False
            found = _music_note.detect_music(path)
            if not found.get("is_music"):
                return False
            heard = str(found.get("heard") or "")
            if self._is_operator(message):
                _music_note.PENDING.remember(message.chat.key, path, heard)
                try:
                    self._bump("replies")
                    self.gateway.send(
                        message.chat.platform, message.chat,
                        _music_note.ASK_TEXT,
                        buttons=_music_note.ask_buttons())
                except Exception:  # noqa: BLE001 - ask send is best-effort
                    _log.exception("music voice-note ask send failed")
                return True
            # Non-owner: no ask, no buttons — Devon decides. Stamp the
            # clip as music (so the brain's _media_notes presents it
            # as music context, never as untranscribed speech), clear
            # the STT reason (so the STT-failure reply below does not
            # fire), and give the brain a bracketed description to
            # react to. voice_in stays unset: a voice reply is her
            # choice via the normal voice-mode rules, never forced.
            try:
                message.meta["music_note"] = {"path": path, "heard": heard}
                message.meta.pop("stt_failure_reason", None)
                message.meta.pop("voice_untranscribed_reason", None)
                message.text = _music_note.music_context_text(heard)
            except Exception as e:
                record_failure("runtime.PartnerRuntime._handle_music_voice_note:719", e)
            return False
        except Exception as e:
            record_failure("runtime.PartnerRuntime._handle_music_voice_note:722", e)
            _log.debug("music voice-note detection failed", exc_info=True)
            return False

    #: Seconds before a failed autonomy-ledger open/write is retried.
    #: The ledger is best-effort bookkeeping: a dead workspace must
    #: cost one journal entry per outage episode, not one per message.
    _AUTONOMY_DB_RETRY_S = 300.0

    def _autonomy_db_lock(self) -> threading.Lock:
        guard = getattr(self, "_autonomy_db_guard", None)
        if guard is None:
            guard = self._autonomy_db_guard = threading.Lock()
        return guard

    def _autonomy_db_outage(self, exc: BaseException, site: str) -> None:
        """Enter/refresh the ledger outage episode.

        Drops the handle (a later retry reopens from scratch), arms
        the retry deadline, and journals the episode exactly once —
        repeated failures inside the cooldown stay silent.
        """
        with self._autonomy_db_lock():
            handle = getattr(self, "_autonomy_db_handle", None)
            self._autonomy_db_handle = None
            self._autonomy_db_retry_at = (
                time.monotonic() + self._AUTONOMY_DB_RETRY_S)
            first = not getattr(self, "_autonomy_db_episode", False)
            self._autonomy_db_episode = True
        if handle is not None:
            # teardown is best-effort
            with contextlib.suppress(Exception):
                handle.close()
        if first:
            record_failure(site, exc)

    def _autonomy_db(self) -> Any:
        """The process-lifetime autonomy ledger handle, or None.

        ONE lazily-opened Database for the idle/pattern/interest
        writers, opened through :func:`autonomy.idle.workspace_db` —
        the canonical seam mapping a workspace DIRECTORY to its DB
        file (``<dir>/nomorals.db``, the same file IdleMonitor,
        IdleCoordinator and presence read). The primary context DB
        is a different file (``data/nomorals.db``), so it cannot
        substitute: the monitor would never see these writes.

        History: the per-message block in ``_process_inner`` used to
        construct ``Database(workspace_dir)`` directly — handing
        SQLite a directory, which cannot open (OperationalError
        "unable to open database file") on every single message,
        each one journaled as a failure. The writes never landed
        and the failure ledger filled with the same row forever.

        Failure contract: never raises. A failed open journals ONE
        entry for the whole outage episode (via _autonomy_db_outage)
        and callers skip quietly until the retry deadline passes; a
        successful open after an episode logs the recovery.
        """
        handle = getattr(self, "_autonomy_db_handle", None)
        if handle is not None:
            return handle
        outage: BaseException | None = None
        with self._autonomy_db_lock():
            handle = getattr(self, "_autonomy_db_handle", None)
            if handle is not None:
                return handle
            if time.monotonic() < getattr(
                    self, "_autonomy_db_retry_at", 0.0):
                return None
            try:
                from pathlib import Path as _Path

                from ...autonomy.idle import workspace_db
                ws_dir = getattr(
                    self.context.settings, "workspace_dir", ".")
                # The DB file's parent IS the workspace dir; ensure
                # it exists at open (fresh installs, bare settings).
                _Path(ws_dir).mkdir(parents=True, exist_ok=True)
                handle = workspace_db(ws_dir)
            except Exception as e:  # noqa: BLE001 - best-effort ledger
                outage = e
            else:
                self._autonomy_db_handle = handle
                if getattr(self, "_autonomy_db_episode", False):
                    self._autonomy_db_episode = False
                    _log.info("autonomy ledger open again after an "
                              "outage episode")
                return handle
        # Journal/arm the cooldown outside the lock: record_failure
        # does its own locking and disk I/O.
        self._autonomy_db_outage(
            outage, "runtime.PartnerRuntime.autonomy_ledger_open")
        return None

    def _note_autonomy_activity(self, message: ChatMessage) -> None:
        """Feed the autonomy idle/pattern/interest models one message.

        Cheap, best-effort, never blocks and never raises — the
        ``_process_inner`` contract. Rides the one shared ledger
        handle from :meth:`_autonomy_db`; while the ledger is in a
        failure cooldown the note is skipped silently.
        """
        db = self._autonomy_db()
        if db is None:
            return
        try:
            from ...autonomy.idle import note_activity
            from ...autonomy.patterns import (
                record_activity,
                record_interests,
            )
            note_activity(db)
            if message.incoming:
                record_activity(db)
                if message.text:
                    record_interests(db, message.text)
        except Exception as e:  # noqa: BLE001 - never break intake
            self._autonomy_db_outage(
                e, "runtime.PartnerRuntime.autonomy_ledger_write")

    def _process(self, message: ChatMessage | list) -> None:
        """Inbound entry: process one message under its idempotency scope.

        The scope (chat + platform message id) names every tool effect
        this message can cause, so a redelivered message — gateway
        retry, adapter replay, process restart — replays recorded
        results instead of re-applying effects (see
        :mod:`nomorals.core.idempotency_keys`). A message with no
        platform id gets no scope and runs unkeyed: inventing an
        identity could collide two distinct messages into a false
        replay.

        A list is a coalesced hot-burst batch (router lane merge):
        every message was already understood + recorded at intake,
        each gets its intake, and ONE brain turn on the last message
        answers the discussion.
        """
        if isinstance(message, list):
            self._process_batch(message)
            return
        # Per-turn extras: this turn owns a thread-local slot for its
        # attachments / open document / open link, so parallel turns
        # (different chats, different users in one group) cannot
        # answer about each other's media. Installed here, snapshot
        # taken right before the brain turn in _process_inner,
        # cleared in the finally — a turn that never reaches the
        # brain still cannot leak a stale slot into the next turn on
        # this thread.
        _begin_turn_extras()
        try:
            # Provider-gate priority for the whole turn (brain and
            # command paths alike): owner DM > owner command >
            # offloaded slow > public standard.
            _meta = getattr(message, "meta", None) or {}
            if self._is_owner_pump(message):
                _gate_priority = "owner"
            elif self._is_owner_command(message):
                _gate_priority = "owner-command"
            elif isinstance(_meta, dict) and _meta.get("slow_offloaded"):
                _gate_priority = "background"
            else:
                _gate_priority = "standard"
            try:
                from ...llm.router import provider_gate_priority

                with provider_gate_priority(_gate_priority):
                    self._process_scoped(message)
            except ImportError:  # noqa: BLE001 — best-effort
                self._process_scoped(message)
        finally:
            _end_turn_extras()

    def _process_scoped(self, message: ChatMessage, *,
                        _coalesce_hold: bool = False) -> None:
        """One message under its idempotency scope (see :meth:`_process`).

        ``_coalesce_hold``: this message is part of a coalesced
        batch — its intake runs, but no brain turn and no reply of
        its own; the batch's one brain turn on the last message
        answers it."""
        from ...core.idempotency_keys import idempotency_scope

        scope = ""
        try:
            chat_key = str(getattr(message.chat, "key", "") or "")
            message_id = str(getattr(message, "message_id", "") or "")
            if chat_key and message_id:
                scope = f"chat:{chat_key}:{message_id}"
        except Exception as e:
            record_failure("runtime.PartnerRuntime._process", e)
            scope = ""
        if scope:
            with idempotency_scope(scope):
                self._process_inner(message, _coalesce_hold=_coalesce_hold)
            return
        self._process_inner(message, _coalesce_hold=_coalesce_hold)

    def _process_batch(self, messages: list) -> None:
        """One coalesced turn for a hot same-sender burst.

        Every message is understood + recorded already (intake);
        each gets its intake here, and ONE brain turn on the LAST
        message answers the discussion, with the earlier messages
        as context (they are in the store). The reply quotes what
        it answers. A failure mid-batch propagates to the router,
        which re-queues the followers — never silently dropped."""
        if not messages:
            return
        _begin_turn_extras()
        try:
            for message in messages[:-1]:
                self._process_scoped(message, _coalesce_hold=True)
            self._process_scoped(messages[-1])
        finally:
            _end_turn_extras()

    def _record_inbound(self, message: ChatMessage) -> None:
        """Understand step: persist one inbound message NOW, in
        arrival order, with its ORIGINAL timestamp.

        Reply turns run in parallel against the store as their
        versioned snapshot, so a reply always sees every message
        understood before it — and a backlog message is context
        (answerable by reply-to) the moment it arrives, not only
        after its own turn runs. Mirrors the brain's
        ``_persist_inbound`` (same conversation id, title, owner
        marker); the brain reuses ``meta["total_recall_row_id"]``,
        so this never double-writes, and a message the gateway
        already recorded is skipped here. Failure-isolated:
        persistence never blocks intake."""
        try:
            meta = getattr(message, "meta", None)
            if isinstance(meta, dict) and meta.get("total_recall_row_id"):
                return
            from ...core.ids import ulid_now
            from ...storage.conversations import ConversationLog

            chat = getattr(message, "chat", None)
            if chat is None:
                return
            conv_id = ""
            if isinstance(meta, dict):
                conv_id = str(meta.get("os_session_id") or "")
            conv_id = conv_id or str(getattr(chat, "key", "") or "")
            if not conv_id:
                return
            title = str(getattr(chat, "title", "")
                        or getattr(chat, "peer", "")
                        or getattr(chat, "chat_id", "") or "")
            sender = "__owner__" if (
                isinstance(meta, dict) and meta.get("own_message")) \
                else str(getattr(message, "sender", "") or "")
            ts = float(getattr(message, "ts", 0) or 0) or time.time()
            row_id = ulid_now()
            log = ConversationLog(self.context.db)
            with log.transaction():
                log.ensure_conversation(
                    conv_id, title=title, agent="partner",
                    channel=str(getattr(chat, "platform", "") or ""),
                    now=time.time())
                log.append_message(
                    row_id=row_id, conversation_id=conv_id, role="user",
                    content=str(getattr(message, "text", "") or ""),
                    name=sender, model="", created_at=ts)
            if isinstance(meta, dict):
                meta["total_recall_row_id"] = row_id
                meta["_inbound_row_id"] = row_id
        except Exception as exc:  # noqa: BLE001 - persistence never blocks intake
            record_failure("runtime.PartnerRuntime._record_inbound", exc)

    def _intake_backpressure(self, router: Any) -> None:
        """Honest backpressure (defect (d)): when the router's queued
        turns exceed ``NM_CHAT_INTAKE_QUEUE_MAX``, slow intake — this
        thread waits briefly — instead of dropping anything. 0 =
        unlimited/off (default). Never raises; a slow intake is still
        an intake. The wait is recorded (metric + log), never silent."""
        try:
            from ...workspace.spawn import chat_intake_queue_max

            limit = chat_intake_queue_max()
            if not limit or limit <= 0:
                return
            depth = router.queue_depth()
            if depth <= limit:
                return
            time.sleep(0.25)
            try:
                from ...workspace.spawn import spawn_metrics
                spawn_metrics().incr("chat_intake_backpressure_total", 1)
            except Exception:  # noqa: BLE001 - the metric never breaks intake
                pass
            _log.info("chat intake backpressure: queue depth %d > %d, "
                      "intake waited 0.25s (nothing dropped)",
                      depth, limit)
        except Exception:  # noqa: BLE001 - backpressure never breaks intake
            pass

    def _process_inner(self, message: ChatMessage, *,
                       _coalesce_hold: bool = False) -> None:
        # /ping stage stamp: processing starts now (after any queue wait).
        try:
            message.meta["process_at"] = time.time()
        except Exception as e:  # noqa: BLE001 - a stamp must never break intake
            record_failure("runtime.PartnerRuntime._process_inner:stamp", e)
        # Identity-change feed (member intel): a UserUpdate the
        # userbot caught while the member sent no message.
        # Silent fan-out to every group whose ledger knows the
        # member — no reply, no narration; the surface journals
        # it per group.  Handled before any claim or personal
        # hook: the message names no chat of its own.
        if (message.meta or {}).get("service") == "user_update":
            try:
                self._handle_user_update(message)
            except Exception as e:  # noqa: BLE001 - intake must not die
                record_failure(
                    "runtime.PartnerRuntime._process_inner:"
                    "user_update", e)
            return
        self._bump("messages")
        # Chat-title index (register #30): record this chat's title
        # so owner commands can target chats BY NAME later. Writes
        # only on change; failure-isolated like every intake beat.
        try:
            from ...partner.chat_targets import note_chat_title
            note_chat_title(self.context.db, message.chat)
        except Exception as e:  # noqa: BLE001
            record_failure("runtime.PartnerRuntime._process_inner:title", e)
        # Background /play + /download jobs: surface any that died in
        # this chat without reporting (crashed worker, heartbeat
        # silence).  The happy path delivers itself from the job
        # thread; this only handles outcomes the job never posted.
        try:
            self._harvest_play_downloads(message.chat.key, message.chat)
        except Exception as e:
            record_failure("runtime.PartnerRuntime._process_inner", e)
        # Startup journey (doc 4): if boot could not deliver the
        # readiness card (no transport was up yet), the owner's
        # first interaction on a live transport delivers the
        # retained record. Cheap no-op once delivered.
        try:
            self._deliver_pending_startup_card(message)
        except Exception as e:  # noqa: BLE001 - a surface, not intake
            record_failure(
                "runtime.PartnerRuntime._process_inner:startup_card", e)
        # Housekeeping beat (§15): the supervision sweep, the
        # WhatsApp live-attach reconcile and the story sweep —
        # throttled inside _housekeeping_beat, and driven from
        # here so ANY inbound message (bot platforms included)
        # can drive it.  It used to ride only the personal-surface
        # turn below, whose platform gate a bot-only deployment
        # never passes — a paired WhatsApp account stayed dark
        # from cold start until a /pair or /start triggered the
        # reconcile by hand.  Failure-isolated, like every cycle
        # here: housekeeping never breaks intake.
        try:
            beat = getattr(self, "_housekeeping_beat", None)
            if beat is not None:
                beat()
        except Exception as e:  # noqa: BLE001
            record_failure(
                "runtime.PartnerRuntime._housekeeping_beat", e)
        # Personal surfaces (§15 slices 2–3): on the owner's own
        # WhatsApp / Telegram-userbot accounts, status posts and DM
        # delete events are consumed here (saved / journaled for the
        # owner alone — never conversation, never replied to), and
        # ordinary DMs are observed for the antidelete cache and
        # view-once preservation before flowing on.  As-him hat: the
        # §33 system-output gate does not apply — nothing here posts
        # anything anywhere.
        try:
            personal_turn = getattr(self, "_personal_surface_turn", None)
            if personal_turn is not None and personal_turn(message):
                return
        except Exception as e:  # noqa: BLE001 - the personal
            record_failure(           # surfaces never break intake
                "runtime.PartnerRuntime._personal_surface_turn", e)
        # Stale replays (adapters stamp meta["stale_replay"]): a
        # message composed while a surface was offline, delivered at
        # (re)connect as if fresh. Everything above has already
        # observed it — housekeeping, the personal-surface hooks,
        # persistence — and that is ALL that happens: no command
        # executes, no reply is composed, no game moves. A stale
        # /help detonating as a 13-chunk catalog at boot (owner's
        # WhatsApp self-chat, 2026-11-04) is the incident this ends;
        # silence over stale performance is the owner's standing law.
        # The one exception (cmdsilence): a stale OWNER slash
        # command gets ONE honest line — "send it again" — never
        # an execution, never a performance. Stale non-commands
        # stay silent, and a notice another surface already sent
        # (proven by its answer claim) is never repeated.
        if message.meta.get("stale_replay"):
            self._bump("stale_held")
            _log.info(
                "stale replay observed, not answered: %s in %s "
                "(message ts %.0f, arrived %.0f)",
                (message.text or "")[:40], message.chat.key,
                float(message.ts or 0), time.time())
            if (isinstance(message.text, str)
                    and message.text.strip().startswith("/")
                    and self._is_operator(message)):
                try:
                    from .command_claims import command_claim_key

                    _platform = str(
                        getattr(message.chat, "platform", "") or "")
                    _key = command_claim_key(
                        message, self._surface_account_id(_platform))
                    if not _key or not self._command_claims().has_answer(
                            _key):
                        # Format sweep phase 4: the stale-command
                        # notice is a refusal sent directly, so it
                        # wears the refusal frame here. The kind is
                        # the command word itself (no `command` in
                        # scope at this site).
                        from ...social.chat.design import frame_refusal as _frame_notice

                        _kind = ((message.text or "").strip()
                                 .lstrip("/").split(None, 1)[0]
                                 .split("@", 1)[0])
                        self.gateway.send(
                            message.chat.platform, message.chat,
                            _frame_notice(
                                "that command arrived while I was away, "
                                "so I didn't run it — send it again and "
                                "I'll pick it up.", _kind))
                        self._record_command_answer(message)
                except Exception as exc:  # noqa: BLE001 - a notice never eats a turn
                    record_failure(
                        "runtime.PartnerRuntime._process_inner:stale_notice",
                        exc)
            return
        # Page-watch beat (§20b): due webshot watches re-shoot
        # on the message cycle (throttled inside; no daemon).
        # The driver owns its sends (§33 re-checked per alert);
        # a failure here never breaks intake.
        try:
            watch_drive = getattr(self, "_drive_webshot_watches",
                                  None)
            if watch_drive is not None:
                watch_drive()
        except Exception as e:  # noqa: BLE001
            record_failure(
                "runtime.PartnerRuntime._drive_webshot_watches",
                e)
        # Security-audit beat: queued /scan + /audit jobs run
        # one per cycle and deliver their report to the DM they
        # were requested from — no daemon, the watch discipline.
        try:
            audit_drive = getattr(self, "_drive_security_audits",
                                  None)
            if audit_drive is not None:
                audit_drive()
        except Exception as e:  # noqa: BLE001
            record_failure(
                "runtime.PartnerRuntime._drive_security_audits",
                e)
        # Channel posture (owner order, 2026-11-02): a channel is a
        # broadcast surface, not a conversation. Devon never replies in
        # one — no commands, no catalog, no games, no persona chat, not
        # even for the owner. Channel control happens in DM or the
        # linked discussion group; the channel system (programming,
        # analytics) reads posts through its own path. Ingest stops
        # here on purpose: channel traffic must not feed the interest
        # models, the memory, or the brain.
        if message.chat.kind == ChatKind.CHANNEL:
            _log.info("channel post in %s noted; channels are silent "
                      "by posture", message.chat.key)
            # Owner-side control plane (P4a): the sighting is
            # noted in the channel registry, the bot-claim probe
            # runs, and the posting queue takes its beat.  The
            # message itself still feeds nothing — no memory,
            # no brain, no reply; control stays in DM.
            note = getattr(self, "_channel_note_and_drive", None)
            if note is not None:
                try:
                    note(message)
                except Exception as e:  # noqa: BLE001 - the
                    # control plane never breaks the silence
                    record_failure(
                        "runtime.PartnerRuntime.channel_note", e)
            return
        # Group surface (DESIGN §1, P1): group chats are claimed by
        # the surface before conversation — service events (join /
        # leave) run the welcome and member-ledger organs, ordinary
        # messages are observed into the ledger and moderated. A
        # message the surface consumes (service event, or moderated
        # away) never reaches the conversation pipeline.
        if message.chat.kind == ChatKind.GROUP:
            try:
                if self._group_surface_turn(message):
                    return
            except Exception as e:  # noqa: BLE001 - surface never
                # breaks the chat; the failure is recorded, the
                # message flows on unmoderated rather than dropped.
                record_failure(
                    "runtime.PartnerRuntime._group_surface_turn", e)
        # One-time secret intake (armed by /provision login, /keys set,
        # /connect github): the owner's next message IS a password, an
        # API key, or a connector token. Consumed here — before the
        # autonomy interest recorder and before the brain — so the
        # secret never reaches history, logs, or interest models.
        try:
            if self._try_consume_secret_intake(message):
                return
        except Exception:  # noqa: BLE001 - intake never breaks chat
            _log.exception("secret intake consume failed")
        # Smart notification triage (audit gap R1-3): every message
        # that flows on to an answer is scored — closeness from
        # the relationship tracker, durable log for the morning
        # digest, a buzz only when the scorer says so. A sensor:
        # it never replies in the room. Guarded: a slim host has
        # no reach mixin. Failure-isolated like every intake beat.
        try:
            triage = getattr(self, "_triage_inbound", None)
            if triage is not None:
                triage(message)
        except Exception as e:  # noqa: BLE001
            record_failure(
                "runtime.PartnerRuntime._process_inner:triage", e)
        # Receipt acknowledgment (presentation Phase 1): everything
        # above has OBSERVED this message — housekeeping, the
        # personal-surface hooks, the stale / channel / group-surface
        # consumption, the login intake. What reaches here flows on
        # to an answer (hooks, commands, the mind, the brain), so
        # this is where the message visibly lands: a light reaction
        # (or the read rung) placed BEFORE any reply composes, gated
        # on her actually answering — _acknowledge_inbound owns the
        # constitution. Failure-isolated like every intake beat.
        try:
            self._acknowledge_inbound(message)
        except Exception as e:  # noqa: BLE001 - a receipt never breaks intake
            record_failure(
                "runtime.PartnerRuntime._acknowledge_inbound", e)
        # Autonomy: every inbound message resets the idle clock and feeds
        # the pattern/interest models. Cheap, never blocks — and never
        # raises (the shared-ledger helper owns its failure episodes).
        self._note_autonomy_activity(message)
        # Pending voice-clone naming: /voice clone with no name holds the
        # audio and asks; the next short text message in that chat is the
        # name. Checked before anything else so it can't be misread as chat.
        if message.incoming and not (message.text or "").strip().startswith("/"):
            pending = getattr(self, "_pending_voice_clones", None) or {}
            hold = pending.get(message.chat.key)
            if hold:
                name = (message.text or "").strip()
                # A name is short and single-line; anything else isn't a name.
                if name and len(name) <= 40 and "\n" not in name:
                    import time as _t
                    if _t.time() - hold.get("ts", 0) < 600:  # 10 min window
                        del pending[message.chat.key]
                        reply = self._finish_voice_clone(
                            message.chat.key, message.chat, name, hold["path"])
                        try:
                            self._typing_for(message.chat, reply)
                            self.gateway.send(message.chat.platform,
                                              message.chat, reply)
                        except Exception as e:
                            record_failure("runtime.PartnerRuntime._process_inner:807", e)
                        return
                    del pending[message.chat.key]  # expired
        # Live DJ room sensing: if DJ Vrede is performing in this chat,
        # every incoming message feeds the room sensor (non-blocking).
        # The brain still processes the message normally — the DJ listens
        # alongside, it doesn't replace her.
        if message.incoming and (message.text or "").strip():
            try:
                from ...media.dj_live import notify_live_message
                notify_live_message(message.chat.key,
                                    message.text, message.sender)
            except Exception as e:
                record_failure("runtime.PartnerRuntime._process_inner:820", e)
        # SMS fallback surface (build-map #19): SMS can't carry media into
        # the brain. Answer honestly instead of letting her hallucinate
        # about a picture she never received.
        if (message.incoming and message.chat.platform == "sms"
                and message.meta.get("sms_has_media")):
            from ...social.chat.sms import SMS_MEDIA_REPLY

            try:
                self.gateway.send(message.chat.platform, message.chat,
                                  SMS_MEDIA_REPLY)
            except Exception:  # noqa: BLE001 - reply is best-effort
                _log.exception("sms media reply send failed")
            return
        # Vision flag: with it off, inbound VISUAL media is dropped
        # before the brain (no download-to-understanding pipeline, no
        # token cost). Audio is NOT vision — voice notes survive so STT
        # still runs (a vision-off chat must not silently kill voice).
        if message.media:
            from ..features import feature_enabled

            if not feature_enabled(self.context, "vision"):
                import dataclasses

                kept = [m for m in message.media
                        if str(getattr(m, "kind", "") or "").lower() in ("audio", "voice")
                        or str(getattr(m, "mime", "") or "").lower().startswith("audio")]
                if len(kept) != len(message.media):
                    message = dataclasses.replace(message, media=kept)
        # Prompt 09 attachment glue: with vision on, the current message's
        # image attachments are addressable as attachment:<n> by the vision
        # tool. The chat media dirs sit outside the workspace sandbox — this
        # is their explicit intake allowance. (Shared context: concurrent
        # chats can clobber the list; the window is one brain turn.)
        if message.media:
            self.context.extras["attachments"] = [
                {"path": m.path, "name": m.name or f"image-{i}", "mime": m.mime}
                for i, m in enumerate(message.media)
                if m.kind == "image"
            ]
        else:
            self.context.extras.pop("attachments", None)
        # Chat documents (gapfix191): a document attachment is opened
        # here — the adapters already downloaded it at arrival — parsed
        # through the real read_document engine and kept open in this
        # chat for follow-ups. The brain's _media_notes turns the
        # opened record into a digest note; the model answers "what's
        # it about" from that, in her own words. Failure-isolated:
        # an unopenable document stamps an honest error, never silence.
        try:
            self._open_chat_document_for(message)
        except Exception as exc:  # noqa: BLE001 - a document never breaks intake
            record_failure(
                "runtime.PartnerRuntime._open_chat_document_for", exc)
        # Chat links (reliability sweep): a URL pasted in this message
        # is fetched and digested the same way a document is — the
        # brain answers from the digest, and a bare link gets "what's
        # this?" first. Same failure isolation: a link never breaks
        # intake.
        try:
            self._open_chat_link_for(message)
        except Exception as exc:  # noqa: BLE001 - a link never breaks intake
            record_failure(
                "runtime.PartnerRuntime._open_chat_link_for", exc)
        # Per-chat voice toggle, decision D3 (text-replies-only): with
        # voice off in this chat, inbound voice notes STILL transcribe
        # (transcription is understanding, not a voice reply) — only
        # the outbound voice reply is suppressed (see _send_reply).
        # There is deliberately no refusal here: a voice note in a
        # voice-off chat is answered in text. Games-only chats stay
        # silent (their gate owns them).
        # Voice notes use the typed-intent path: if the owner's voice note
        # transcribes to a slash command, it becomes the message text so the
        # whole downstream pipeline (command parsing, routing, gating) treats
        # it exactly like typed text. Anything else stays conversation
        # context via _media_notes as before.
        if message.incoming and not message.text.strip().startswith("/"):
            spoken = self.brain._spoken_command(message)
            if spoken:
                import dataclasses

                message = dataclasses.replace(message, text=spoken)
                _log.info("voice note in %s transcribed to command %r",
                          message.chat.key, spoken[:40])
        # Voice-note ping-pong (inbound): a voice note that isn't a slash
        # command still becomes spoken text, so the brain hears it.  Gated
        # on the "voice" feature; transcription is best-effort.
        if message.incoming and not message.text.strip():
            from ..features import feature_enabled as _fe
            if _fe(self.context, "voice"):
                from ...voice.pingpong import has_voice_media, transcribe_voice_media_with_reason
                if has_voice_media(message):
                    heard, _stt_reason = transcribe_voice_media_with_reason(
                        self.context, message)
                    if heard:
                        import dataclasses

                        message = dataclasses.replace(message, text=heard)
                        message.meta["voice_in"] = True
                        _log.info("voice note in %s heard: %r",
                                  message.chat.key, heard[:60])
                        # Voice money commands (owner only): a confident
                        # money intent short-circuits here so a transfer
                        # hits the fingerprint gate before the brain ever
                        # sees it. Anything else falls through untouched.
                        if self._is_operator(message):
                            from ...voice.money import voice_money_precheck
                            try:
                                money_reply = voice_money_precheck(
                                    heard, self.context)
                            except Exception:  # noqa: BLE001
                                _log.exception("voice money pre-check failed")
                                money_reply = None
                            if money_reply:
                                try:
                                    self.gateway.send(
                                        message.chat.platform,
                                        message.chat, money_reply)
                                except Exception:  # noqa: BLE001
                                    _log.exception(
                                        "voice money reply send failed")
                                return
                            # Ekiti pronunciation check (owner only): an armed
                            # /ekiti check consumes the next voice note here.
                            from ...learn.dialect import consume_check, pending_check
                            if pending_check(message.chat.key):
                                try:
                                    scored = consume_check(
                                        message.chat.key, heard)
                                except Exception:  # noqa: BLE001
                                    _log.exception("ekiti check failed")
                                    scored = None
                                if scored:
                                    try:
                                        self.gateway.send(
                                            message.chat.platform,
                                            message.chat, scored)
                                    except Exception:  # noqa: BLE001
                                        _log.exception(
                                            "ekiti check reply failed")
                                    return
        # Meal photo logging (owner only): a photo with meal intent — or an
        # armed /health meal — starts the 2-question flow. The next text
        # message answers the questions and completes the log.
        if message.incoming and self._is_operator(message):
            from ...health import nutrition as _nut
            try:
                images = [m for m in (message.media or [])
                          if getattr(m, "kind", "") == "image"]
                chat_key = message.chat.key
                text = (message.text or "").strip()
                if images and (_nut.meal_flow_armed(chat_key)
                               or _nut.meal_intent_in_text(text)):
                    _nut.disarm_meal_flow(chat_key)
                    draft = _nut.log_meal(getattr(images[0], "path", ""))
                    if draft.ok:
                        _nut.arm_meal(chat_key, draft)
                        reply = _nut.format_draft_message(draft)
                    else:
                        reply = (f"couldn't log this one — {draft.error}. "
                                 "try a clearer photo of the food.")
                    try:
                        self.gateway.send(message.chat.platform,
                                          message.chat, reply)
                    except Exception:  # noqa: BLE001
                        _log.exception("meal photo reply failed")
                    return
                pending = _nut.pending_meal(chat_key)
                if (pending and text and not text.startswith("/")
                        and not images):
                    questions = _nut.follow_up_questions(pending)
                    answers = _nut.parse_meal_answers(text, questions)
                    meal_log = _nut.complete_meal(pending, answers)
                    _nut.consume_meal(chat_key)
                    try:
                        self.gateway.send(message.chat.platform,
                                          message.chat, meal_log.summary())
                    except Exception:  # noqa: BLE001
                        _log.exception("meal summary reply failed")
                    return
                # /distribute walk-through: plain replies advance the draft
                dist_reply = self._distribute_answer(chat_key, text or "")
                if (dist_reply is not None and text
                        and not text.startswith("/") and not images):
                    try:
                        self.gateway.send(message.chat.platform,
                                          message.chat, dist_reply)
                    except Exception:  # noqa: BLE001
                        _log.exception("distribute reply failed")
                    return
            except Exception:  # noqa: BLE001
                _log.exception("meal photo flow failed")
        # Owner-replied suppression ledger (register #28, restored
        # 2026-11-05): every adapter's owner-sent echo lands here
        # before anything else reads the turn, so the brain's
        # conversational path can stay quiet on a message/thread
        # the owner already answered himself. Control/command
        # handling never consults the ledger — commands answer.
        if (message.meta or {}).get("own_message"):
            try:
                self._owner_reply_ledger().record_owner_reply(
                    message.chat.key,
                    reply_to=str(
                        (message.meta or {}).get("reply_to") or ""))
            except Exception as exc:  # noqa: BLE001 - bookkeeping never eats a turn
                record_failure(
                    "runtime.PartnerRuntime.owner_reply_ledger", exc)
        # Own-echo commands (cmdsilence): the adapter delivers the
        # owner's own sends as own-echoes (incoming=False), and the
        # Route-1 fix (2026-11-14) made the game/operator branches
        # require incoming — so an echo never arbitrated and never
        # deferred, and the dupfix2 failover was dead for exactly
        # the shape that needs it (the userbot's echo is the only
        # copy that can fail over when the bot never answers).
        # An echo slash command from the operator arbitrates and
        # DEFERS — except a bot-less DM with a proven-human peer,
        # which executes at once (Route-1 holds only where a
        # primary's own live copy exists to answer: in a DM with
        # no bot copy there is no primary, so deferring waits on
        # nothing and the command dies). "down" stands down
        # (provably answered); anything else registers the
        # deferral. Unkeyable stands down silently ONLY in a peer
        # bot's DM (the primary holds its own live copy there);
        # anywhere else it handles at once instead of vanishing.
        # Non-command and unknown-slash echoes flow on as today.
        if ((message.meta or {}).get("own_message")
                and not message.incoming
                and isinstance(message.text, str)
                and message.text.strip().startswith("/")):
            try:
                from ...social.chat.control import parse_control

                _echo_cmd = parse_control(message.text)
                if _echo_cmd is not None and (
                        self._is_operator(message)
                        or bool((message.meta or {}).get("from_owner"))):
                    # dupfix6: the primary may already have
                    # answered in the room BEFORE this echo
                    # arrived (fast bot, late echo) — an answer
                    # observed in-room stands the echo down
                    # WITHOUT arming a failover for it. Arming
                    # one here is the shape that now doubles:
                    # the sweep would fire on an answer nobody
                    # can prove, because the proof already
                    # landed and was dropped for want of a
                    # pending record.
                    if self._already_answered_in_room(
                            message.chat.key,
                            str(getattr(message, "message_id", "")
                                or "")):
                        _log.info(
                            "dupfix6: echo /%s in %s already "
                            "answered in-room — standing down "
                            "without arming failover",
                            _echo_cmd.kind, message.chat.key)
                        return
                    # Read-only verdict: the echo must never TAKE
                    # the command key — the primary's incoming
                    # copy claims and handles it, and an echo
                    # that claimed would mute the primary.
                    _echo_verdict = self._command_arbitration(
                        message, _echo_cmd, claim=False)
                    if _echo_verdict == "down":
                        return
                    if (_echo_verdict == "handle"
                            and message.chat.kind == ChatKind.DM
                            and (message.meta or {}).get(
                                "peer_is_bot") is False
                            and self._peer_bot_dm(message) is None):
                        # No bot copy exists in this DM: the
                        # adapter positively stamped the peer a
                        # human (telegram _deliver_owner_echo
                        # stamps peer_is_bot False for a human
                        # peer), and no bot id is known for the
                        # peer — there is no primary whose live
                        # copy could answer. Deferring would wait
                        # on a primary that is not in this chat
                        # and end, blind, in an honest failure.
                        # Execute at once, the same path the
                        # failover sweep uses (step 4). The stamp
                        # must be EXPLICITLY False: an unstamped
                        # echo cannot prove the peer is human,
                        # and the pinned Route-1 test (the
                        # personal bot's DM, unstamped) still
                        # defers.
                        self._run_control_command(message, _echo_cmd)
                        return
                    if not self._defer_peer_command(message, _echo_cmd):
                        # Unkeyable: no deferral was registered,
                        # so nothing will ever fail over — handle
                        # at once instead of vanishing, unless
                        # the peer is a bot whose own intake owns
                        # the command (the callee's contract: the
                        # caller must NOT stand down on an
                        # unregistered deferral).
                        if not self._peer_dm_owns_command(message):
                            self._run_control_command(message, _echo_cmd)
                        return
                    return
            except Exception as exc:  # noqa: BLE001 - an echo never eats a turn
                record_failure(
                    "runtime.PartnerRuntime._process_inner:echo_command",
                    exc)
        # Peer-post observations + the bot-turn law (dupfix2): a
        # bot's own post in a DM is an OBSERVATION for the
        # deferral registry, never a turn — and a post from one of
        # Devon's own bots arriving as an ordinary message is
        # converted to one here, so a bot's output can never feed
        # the game, coremind or conversational engines on a
        # second surface (the shape that produced the duplicate
        # status blocks and leaderboards: the second surface
        # ingested the first's output as a turn and answered it).
        # Runs before every turn consumer below.
        _pmeta = message.meta or {}
        if _pmeta.get("service") == "peer_post" \
                or _pmeta.get("observe_only"):
            self._peer_post_observed(message)
            return
        if message.incoming:
            # dm-proof-gap (candidate a): journal every incoming
            # DM post BEFORE any routing — the journal is the
            # sweep's (1b-bis) proof channel, and in a DM it is
            # the only room-side proof when recognition misses
            # and the ledger is invisible across the split. The
            # group call site below stays untouched, and
            # _journal_room_post never raises, so no
            # double-journaling and no routing change on a
            # journal fault.
            if message.chat.kind == ChatKind.DM:
                self._journal_room_post(message)
            _bot_peer = self._peer_bot_dm(message)
            if _bot_peer is not None \
                    and str(getattr(message, "sender_id", "") or "") \
                    == _bot_peer:
                self._peer_post_observed(message)
                return
            # DM deferral-context recognition (dupfix4, DM
            # commands): a pending deferral in this chat certifies
            # it is a bot DM — the deferral only registers when
            # _peer_bot_dm said so. In a DM the participants are
            # the owner and the peer, so ANY non-owner sender
            # while a deferral is pending IS the primary's answer
            # — no companion set, no registry, no .bot flag, no
            # shared store needed. The ack (and its pick-list
            # edit) resolve the deferral here even when the
            # adapter never recognised the bot.
            if message.chat.kind == ChatKind.DM:
                try:
                    _dm_pending = self._peer_deferral().has_pending(
                        message.chat.key)
                except Exception:  # noqa: BLE001 - observation never dies
                    _dm_pending = False
                if _dm_pending and self._is_peer_dm_sender(message):
                    self._peer_post_observed(message)
                    return
            # double-send-apps (2026-12-06): a late primary
            # answer — it landed after the deferral was already
            # stood down, so no deferral is pending, but the post
            # quotes a command the observation memory knows was
            # answered. The quote proves it is the primary's
            # answer, never a turn — noted, not resolved (there
            # is nothing pending to resolve), and never a brain
            # turn. No registry, no stamp.
            if message.chat.kind == ChatKind.DM \
                    and self._quotes_answered_command(message):
                self._note_peer_answer_observed(message)
                return
            # DM brain-turn seam (2026-12-07, the late-echo
            # shape): a post quoting a command that NO ground
            # above recognised — no bot id, no deferral pending
            # yet, no answered memory — is the peer's answer
            # arriving before the echo, and the brain must not
            # answer the bot's own card. The quoted id cannot be
            # certified a command here (the echo has not arrived,
            # the journal holds no entry for it), so the turn
            # DEFERS briefly instead of answering blind — the
            # dupfix4-fix-2 shape, applied to DMs. The existing
            # machinery resolves it, no new sweep path needed:
            # one outstanding deferral per chat, so when the echo
            # arrives its command deferral supersedes the text
            # record and the post is never answered; with no
            # command ever, the text stays newest, expires, and
            # fails over to answer once. Narrow on purpose:
            # non-slash-led (a command must reach arbitration),
            # quoting (reply_to set), and the sender is the DM
            # peer or unknown — a proven owner sender never
            # defers, and an ordinary (non-quoting) DM post
            # answers at once, as today. The failover re-queue
            # carries the bypass flag and never re-defers.
            # Fail-open: an unkeyable deferral falls through
            # and the turn proceeds as today.
            _text = str(getattr(message, "text", "") or "")
            _reply_to = str(
                (message.meta or {}).get("reply_to") or "")
            _sender = str(
                getattr(message, "sender_id", "") or "")
            if (message.chat.kind == ChatKind.DM
                    and _text.strip()
                    and not _text.startswith("/")
                    and _reply_to
                    and not (message.meta or {}).get(
                        "dupfix4_text_failover")
                    and (not _sender
                         or self._is_peer_dm_sender(message))
                    and self._defer_peer_text(message)):
                return
        # Group peer recognition (dupfix4 fix 1): a post from one
        # of Devon's own surfaces is an OBSERVATION, never a turn
        # — for EVERY group post, not only when a peer deferral
        # is already pending. The pending-gated check below stays
        # for the broader grounds (roster, owner-with-no-room);
        # the unconditional set is narrow on purpose: the bot's
        # own id, or an owner-account post while THIS runtime
        # holds a live conversational claim in the chat. That
        # kills the ping-pong even when the shared store is down,
        # without eating a fresh owner message (no live claim, no
        # eat) and without eating an admin member's message (the
        # roster ground is NOT in the unconditional set).
        if message.incoming and message.chat.kind == ChatKind.GROUP:
            # Fix 3: re-sync the bot registry on group traffic
            # — _bot_account_ids is otherwise reached only via
            # the DM-only _peer_bot_dm, so the userbot's
            # companion set can stay empty for a runtime's
            # life after a boot-order miss. TTL-gated (60s),
            # so the hot path pays a timestamp check. Suppressed:
            # observation never dies on a registry fault.
            with contextlib.suppress(Exception):
                self._bot_account_ids()
            # helpdup2 (Q1-4): journal every incoming group post
            # BEFORE any routing — sender, reply_to, time. The
            # journal is the belt-and-braces second proof source
            # for the sweep: a bot's answer quoting a command is
            # provable from the room's own history even when the
            # peer-post recognition below missed it entirely.
            with contextlib.suppress(Exception):
                self._journal_room_post(message)
            # helpdup2 (Q1-1): a group post from one of Devon's
            # own bot accounts IS a peer post, full stop — no
            # slash exemption, no game-live exemption, no
            # conversational-claim consult. A bot never types a
            # fresh owner command, and the owner account id can
            # never be in the bot set (_bot_id exists only on the
            # Bot API adapters, from their tokens), so this
            # cannot eat an owner message. Numeric sender_id
            # against the registry (settings tokens included),
            # so it holds even when the adapter companion set
            # is empty and Telethon never resolved the sender.
            if self._sender_is_bot_account(message):
                self._peer_post_observed(message)
                return
            if self._is_own_surface_group_post(message):
                self._peer_post_observed(message)
                return
            # gapfix170: an EDIT of a peer answer inherits its
            # proof — the edit carries the ack's message id but
            # no quote, so the journal links it back to the
            # command the ack quoted. Without this the edit is
            # another unrecognised post and the deferral stands
            # until the sweep fails over (the 11:57 echo).
            if (message.meta or {}).get("edited") \
                    and self._room_peer_edit_reply_to(message):
                self._peer_post_observed(message)
                return
            # WhatsApp group peer posts (groupdup): the bot's answer
            # in a group — and the userbot's answer, which the bot
            # runtime sees as its owner's account posting — arrive
            # on the sibling's WhatsApp stream as ordinary incoming
            # messages. When a deferral is pending in that chat, a
            # post from one of Devon's own surfaces is an
            # OBSERVATION for the deferral registry, never a turn:
            # the sibling answered, this surface stands down
            # silently. The pending check runs first so the hot path
            # pays nothing when nothing is deferred; the sender is
            # identified only then (durable bot JID, then the owner
            # registry, then the group roster).
            try:
                _pending = self._peer_deferral().has_pending(
                    message.chat.key)
            except Exception:  # noqa: BLE001 - observation never dies
                _pending = False
            if _pending and self._is_peer_surface_group_post(message):
                self._peer_post_observed(message)
                return
            # double-send-apps (2026-12-06): the quote is the
            # proof — but ONLY as a note, never as a resolution
            # at delivery. The sender registry is empty on this
            # runtime and the .bot flag is never consulted here,
            # so a missed-recognition answer otherwise becomes a
            # brain turn. This gate runs AFTER every recognised
            # path above (registry, own-surface, edit link,
            # identified sender — those still resolve at once,
            # as today), and it only NOTES the observation: the
            # deferral stays pending, and the sweep stands it
            # down on the noted proof, exactly as the pinned
            # journal law requires ("the journal proves at sweep
            # time, not at delivery"). Consuming the post here
            # keeps it from ever becoming a brain turn. Same
            # accepted trade as the sweep's journal proof: a
            # member quoting the command to comment on it inside
            # the window is noted as an answer — the cost of one
            # missed answer against the live double. A normal
            # comment quotes the ANSWER, not the command, so it
            # is untouched; a slash-led post quoting the command
            # is a new command and never reaches this gate.
            if self._quotes_pending_command(message) \
                    or self._quotes_answered_command(message):
                self._note_peer_answer_observed(message)
                return
        # Failover clock, second hand (cmdsilence): the sweeper
        # thread is the primary clock, but a deferred command
        # must not depend on one thread alone — if the thread is
        # dead or never started, the failover would never fire.
        # Every inbound message drives a sweep here, AFTER the
        # peer-observation block above (so a primary answer
        # arriving as THIS message resolves the deferral before
        # the sweep can fail over it) and BEFORE the plain-text
        # deferral below. Failure-isolated: a sweep fault never
        # eats the turn.
        try:
            self._sweep_peer_deferrals()
        except Exception as exc:  # noqa: BLE001 - the turn must go on
            record_failure(
                "runtime.PartnerRuntime._process_inner:cycle_sweep", exc)
        # Own-echoes are ledger bookkeeping (+ the slash deferral
        # above) ONLY — never a turn, never a brain call, never a
        # send. Live defect 2026-12-05: Devon-as-him answered the
        # owner's own "yeah sorry, got buried in a bug. what's up?"
        # in a DM with the brain's abstention text. Every consumer
        # below requires incoming except the brain seam, which called
        # handle_message unconditionally and let the delayed half
        # generate on the echo. The self-chat path is untouched: it
        # builds incoming=True with no own_message meta, so it never
        # matches this. The sweep above stays: an echo still drives
        # the failover second hand.
        if ((message.meta or {}).get("own_message")
                and not message.incoming):
            self._bump("own_echo_observed")
            _log.info("own-echo in %s observed only — never a turn",
                      message.chat.key)
            return
        # Plain-text defer-and-observe for groups (dupfix4 fix 2):
        # when the shared conversational claim is unavailable, a
        # plain-text group turn DEFERS briefly instead of answering
        # blind — mirroring the command path. The sibling's answer
        # in the room resolves it (fix 1 observes it); if no
        # answer lands, the sweep fails over and answers once.
        # The deferral sits BEFORE the conversational seam, so the
        # deferred pass claims nothing — the failover re-queue
        # claims fresh at the seam, and a sibling that claimed
        # meanwhile stands this one down. Commands are exempt
        # (their own arbitration below); the failover re-queue
        # carries the bypass flag and never re-defers.
        _text = str(getattr(message, "text", "") or "").strip()
        if (message.incoming and message.chat.kind == ChatKind.GROUP
                and _text and not _text.startswith("/")
                and not (message.meta or {}).get(
                    "dupfix4_text_failover")
                and not self._claims_are_shared()
                and self._defer_peer_text(message)):
            return
        # Cross-surface conversational exactly-once (dupfix3): one
        # plain-text turn, one answer, across BOTH runtimes. The
        # in-memory reply seam below only sees one runtime; the
        # shared claim keys on (chat, sender, words), so the same
        # turn arriving on the sibling surface stands down instead
        # of generating a second reply — in the DM and in groups
        # alike (group chat ids are perspective-independent, so
        # the key collides there too). Runs before every turn
        # consumer below, including the override and all hooks.
        # Observations return above, so they never claim; echoes
        # are not incoming turns, so they never claim either.
        # SLASH COMMANDS ARE EXEMPT: a command must reach the
        # peer deferral below, which is the arbitration that
        # decides which surface answers — claiming it here would
        # swallow the deferral on the second surface, so its
        # failover never fires (and a later peer observation has
        # no pending deferral to resolve). Commands keep their
        # own arbitration: the shared command claim + deferral.
        _text = str(getattr(message, "text", "") or "").strip()
        if (message.incoming and not _text.startswith("/")
                and self._conversation_already_claimed(message)):
            self._bump("conversation_claim_held")
            _log.info(
                "conversation claim: turn held in %s "
                "(id=%s) — already answered on another surface",
                message.chat.key,
                str(getattr(message, "message_id", "") or ""))
            return
        # Trigger engine hook (nomorals/triggers): message-source triggers
        # evaluate the final inbound text here.  One call, no fork of the
        # dispatch path below; a no-op when no engine is attached, and a
        # trigger failure here never breaks message intake.
        if message.incoming:
            try:
                from ...triggers.engine import message_hook
                message_hook(self.context, message.text, message.chat.key,
                             platform=message.chat.platform,
                             sender=getattr(message, "sender", ""))
            except Exception:  # noqa: BLE001 - triggers must never break intake
                _log.exception("trigger message hook failed")
        # Games: while a game is live in this chat, the room owns the
        # conversation — plain messages are moves and the in-game commands
        # (/status /pass /shop /leave …) work for every participant.
        # /game itself stays the control plane (the router lets it through).
        if message.incoming:
            move_reply = self._route_game_move(
                message.chat.key, message.text,
                player=self._game_player(message), kind=message.chat.kind)
            if move_reply is not None:
                # Games-off / games-disabled: a live game in this chat
                # is dead — a move or in-game command gets the honest
                # refusal, never a game turn. Plain messages return
                # None from the router and flow to normal chat below.
                # Format sweep phase 4: the refusal is a terminal
                # answer, not a game turn, so it wears the refusal
                # frame — real move replies are untouched.
                if _chat_modes_is_games_disabled(message.chat.key):
                    from ...social.chat.design import frame_refusal as _frame_refusal

                    move_reply = _frame_refusal(
                        _chat_modes_disabled_reply("games"), "games")
                # A game move's reply is owed its delivery: a failed
                # send used to vanish — the gateway returns a result,
                # never raises, and nobody checked result.ok. Check
                # it: on failure run the shared handler (WARN + rights
                # page + send-blocked marking + conversation-claim
                # release) and mark the move undelivered, so a
                # re-typed move replays the stored reply instead of
                # playing twice. On success mark it delivered.
                try:
                    result = self.gateway.send(
                        message.chat.platform, message.chat, move_reply,
                        reply_keyboard=self._game_move_reply_keyboard(
                            message.chat, move_reply))
                    ok = bool(getattr(result, "ok", False))
                    if not ok:
                        self._game_send_failed(
                            message.chat.key,
                            getattr(result, "error", "") or "send failed",
                            message=message)
                    self._game_note_move_delivered(message.chat.key, ok)
                except Exception:  # noqa: BLE001 - a failed reply must not kill the turn
                    _log.exception("game reply send failed")
                    self._game_send_failed(message.chat.key, "send raised",
                                           message=message)
                    self._game_note_move_delivered(message.chat.key, False)
                return
        # Per-chat games-only mode: this chat stays silent for normal
        # chat, but game commands and owner control commands still work
        # (so the owner can unset it). Game moves were handled above —
        # a plain message reaching here is not a move, so it drops.
        if message.incoming and _chat_modes_is_games_only(message.chat.key):
            if not self._passes_games_only(message):
                self._bump("dropped")
                _log.info("games-only: dropped non-game message in %s",
                          message.chat.key)
                return
        # Inbound locations (M9 + M6 + R1-45): a location the OWNER
        # supplied (a share/pin in chat, surfaced in meta by the
        # adapters) is checked FIRST against his armed pending
        # marks — an armed /map mark is explicit intent and
        # completes before anything else reads the share — and
        # THEN evaluated against his fences (R1-45: enter/exit
        # events + fired reminders go out through the notifier)
        # and THEN evaluated by the LiveLocationBroker against any
        # live share sessions, forwarded to the session
        # recipients or withheld, the decision recorded either
        # way.  All three hooks are passive and fail-open: a
        # failure in any never eats the message.
        if message.incoming and (message.meta or {}).get("location"):
            try:
                self._maybe_pending_mark_update(message)
            except Exception:  # noqa: BLE001 - a mark never eats chat
                _log.exception("pending-mark hook failed")
            try:
                self._maybe_fence_update(message)
            except Exception:  # noqa: BLE001 - a fence never eats chat
                _log.exception("fence hook failed")
            try:
                self._maybe_live_share_update(message)
            except Exception:  # noqa: BLE001 - the broker never eats chat
                _log.exception("live-share hook failed")
        # Music voice note (owner: Find/Create ask; non-owner: music
        # context, Devon decides). A voice note whose transcription
        # failed may have failed because it contains MUSIC, not
        # speech — STT on a song returns an empty transcript. Check
        # BEFORE the honest STT-failure reply below, or a music note
        # would get "couldn't transcribe" and never reach the ask.
        # Games-only chats never reach here (their gate returned
        # above), so the ask stays silent there like every reply.
        if message.incoming and not message.text.strip():
            try:
                if self._handle_music_voice_note(message):
                    return
            except Exception:  # noqa: BLE001 - music detection never eats chat
                _log.exception("music voice-note hook failed")
        # STT failure, answered honestly — but ONLY in non-games-only
        # chats: the games-only gate above already returned, so silence
        # wins there and this never replies in a games-only chat. A
        # voice note whose transcription failed (no backend, API error,
        # empty transcript) gets ONE honest reply instead of silence
        # or a confused brain turn. Non-voice messages never reach
        # here with a reason recorded (only the STT paths set it).
        if message.incoming and not message.text.strip():
            _stt_reason = (message.meta or {}).get("stt_failure_reason", "")
            if _stt_reason:
                from ...voice.pingpong import has_voice_media as _has_voice
                if _has_voice(message):
                    self._bump("replies")
                    _log.info("STT failed in %s: %s",
                              message.chat.key, _stt_reason)
                    try:
                        self.gateway.send(
                            message.chat.platform, message.chat,
                            f"I couldn't transcribe that voice note "
                            f"({_stt_reason}).")
                    except Exception:  # noqa: BLE001 - honest reply is best-effort
                        _log.exception("STT failure reply send failed")
                    return
        # /game AND the direct game commands (/hangman, /mafia, …) work in
        # EVERY chat, for EVERY participant — games are social by nature, so
        # a member of any group can start and play one. These are also the
        # ONLY game start triggers outside the owner's DMs: natural language
        # never launches a game in a non-owner chat (wave 87). All other
        # slash commands stay owner-only: for everyone else a slash falls
        # through to her as text.
        # Cobalt (52-websites #1): a bare media link pasted by the
        # owner is a fetch request — the same /download contract,
        # without the slash.  Owner-only, exactly like /download
        # (which is NOT in PUBLIC_COMMANDS): a non-owner's link, a
        # link that is not media, and any multi-token message all
        # flow on to the brain as conversation, exactly as before.
        # Placed after the games-only gate and the conversation
        # claim above, so neither is bypassed.  The handler sends
        # its own ack in chat mode and returns "" — a non-empty
        # return (no resolvable chat) is sent here, mirroring the
        # slash dispatch below.
        if message.incoming and self._is_operator(message):
            from ...media.downloader import is_bare_media_url

            _bare_url = is_bare_media_url(message.text or "")
            if _bare_url:
                self._bump("controls")
                _bare_error = ""
                try:
                    # The owner key rides the same ContextVar as
                    # /play: a bare-link download is the same
                    # /download contract, and its harvest tags the
                    # requester from it.
                    _btok = play_owner_var.set(
                        _pick_owner_key(message))
                    try:
                        _bare_reply = self._control_download(
                            _bare_url, chat_key=message.chat.key)
                    finally:
                        play_owner_var.reset(_btok)
                except Exception as e:  # noqa: BLE001
                    record_failure(
                        "runtime.PartnerRuntime._process_inner.bare_url",
                        e)
                    _bare_reply = ""
                    _bare_error = str(e)[:120]
                if _bare_reply:
                    try:
                        self.gateway.send(message.chat.platform,
                                          message.chat, _bare_reply)
                    except Exception:  # noqa: BLE001
                        _log.warning("bare-URL reply send failed")
                elif _bare_error:
                    # A fetch that RAISED is an answer, not a
                    # silence: the owner pasted a link and got
                    # nothing. (A "" return means the handler
                    # already sent its own ack — no reply here,
                    # or the ack doubles.) Name the link and the
                    # failure, capped so a long traceback never
                    # floods the chat.
                    try:
                        self.gateway.send(
                            message.chat.platform, message.chat,
                            f"couldn't fetch {_bare_url}: "
                            f"{_bare_error}")
                    except Exception:  # noqa: BLE001
                        _log.warning(
                            "bare-URL failure reply send failed")
                return
        if message.incoming and message.text.strip().startswith("/"):
            # Button stamps are control acts, not catalog commands:
            # ``draft:<action>:<id>`` re-enters as ``/draft:...`` text
            # and parse_control returns None for it (the whole colon
            # stamp is one "word", not a catalog kind), so without
            # this the tap falls through to the brain as an
            # orchestrator goal — the "acknowledged. working on
            # draft:post:..." ack — and the button is a dead tap.
            # The stamp's own interception lives in
            # _handle_control_inner beside cardtap (a button stamp,
            # not a catalog command); this only gets it there, on the
            # same run-and-send path as a parsed command. The stamp's
            # owner gate stays in _draft_callback, and a tap is
            # surface-local by construction (the button exists on
            # one message in one chat), so no cross-surface
            # arbitration applies to it.
            if _DRAFT_CALLBACK_RE.match(message.text.strip()):
                self._run_control_command(message, None)
                return
            from ...social.chat.control import (
                GAME_COMMANDS,
                caller_may_run,
                parse_control,
                split_command_stack,
            )

            command = parse_control(message.text)
            _log.debug("game command check: text=%r, command=%s",
                      message.text[:40], command)
            # One command, one handling, across surfaces (owner
            # order 2026-11-05): this message may be another
            # surface's copy of the same command — addressed to
            # it, in its DM, in a group where the bot's standing
            # is verified, or already claimed by it. Then this
            # copy stands down silently: observed and persisted
            # above, never handled, never answered here. A
            # "defer" verdict is NOT a stand-down for game
            # commands: the deferral must be REGISTERED (the
            # control branch below does this for its commands),
            # or the command would vanish with no failover — the
            # silence hole the old stands-down check left open
            # for every deferred game command.
            if command is not None:
                _arb = self._command_arbitration(message, command)
                if _arb == "defer":
                    self._bump("controls")
                    if self._defer_peer_command(message, command):
                        _log.info(
                            "command /%s in %s defers on %s — waiting "
                            "to see whether the bot answers",
                            command.kind, message.chat.key,
                            message.chat.platform)
                        return
                    # Unkeyable: the deferral could not be
                    # registered, so the command cannot be delayed
                    # safely. A "defer" verdict is NOT a stand-down
                    # when the deferral was never registered — handle
                    # it here instead of vanishing. Treat the verdict
                    # as "handle" so the stand-down below does not
                    # swallow it. EXCEPT in an identified peer bot's
                    # DM (video-defects, 2026-11-19): the peer IS
                    # the DM's other participant and its own intake
                    # handles the command — handling here as well is
                    # the double the owner screenshotted, so the
                    # verdict stands down instead.
                    if self._peer_dm_owns_command(message):
                        _log.warning(
                            "command /%s in %s is unkeyable — "
                            "deferral refused, but the peer owns "
                            "this DM — standing down without "
                            "handling", command.kind,
                            message.chat.key)
                        return
                    _log.warning(
                        "command /%s in %s is unkeyable — deferral "
                        "refused, handling at once instead of "
                        "vanishing", command.kind, message.chat.key)
                    if self._group_bot_verified_present(message):
                        _log.warning(
                            "command /%s in %s is unkeyable — "
                            "deferral refused, but the bot is "
                            "verified in this group — standing "
                            "down without handling", command.kind,
                            message.chat.key)
                        return
                    _arb = "handle"
                if _arb != "handle":
                    self._bump("controls")
                    _log.info(
                        "command /%s in %s stands down on %s — another "
                        "surface owns it", command.kind, message.chat.key,
                        message.chat.platform)
                    return
            # /math in an outsider DM is conversation only (social_gate:
            # games are public in groups, not in DMs). Skip the game
            # branch entirely so the message falls through to the brain
            # as conversation — the gate inside _control_math alone
            # would return None and the dispatch would send nothing.
            _math_dm_outsider = (
                command is not None
                and command.kind == "math"
                and not self._is_operator(message)
                and message.chat.kind == ChatKind.DM)
            if (command is not None
                    and (command.kind == "game" or command.kind in GAME_COMMANDS)
                    and not _math_dm_outsider):
                # Per-chat games toggle: games-off / games-disabled chats
                # refuse game commands honestly — never silently dropped,
                # never run. /chatmode (the control plane) is not a game
                # command, so the owner can always re-enable from here.
                if _chat_modes_is_games_disabled(message.chat.key):
                    self._bump("controls")
                    try:
                        # Format sweep phase 4: the games-off reply is
                        # a refusal, so it wears the refusal frame.
                        from ...social.chat.design import frame_refusal as _frame_refusal

                        self.gateway.send(
                            message.chat.platform, message.chat,
                            _frame_refusal(
                                _chat_modes_disabled_reply("games"),
                                command.kind))
                        self._record_command_answer(message)
                    except Exception as e:
                        record_failure("runtime.PartnerRuntime._process_inner:1110", e)
                    return
                # Stacking never includes games (interactive, stateful):
                # a stack starting with a game is rejected explicitly
                # instead of running its first game and silently
                # dropping the rest. Stacks with a game in a later
                # step are rejected the same way by handle_control.
                _stacked = split_command_stack(message.text)
                if _stacked is not None and len(_stacked) > 1:
                    self._bump("controls")
                    try:
                        # Format sweep phase 4: the stack refusal is
                        # sent directly, so it wears the refusal
                        # frame here — a refusal is a terminal answer,
                        # not an ack, so the one-line rule does not
                        # pass it through plain.
                        from ...social.chat.design import frame_refusal as _frame_refusal

                        self.gateway.send(
                            message.chat.platform, message.chat,
                            _frame_refusal(
                                "stacks can't include games — send one game "
                                "command per message. Nothing ran.",
                                command.kind))
                        self._record_command_answer(message)
                    except Exception as e:
                        record_failure("runtime.PartnerRuntime._process_inner:1126", e)
                    return
                # Capability grant, stated explicitly: games are social,
                # so any caller may run them (caller_may_run returns True
                # for every game kind). The check documents the grant
                # instead of leaving it implicit in the dispatch below.
                if not caller_may_run(command.kind,
                                      self._is_operator(message)):
                    self._bump("controls")
                    _log.info("game command /%s denied for %s in %s",
                              command.kind, message.sender or "?",
                              message.chat.key)
                    try:
                        # Format sweep phase 4: the owner-only denial
                        # is a refusal, so it wears the refusal frame.
                        from ...social.chat.design import frame_refusal as _frame_refusal

                        self.gateway.send(message.chat.platform, message.chat,
                                          _frame_refusal(
                                              "that one's just for the owner.",
                                              command.kind))
                        self._record_command_answer(message)
                    except Exception as e:
                        record_failure("runtime.PartnerRuntime._process_inner:1142", e)
                    return
                self._bump("controls")
                _log.info("game command %r from %s in %s (any-chat dispatch)",
                          message.text[:40], message.sender or "?", message.chat.key)
                _game_delivered_before = _control_deliveries.get()
                try:
                    _gate = None
                    if message.chat.kind == ChatKind.GROUP:
                        try:
                            _gate = self._group_surface().game_gate(
                                message.chat.key, command.kind)
                        except Exception:  # noqa: BLE001 gate never breaks games when on
                            _gate = None
                    if _gate and not _gate.get("allowed", True):
                        reply = _gate.get("reply") or "games are off in this group."
                    elif message.chat.kind == ChatKind.CHANNEL:
                        # Telegram doesn't identify individual senders in
                        # channels (the sender IS the channel), so per-player
                        # game state can't work there. Friendly redirect
                        # instead of minting a channel-named phantom profile.
                        reply = ("Games work in groups and DMs, not channels — "
                                 "Telegram doesn't tell me who's sending in a channel.")
                    elif command.kind in ("inventory", "equip", "unequip",
                                        "repair"):
                        reply = self._control_gear(
                            command.kind, command.tail or command.arg,
                            player=self._game_player(message))
                    elif command.kind == "level":
                        reply = self._control_level(
                            player=self._game_player(message))
                    elif command.kind == "skill":
                        reply = self._control_skills(
                            command.tail or command.arg,
                            chat_key=str(message.chat.key or ""),
                            player=self._game_player(message))
                    elif command.kind == "title":
                        reply = self._control_titles(
                            command.tail or command.arg,
                            player=self._game_player(message))
                    elif command.kind == "stats":
                        reply = self._control_stats(
                            command.tail or command.arg,
                            player=self._game_player(message))
                    elif command.kind == "daily":
                        reply = self._control_daily(
                            player=self._game_player(message))
                    elif command.kind == "mastery":
                        reply = self._control_mastery(
                            command.tail or command.arg,
                            player=self._game_player(message))
                    elif command.kind == "gift":
                        reply = self._control_gift(
                            command.tail or command.arg,
                            player=self._game_player(message))
                    else:
                        verb = (command.tail or command.arg) \
                            if command.kind == "game" \
                            else command.kind + ((" " + command.tail)
                                                 if command.tail else "")
                        # Quiz config is admin-gated in groups: prove
                        # it here, from the live message, only when
                        # the verb is a quiz command — a platform
                        # membership probe on every game command
                        # would tax every move.
                        quiz_admin = None
                        if str(message.chat.kind).lower() == "group" \
                                and (verb or "").split()[:1] == ["quiz"]:
                            quiz_admin = self._quiz_group_admin_ok(message)
                        reply = self._control_game(
                            verb, chat_key=message.chat.key,
                            player=self._game_player(message),
                            kind=message.chat.kind,
                            is_owner=self._is_operator(message),
                            is_group_admin=quiz_admin,
                            # the live message rides along: a hunt
                            # photo proof is the attachment on it.
                            message=message)
                    _log.debug("game command reply: %r",
                               str(getattr(reply, "text", reply))[:100]
                               if reply else "")
                except Exception as exc:  # noqa: BLE001
                    _log.exception("game command failed: %s", exc)
                    reply = (f"that move broke something on my end: {exc} — "
                             f"try /help {command.kind} for the usage, "
                             f"or /game quit and start it fresh")
                if reply:
                    try:
                        _okind, _ometa = self._control_output_kind(command)
                        result = self._send_control_reply(
                            message, reply, output_kind=_okind,
                            output_meta=_ometa,
                            reply_keyboard=self._game_command_reply_keyboard(
                                message, reply, command))
                        if result is not None and not result.ok:
                            _log.warning("game reply send failed in %s: %s",
                                         message.chat.key, result.error)
                        else:
                            _log.info("game reply sent to %s", message.chat.key)
                    except Exception as exc:  # noqa: BLE001
                        _log.warning("game reply send failed: %s", exc)
                else:
                    # The #32 no-empty law, for the game branch:
                    # a handler returning "" (real case:
                    # engine.quit returning no lines) is silence,
                    # not an answer. One honest fallback — unless
                    # the handler already delivered during the
                    # dispatch (a chunked / file_send delivery
                    # marks _control_deliveries), in which case
                    # the "" is a delivered answer and the
                    # fallback would be a false "bug on my end"
                    # after a successful send.
                    if _control_deliveries.get() \
                            == _game_delivered_before:
                        _log.warning(
                            "game command produced empty reply in %s",
                            message.chat.key)
                        try:
                            _okind, _ometa = self._control_output_kind(
                                command)
                            self._send_control_reply(
                                message,
                                f"/{command.kind} ran but produced "
                                f"no reply — that's a bug on my end, "
                                f"not something you did. "
                                f"/help {command.kind} shows what it "
                                f"should do.",
                                output_kind=_okind, output_meta=_ometa)
                        except Exception as exc:  # noqa: BLE001
                            _log.warning(
                                "game empty-reply fallback send failed: "
                                "%s", exc)
                    else:
                        _log.info(
                            "game command /%s delivered during "
                            "dispatch in %s",
                            command.kind, message.chat.key)
                return
            # Command claim, every surface (identity + scope rule,
            # 2026-12-22): a recognized slash command is claimed
            # exactly once here when it arrives on the public bot
            # (any caller, DM or group) or from a non-operator in a
            # DM/group on any other surface (WhatsApp included).
            # Operators on other surfaces keep their branch below.
            # The grant is scope-based (command_scope): public
            # commands, catalog navigation and chat-bound document
            # continuations (read go/get — Next/Contents taps) run
            # for anyone; group-decision/group-admin kinds run in
            # the group (handlers enforce the admin rule); personal
            # controls run for the OWNER on every surface (identity
            # authorizes — the reply is privatized from a group in
            # handle_control) and are denied honestly to strangers.
            # Unknown slashes keep falling through as ordinary text.
            if command is not None and not _math_dm_outsider and (
                    message.chat.platform == "telegram-bot"
                    or (message.chat.kind in (ChatKind.DM, ChatKind.GROUP)
                        and not self._is_operator(message))):
                from ...social.chat.control import (
                    GROUP_ADMIN_COMMANDS,
                    GROUP_DECISION_COMMANDS,
                    caller_may_run,
                )

                # Bare /start and bare /menu are menu triggers (the
                # menu text is public) — bare by the PARSED command,
                # so the addressed form Telegram's command menu
                # inserts (/menu@Nomorals_bot) is the same trigger
                # when the addressee is THIS surface. /menu <group>
                # is catalog navigation (audience-filtered render);
                # /start <platform> is the owner's hot-start.
                bare_menu = (
                    command.kind in ("menu", "start")
                    and not command.tail
                    and (not command.addressee
                         or self._surface_usernames().get(
                             command.addressee)
                         == message.chat.platform))
                _is_op = self._is_operator(message)
                if (bare_menu or command.kind == "error"
                        or caller_may_run(command.kind, _is_op,
                                          command.tail)
                        or (message.chat.kind == ChatKind.GROUP
                            and command.kind
                            in GROUP_DECISION_COMMANDS)
                        or (message.chat.kind == ChatKind.GROUP
                            and command.kind
                            in GROUP_ADMIN_COMMANDS)):
                    if bare_menu:
                        self._clear_menu_grid_once(message)
                    # _run_control_command owns dispatch+send (and
                    # the needs-brain escalation: False falls
                    # through to the brain turn below).
                    if self._run_control_command(message, command):
                        return
                else:
                    self._bump("controls")
                    _log.info("command gate: denied /%s from %s in %s "
                              "(personal scope, non-owner)",
                              command.kind, message.sender or "?",
                              message.chat.key)
                    # Access-path learning, true label: a stranger's
                    # denied personal control is a denied slice,
                    # never a competence success/failure.
                    self._record_command_outcome(
                        command.kind, False, 0.0, status="denied")
                    from ...social.chat.design import (
                        frame_refusal as _frame_refusal)

                    refusal = _frame_refusal(
                        _PUBLIC_BOT_NOT_AVAILABLE, command.kind)
                    try:
                        self._typing_for(message.chat, refusal)
                        self.gateway.send(message.chat.platform,
                                          message.chat, refusal)
                        self._record_command_answer(message)
                    except Exception:  # noqa: BLE001
                        _log.warning("command gate reply failed")
                    return
        # WisdomKeeper practice sessions own their chats while live: plain
        # words (pause/resume/stop) steer the run and the reply after a
        # session closes is journaled. Only active sessions and pending
        # journal prompts intercept — everything else falls through to
        # normal flow untouched.
        if message.incoming:
            wisdom_reply = self._wisdom_incoming(message.chat.key, message.text)
            if wisdom_reply is not None:
                try:
                    self.gateway.send(message.chat.platform, message.chat,
                                      wisdom_reply)
                except Exception:  # noqa: BLE001
                    _log.exception("wisdom reply send failed")
                return
        # Explicit-override (user directive 2026-10-07): the owner saying
        # "send it" right after a draft preview sends that draft with no
        # re-confirmation. Owner chats only; never fires without an armed
        # draft, and the draft preview already showed the exact payload.
        if message.incoming and self._is_operator(message):
            try:
                from ..email_triage import check_explicit_send

                send_reply = check_explicit_send(message.text,
                                                 context=self.context)
            except Exception as e:
                record_failure("runtime.PartnerRuntime._process_inner:1294", e)
                send_reply = None
            if send_reply is not None:
                try:
                    self.gateway.send(message.chat.platform, message.chat,
                                      send_reply)
                except Exception:  # noqa: BLE001
                    _log.warning("explicit-send reply failed")
                return
        # Control commands: from the console or the owner chat, a *known*
        # slash command is a command, not conversation. Unknown slashes and
        # stray / from non-operators fall through to her as ordinary text.
        # Route 1 (regression fix, 2026-11-14): the branch requires an
        # INBOUND turn. An own-echo (incoming=False — the owner's own
        # message as the MTProto stream reports it back) is ledger
        # bookkeeping only (#28) and must never execute as a command:
        # before 4f0f3518 the userbot adapter dropped non-self-chat
        # outgoing events, so the userbot runtime never saw these
        # commands at all. Every live command turn is inbound — the
        # Bot API, the Telethon inbound path, the self-chat path
        # (_handle_inbound builds incoming=True), the WhatsApp
        # owner-command turn, the local console — so no carve-out
        # is needed. The first slash branch above already requires
        # incoming; this closes the same hole for the operator
        # branch, the only turn consumer that did not.
        if (message.incoming
                and message.text.strip().startswith("/")
                and self._is_operator(message)):
            from ...social.chat.control import parse_control

            _parsed = parse_control(message.text)
            # One command, one handling, across surfaces: an own
            # echo can be another surface's command (the owner's
            # /play in the BOT's DM arrives here through the
            # userbot and used to mint a second job). Standing
            # down is silent — the owning surface answers. A
            # "defer" verdict is the dupfix2 shape: this surface
            # cannot prove the primary claimed it (no shared
            # ledger, no sibling adapter), so it waits to SEE the
            # primary's answer in the room instead of guessing.
            if _parsed is not None:
                _arb = self._command_arbitration(message, _parsed)
                if _arb == "defer":
                    self._bump("controls")
                    if self._defer_peer_command(message, _parsed):
                        _log.info(
                            "command /%s in %s defers on %s — waiting to "
                            "see whether the bot answers",
                            _parsed.kind, message.chat.key,
                            message.chat.platform)
                        return
                    # Unkeyable: the deferral could not be
                    # registered, so the command cannot be delayed
                    # safely. A "defer" verdict is NOT a stand-down
                    # when the deferral was never registered — fall
                    # through to _run_control_command below instead
                    # of vanishing. EXCEPT in an identified peer
                    # bot's DM (video-defects, 2026-11-19): the peer
                    # IS the DM's other participant and its own
                    # intake handles the command — handling here as
                    # well is the double the owner screenshotted, so
                    # the verdict stands down instead.
                    if self._peer_dm_owns_command(message):
                        _log.warning(
                            "command /%s in %s is unkeyable — "
                            "deferral refused, but the peer owns "
                            "this DM — standing down without "
                            "handling", _parsed.kind,
                            message.chat.key)
                        return
                    _log.warning(
                        "command /%s in %s is unkeyable — deferral "
                        "refused, handling at once instead of "
                        "vanishing", _parsed.kind, message.chat.key)
                    if self._group_bot_verified_present(message):
                        _log.warning(
                            "command /%s in %s is unkeyable — "
                            "deferral refused, but the bot is "
                            "verified in this group — standing "
                            "down without handling", _parsed.kind,
                            message.chat.key)
                        return
                if _arb == "down":
                    self._bump("controls")
                    _log.info(
                        "command /%s in %s stands down on %s — another "
                        "surface owns it", _parsed.kind, message.chat.key,
                        message.chat.platform)
                    return
            if _parsed is not None:
                # Escalation (command router, two paths): False
                # means the handler needs the brain's judgment —
                # fall through to the brain turn below instead of
                # returning. The brain turn answers; nothing is
                # silent and nothing thin is sent.
                if self._run_control_command(message, _parsed):
                    return
        # Armed asks (button-fix lanes 1 + 3): a review card's
        # Schedule/Edit tap — or a proposals Deny tap on an
        # upgrade ticket, which arms a reason ask — waits on the
        # owner's next non-command message in this chat, and that
        # message IS its answer: it completes the act (the
        # schedule lands with its time; the revision replaces the
        # draft's content; the denial lands with its reason
        # recorded). Checked BEFORE the explicit-post override
        # below: an armed ask names its target, while the
        # override would act on the first pending one it finds.
        if (message.incoming and self._is_operator(message)
                and not message.text.strip().startswith("/")):
            try:
                ask_reply = self._draft_ask_answer(message)
                if ask_reply is None:
                    ask_reply = self._proposal_ask_answer(message)
                if ask_reply is None:
                    ask_reply = self._trendops_ask_answer(message)
            except Exception:  # noqa: BLE001 - an ask never eats chat
                _log.exception("ask answer failed")
                ask_reply = None
            if ask_reply is not None:
                self._bump("controls")
                try:
                    self.gateway.send(message.chat.platform, message.chat,
                                      ask_reply)
                except Exception:  # noqa: BLE001
                    _log.warning("draft ask reply send failed")
                return
        # Build-map #43 — the explicit-override rule (user's standing
        # directive 2026-10-07): the owner's explicit "post this" / "send
        # it" / "post at 6" / "publish now" / "reply now" means EXECUTE
        # immediately. No re-confirmation, no hesitation, no policy text.
        # Owner-DM/operator only; never fires on other people's messages.
        if (message.incoming and self._is_operator(message)
                and not message.text.strip().startswith("/")):
            try:
                override_reply = self._explicit_post_override(message)
            except Exception:  # noqa: BLE001 - the override must never eat chat
                _log.exception("explicit-post override failed")
                override_reply = None
            if override_reply is not None:
                # dupfix3: an override reply is still one
                # conversational turn for one message identity —
                # claim it before sending, so a byte-identical
                # repeat inside the window is held instead of
                # re-firing the override.
                if self._reply_already_claimed(message):
                    self._bump("reply_claim_held")
                    _log.info(
                        "reply claim: override repeat held in %s "
                        "(id=%s) — already answered",
                        message.chat.key,
                        str(getattr(message, "message_id", "") or ""))
                    return
                self._bump("controls")
                try:
                    self._typing_for(message.chat, override_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      override_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("explicit-post reply send failed: %s", exc)
                return
        # Build-map #49: conversational money — "send 5k to Mama" is a
        # first-class chat primitive (owner only). Guard warnings surface
        # here with [Send anyway] [Cancel]; biometric gates the movement.
        if (message.incoming and self._is_operator(message)
                and not message.text.strip().startswith("/")):
            try:
                money_reply = self._money_send_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("money-send hook failed")
                money_reply = None
            if money_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, money_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      money_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("money-send reply send failed: %s", exc)
                return
        # Build-map #58: "make me a song about X" → full vocal pipeline
        # (bed + DiffSinger + RVC + master). Owner only, non-slash.
        if (message.incoming and self._is_operator(message)
                and not message.text.strip().startswith("/")):
            try:
                song_reply = self._music_full_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("music-full hook failed")
                song_reply = None
            if song_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, song_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      song_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("music-full reply send failed: %s", exc)
                return
        # Build-map #71: "track this flight for me" → price watcher.
        # Owner only, non-slash. The retail price hook runs first:
        # a product "track the price ..." line would otherwise be
        # eaten by the flight hook (CamelCamelCamel #22).
        if (message.incoming and self._is_operator(message)
                and not message.text.strip().startswith("/")):
            try:
                price_reply = self._price_watch_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("price watch hook failed")
                price_reply = None
            if price_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, price_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      price_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("price watch reply send failed: %s", exc)
                return
            # AccountKiller (#28): "how do I delete my X account?"
            # → the runbook; "close my X" → walk it with the owner.
            # Owner only, non-slash, never eats chat.
            try:
                delete_reply = self._delete_guide_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("delete guide hook failed")
                delete_reply = None
            if delete_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, delete_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      delete_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("delete guide reply send failed: %s", exc)
                return
            try:
                snapshot_reply = self._snapshot_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("snapshot hook failed")
                snapshot_reply = None
            if snapshot_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, snapshot_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      snapshot_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("snapshot reply send failed: %s", exc)
                return
            # MusicForProgramming (#31): "put on a coding mix" /
            # "focus music, darker" → focus session + mix, first
            # track playing. Owner only, non-slash, never eats chat.
            try:
                focus_reply = self._focus_mix_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("focus mix hook failed")
                focus_reply = None
            if focus_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, focus_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      focus_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("focus mix reply send failed: %s", exc)
                return
            try:
                radio_reply = self._radio_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("radio hook failed")
                radio_reply = None
            if radio_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, radio_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      radio_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("radio reply send failed: %s", exc)
                return
            # Film / motion / artist surface (lane 95): "show me the
            # film project <name>" / "show the artist scene <name>"
            # → the matching verb. Owner only, non-slash, never eats
            # chat — the parsers match known names only.
            try:
                film_reply = self._film_surface_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("film surface hook failed")
                film_reply = None
            if film_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, film_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      film_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("film surface reply send failed: %s", exc)
                return
            # Studio photo editor (lane 117): "open this photo
            # <path.psd>" / "edit this photo <name>" → the
            # matching /photo verb. Owner only, non-slash, never
            # eats chat — the parser matches a .psd path or a
            # known open document only.
            try:
                photo_reply = self._photo_surface_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("photo surface hook failed")
                photo_reply = None
            if photo_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, photo_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      photo_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("photo surface reply send failed: %s", exc)
                return
            try:
                union_reply = self._union_catalog_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("union catalogue hook failed")
                union_reply = None
            if union_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, union_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      union_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("union catalogue reply send failed: %s", exc)
                return
            try:
                track_reply = self._track_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("track hook failed")
                track_reply = None
            if track_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, track_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      track_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("track reply send failed: %s", exc)
                return
            # Build-map #72: forwarded booking confirmation → itinerary.
            try:
                trip_reply = self._trip_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("trip hook failed")
                trip_reply = None
            if trip_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, trip_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      trip_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("trip reply send failed: %s", exc)
                return
            # Producer NL: "make me something for the gym" -> compose;
            # "I like this" / "too slow" right after a production -> feedback.
            # Owner only, non-slash, never eats chat.
            try:
                produce_reply = self._produce_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("produce hook failed")
                produce_reply = None
            if produce_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, produce_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      produce_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("produce reply send failed: %s", exc)
                return
            # /play pick-list: a bare number reply ("3") right after a
            # vague /play resolves the pending pick-list choice and
            # downloads that track — old-school WhatsApp-bot style.
            # Owner only, non-slash, never eats chat.
            try:
                pick_reply = self._button_pick_hook(message)
            except Exception:  # noqa: BLE001 - the hook must never eat chat
                _log.exception("button-pick hook failed")
                pick_reply = None
            if pick_reply is None:
                try:
                    pick_reply = self._play_pick_hook(message)
                except Exception:  # noqa: BLE001 - the hook must never eat chat
                    _log.exception("play-pick hook failed")
                    pick_reply = None
            if pick_reply is not None:
                self._bump("controls")
                try:
                    self._typing_for(message.chat, pick_reply)
                    self.gateway.send(message.chat.platform, message.chat,
                                      pick_reply)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("play-pick reply send failed: %s", exc)
                return
        # Helpdesk hooks (help bot): unknown slash commands get a
        # did-you-mean card and explicit how-do-I questions get
        # the command — instead of falling into conversation and
        # a brain guess. Configurable (NM_HELP_UNKNOWN_MODE /
        # NM_HELP_NL_MODE off|suggest|auto); groups only when the
        # sender is the operator or the command is addressed to
        # this bot, so rooms are never spammed. Channels never
        # reach here. A hook failure never eats chat.
        if message.incoming and message.chat.kind in (
                ChatKind.DM, ChatKind.GROUP):
            _help_text = (message.text or "").strip()
            _help_reply = None
            try:
                if _help_text.startswith("/"):
                    from ...social.chat.control import parse_control
                    if parse_control(_help_text) is None and (
                            message.chat.kind == ChatKind.DM
                            or self._is_operator(message)
                            or "@" in _help_text.split()[0]):
                        _help_reply = self._help_unknown_reply(
                            _help_text, message.chat.key, message)
                else:
                    _help_reply = self._help_nl_reply(message)
            except Exception:  # noqa: BLE001 — hook never eats chat
                _log.exception("helpdesk hook failed")
                _help_reply = None
            if _help_reply is not None:
                self._bump("controls")
                try:
                    self._send_control_reply(
                        message, _help_reply, command_kind="help")
                except Exception:  # noqa: BLE001
                    _log.warning("helpdesk reply send failed")
                return
        # Conversational exactly-once (reply claims, 2026-11-06):
        # everything above this seam has OBSERVED the message
        # (housekeeping, personal-surface hooks, persistence,
        # command arbitration); everything below GENERATES a
        # conversational reply (Core Mind, the brain, the delayed
        # path). One platform message identity gets one turn at
        # that generation: a redelivery — bridge replay inside the
        # stale window, adapter seen-set lost to a restart — is
        # held here instead of answering twice. (The owner's
        # Telegram, 2026-11-06: the same photo processed twice
        # sent the same line twice in one minute.) The delayed
        # reply is part of the same claimed turn and never
        # re-enters this seam.
        if self._reply_already_claimed(message):
            self._bump("reply_claim_held")
            _log.info(
                "reply claim: redelivered message held in %s "
                "(id=%s) — already answered",
                message.chat.key,
                str(getattr(message, "message_id", "") or ""))
            return
        # wave 87: the Core Mind. A natural-language goal in the owner's DM
        # routes to the right organ (research, builder, browser, downloader,
        # missions, games). Structurally owner-DM-only: in every other chat
        # this returns None and the message falls through to conversation.
        if message.incoming and not message.text.strip().startswith("/"):
            try:
                mind_reply = self.mind.handle(
                    message.text, message=message, chat_key=message.chat.key)
            except Exception:  # noqa: BLE001 - the mind must never eat the chat
                _log.exception("core mind failed on %s", message.chat.key)
                mind_reply = None
            if mind_reply is not None:
                self._bump("controls")
                _log.info("core mind routed %r in %s",
                          message.text[:40], message.chat.key)
                # The fast path skips the brain (zero model calls) — but the
                # turn still counts: persist it and run the downstream hooks
                # (curator, training pairs) so history never silently gaps.
                try:
                    self.brain.note_fast_turn(message, mind_reply)
                except Exception as exc:  # noqa: BLE001 - never eat the chat
                    _log.warning("fast turn hook failed: %s", exc)
                self._send_mind_reply(message, mind_reply)
                return
        # While the brain works, the indicator stays up (own thread — the
        # model call must not be delayed by a blocking typing window).
        # In groups she only speaks when addressed — decide BEFORE showing
        # any typing indicator, so a message she'll stay quiet on never
        # flashes "typing..." with no reply after it.
        keepalive_stop = threading.Event()
        _will_answer = (
            message.chat.kind != ChatKind.GROUP
            or self.brain.should_speak_in_group(message)
        )
        if _coalesce_hold:
            # Coalesced burst: this message was understood + recorded
            # and its intake ran; its reply comes with the batch's
            # one brain turn on the last message. No brain turn, no
            # send, and no typing keepalive for a turn that will not
            # reply on its own.
            return
        if self.settings.partner.typing_while_thinking and not self.dry_run and _will_answer:
            threading.Thread(
                target=self._typing_keepalive,
                args=(message.chat, keepalive_stop),
                name=f"typing-keepalive-{message.chat.key}",
                daemon=True,
            ).start()
        try:
            # Per-turn extras: snapshot THIS turn's attachments / open
            # document / open link into the thread-local slot right
            # before the brain turn, so a parallel turn's media cannot
            # leak into this turn's answers (and vice versa).
            # Failure-isolated: a snapshot error falls back to the
            # shared extras, it never blocks the turn.
            try:
                from ...core.turn_extras import snapshot_turn_extras
                snapshot_turn_extras(self.context)
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime.PartnerRuntime.snapshot_extras", exc)
            outcome = self.brain.handle_message(message)
        except Exception as exc:  # noqa: BLE001
            self._bump("errors")
            _log.exception("brain failed on %s: %s", message.chat.key, exc)
            keepalive_stop.set()
            return
        finally:
            keepalive_stop.set()
        if not outcome.parts:
            if outcome.presence.delay_seconds > 0:
                self._schedule_delayed(message, outcome.presence)
            return
        self._bump("replies")
        self._send_reply(message, outcome.parts,
                         degraded=outcome.degraded,
                         degraded_note=outcome.degraded_note)
        # Two-tier memory (build-map #36): opt-in parallel layer. Runs AFTER
        # the reply is sent and AFTER all existing memory work — it never
        # replaces or precedes the trusted recall path.
        self._two_tier_observe(message, outcome)

    def _two_tier_observe(self, message: Any, outcome: Any) -> None:
        """Feed one exchange to the two-tier memory layer. Opt-in via
        ``memory.two_tier_enabled`` (default off). Never raises — a memory
        failure must never break chat."""
        try:
            mem_settings = getattr(self.settings, "memory", None)
            if not getattr(mem_settings, "two_tier_enabled", False):
                return
            if not getattr(message, "incoming", False):
                return
            user_text = (getattr(message, "text", "") or "").strip()
            parts = getattr(outcome, "parts", None) or []
            reply_text = "\n".join(str(p) for p in parts).strip()
            if not user_text and not reply_text:
                return
            from ...memory.tiers import TwoTierMemory
            if self._two_tier is None:
                # BM25 recall spine: the documents/ types are injected
                # into HybridMemoryIndex (memory L3 never imports
                # documents L4); see nomorals/memory/hybrid.py.
                from ...documents.index import DocumentIndex
                from ...documents.model import Document, Section
                from ...memory.hybrid import HybridMemoryIndex
                self._two_tier = TwoTierMemory(
                    settings=self.settings, llm_fn=self._two_tier_llm,
                    hybrid_index_factory=lambda: HybridMemoryIndex(
                        index_factory=DocumentIndex,
                        document_factory=Document,
                        section_factory=Section))
            exchange = f"user: {user_text}\ndevon: {reply_text}"
            self._two_tier.observe(exchange, tags=f"chat:{message.chat.platform}")
        except Exception:  # noqa: BLE001 — memory never breaks chat
            _log.exception("two-tier observe failed")

    def _two_tier_llm(self, prompt: str) -> str:
        """Synchronous LLM call for the Muninn extraction pass."""
        from ...llm.base import Message, SamplingParams
        # Bounded (hang-fix 2026-12-13): this call used to run with no
        # timeout_s at all, so a stalled provider chain could wedge
        # the chat-pool worker running the turn forever. 120 s matches
        # the tool-loop model budget.
        response = brain_for(self.context).chat(
            [Message.system("Output JSON only. No prose around it."),
             Message.user(prompt)],
            SamplingParams(temperature=0.2, max_tokens=500),
        task_kind="chat", timeout_s=120.0)
        if not response.ok or not response.text:
            raise RuntimeError(response.error or "empty LLM response")
        return response.text

    def _schedule_delayed(self, message: ChatMessage, presence: Presence) -> None:
        """She's busy: the reply lands later, on its own daemon thread.

        A dedicated thread (not the chat pool) — a half-hour gap must not
        occupy one of the ``max_parallel_chats`` workers. The brain's state
        already heard the message; ``deliver_reply`` only generates + sends.
        """
        delay = presence.delay_seconds

        def _job() -> None:
            try:
                if self._stopped.is_set():
                    return
                time.sleep(delay)
                if self._stopped.is_set():
                    return
                try:
                    outcome = self.brain.deliver_reply(message)
                    if outcome.parts:
                        self._bump("replies")
                        self._send_reply(
                            message, outcome.parts,
                            degraded=outcome.degraded,
                            degraded_note=outcome.degraded_note)
                except Exception:  # noqa: BLE001 - a late reply must not crash the thread
                    _log.exception("delayed reply for %s failed", message.chat.key)
            finally:
                self._release_db_thread()

        threading.Thread(target=_job, name=f"delayed-reply-{message.chat.key}", daemon=True).start()

    def _synthesize_voice_part(self, text: str) -> str:
        """Synthesize one voice-reply part → path to an .ogg voice note.

        Routes through the voice degradation ladder when the error
        system is wired: rung 0 is the real TTS engine (injected at
        the composition root), rung 1 is the silent rung — a TTS
        failure raises :class:`_VoiceUnavailable` carrying the ladder's
        honesty clause, so the text fallback in :meth:`_send_voice_reply`
        can say WHY the reply is text. Without a wired ladder the
        direct synthesis call runs, exactly as before.
        """
        from ...voice.pingpong import synthesize_voice_reply

        ladder = None
        es = getattr(self.context, "error_system", None)
        if es is not None:
            try:
                ladder = es.ladders.get("voice")
            except Exception as e:
                record_failure("runtime.PartnerRuntime._synthesize_voice_part", e)
                ladder = None
        if ladder is None:
            return synthesize_voice_reply(self.context, text)
        result, meta = ladder.call(text, context=self.context)
        if isinstance(result, dict) and result.get("ok") \
                and result.get("path"):
            return str(result["path"])
        note = ""
        if isinstance(meta, dict):
            note = str(meta.get("honesty") or "")
        if isinstance(result, dict):
            note = note or str(result.get("note") or "")
        raise _VoiceUnavailable(note)

    def _send_voice_reply(self, message: ChatMessage,
                            parts: list[str]) -> bool:
        """Reply with voice note(s).  True when at least one went out.

        Shows the "recording voice" indicator (not "typing") for the
        actual length of the note, and sends it as a voice bubble.

        If TTS/ffmpeg throws part-way through, the failed part and every
        part after it fall back to TEXT — a mid-reply voice failure must
        never silently drop the rest of the reply.
        """
        from ...social.chat.voice_transport import send_voice_note
        from ...voice.pingpong import ogg_duration
        sent_any = False
        part_list = list(parts or [])
        for idx, part in enumerate(part_list):
            text = (part or "").strip()
            if not text:
                continue
            try:
                ogg_path = self._synthesize_voice_part(text)
                # recording indicator matches the note's real length —
                # unless this chat has the typing simulation off (owner
                # order: userbot owner DM + personal bot send at once).
                if self._typing_enabled(message.chat):
                    try:
                        secs = max(1.0, min(60.0, ogg_duration(ogg_path)))
                        self.gateway.typing(message.chat.platform, message.chat,
                                            seconds=secs, action="recording")
                    except Exception as e:
                        record_failure("runtime.PartnerRuntime._send_voice_reply", e)
                adapter = self.gateway._adapter_for(message.chat.platform)
                if adapter is None or self.gateway.dry_run:
                    return sent_any
                # The shared voice transport owns the send: it converts,
                # uses the surface's native voice type, and reports a
                # voice note only when a real bubble landed (a rejected
                # bubble degrades to a labelled file inside the
                # transport — still "went out", but never AS a voice
                # note in the log or anywhere else).
                delivery = send_voice_note(adapter, message.chat, ogg_path)
                if delivery.ok:
                    sent_any = True
                    if delivery.voice_note:
                        _log.info("voice reply sent in %s", message.chat.key)
                    else:
                        _log.warning(
                            "voice reply for %s went out as a file, "
                            "not a voice note: %s",
                            message.chat.key, delivery.reason)
                else:
                    # The transport delivered nothing for this part —
                    # treat it like a synthesis failure (the except
                    # below): this part and everything after it fall
                    # back to text instead of vanishing silently.
                    raise RuntimeError(
                        f"voice send failed: {delivery.reason}")
            except Exception as exc:  # noqa: BLE001 - fall back to text
                _log.warning("voice reply failed, falling back to text: %s",
                             exc)
                # When the degradation came through the voice ladder,
                # its honesty clause rides on the first text part — the
                # chat is told the reply is text because voice is down,
                # not left to guess.
                honesty_note = str(getattr(exc, "honesty_note", "") or "")
                note_pending = bool(honesty_note)
                for rest in part_list[idx:]:
                    rest_text = (rest or "").strip()
                    if not rest_text:
                        continue
                    if note_pending:
                        rest_text = f"{honesty_note}\n{rest_text}"
                        note_pending = False
                    try:
                        tts_result = self.gateway.send(
                            message.chat.platform, message.chat, rest_text)
                        if tts_result.ok:
                            sent_any = True
                    except Exception:  # noqa: BLE001 - degraded but not silent
                        _log.exception("voice-fallback text send failed")
                return sent_any
        return sent_any

    def _get_brain_gate(self) -> BrainGate:
        """The competence-gate state, built on first use.

        ``__init__`` sets it; the getattr covers runtimes assembled
        without ``__init__`` (test fixtures that hand-wire a brain).
        """
        gate = getattr(self, "_brain_gate", None)
        if gate is None:
            gate = BrainGate()
            self._brain_gate = gate
        return gate

    def _reply_already_answered(self, message: ChatMessage) -> str:
        """Pre-send already-answered check (defect (a)): the reason
        this exact message was already answered while this turn was
        generating, or "" when it was not.

        A peer post quoting this message was observed in the room,
        or the owner answered it (ledger). Deliberately message-id
        scoped, NOT the brain's newer-row guard: that guard belongs
        at handle START (where it already is) — at send time it
        would wrongly kill live-discussion replies, because an
        earlier message's reply legitimately lands while a later
        message's turn is still generating. Redelivery doubles are
        already stopped at generation time by the reply-claim seam
        in _process_inner. Never raises: a check fault fails OPEN
        (send) — a double is better than a silence — and is logged."""
        try:
            message_id = str(getattr(message, "message_id", "") or "")
            if message_id and self._already_answered_in_room(
                    message.chat.key, message_id):
                return "peer answered in room"
        except Exception as exc:  # noqa: BLE001 - check faults fail open
            record_failure(
                "runtime.PartnerRuntime._reply_already_answered", exc)
        try:
            why = self.brain._owner_already_replied(message)
            if why:
                return f"owner answered ({why})"
        except Exception as exc:  # noqa: BLE001 - check faults fail open
            record_failure(
                "runtime.PartnerRuntime._reply_already_answered", exc)
        return ""

    def _send_reply(self, message: ChatMessage, parts: list[str], *,
                    degraded: bool = False,
                    degraded_note: str = "") -> None:
        # Competence gate (brain_gate): a PERSONAL-surface reply the
        # degraded brain produced from its template bank — no model
        # rung answered — is never sent AS the owner. The inbound
        # turn was already observed and persisted upstream; only the
        # reply is held, journaled once per degraded episode, and
        # replies resume automatically on the first healthy send.
        # Control/command replies never cross this seam. Bot-surface
        # replies are out of scope (theirs is degraded liveness, not
        # impersonation) and pass regardless of brain state.
        gate = self._get_brain_gate()
        # Every observed outcome feeds the gate's degraded state —
        # unsolicited-send paths (Notifier pushes, greetings) consult
        # it before speaking as the owner between live turns.
        gate.observe_outcome(degraded)
        if degraded and is_personal_platform(message.chat.platform):
            gate.note_hold(platform=message.chat.platform,
                           chat_key=message.chat.key,
                           note=degraded_note)
            return
        if not degraded:
            gate.note_healthy()
        # Deliberation hold (reply_guard, 2026-11-06): the third
        # check of this one gate. A healthy model can still leak its
        # raw deliberation as the "reply" — reasoning inlined into
        # the content channel, untagged, narrating the conversation
        # ("the user seems to be continuing… let me re-read…") — and
        # neither the competence gate (the brain WAS competent) nor
        # the scaffold guard (no scaffold furniture) stops it. On
        # personal surfaces, where Devon speaks AS the owner, a
        # deliberation-shaped part is HELD: journaled, counted, and
        # never sent — and a turn whose every part is held resolves
        # to silence, never a substitute line. Bot surfaces are out
        # of scope (her own voice, her own chats) and control/command
        # replies never cross this seam.
        if is_personal_platform(message.chat.platform):
            parts, held = guard_deliberation_parts(
                parts, platform=message.chat.platform,
                chat_key=message.chat.key)
            if held:
                self._bump("deliberation_held", held)
            if not parts:
                return
        # Pre-send already-answered check (defect (a)): a parallel
        # turn — or the owner, or a peer — may have answered this
        # exact message while this turn was generating. Sending
        # anyway would double up. The skip is recorded (bump +
        # log), never silent; the message itself was already
        # understood + recorded at intake.
        _answered_why = self._reply_already_answered(message)
        if _answered_why:
            self._bump("already_answered_skips")
            _log.info("reply to %s in %s skipped, already answered: %s",
                      str(getattr(message, "message_id", "") or ""),
                      message.chat.key, _answered_why)
            return
        # Send-boundary scaffold guard (reply_guard): the model's raw
        # analysis of the incoming message is not a reply and must
        # never reach a chat — least of all a personal-account surface
        # where she posts AS the owner. Runs before EVERY outbound
        # branch below (voice included: a scaffold must not be spoken
        # either). Clean parts pass untouched; a fully-scaffolded turn
        # resolves to one in-character reaction, journaled in the
        # partner failure ledger.
        parts = guard_reply_parts(
            parts, kind=message.chat.kind, rng=self.brain.presence_rng)
        if not parts:
            return
        # Voice-note ping-pong (outbound): the user spoke, so Devon answers
        # in voice.  Best-effort — any TTS/ffmpeg failure falls back to the
        # normal text path below. Per-chat voice toggle wins: with voice
        # off in this chat, replies stay text.
        if message.meta.get("voice_in"):
            from ..features import feature_enabled as _fe
            if (_fe(self.context, "voice")
                    and not _chat_modes_is_feature_disabled(
                        message.chat.key, "voice")
                    and self._send_voice_reply(message, parts)):
                return
        # Voice conversation mode: chat explicitly set to voice — replies go
        # out as voice notes even when the input was typed. Per-chat voice
        # toggle wins over the mode: voice off means text replies.
        try:
            from ...voice.conversation import voice_mode_on
            if (voice_mode_on(message.chat.key)
                    and not _chat_modes_is_feature_disabled(
                        message.chat.key, "voice")):
                if self._send_voice_reply(message, parts):
                    return
        except Exception as e:
            record_failure("runtime.PartnerRuntime._send_reply", e)
        partner_cfg = self.settings.partner
        values = self.brain.mood.current().values
        # Typing indicator on every kind of chat, per part: each chunk of a
        # split reply gets its own realistic, length-scaled typing run —
        # except chats where the owner ordered the simulation off
        # (userbot owner DM + personal bot: send at once, no delay).
        typing_on = (
            self._typing_enabled(message.chat)
            and (message.chat.kind != ChatKind.GROUP
                 or partner_cfg.typing_in_groups)
        )
        _log.info("_send_reply: %d part(s), typing_on=%s, chat=%s",
                  len(parts), typing_on, message.chat.key)
        try:
            send_failed = False
            for i, part in enumerate(parts):
                if i and typing_on:
                    # Between parts: a breath, a re-think, thumbs back on the
                    # keys. The configured delay is a base, not a metronome.
                    # Same simulation as the indicator — off where the
                    # owner ordered it off, so parts land back-to-back.
                    delay = partner_cfg.part_delay_seconds * self.brain.presence_rng.uniform(0.6, 2.4)
                    _log.debug("_send_reply: sleeping %.1fs between parts", delay)
                    time.sleep(delay)
                if typing_on:
                    # Human typing pace: the indicator stays up as long as it
                    # takes to actually type THIS part — length- and
                    # mood-dependent, jittered (presence.human_typing_seconds).
                    typing_seconds = human_typing_seconds(
                        part,
                        mood=values,
                        rng=self.brain.presence_rng,
                        minimum=partner_cfg.typing_seconds,
                        cap=partner_cfg.typing_cap_seconds,
                    )
                    _log.info("_send_reply: calling typing for part %d/%d, seconds=%.1f, text_len=%d",
                              i+1, len(parts), typing_seconds, len(part))
                    typing_result = self.gateway.typing(
                        message.chat.platform, message.chat,
                        seconds=typing_seconds,
                    )
                    _log.info("_send_reply: typing returned %s", typing_result)
                # Conversational replies are NEVER stamped or
                # otherwise mutated at this boundary: the personal-
                # surface constitution (brain-gate + reply-guard
                # pins, post-2026-11-04 harm) is byte-identical
                # passage — Devon speaking as the owner in his own
                # chats carries no brand, on any surface.  The
                # always-present stamp (owner law, 2026-11-05)
                # governs SYSTEM/PRESENTED output: control replies
                # (_send_control_reply), scheduled reporters and
                # presented cards carry it; free conversation does
                # not.
                send_text = part
                result = self.gateway.send(
                    message.chat.platform, message.chat, send_text,
                    # Quote anchoring (presentation Phase 1): a
                    # reply quotes the message it answers — the
                    # TRIGGER's own id, the same rule as
                    # _send_control_reply. message.reply_to is NOT
                    # the trigger: on WhatsApp it is the id of the
                    # message the trigger itself quoted, so anchoring
                    # to it quoted the wrong message (often Devon's
                    # own, or the owner's) — or nothing at all for a
                    # plain trigger (2026-12-04, "The O-Fam" group).
                    # reply_to survives only as a fallback when the
                    # trigger carries no id (defensive; never in
                    # practice).
                    reply_to=(str(getattr(message, "message_id", "")
                                  or "") or message.reply_to or ""),
                    # A live turn's reply, first dispatch attempt:
                    # send-once guards must never swallow it.
                    fresh=True,
                )
                _log.info("_send_reply: send part %d/%d, ok=%s", i+1, len(parts), result.ok)
                if not result.ok:
                    send_failed = True
                    _log.warning("send failed on %s: %s", message.chat.platform, result.error)
                    self._note_offline_send_failure(result.error or "")
            if not send_failed:
                # First fully-successful send after a failure is the
                # reconnect signal: clear the offline observation and
                # flush anything the offline host queued (fast path —
                # the 5-minute tick is the backstop, not the driver).
                self._note_offline_send_success()
        except Exception as exc:  # noqa: BLE001
            _log.exception("send loop failed: %s", exc)
            self._note_offline_send_failure(str(exc))

    def _note_offline_send_failure(self, error: str) -> None:
        """Feed a send failure to the offline host's observation.

        Never raises — an observation must never break a send.
        """
        try:
            host = getattr(self, "_offline_host", None)
            if host is not None:
                host.note_send_failure(error)
        except Exception:  # noqa: BLE001 - observation is best-effort
            pass

    def _note_offline_send_success(self) -> None:
        """Feed a fully-successful send loop to the offline host.

        Clears the offline observation and, when the host has queued
        work, drains it now (the reconnect fast path). Never raises.
        """
        try:
            host = getattr(self, "_offline_host", None)
            if host is None or not host.is_offline:
                return
            host.note_send_success()
            if host.queue.count_pending():
                from ..notifier import Notifier

                host.drain(gateway=self.gateway,
                           notifier=Notifier(self.context, self.gateway))
        except Exception as exc:  # noqa: BLE001 - the fast path is best-effort
            _log.debug("offline fast-path drain skipped: %s", exc)

    def _offline_feature_refusal(self, matrix_feature: str) -> str | None:
        """Honest refusal for an offline-blocked feature, or None.

        The matrix consult behind the ``/search`` / ``/news`` gates:
        when the host has observed the transport down and the matrix
        says ``matrix_feature`` is ``unavailable`` offline, the reply
        says so instead of running the feature into a dead network.
        Degraded features (email) return None — they queue, they do
        not refuse.
        """
        host = getattr(self, "_offline_host", None)
        if host is None:
            return None
        status = host.feature_status(matrix_feature)
        if not status["offline"] or status["allowed"]:
            return None
        note = status.get("note") or "needs the network."
        return f"offline — {matrix_feature} is unavailable: {note}"

    # ── lifecycle ────────────────────────────────────────────────────────────
    def start(self) -> list[str]:
        if not self.dry_run:
            # Boot mission resumption kicks off BEFORE the gateway
            # begins dispatch: its claims must land before any
            # /mission status read can reconcile-flip a crashed
            # mission to FAILED (after which resume is a no-op). The
            # sweep runs on a background thread — startup and chat
            # readiness are never blocked by it.
            try:
                self._start_boot_mission_resume()
            except Exception as exc:  # noqa: BLE001 - boot must not fail here
                _log.warning("boot mission resume not started: %s", exc)
        # Self-provisioned credentials: bridge vault keys into the env
        # before anything can fail for a missing one. Best-effort — a
        # locked vault skips the bridge, never the boot.
        self._bridge_provisioned_credentials()
        # Self-provisioned native accelerators: build the C++ kernels
        # when they are missing, on a daemon thread — startup and chat
        # readiness are never blocked by a compile (same shape as the
        # boot mission resume above).
        if not self.dry_run:
            try:
                self._start_native_build()
            except Exception as exc:  # noqa: BLE001 - boot never dies here
                _log.warning("native self-provision not started: %s", exc)
        # Self-provisioned font library: stock the full pack when
        # it is missing, on a daemon thread — startup and chat
        # readiness are never blocked by a multi-gigabyte fetch
        # (same shape as the native build above; the stocker
        # resumes a partial build and reports honestly).
        if not self.dry_run:
            try:
                self._start_font_stock()
            except Exception as exc:  # noqa: BLE001 - boot never dies here
                _log.warning("font self-provision not started: %s", exc)
        started = self.gateway.start(self.on_message)
        # Wave 17 idle ticker: labelled useful idle work (file
        # indexing + module cache-warming) fills otherwise-idle
        # farm slices in production.  Cooperative + preemptible —
        # owner/standard work preempts instantly, the ticker only
        # starts a job when no real work is pending, and
        # NM_IDLE_WORK=off is the owner opt-out.  Failure-isolated:
        # idle work never breaks boot or chat.
        try:
            self._start_idle_ticker()
        except Exception as exc:  # noqa: BLE001 - idle never breaks boot
            record_failure("runtime.PartnerRuntime.idle_ticker", exc)
        # Shared bot registry (dupfix3): register this runtime's
        # bot ids and push the merged set into the userbot
        # adapter(s) before any inbound arrives, so the peer-bot
        # guard holds from the first message. Failure-isolated.
        try:
            self._sync_bot_registry()
        except Exception as exc:  # noqa: BLE001 - boot never dies here
            record_failure(
                "runtime.PartnerRuntime.start:bot_registry", exc)
        # Shared claims store, resolved at boot (dupfix4 fix 5):
        # the live "is the store shared?" check is one log grep,
        # not a guess from behaviour after pull.
        try:
            from .command_claims import shared_claims_path

            _log.info(
                "shared claims store: %s (shared=%s)",
                shared_claims_path(), self._claims_are_shared())
        except Exception as exc:  # noqa: BLE001 - boot never dies here
            record_failure(
                "runtime.PartnerRuntime.start:shared_claims_log", exc)
        # WhatsApp cold-start attach (§15): gateway start builds
        # the whatsapp adapter once, against the static config
        # endpoint, and drops it when no bridge is listening yet —
        # an account paired in a PREVIOUS run (registry: linked,
        # its bridge relaunched by the supervisor) would stay
        # conversationally dark until some inbound message drove
        # the housekeeping beat.  Reconcile once here, now that
        # the gateway is live and its builders exist: a qualifying
        # account raises its surface with zero inbound messages.
        # Failure-isolated — the reconcile notes a failure on the
        # account record itself (visible in /pair), and a raise
        # here is recorded, never a broken boot.
        if not self.dry_run:
            try:
                self._sync_whatsapp_surface()
            except Exception as e:  # noqa: BLE001 - attach is
                record_failure(           # never load-bearing
                    "runtime.PartnerRuntime.start:wa_attach", e)
            try:
                # Telegram cold-start attach (§15): same story as
                # WhatsApp — an account paired in a PREVIOUS run
                # would stay conversationally dark until some
                # inbound message drove the housekeeping beat.
                # Reconcile once here, now that the gateway is live.
                self._sync_telegram_surface()
            except Exception as e:  # noqa: BLE001 - attach is
                record_failure(           # never load-bearing
                    "runtime.PartnerRuntime.start:tg_attach", e)
        if self.settings.partner.enabled and not self.dry_run:
            try:
                from ..autonomy import AutonomyAgent

                dm_cap, group_cap = self._tuned_autonomy_caps()
                self._autonomy = AutonomyAgent(
                    self.context, self.brain, self.gateway,
                    mode=self.settings.partner.autonomy_mode,
                    owner_chats=_key_set(self.settings.partner.owner_chats),
                    group_chats=_key_set(self.settings.partner.group_chats),
                    quiet_start=self.settings.partner.quiet_start,
                    quiet_end=self.settings.partner.quiet_end,
                    max_dm_per_day=dm_cap,
                    max_group_per_day=group_cap,
                )
                self._autonomy.start()
            except Exception as exc:  # noqa: BLE001 - autonomy is optional
                _log.warning("autonomy agent failed to start: %s", exc)
                self._autonomy = None
        # Arena: the autonomous research/build loop. ON by default
        # (NM_ARENA_ENABLED=0 turns it off); each cycle re-checks the
        # ``arena`` feature flag and power mode before doing anything.
        self._arena: Any = None
        if getattr(self.settings, "arena", None) is not None \
                and self.settings.arena.enabled and not self.dry_run:
            try:
                from ..arena import Arena

                self._arena = Arena(self.context)
                self._arena.start_loop(notify=self._arena_notify)
            except Exception as exc:  # noqa: BLE001 - arena is optional
                _log.warning("arena failed to start: %s", exc)
                self._arena = None
        # Research: always-on research & suggestions (opt-in via the real
        # `research` feature flag — /features or `nm features`; the
        # per-cycle feature flag + daily cap still apply inside the agent).
        # NOTE: there is no `settings.research` section — the flag lives in
        # kv_store via FeatureRegistry (nomorals/agents/features.py).
        self._research: Any = None
        from ..features import feature_enabled as _research_flag_on
        if _research_flag_on(self.context, "research") and not self.dry_run:
            try:
                from ..notifier import Notifier
                from ..researcher import ResearchAgent

                self._research = ResearchAgent(
                    self.context, notifier=Notifier(self.context, self.gateway)
                )
                self._research.start_loop()
            except Exception as exc:  # noqa: BLE001 - research is optional
                _log.warning("research agent failed to start: %s", exc)
                self._research = None
        # Scheduler: durable at/every/daily jobs (message/tool/command payloads),
        # outcomes published through the notifier.
        self._scheduler: Any = None
        #: The boot-built autonomy stack (UnifiedScheduler + its real
        #: satellites) — ONE shared instance, so the unified-scheduler
        #: tick tool runs due work on the same stack boot registered.
        self._autonomy_stack: Any = None
        sched_settings = getattr(self.settings, "scheduler", None)
        # The job table is durable regardless of the tick-loop switch: we
        # build the scheduler whenever we're live, but only spin its thread
        # when the section is enabled — booting from another process must
        # still see (and idempotently extend) the registered jobs.
        if sched_settings is not None and not self.dry_run:
            try:
                from ..scheduler import Scheduler

                # Resource-aware scheduling: heavy jobs defer (never drop)
                # while the machine is under pressure.  Best-effort — the
                # scheduler runs ungated when no advisor is available.
                _resources = None
                if self._resource_advisor is not None:
                    try:
                        _resources = self._resource_advisor()
                    except Exception as e:
                        record_failure("runtime.PartnerRuntime.start", e)
                        _log.debug("no resource advisor for scheduler",
                                   exc_info=True)
                # NM_SCHEDULER_* env wins over settings at boot
                # (docs/SCHEDULER.md config table).
                import os as _os

                def _env_num(name, fallback, cast=float):
                    raw = (_os.environ.get(name) or "").strip()
                    try:
                        return cast(raw) if raw else fallback
                    except ValueError:
                        _log.warning("bad %s=%r — using %s",
                                     name, raw, fallback)
                        return fallback

                self._scheduler = Scheduler(
                    self.context,
                    gateway=self.gateway,
                    tick_seconds=_env_num(
                        "NM_SCHEDULER_TICK_S",
                        getattr(sched_settings, "tick_seconds", 60.0)),
                    max_concurrent=_env_num(
                        "NM_SCHEDULER_MAX_CONCURRENT",
                        getattr(sched_settings, "max_concurrent", 2), int),
                    wall_seconds=_env_num(
                        "NM_SCHEDULER_WALL_S",
                        getattr(sched_settings, "wall_seconds", 300.0)),
                    resources=_resources,
                    # enabled/tool_grant_mode resolve in ctor:
                    # env NM_SCHEDULER_* > config > default.
                )
                if self._scheduler.enabled:
                    self._scheduler.start()
                else:
                    _log.warning(
                        "scheduler DISABLED (scheduler.enabled=0 / "
                        "NM_SCHEDULER_ENABLED=0): boot jobs register "
                        "and adds succeed, but NOTHING will fire "
                        "until re-enabled + restart")
                # expose to agents: the cognitive loop's cost-aware cadence
                # (wave 63) reschedules its own job through this handle
                self.context.extras["scheduler"] = self._scheduler
                # Scheduler unification (games-classes slice 2): move any
                # rows the retired legacy user scheduler left in its own
                # tables (scheduled_tasks / cron_jobs / reminders) onto
                # this canonical engine, exactly once. Best-effort —
                # migration never breaks boot; unmigratable rows stay
                # listed in health (`nm schedule migrate` retries them).
                try:
                    from ...scheduler.migration import migrate_legacy_jobs

                    _mig = migrate_legacy_jobs(
                        self.context.db, self._scheduler)
                    if _mig.get("migrated") or _mig.get("unmigrated"):
                        _log.warning(
                            "legacy scheduler migration: %d migrated, "
                            "%d already there, %d unmigrated: %s",
                            len(_mig.get("migrated") or []),
                            len(_mig.get("already") or []),
                            len(_mig.get("unmigrated") or []),
                            [u.get("task_id") for u in
                             _mig.get("unmigrated") or []])
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("legacy scheduler migration failed: %s",
                                 exc)
                # Closed-loop self-improvement tick: ON by default
                # (improvement.auto_tick, mode != "off"); run a cycle on a
                # schedule. Idempotent — one durable job by name.
                imp = getattr(self.settings, "improvement", None)
                try:
                    if imp is not None and imp.auto_tick \
                            and imp.mode != "off":
                        _imp_hours = float(
                            getattr(sched_settings, "interval_hours", 6.0)
                            or 6.0)
                        # interval_hours was a deprecated no-op; when
                        # set non-default it now drives this tick
                        # (the ctor also warns). Default stays 6h.
                        self._scheduler.ensure_job(
                            "improvement tick",
                            f"every {_imp_hours:g}h", "tool",
                            {"tool": "improve",
                             "args": {"action": "cycle"}},
                            routine=True)
                    elif imp is not None:
                        from ...scheduler.ensure import remove_job_by_name

                        remove_job_by_name(self._scheduler,
                                           "improvement tick")
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "improvement tick job not registered: %s", exc)
                # Mining session: daily conversation→training-data mining.
                # Idempotent — one durable job by name. Mines new chat
                # pairs into scored bundles for nm train; manual runs
                # still work via /data mine.
                try:
                    _mine_routine = _os.environ.get(
                        "NM_MINING_ROUTINE", "1").strip().lower() \
                        not in ("0", "false", "no", "off")
                    self._scheduler.ensure_job(
                        "mining session", "daily 03:00", "tool",
                        {"tool": "train_mine", "args": {}},
                        routine=_mine_routine)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("mining session job not registered: %s", exc)
                # Autonomous organs: research + wisdom run their own ticks on
                # the durable scheduler. Idempotent by name; the tools do one
                # full organ cycle each. No commands needed — this is the
                # "system works together without tripping commands" wiring.
                # Research tick is light (due-check + gaps); wisdom tick is
                # heavy (fetch + parse + index).
                # NOTE: memory consolidation is deliberately NOT in
                # this loop. It has exactly ONE registration — the
                # cadence job ("memory-consolidation", configured
                # interval) registered via ensure_consolidation_job
                # below. A second entry here ("memory consolidation",
                # every 12h, memory_consolidate) double-ran the same
                # additive tick on a hardcoded cadence, ignored the
                # configured interval (including disable), and bypassed
                # the cadence bookkeeping (last run / run count).
                for _name, _spec, _tool, _heavy, _routine in (
                    ("research organ tick", "every 30m",
                     "research_organ_tick", False, True),
                    ("wisdom organ tick", "every 6h",
                     "wisdom_organ_tick", True, True),
                ):
                    try:
                        self._scheduler.ensure_job(
                            _name, _spec, "tool",
                            {"tool": _tool, "args": {}},
                            heavy=_heavy, routine=_routine)
                    except Exception as exc:  # noqa: BLE001 - optional
                        _log.warning("%s job not registered: %s", _name, exc)
                # Prompt 01: skill self-rewrite loop + synthesis scan jobs.
                # ensure_improvement_schedule is idempotent by name; both
                # jobs are no-ops while settings.improvement.mode == "off".
                try:
                    from ..skill_evolution import ensure_improvement_schedule
                    ensure_improvement_schedule(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "self-improvement schedule not registered: %s", exc)
                # Prompt 03: watchers sweeper — one durable "watchers sweep"
                # job (every 1m) that runs the watch tool's sweep action.
                # ensure_sweeper_job is idempotent by name; the sweep itself
                # is a no-op when no watchers exist.
                try:
                    from ..watchers import ensure_sweeper_job
                    ensure_sweeper_job(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "watchers sweeper job not registered: %s", exc)
                # Prompt 05: rooms tick — one durable "rooms tick" job
                # (every 5m) that runs the room tool's tick action, advancing
                # each active room's linked goal/project.  Idempotent by
                # name; a no-op when no rooms exist.
                try:
                    from ...workspace.rooms import ensure_rooms_tick_job
                    ensure_rooms_tick_job(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "rooms tick job not registered: %s", exc)
                # Prompt 11: persona rebuild + curation — two durable daily
                # jobs (rebuild at 03:30, curate at 04:00) that keep the
                # user model fresh and memory hygienic.  Idempotent by name;
                # no-ops when memory is empty.
                try:
                    from ..scheduler import ensure_persona_jobs
                    ensure_persona_jobs(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "persona jobs not registered: %s", exc)
                # Prompt 04: morning briefing — one durable "briefing" job
                # (daily at settings.briefing.time, default 07:00, owner
                # tz) that composes + delivers the overnight digest.
                # Idempotent by name; catch-up runs once on boot if Devon
                # was down at briefing time.
                try:
                    from ..morning_briefing import check_catchup, ensure_briefing_job
                    ensure_briefing_job(self.context)
                    check_catchup(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("briefing job not registered: %s", exc)
                # Briefing slots — morning pulse (news → briefing → voice,
                # daily 23:00 America/Denver = 06:00 WAT) plus afternoon
                # (markets + fresh news, 13:00), evening (day wrap +
                # tomorrow, 19:00) and midnight (overnight fresh news,
                # 00:00).  Idempotent by name; catch-up covers
                # slots whose time passed without delivery.
                try:
                    from ..morning_pulse import check_all_catchup, ensure_pulse_jobs
                    ensure_pulse_jobs(self.context)
                    check_all_catchup(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("briefing-slot jobs not registered: %s",
                                 exc)
                # Finance: alert watchtower (every 15m, delivers via
                # Notifier) + weekly money digest (Sundays 09:00 local).
                # Idempotent by name; no-ops when no alerts/goals exist.
                try:
                    from ...finance.jobs import ensure_finance_jobs
                    ensure_finance_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("finance jobs not registered: %s", exc)
                # Legal: the daily contract-obligation check (08:00)
                # + regulatory scan (07:00). These registrars existed
                # with no production caller, so neither job ever
                # fired. Idempotent by name, churn-free; specs and
                # on/off are NM_LEGAL_* configurable; quiet ticks are
                # silent.
                try:
                    from ...legal.jobs import ensure_legal_jobs
                    ensure_legal_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("legal jobs not registered: %s", exc)
                # Commerce dunning (register §8 L969): one durable
                # "dunning tick" job (daily 09:00) driving retries for
                # failed subscription charges — the 1/3/7-day schedule,
                # then past_due. Idempotent by name; a no-op when no
                # subscription is due. A missing provider key is a
                # named skip in the dunning journal, never a charge.
                try:
                    from ...commerce.dunning import ensure_dunning_job
                    ensure_dunning_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("dunning job not registered: %s", exc)
                # Marketing (census #14): weekly AEO tracking, daily
                # guardrail evaluation over recorded metrics, 15m send
                # queue drain. These registrars existed but nothing
                # called them; ticks refuse honestly when unconfigured.
                try:
                    from ...marketing.jobs import ensure_marketing_jobs
                    ensure_marketing_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("marketing jobs not registered: %s", exc)
                # Ticket relay sync (discord-github-ticket-relay
                # port): one durable "ticket relay sync" job (hourly)
                # polling every open ticket's GitHub issue and posting
                # new comments and state changes back to Discord.
                # Idempotent by name; a no-op when no ticket is open.
                try:
                    from ...relay.jobs import ensure_ticket_relay_job
                    ensure_ticket_relay_job(self._scheduler)
                    # Device sync (nomorals/sync): interval job /
                    # live AutoSync when configured (NM_SYNC_MODE);
                    # honest no-op when off/unconfigured.
                    try:
                        from ...sync.jobs import (ensure_sync_job,
                                                  start_autosync)
                        ensure_sync_job(self._scheduler)
                        start_autosync(self.context)
                    except Exception as exc:  # noqa: BLE001
                        _log.warning("device sync not registered: %s", exc)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("ticket relay job not registered: %s",
                                 exc)
                # Triage sync (autocraft port): one durable "triage
                # sync" job (hourly) mirroring every tracked repo's
                # issues and running the code-rung triage pass (the
                # model rung only when the brain is up). Idempotent
                # by name; a no-op when no repo is tracked.
                try:
                    from ...triage.jobs import ensure_triage_job
                    ensure_triage_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("triage job not registered: %s", exc)
                # Impossible-class reader digest (2026-12-07): one durable
                # "impossible digest" job (every 6h) running the digest
                # tick — reads the real sources across physics/chemistry/
                # biology, digests them into the Library, shelves for the
                # brain. Idempotent by name; the tick itself reads the
                # standing topics even with an empty queue, so the
                # Library grows without anyone asking first.
                try:
                    from ...impossible.digest import ensure_impossible_digest_job
                    ensure_impossible_digest_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("impossible digest job not registered: %s",
                                 exc)
                # Learn due reminders (legacy-hygiene): one durable daily
                # job (08:00 local) nudging the owner when FSRS flashcards
                # are due. Idempotent by name.
                try:
                    from ...learn.jobs import ensure_learn_due_job
                    ensure_learn_due_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("learn due job not registered: %s", exc)
                # Legacy dead-man's watch (legacy-hygiene): one durable
                # daily job (09:00 local) nudging the owner when the
                # silence window passes without a check-in. Idempotent
                # by name; never contacts the executor, never releases
                # the sealed body.
                try:
                    from ...legacy.jobs import ensure_legacy_watch_job
                    ensure_legacy_watch_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("legacy watch job not registered: %s", exc)
                # Scheduled backups (gapfix 2): the encrypted offsite
                # 3-2-1 pipeline — daily generation at 02:00 + monthly
                # restore drill on the 1st at 03:00. Idempotent by name;
                # a run with no GitHub credential queues in the outbox
                # instead of failing. Installed on the live scheduler
                # whose tick actually fires (see backup/jobs.py — the
                # unified-scheduler store has no firing driver).
                try:
                    from ...backup.jobs import ensure_backup_jobs
                    ensure_backup_jobs(self._scheduler, self.settings)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("backup jobs not registered: %s", exc)
                # Social: the weekly content pipeline (Mondays 08:00 —
                # research -> drafts queued for review at the best
                # windows; never auto-posts). Idempotent by name.
                try:
                    from ...social.jobs import ensure_weekly_content_jobs
                    ensure_weekly_content_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("weekly content job not registered: %s",
                                 exc)
                # Reviews: the weekly review (Sundays 20:00 local — the
                # week's review, built from the real ledgers and
                # published to the owner; watermarked, empty weeks
                # skipped). Idempotent by name; a stale spec is replaced.
                try:
                    from ...reviews.jobs import ensure_weekly_review_job

                    ensure_weekly_review_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("weekly review job not registered: %s",
                                 exc)
                # Security: the daily antivirus sweep (03:00 local —
                # the media dir, quarantining hits; silent when clean).
                # Idempotent by name; a stale spec is replaced.
                try:
                    from ...security.av_sweep import ensure_av_sweep_job

                    ensure_av_sweep_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("av sweep job not registered: %s",
                                 exc)
                # Security: the daily breach watch (05:00 local — the
                # owner's watched addresses against HaveIBeenPwned; a
                # NEW breach pages him once, clean days are silent).
                # Idempotent by name; a stale spec is replaced.
                try:
                    from ...security.breach import ensure_breach_watch_job

                    ensure_breach_watch_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("breach watch job not registered: %s",
                                 exc)
                # Travel: the monthly airport dataset refresh (1st
                # 04:00 local — the 03:00 slot is the backup drill's;
                # the IATA→country table, rebuilt from the canonical
                # dump with validation, old table kept on failure).
                # Idempotent by name; a stale spec is replaced.
                try:
                    from ...travel.refresh import ensure_airport_refresh_job

                    ensure_airport_refresh_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("airport refresh job not registered: %s",
                                 exc)
                # Travel: the flight-watch tick (every 15 minutes —
                # armed flight watches checked against the live
                # ADS-B feed; one alert per landing/diversion/delay/
                # loss, silent otherwise). Idempotent by name; a
                # stale spec is replaced.
                try:
                    from ...travel.tracking import ensure_flight_track_job

                    ensure_flight_track_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("flight track job not registered: %s",
                                 exc)
                # Travel: the price-watch tick (daily 07:00 — armed
                # flight-price watchers checked against Duffel; one
                # alert per drop level, silent otherwise).  The
                # seam existed (``travel.watchers.ensure_schedule``)
                # but was never called in production — the daily
                # job simply never ran.  Idempotent by name.
                try:
                    from ...travel.watchers import ensure_schedule \
                        as ensure_price_watch_schedule

                    ensure_price_watch_schedule(
                        self._scheduler, context=self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("price watch job not registered: %s",
                                 exc)
                # Commerce: the price-history tick (daily 07:00 —
                # armed retail price watches checked against the
                # live shopping engine; one alert per drop level /
                # back-in-stock, silent otherwise). Idempotent by
                # name; a stale spec is replaced.
                try:
                    from ...commerce.price_history import ensure_price_history_job

                    ensure_price_history_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("price history job not registered: %s",
                                 exc)
                # Browser: the snapshot prune tick (daily 03:00 —
                # page snapshots older than the owner's retention
                # setting are deleted, files and record together).
                # Idempotent by name; a stale spec is replaced.
                try:
                    from ...browser.snapshot import ensure_snapshot_prune_job

                    ensure_snapshot_prune_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("snapshot prune job not registered: %s",
                                 exc)
                # Sources: the watchtower tick (every 4 minutes —
                # watched external services probed from this host;
                # a critical target going down pages the owner once,
                # silent otherwise). Idempotent by name; a stale
                # spec is replaced.
                try:
                    from ...sources.watchtower import ensure_watchtower_job

                    ensure_watchtower_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("watchtower job not registered: %s",
                                 exc)
                # Media: the offer-reconcile tick (daily 06:00 —
                # watchlisted films/shows re-checked against the
                # streaming catalogues; one alert per new/leaving
                # offer, silent otherwise). Idempotent by name; a
                # stale spec is replaced.
                try:
                    from ...media.film_sources import ensure_offer_reconcile_job

                    ensure_offer_reconcile_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("offer reconcile job not registered: %s",
                                 exc)
                # Memory: the burn-note sweep (hourly — expired
                # unread notes are deleted; a live note is never
                # touched). Idempotent by name; a stale spec is
                # replaced.
                try:
                    from ...memory.ephemeral_notes import (
                        ensure_burn_note_job,
                    )

                    ensure_burn_note_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("burn note job not registered: %s",
                                 exc)
                # Accounts: the own-domain mail sweep (every 5 min —
                # expired own-domain mailboxes are deleted, not
                # archived; a live mailbox is never touched) and the
                # catch-all SMTP listener when a domain is configured
                # (a no-op that logs when unconfigured). Idempotent
                # by name; a stale spec is replaced.
                try:
                    from ...accounts.temp_mail import (
                        ensure_own_domain_mail_job,
                        start_own_domain_listener,
                    )

                    ensure_own_domain_mail_job(self._scheduler)
                    start_own_domain_listener()
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("own-domain mail not registered: %s",
                                 exc)
                # Storage: the share sweep (hourly — expired and
                # exhausted shares are deleted, record and blob ref
                # both; a live share is never touched). Idempotent
                # by name; a stale spec is replaced.
                try:
                    from ...storage.share import ensure_share_job

                    ensure_share_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("share sweep job not registered: %s",
                                 exc)
                # Research: the paper-feed tick (daily 08:00 —
                # watched topics checked against Semantic Scholar
                # search; new papers page the owner once each).
                # Idempotent by name; a stale spec is replaced.
                try:
                    from ...research.paper_records import (
                        ensure_paper_feed_job,
                    )

                    ensure_paper_feed_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("paper feed job not registered: %s",
                                 exc)
                # Social measurement spine (WS3 P1): posted rows get
                # their real metrics refreshed every 6h, so posting
                # windows and brief outcomes learn from measured data
                # instead of fallbacks. Idempotent by name.
                try:
                    from ...social.jobs import ensure_social_metrics_jobs
                    ensure_social_metrics_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("social metrics job not registered: %s",
                                 exc)
                # Social engagement loop (WS3 P8): replies/comments
                # on his posts are read back every 6h into the
                # /engage board — routine bookkeeping; what needs
                # him reaches him through the board and the
                # morning briefing, not job alerts. Idempotent.
                try:
                    from ...social.jobs import ensure_social_engagement_jobs
                    ensure_social_engagement_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "social engagement job not registered: %s",
                        exc)
                # Day derivation (WS3 P4): at 19:00 owner-local the
                # day record turns itself into review drafts —
                # drafts only, the review queue owns every outward
                # step. Idempotent by name; honours a per-day skip
                # recorded on the record itself.
                try:
                    from ..dayrecord import ensure_day_derivation_job
                    ensure_day_derivation_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("day derivation job not registered: %s",
                                 exc)
                # Exploration (WS4 P3): two durable sweeps a day
                # (08:30 + 18:30 owner-local) watch the video field
                # and re-evaluate trends — routine bookkeeping;
                # findings reach him through the morning briefing
                # and the /explore board, never job alerts.
                # Idempotent by name.
                try:
                    from ...media.explore.jobs import ensure_explore_jobs
                    ensure_explore_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("exploration jobs not registered: %s",
                                 exc)
                # TrendOps proposals (owner vision 2026-10-21: the
                # class PROPOSES applications unprompted) — one
                # durable daily job (09:00) that calls
                # TrendOps.propose() and publishes the ranked
                # proposals.  NOT routine: the proposal IS the
                # delivery, so a successful run pages through the
                # scheduler's alert path; when no formats are live
                # the run is silent by the scheduled-silence rule.
                # Idempotent by name.
                try:
                    from ...media.trendops.jobs import ensure_trendops_jobs
                    ensure_trendops_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("trendops jobs not registered: %s",
                                 exc)
                # Outcome stewardship (doc 15 P4): every 6h the
                # steward sweeps missions + background jobs for work
                # whose outcome is overdue, stalled, orphaned or
                # unknown, opens a reconciliation case per operation
                # and investigates it under a delegation contract —
                # routine bookkeeping; cases surface through the
                # inspection API, not job alerts. Idempotent by name.
                try:
                    from ..outcome_steward import (
                        ensure_outcome_steward_job,
                    )
                    ensure_outcome_steward_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "outcome steward job not registered: %s", exc)
                # Shorts publisher (WS3 P6): the contentops
                # calendar's due posts finally fire — every 30
                # minutes the sweep renders and delivers them
                # through the factory's publishers, as a delivery
                # cell. Routine: outcomes live on the calendar, the
                # publish ledger and /calendar, not job alerts.
                try:
                    from ..shorts_publisher import ensure_shorts_publisher_job
                    ensure_shorts_publisher_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("shorts publisher job not registered:"
                                 " %s", exc)
                # Animato auto-post (port step 2): the studio's
                # projects run their own schedules and post
                # themselves — every 30 minutes the sweep renders
                # and posts due episodes through YouTube. Routine:
                # outcomes live in the mission journal and
                # `animato autopost status`, not job alerts.
                try:
                    from ...media.contentops.autopost import ensure_animato_autopost_job
                    ensure_animato_autopost_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("animato autopost job not registered:"
                                 " %s", exc)
                # Price sources: the quote-provider health loop
                # (every 6h — one bounded real quote probe per
                # keyless provider; keyed providers never probed;
                # pass #91).
                try:
                    from ...finance.price_jobs import ensure_price_source_health_jobs
                    ensure_price_source_health_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("price source health job not "
                                 "registered: %s", exc)
                # Trading system (Pass 6): the standing pipeline —
                # tick (default every 15m: read → setups → forecast
                # → judgment shadow → management poll) + audit cycle
                # (default every 6h: retrain + self-audit).  The
                # jobs call the trading tool; the pipeline's own
                # control state (start/stop, HALT switch) lives in
                # the trading journal and the tick honors it.
                # Idempotent by name.
                try:
                    from ...finance.trading_jobs import ensure_trading_jobs
                    ensure_trading_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("trading jobs not registered: %s", exc)
                # News: the continuous poll (every 30m — fetch, store,
                # interest-score, push the high tier).  The digests
                # ride the briefing slots above; this job is what
                # keeps the store current between them (pass #85).
                try:
                    from ..news_jobs import ensure_news_jobs
                    ensure_news_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("news jobs not registered: %s", exc)
                # Betting desk: study cycle (every 30m — collect, lab,
                # library) + signal evaluation (every 10m — timed
                # calls off lab-confirmed time structure only).
                # Idempotent by name; both routine (the desk's output
                # rides its own surfaces).
                try:
                    from ..betdesk.jobs import ensure_betdesk_jobs
                    ensure_betdesk_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("betdesk jobs not registered: %s", exc)
                # Markets desk: study cycle (every 30m — collect, lab,
                # library) + signal evaluation (every 10m — timed
                # calls off lab-confirmed hour structure only).
                # Idempotent by name; both routine (the desk's output
                # rides its own surfaces).
                try:
                    from ..marketdesk.jobs import ensure_marketdesk_jobs
                    ensure_marketdesk_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("marketdesk jobs not registered: %s", exc)
                # Opportunity hunt: the weekly paid-task scan
                # (Mondays 05:30 — ahead of the 07:00 briefing) that
                # vets the OpportunityHunter's finds for Nigerian
                # signup + payout and stocks the briefing's Paid
                # Tasks section.  Idempotent by name; routine (its
                # output rides the briefing).
                try:
                    from ..opportunity_jobs import ensure_opportunity_jobs
                    ensure_opportunity_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("opportunity hunt job not registered: "
                                 "%s", exc)
                # Pump desk: watch cycle (every 5m — intake, dossiers,
                # gate, calls) + study cycle (every 30m — grade calls,
                # dev profiles).  Idempotent by name; both routine
                # (calls ride their own surface).  The standing
                # firehose consumer starts best-effort alongside.
                try:
                    from ..pumpdesk.jobs import ensure_pumpdesk_jobs
                    ensure_pumpdesk_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("pumpdesk jobs not registered: %s", exc)
                try:
                    from ..pumpdesk import PumpDesk
                    PumpDesk(getattr(self, "context", None)) \
                        .ensure_stream()
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("pumpdesk stream not started: %s", exc)
                # Motivation class: randomized Lagos-anchored one-shots
                # (self-rescheduling inside the 05:00–06:00 WAT morning
                # window + the evening window) drawing on the Teachings
                # ledger; catch-up covers an overnight-off host.
                try:
                    from ..motivation import (
                        check_motivation_catchup,
                        ensure_motivation_jobs,
                    )
                    ensure_motivation_jobs(self.context)
                    check_motivation_catchup(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("motivation jobs not registered: %s", exc)
                # Download sources: the registry health loop (every
                # 6h — re-verify sources + discovery candidates,
                # promote the verified, shed the dead; pass #86).
                try:
                    from ...media.source_jobs import ensure_source_health_jobs
                    ensure_source_health_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("download source health job not "
                                 "registered: %s", exc)
                # Provisioning housekeeping: key validation / model
                # drift / disk accounting beat (configurable interval,
                # NM_PROVISION_HEALTH_INTERVAL_HOURS=0 disables).
                try:
                    from ...tools.models_provision import (
                        ensure_provisioning_job)
                    ensure_provisioning_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("provisioning health job not "
                                 "registered: %s", exc)
                # Story chapter discovery: one routine sweep job
                # (every 30m; 1h on termux) that only ASKS whether
                # followed stories gained chapters — the reading
                # engine below does the reading itself, immediately
                # on the discovery event.  Idempotent by name.
                try:
                    from ...books.jobs import ensure_novel_cadence_jobs, ensure_story_jobs
                    ensure_story_jobs(self._scheduler)
                    ensure_novel_cadence_jobs(
                        self._scheduler,
                        getattr(self.context.settings,
                                "workspace_dir", None))
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("story discovery job not "
                                 "registered: %s", exc)
                # Autonomous nervous system (nomorals/autonomy): the organs
                # work without commands. Idle monitor watches for quiet
                # periods; presence heartbeat notices/prepares every 30m.
                # Idempotent; safe to call on every boot.
                try:
                    from ...autonomy.coordinator import IdleCoordinator
                    from ...autonomy.idle import IdleMonitor, note_activity
                    from ...autonomy.presence import ensure_heartbeat_job
                    ws_dir = getattr(self.context.settings,
                                     "workspace_dir", ".")
                    self._idle_monitor = IdleMonitor(ws_dir)
                    self._idle_monitor.start()
                    self._idle_coordinator = IdleCoordinator(ws_dir)
                    self._idle_coordinator.subscribe()
                    ensure_heartbeat_job(self._scheduler)
                    # Seed the activity clock so we don't start "idle".
                    # Rides the same shared ledger handle as the
                    # per-message writers (see _autonomy_db).
                    _adb = self._autonomy_db()
                    if _adb is not None:
                        try:
                            note_activity(_adb)
                        except Exception as e:  # noqa: BLE001
                            self._autonomy_db_outage(
                                e, "runtime.PartnerRuntime.start:2149")
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("autonomy nervous system not started: %s",
                                 exc)
                # Agency layer (nomorals/agency): initiative backlog +
                # boot reconcile (lease recovery, missed-check coalesce,
                # idempotent watch re-registration). Best-effort: agency
                # must never break boot. Deliberation/execution run via
                # the existing scheduler facade + idle coordinator.
                try:
                    from ...agency.wiring import boot_agency
                    # context= routes the boot through the ONE agency
                    # composition root (F09): the runtime's systems
                    # get the same real gateway/search/organs the
                    # scheduled shift composes, not an organ-less twin.
                    self._agency = boot_agency(
                        self.context.db,
                        scheduler=getattr(self, "_scheduler", None),
                        context=self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("agency layer not started: %s", exc)
                    self._agency = None
                # Trigger engine (nomorals/triggers): the automation layer
                # that lets systems wake each other.  Message-source
                # triggers evaluate inbound chat via message_hook (wired
                # below through attach()); bus-source triggers fire on the
                # shared event bus (scheduler.job.finished, mission.terminal,
                # trigger.fired, …) through attach_bus() — that is the real
                # cross-system wiring.  schedule/file/price/webhook sources
                # run on the engine's own scheduler worker + poll thread.
                # Best-effort: automation must never break boot.
                try:
                    from ...triggers.engine import TriggerEngine, attach

                    _engine = TriggerEngine(
                        self.context.db, self.context,
                        resources=_resources,
                        send_message=self.say,
                    )
                    attach(_engine, self.context)
                    _engine.attach_bus()
                    _engine.start()
                    self._trigger_engine = _engine
                    # The __trigger_fire__ tool fires schedule triggers
                    # through this live engine (its send_message /
                    # bus bindings); a fresh engine is built only when
                    # boot never ran (CLI/API contexts).
                    self.context.extras["trigger_engine"] = _engine
                    self.context.extras["trigger_send_message"] = self.say
                    # /watch revival: saved-search matchers + hourly
                    # sweep on the engine scheduler, owner-DM push.
                    try:
                        from ...triggers.saved_search import (
                            register_saved_search)
                        def _owner_push(text, _self=self):
                            for _key in _key_set(
                                    _self.settings.partner.owner_chats):
                                _self.say(_key, text)
                                return True
                            return False
                        register_saved_search(
                            _engine._ensure_scheduler(),
                            sender_fn=_owner_push, context=self.context)
                    except Exception as exc:  # noqa: BLE001
                        _log.warning("saved-search not registered: %s", exc)
                    # entity_state feeders (HA/MQTT) when configured.
                    try:
                        from ...triggers.entity_feed import (
                            attach_entity_feeders)
                        attach_entity_feeders(_engine, self.context)
                    except Exception as exc:  # noqa: BLE001
                        _log.warning("entity feeders not attached: %s", exc)
                    _log.info("trigger engine started (bus-attached)")
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("trigger engine not started: %s", exc)
                    self._trigger_engine = None
                # Daily email triage + weekly red-team: ONE live
                # registration each, on the canonical agent scheduler
                # (registrar census below: ensure_email_triage_agent_job
                # / ensure_redteam_agent_job, ensure_job upsert).  An
                # earlier build registered them on the TriggerEngine's
                # async cron scheduler instead; those persisted cron
                # rows are cancelled here so a database that booted
                # that build cannot double-fire alongside the
                # canonical jobs.  Idempotent; best-effort.
                try:
                    import asyncio

                    from ..email_triage import EMAIL_DAILY_TASK_ID
                    from ..redteam import REDTEAM_WEEKLY_TASK_ID

                    if getattr(self, "_trigger_engine", None) is not None:
                        _cron = self._trigger_engine._ensure_scheduler()
                        if hasattr(_cron, "cancel_cron"):
                            asyncio.run(_cron.cancel_cron(EMAIL_DAILY_TASK_ID))
                            asyncio.run(
                                _cron.cancel_cron(REDTEAM_WEEKLY_TASK_ID))
                        else:
                            # Canonical scheduler (unification slice 2):
                            # it has no cancel_cron, and it needs none —
                            # the boot migration already moved any live
                            # rows for these jobs onto the canonical
                            # engine (status 'migrated'), and legacy rows
                            # never fire on their own, so nothing here
                            # can double-fire.
                            _log.debug(
                                "legacy email triage / redteam cron rows "
                                "already retired by boot migration")
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "legacy email triage / redteam cron rows not "
                        "retired: %s", exc)
                # Wave E: always-on research loop — one durable
                # "research loop" job (every NM_RESEARCH_LOOP_HOURS,
                # default 6h) ticking the Wave C organs (swarm -> digest
                # -> upgrade queue). Idempotent; the loop itself
                # re-checks the research feature flag, the proactive
                # master switch, and quiet hours before running.
                try:
                    from ..research_loop import ensure_research_job
                    ensure_research_job(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("research loop job not registered: %s", exc)
                # Arena researcher (owner phase 2026-10-21 item 2):
                # one durable "arena researcher" job (every
                # NM_ARENA_RESEARCHER_HOURS, default 24h) ticking the
                # live survey -> rank -> upgrade-queue cycle. Idempotent;
                # the organ itself re-checks the research feature flag,
                # the proactive master switch, and quiet hours.
                try:
                    from ..arena_researcher import ensure_arena_researcher_job
                    ensure_arena_researcher_job(self.context)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("arena researcher job not registered: %s",
                                 exc)
                # Memory consolidation cadence: THE single durable
                # "memory-consolidation" job (every
                # consolidation_interval_seconds, default 1h) running the
                # *additive* consolidation tick.  Idempotent; the tick
                # itself never deletes anything.  This is the only
                # consolidation registration — the registrar also removes
                # the legacy duplicate ("memory consolidation", every
                # 12h) from databases that still carry it.
                try:
                    from ...memory.cadence import ensure_consolidation_job
                    from ..scheduler import Scheduler

                    ensure_consolidation_job(
                        self.context, scheduler_factory=Scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("consolidation job not registered: %s", exc)
                # Memory maintenance cadence (dead-things revival D5):
                # one durable "memory-maintenance" job (every
                # maintenance_interval_seconds, default 1d) running
                # the memory tool's maintain action (health +
                # auto-repair). Idempotent; best-effort.
                try:
                    from ...memory.cadence import ensure_maintenance_job

                    ensure_maintenance_job(
                        self.context, scheduler=self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "maintenance job not registered: %s", exc)
                # Shadow-parity housekeeping (Mongo program P2): one
                # durable "storage-shadow-parity" job (every
                # storage.shadow_parity_interval_seconds, default 1h)
                # running the db_shadow_parity tool — sweep + parity
                # check of the document-store shadow pair. Idempotent;
                # the tool itself is inert when shadow mode is off.
                try:
                    from ...storage.parity import ensure_shadow_parity_job
                    from ..scheduler import Scheduler

                    ensure_shadow_parity_job(
                        self.context, scheduler_factory=Scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("shadow parity job not registered: %s", exc)
                # Retention housekeeping (storage round B): one durable
                # "storage-housekeeping" beat running the sweep legs +
                # local backup-if-due. Idempotent; interval 0 removes it.
                try:
                    from ...storage.health import ensure_housekeeping_job

                    ensure_housekeeping_job(
                        self.context, scheduler=self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "housekeeping job not registered: %s", exc)
                # The cognitive loop (wave 51): one heartbeat that ticks
                # goals (driving linked projects), improvement, and the
                # personal-model fine-tune. On when the autonomy dial is on
                # (config, power mode, or the durable `nm autonomy on`).
                # Idempotent.
                from ..cognition import autonomy_enabled as _auto_on
                if not _auto_on(self.context):
                    from ...scheduler.ensure import remove_job_by_name

                    remove_job_by_name(self._scheduler, "cognitive loop")
                if _auto_on(self.context):
                    try:
                        # Warm the tick's lazy imports on the main
                        # thread, before any worker exists (2026-12-04
                        # import-lock wedge: the tick imported
                        # self_improvement / events / backends lazily
                        # on the worker and wedged behind another
                        # thread's import). Best-effort — a warm
                        # failure never blocks registration.
                        try:
                            from ..cognition import warm_tick_imports

                            warm_tick_imports()
                        except Exception:  # noqa: BLE001 - warm is best-effort
                            _log.debug("cognitive import warm failed",
                                       exc_info=True)
                        try:
                            from ..cognition import CognitiveLoop

                            hours = CognitiveLoop(self.context) \
                                .effective_interval()
                        except Exception as e:
                            record_failure("runtime.PartnerRuntime.start:2232", e)
                            _auto = getattr(self.settings, "autonomy", None)
                            hours = max(0.25, float(getattr(
                                _auto, "interval_hours", 6.0) or 6.0))
                        hours = max(0.25, hours)
                        # ensure_job reconciles cadence + owned overlap
                        # policy in place, preserving disable/history.
                        self._scheduler.ensure_job(
                            "cognitive loop", f"every {hours:g}h", "tool",
                            {"tool": "autonomy", "args": {"action": "tick"}},
                            overlap_policy="skip",
                            owned_fields={"overlap_policy"})
                    except Exception as exc:  # noqa: BLE001 - optional
                        _log.warning(
                            "cognitive loop job not registered: %s", exc)
                # Wave 71: change monitors — a short fixed-interval job
                # ticks every active watch while the bot runs. Idempotent.
                try:
                    from ..monitor import MonitorAgent as _MonitorAgent

                    if _MonitorAgent(self.context).list():
                        self._scheduler.ensure_job(
                            "monitor tick", "every 5m", "tool",
                            {"tool": "monitor",
                             "args": {"action": "tick"}},
                            routine=True)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("monitor tick job not registered: %s", exc)
                # Agent modes: the autonomous-modes engine gets its
                # proactive bridge (ProactiveEngine suggestions become
                # initiatives) + one durable "agent modes tick" job on
                # this same scheduler, so chats with autonomous mode
                # get cycles without anyone poking them.  Idempotent
                # by source name / job name; best-effort, never breaks
                # boot.  Under /mode suggest the bridge's initiatives
                # land in /proposals for approval; under /mode auto
                # they execute immediately (existing policy).
                try:
                    modes = self.agent_modes
                    if "proactive" not in \
                            modes.autonomous.source_names():
                        from ..modes import proactive_source
                        from ..proactive import ProactiveEngine

                        # One engine, retained on the modes engine and
                        # backed by the durable pattern store under the
                        # real home: the bridge reads its suggestions
                        # and the approval path feeds decisions back
                        # into it, so patterns survive a restart.
                        # Best-effort home resolution — a missing home
                        # still wires the bridge, memory-only.
                        _settings = getattr(self, "settings", None)
                        _home = (getattr(_settings, "home_path", None)
                                 or getattr(_settings, "home", None))
                        _engine = ProactiveEngine(home=_home)
                        modes.autonomous.add_source(
                            "proactive",
                            proactive_source(_engine, "owner"))
                        modes.autonomous.proactive_engine = _engine
                    from ..modes import ensure_agent_modes_tick_job

                    ensure_agent_modes_tick_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "agent modes tick not registered: %s", exc)
                # Immune adaptive gate: one durable "immune sampler
                # tick" job (every 1m) collecting real process
                # samples into the persisted adaptive baseline, so the
                # cancer gate learns from live behaviour and can
                # actually arm — before this wiring nothing recorded
                # samples at runtime and the baseline stayed empty
                # forever.  Idempotent; best-effort.
                try:
                    from ...immune.wiring import ensure_immune_sampler_job

                    ensure_immune_sampler_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "immune sampler job not registered: %s", exc)
                # Cognition failure loop: one durable "failure loop
                # tick" job (every 1h) clustering the recorded
                # failures into sandbox-checked, owner-gated fix
                # proposals filed on the FailureKB — before this
                # wiring the loop had no production caller and no
                # proposal was ever built.  Idempotent; best-effort.
                try:
                    from ...cognition.failure_loop import ensure_failure_loop_job

                    ensure_failure_loop_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "failure loop job not registered: %s", exc)
                # WAL checkpoint (audit gap R1-11 remainder): the old
                # durable "wal checkpoint tick" job is RETIRED here —
                # the hourly checkpoint now runs as the
                # "wal-checkpoint" organ tick on the unified scheduler
                # (registered on the boot-built stack below), so the
                # -wal file still drains hourly (PASSIVE first, never
                # blocks; TRUNCATE only when no reader pins the log)
                # but through exactly one firing path. Leaving the
                # durable job registered would fire the
                # __wal_checkpoint__ tool alongside the unified tick.
                # Idempotent; best-effort.
                try:
                    from ...storage.db import remove_wal_checkpoint_job

                    remove_wal_checkpoint_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "wal checkpoint job not retired: %s", exc)
                # Calibration loop (audit gap R1-9): one durable
                # "calibration loop tick" job (every 1h) replaying
                # trajectory rows into a fresh calibration store,
                # ranking learning targets into the weakness ledger,
                # and persisting per-slice abstention thresholds that
                # move with measured overconfidence — before this
                # wiring the store was never constructed and the
                # threshold/target functions had zero callers.
                # Idempotent; best-effort.
                try:
                    from ...cognition.calibration_loop import (
                        ensure_calibration_loop_job,
                    )

                    ensure_calibration_loop_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "calibration loop job not registered: %s", exc)
                # Living-learning organ (ASI rung): hourly lesson
                # extraction from graded action outcomes.
                try:
                    from ...cognition.living_learning import (
                        ensure_learning_job,
                    )

                    ensure_learning_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "living learning job not registered: %s", exc)
                # Universal learning substrate (learn-all slice A):
                # hourly open-ended pass — picks its own next
                # capability area, researches it, verifies what it
                # learns by running it, and feeds the spine.
                try:
                    from ...learning.tick import ensure_learn_tick_job

                    ensure_learn_tick_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "universal learning job not registered: %s", exc)
                # Agents+cognition round: golden-missions weekly,
                # mission-health self-heal, braineval weekly, and
                # the organ-bus drain (defensive import — its
                # registrar lands with the autonomy chunk).
                # Idempotent; best-effort, never breaks boot.
                try:
                    self._register_cognition_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "cognition jobs not registered: %s", exc)
                # Unified scheduler (audit gap R1-11): one durable
                # "unified scheduler tick" job (every 5m) driving
                # run_due() on the boot-built autonomy stack — before
                # this wiring the unified scheduler had no live driver
                # and only `nm why run` ever fired it, so a scheduled
                # mission would only run if someone happened to run
                # `nm why`. The stack is built ONCE here and shared
                # (context.extras["autonomy_stack"]) so organ ticks
                # and mission handlers registered on it survive
                # across ticks; the tick tool falls back to building
                # a fresh stack from the same home when boot never
                # ran (the mission queue + why log are files, so a
                # fresh stack sees the same durable state).
                # Idempotent; best-effort.
                try:
                    from ...autonomy.unified import (
                        ensure_unified_scheduler_job,
                    )
                    from ...autonomy.wiring import build_stack

                    self._autonomy_stack = build_stack(
                        self.settings.home,
                        canonical_scheduler=getattr(
                            self, "_scheduler", None))
                    self.context.extras["autonomy_stack"] = (
                        self._autonomy_stack)
                    ensure_unified_scheduler_job(self._scheduler)
                    # First live load on the unified scheduler (audit
                    # gap R1-11 remainder): the WAL checkpoint tick
                    # migrated off its retired durable job, the
                    # notify_owner mission handler, and the
                    # commitment-producer tick — due commitments
                    # become durable nudge missions instead of
                    # sitting unread in the ledger. All three ride
                    # the shared stack, so they survive across ticks
                    # and fire through the 5m driver above.
                    from ...autonomy import missions as autonomy_missions
                    from ...commitments.ledger import CommitmentLedger
                    from ..notifier import Notifier

                    _db = getattr(self.context, "db", None)
                    if _db is None:
                        from ...storage.db import Database

                        _ws = getattr(getattr(self.context, "settings",
                                              None),
                                      "workspace_dir", ".")
                        _db = Database(_ws or ".")

                    def _notify_owner(kind: str, title: str,
                                      body: str) -> Any:
                        return Notifier(
                            self.context,
                            gateway=self.gateway).publish(
                            kind, title, body)

                    autonomy_missions.register_boot_autonomy(
                        self._autonomy_stack,
                        db=_db,
                        ledger=CommitmentLedger(str(
                            self.context.settings.home_path
                            / "data" / "commitments.json")),
                        notify_fn=_notify_owner,
                        scheduler=self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "unified scheduler job not registered: %s", exc)
                # GoldenSwing adopted supervision (wave 15):
                # supervised own-process with external fallback.
                # Default off — nothing launches unless the owner
                # configured NM_GS_* (mode/command; see mt5_bridge).
                # Failure banners route through fingerprint
                # coalescing into the owner Notifier; an external
                # GoldenSwing is observed, never owned/killed.
                # Best-effort; never breaks boot.
                try:
                    from ...connectors.mt5_bridge import (
                        GoldenSwingConfig,
                        GoldenSwingSupervisor,
                        notifier_sink,
                    )
                    from ..notifier import Notifier as _GSNotifier

                    _gs_config = GoldenSwingConfig.from_env()

                    def _gs_banner_sink(kind, title, body, meta):
                        # Fresh Notifier per banner so the live
                        # gateway is resolved at delivery time.
                        return notifier_sink(_GSNotifier(
                            self.context,
                            gateway=self.gateway))(
                            kind, title, body, meta)

                    self._goldenswing_supervisor = \
                        GoldenSwingSupervisor(
                            _gs_config, banner_sink=_gs_banner_sink)
                    self.context.extras["goldenswing_supervisor"] = (
                        self._goldenswing_supervisor)
                    if _gs_config.enabled:
                        self._goldenswing_supervisor.start(
                            monitor_interval_s=2.0)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "goldenswing supervision not started: %s", exc)
                # Games seasons (AA-16): one durable "season tick"
                # job (every 1h) rolling each group's quarterly
                # season over at the boundary and paying closed
                # seasons' prizes through the group economy — the
                # engine folds finished group games into the season
                # boards, but before this wiring nothing ever closed
                # a season or moved a prize.  Idempotent; best-effort.
                try:
                    from ...games.tournaments_seasons import ensure_season_tick_job

                    ensure_season_tick_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "season tick job not registered: %s", exc)
                # Daily group quiz: one durable "daily quiz" job
                # (every 1h) posting today's question to each
                # opted-in group at its configured hour. The tick
                # itself checks the hour, so one job serves every
                # hour choice. Idempotent; best-effort.
                try:
                    from ...games.daily_quiz import ensure_daily_quiz_job

                    ensure_daily_quiz_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "daily quiz job not registered: %s", exc)
                # Games invented challenge (dead-things revival C2):
                # one durable daily job — Devon opens a table for an
                # invented game in every game-active group and posts
                # it, so the brain challenges members to its own
                # inventions without being asked. Idempotent;
                # best-effort.
                try:
                    from ...games.jobs import ensure_invented_game_challenge_job

                    ensure_invented_game_challenge_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "invented game challenge job not registered: %s",
                        exc)
                # Group backups (§9.8): one durable "group backup
                # tick" job (every 1h) backing up every group
                # whose cadence is due — the builder is the
                # per-group backup organ; the tick itself posts
                # nothing and journals to each group's audit log.
                # Idempotent; best-effort.
                try:
                    from ...social.chat.group_backup import ensure_group_backup_job

                    ensure_group_backup_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "group backup tick job not registered: %s", exc)
                # Roster diffing (§9.1): one durable "group
                # roster diff tick" job (every 1h) diffing every
                # claimed group whose cadence is due against the
                # live member list — the builder is the
                # per-group roster-diff organ; the tick itself
                # posts nothing and journals to each group's
                # audit log.  Idempotent; best-effort.
                try:
                    from ...social.chat.group_roster_diff import ensure_group_roster_diff_job

                    ensure_group_roster_diff_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "group roster diff tick job not registered: %s",
                        exc)
                # Group rhythm (§33/P3, owner reports 2026-11-16):
                # one durable "group rhythm tick" job (every 5m)
                # running the rhythm + estate cycle across claimed
                # groups on its own clock — richest-balance
                # records, district events and the weekly gift
                # proposal post when due, not on the next message.
                # Bot-first via the shared tick marker; the
                # per-turn drain stays the fast path for rooms
                # with traffic. Idempotent; best-effort.
                try:
                    from ...agents.group_rhythm import ensure_group_rhythm_job

                    ensure_group_rhythm_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "group rhythm tick job not registered: %s",
                        exc)
                # Group digests (audit gap R2-20): one durable
                # "group digest tick" job (every 6h) publishing
                # digests for busy WhatsApp groups — mentions,
                # decisions, resolved threads — to the owner via
                # the Notifier. Idempotent; best-effort.
                try:
                    from ...social.chat.whatsapp_digest import ensure_group_digest_job

                    ensure_group_digest_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "group digest tick job not registered: %s",
                        exc)
                # Resident watch loop (audit gap R2-22): one durable
                # "watch loop tick" job (every 5m) re-scanning the ops
                # surfaces (stuck missions with one self-heal attempt,
                # chronic roles, unrecovered pivots), redelivering the
                # durable pending-alert queue, and re-mining the
                # reasoning journal for prevention skills.
                # Idempotent; best-effort.
                try:
                    from ...agents.watcher import ensure_watch_loop_job

                    ensure_watch_loop_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "watch loop tick job not registered: %s",
                        exc)
                # Group rituals (audit gap R2-29): one durable
                # "group ritual tick" job (every 5m) posting due
                # rituals into their themed group feeds as Devon.
                # Idempotent; best-effort.
                try:
                    from ...community.digest import ensure_group_ritual_job

                    ensure_group_ritual_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "group ritual tick job not registered: %s",
                        exc)
                # Themed group digests (dead-things revival): one
                # durable "themed group digest tick" job (every 6h)
                # publishing digests into busy themed-group feeds as
                # Devon. Idempotent; best-effort.
                try:
                    from ...community.groups import ensure_themed_group_digest_job

                    ensure_themed_group_digest_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "themed group digest tick job not registered: %s",
                        exc)
                # Party tick (dead-things revival C1): one durable
                # "party tick" job (every 5m) starting due parties
                # and posting last-night recaps. Idempotent;
                # best-effort.
                try:
                    from ...community.party_jobs import ensure_party_job

                    ensure_party_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("party tick job not registered: %s", exc)
                # Devon FM (dead-things revival C2): one durable
                # "devon fm tick" job (every 5m) playing a scheduled
                # Radio.Garden sample into the configured group/chat.
                # Idempotent; best-effort.
                try:
                    from ...community.devon_fm import ensure_devon_fm_job

                    ensure_devon_fm_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning("devon fm tick job not registered: %s", exc)
                # Health drift (audit gap R2-28): one durable
                # "health drift tick" job (daily 07:00) checking the
                # owner's 3-day sleep/mood/HRV/activity trends against
                # their baselines — an "act" report pings the owner
                # once a day at most, a "watch" report reaches him
                # through the morning briefing. Idempotent; best-effort.
                try:
                    from ...health.drift import ensure_health_drift_job

                    ensure_health_drift_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "health drift tick job not registered: %s",
                        exc)
                # Power tick (hardware/mesh round): one durable
                # "power tick" job (every 5m) sampling the live power
                # monitor and reporting the power-aware scheduler's
                # gate — which classes flow, which are deferred, what
                # escalated. The headline scheduler was tested but
                # dead (zero callers); this tick is its heartbeat.
                # Idempotent; best-effort.
                try:
                    from ...power.jobs import ensure_power_tick_job

                    ensure_power_tick_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "power tick job not registered: %s",
                        exc)
                # Identity expiry reminder (census #15): one durable
                # "identity expiry reminder" job (daily 08:00,
                # NM_IDENTITY_REMINDER_SPEC) pinging the owner about
                # documents overdue / expiring within the lead window.
                try:
                    from ...identity.service import (
                        ensure_identity_expiry_job)

                    ensure_identity_expiry_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "identity expiry reminder job not "
                        "registered: %s", exc)
                # Delegation manager: one durable "delegation manager
                # tick" job (every 5m) recovering delegated runs
                # orphaned by a restart, resuming what the restart
                # interrupted, finalizing finished workers, and
                # collecting completed runs into the owner's chat.
                # Idempotent; best-effort.
                try:
                    from ...agents.delegation_manager import ensure_delegation_manager_job

                    ensure_delegation_manager_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "delegation manager tick job not registered: %s",
                        exc)
                # Dynamic workflows: one durable "workflow tick" job
                # (every 5m) starting queued workflow scripts on
                # background threads, reaping finished threads,
                # delivering finished summaries into the origin chat,
                # and marking runs whose thread died with the process
                # interrupted. Idempotent; best-effort.
                try:
                    from ...agents.workflow.runner import ensure_workflow_job

                    ensure_workflow_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "workflow tick job not registered: %s", exc)
                # Swarm board (Antigravity /swarm): one durable
                # "swarm board tick" job (every 5m) waking stalled
                # swarm boards — a board quiet past 10 minutes with
                # unfinished work gets one @monitor wake-up naming
                # the unfinished workers, and the owner is told once
                # per stall episode. Idempotent; best-effort.
                try:
                    from ...agents.swarm_board import ensure_swarm_board_job

                    ensure_swarm_board_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "swarm board tick job not registered: %s", exc)
                # Continual update (audit gap R2-32): one durable
                # "continual update tick" job (every 24h) driving the
                # confined continual-update loop — fresh ledger pairs
                # into the durable replay buffer, one adapter-only
                # update against the frozen eval harness when due.
                # Idempotent; best-effort.
                try:
                    from ...training.continual_driver import ensure_continual_update_job

                    ensure_continual_update_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "continual update tick job not registered: %s", exc)
                # Periodic distillation (scout 17, A6): one durable
                # "distill tick" job (every 24h) driving the distillation
                # loop — kept cloud turns from the conversation log into
                # the durable pair store, one local-adapter train through
                # the TrainingRegistry gate when enough pairs exist.
                # Idempotent; best-effort.
                try:
                    from ...training.distill_driver import ensure_distill_job

                    ensure_distill_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "distill tick job not registered: %s", exc)
                # Visual idle trigger (scout 17, A9): one durable
                # "visual idle tick" job (every 5m) driving the
                # danpeg-style breakpoint detector — a pause after
                # owner activity, firing at most once per pause, never
                # while the owner is simply AFK. On a fire with open
                # work, one Notifier note names it; with nothing open
                # the tick stays silent. Idempotent; best-effort.
                try:
                    from ...visuals.idle import ensure_visual_idle_job

                    ensure_visual_idle_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "visual idle tick job not registered: %s", exc)
                # Mission render queue (audit gap R2-33): one durable
                # "render tick" job (every 5m) advancing non-terminal
                # render-tagged missions one stage (proxy, then full)
                # through the real render engine — before this wiring
                # the mission render queue had zero production callers
                # and render work could never flow through missions.
                # Idempotent; best-effort.
                try:
                    from ...missions.render_driver import ensure_render_tick_job

                    ensure_render_tick_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "render tick job not registered: %s", exc)
                # Offline fallback host (audit gap R2-42): one durable
                # "offline sync tick" job (every 5m) draining the
                # offline queue through the sync engine on reconnect
                # and pumping the gateway outbox — before this wiring
                # the offline package had zero production callers and
                # a failed send lost the action.
                # Idempotent; best-effort.
                try:
                    from ...agents.offline_host import ensure_offline_sync_job

                    ensure_offline_sync_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "offline sync tick job not registered: %s", exc)
                # Community orchestration (AA-18): one durable
                # "community orchestration tick" job (every 1m)
                # heartbeating this device into the fleet session
                # registry and dispatching due scheduled group posts
                # through the router — before this wiring the device
                # Router had no production caller and scheduled posts
                # were never sent.  Idempotent; best-effort.
                try:
                    from ...community.orchestration import ensure_orchestration_job

                    ensure_orchestration_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "orchestration job not registered: %s", exc)
                # Channel heartbeat: one durable "channel
                # heartbeat tick" job (every 1m default, cadence
                # configurable, 0/off retires it) driving every
                # claimed channel's queue/series/digest with
                # zero traffic — before this wiring due channel
                # posts waited for an unrelated group message.
                # Bot-first; idempotent without churn;
                # best-effort.
                try:
                    from ...agents.channel_heartbeat import ensure_channel_heartbeat_job

                    ensure_channel_heartbeat_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "channel heartbeat job not registered: %s",
                        exc)
                # Economy claim tick: one durable "economy claim
                # tick" job (every 15m default, cadence
                # configurable, 0/off retires it) auto-claiming
                # finished quests and batching daily/mining
                # nudges per claimed economy-on group — the
                # claim organs were manual-only before.
                # Idempotent; best-effort.
                try:
                    from ...community.economy_jobs import ensure_economy_claim_jobs

                    ensure_economy_claim_jobs(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "economy claim job not registered: %s", exc)
                # Show scheduling: one durable "show schedule tick"
                # job (every 15m) composing a DRAFT episode for every
                # show whose schedule is due, from the morning pulse
                # + research. The tick never publishes — publishing
                # stays the owner's tap on /show publish. Idempotent;
                # best-effort.
                try:
                    from ...shows.scheduling import ensure_show_schedule_job

                    ensure_show_schedule_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "show schedule tick job not registered: %s", exc)
                # Registrar census: Gmail triage + weekly red-team on
                # the canonical agent scheduler — the one live
                # registration each (legacy async cron rows retired
                # above). Idempotent by name via ensure_job upsert;
                # red-team stays workstation-only, triage no-ops
                # until Gmail is connected.
                try:
                    from ..email_triage import ensure_email_triage_agent_job

                    ensure_email_triage_agent_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "gmail triage job not registered: %s", exc)
                try:
                    from ..redteam import ensure_redteam_agent_job

                    ensure_redteam_agent_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "redteam weekly job not registered: %s", exc)
                # Wave22: daily capability ladder on the canonical
                # scheduler (tick tool + schedule_jobs upsert) --
                # producers -> ladder -> velocity ledger ->
                # failure-learning on regression.
                try:
                    from ...capability_ladder.daily import (
                        ensure_daily_ladder)

                    ensure_daily_ladder(
                        self._scheduler,
                        getattr(self.context, "tools", None))
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "capability ladder daily job not registered: %s",
                        exc)
                # Error system: the daily error digest (06:30 — enforces
                # error budgets, prunes the journal per retention, and
                # publishes frozen subsystems / critical alerts).
                # Idempotent by name; a stale spec is replaced.
                try:
                    from ...core.error_system import ensure_error_digest_job

                    ensure_error_digest_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "error digest job not registered: %s", exc)
                # Formerly-dead registrars (audit): community events,
                # legal portfolio/regulatory, marketing guardrails,
                # travel price-watch, saved search + evergreen — each
                # now registers a real tick tool on the canonical
                # scheduler; their async twins remain for that stack.
                for _label, _mod, _fn in (
                    ("community event reminders",
                     "nomorals.community.events", "ensure_schedule"),
                    ("contracts portfolio",
                     "nomorals.legal.portfolio", "ensure_schedule"),
                    ("regulatory watch",
                     "nomorals.legal.regulatory", "ensure_schedule"),
                    ("guardrails daily",
                     "nomorals.marketing.guardrails", "ensure_schedule"),
                    ("price watch",
                     "nomorals.travel.watchers", "ensure_schedule"),
                    ("saved search",
                     "nomorals.triggers.saved_search", "ensure_schedule"),
                    ("evergreen repost",
                     "nomorals.social.voice", "ensure_evergreen_job"),
                ):
                    try:
                        import importlib as _il

                        getattr(_il.import_module(_mod), _fn)(
                            self._scheduler)
                    except Exception as exc:  # noqa: BLE001 - optional
                        _log.warning("%s job not registered: %s",
                                     _label, exc)
            except Exception as exc:  # noqa: BLE001 - scheduler is optional
                _log.warning("scheduler failed to start: %s", exc)
                self._scheduler = None
        # Story reading engine: the standing consumer that turns a
        # follow (story.followed) and a chapter discovery
        # (story.chapters_discovered) into her actually reading the
        # story — fetch + bible digestion on its own worker, pinging
        # the chat that asked.  Independent of the scheduler (its
        # triggers are events, not ticks); the boot catch-up reads
        # whatever a follow left undigested while no engine ran.
        if not self.dry_run:
            try:
                from ...books.reading_engine import ensure_reading_engine

                _story_engine = ensure_reading_engine(
                    self.context, chat_notify=self._story_chat_notify)
                _story_engine.catch_up_all()
            except Exception as exc:  # noqa: BLE001 - optional
                _log.warning("story reading engine not started: %s", exc)
        # Supervision: watched threads get restarted on death, with incident
        # recording and restart budgets. The supervisor watches; components
        # keep owning their threads (no invasive lifecycle rewrites).
        try:
            es = getattr(self.context, "error_system", None)
            if es is not None and not self.dry_run:
                if self._scheduler is not None:
                    _sched = self._scheduler
                    es.supervisor_for("scheduler").watch(
                        "tick_loop",
                        is_alive=lambda: _sched.running(),
                        restart=lambda: _sched.start(),
                        check_interval_s=30.0,
                    )
                    _log.info("scheduler tick loop under supervision")
                if getattr(self, "_autonomy", None) is not None:
                    _auto = self._autonomy
                    es.supervisor_for("autonomy").watch(
                        "agent_loop",
                        is_alive=lambda: getattr(_auto, "_running", True),
                        restart=lambda: _auto.start(),
                        check_interval_s=60.0,
                    )
                if getattr(self, "_trigger_engine", None) is not None:
                    _eng = self._trigger_engine
                    es.supervisor_for("triggers").watch(
                        "engine",
                        is_alive=lambda: getattr(_eng, "_running", True),
                        restart=lambda: _eng.start(),
                        check_interval_s=60.0,
                    )
        except Exception as exc:  # noqa: BLE001 - supervision is optional
            _log.warning("worker supervision failed to start: %s", exc)
        # Trial assist: background signups killed by a restart are marked
        # interrupted and reported once, so no run silently disappears.
        # Idempotent — only non-terminal rows are touched.
        # Trial SMS watches: background verification-code watches killed
        # by a restart are resumed (deadline ahead) or closed as
        # timed-out, and reported once — same guarantee as assist runs.
        if not self.dry_run:
            try:
                from ..trial import TrialFlow

                TrialFlow.recover_interrupted_runs(
                    self.context, gateway=self.gateway)
                TrialFlow.recover_interrupted_watches(
                    self.context, gateway=self.gateway)
            except Exception as exc:  # noqa: BLE001 - recovery is optional
                _log.warning("trial assist recovery failed: %s", exc)
        # People spine: the JSON relationship tracker is still the
        # live feed (the triage hook notes every inbound message
        # into it) while the SQLite spine starts empty — sync the
        # tracker into the spine here so the history moves without
        # the owner remembering a verb. Idempotent — a second run
        # inserts nothing new — so it runs at every boot and keeps
        # the spine caught up. Same guarantee class as the trial
        # recovery above: a failure inside never blocks boot.
        if not self.dry_run:
            try:
                migrated = self._sync_people_from_tracker()
                if migrated:
                    _log.info("people spine: migrated %d from tracker",
                              migrated)
            except Exception as exc:  # noqa: BLE001 - sync is optional
                _log.warning("people migration failed: %s", exc)
        # Download swarm: the durable queue's daemon pump.  A queued
        # swarm job drains on its own clock once the pump runs —
        # without this, a job only moves when a /download --swarm
        # call happens to run process_one in-band.  The pump is its
        # own daemon thread by design (download_swarm.SwarmPool),
        # not a scheduler tick — a tick would be a duplicate system.
        # Failure-isolated like the recovery blocks around it: a
        # failure here never blocks boot, and the pump restarts from
        # the durable queue on the next boot.
        if not self.dry_run:
            try:
                self._start_download_swarm_pool()
            except Exception as exc:  # noqa: BLE001 - swarm is optional
                _log.warning("download swarm pump not started: %s", exc)
        # Self-update crash recovery: an update interrupted mid-run
        # (crash / power loss) leaves a journal with no terminal
        # event; replay it once here so a run that died at/after a
        # dangerous step is rolled back (state snapshot AND code
        # tree) before Devon serves on a possibly half-migrated
        # database paired with new code. A clean journal is a cheap
        # no-op (one journal read, no notice). Same guarantee class
        # as the trial recovery above: reported once when it acts,
        # and a failure inside recovery never blocks boot.
        if not self.dry_run:
            try:
                self._boot_update_receipt = \
                    self._recover_interrupted_update()
            except Exception as exc:  # noqa: BLE001 - recovery is optional
                _log.warning("update crash recovery failed: %s", exc)
        # Startup journey (doc 4, Living Chat P2): ONE readiness
        # card to the owner's surface, built from the facts this
        # boot actually established and revised from the durable
        # record — not a boot log dump. Best-effort like every
        # boot surface: a failure here never breaks the boot, and
        # an undelivered card stays persisted for delivery on the
        # first owner interaction.
        if not self.dry_run:
            try:
                self._publish_startup_card(started)
            except Exception as exc:  # noqa: BLE001 - surface, not boot
                _log.warning("startup card not published: %s", exc)
        # Pump watchdog (hang-fix 2026-12-13): a stuck pump must be
        # noticed and replaced while the bot runs, not only at boot.
        # Best-effort like the other watchdogs here — a failure
        # starts no watchdog, it never breaks the boot.
        try:
            self._start_pump_watchdog()
        except Exception as exc:  # noqa: BLE001 - watchdog is optional
            _log.warning("pump watchdog not started: %s", exc)
        # Prometheus export of the vcpu_spawn_* metrics (and the rest
        # of the registry): opt-in via NM_METRICS_EXPORT_PATH, off
        # by default. Best-effort — a bad path never breaks the boot.
        try:
            self._start_metrics_exporter()
        except Exception as exc:  # noqa: BLE001 - exporter is optional
            _log.warning("metrics exporter not started: %s", exc)
        return started

    def _recover_interrupted_update(
            self, *, repo_root: Any = None) -> dict[str, Any] | None:
        """Replay the self-update journal once at boot (pass 46).

        Builds the UpdateManager exactly as the chat ``/update``
        branch does (same SnapshotManager from the runtime's real
        settings, same repo-root derivation) and calls
        :meth:`UpdateManager.recover_interrupted`. On a clean journal
        this is the cheap no-op that method already is — one journal
        read, nothing restored, no owner notice. When the receipt
        says the recovery acted, the owner is told via
        :meth:`_report_update_recovery`.

        Returns the receipt, or None when the check itself could not
        run. NEVER raises — a recovery failure is logged and boot
        continues on the state as found.
        """
        try:
            from pathlib import Path

            from ...os.snapshots import SnapshotManager, document_leg
            from ...os.update import UpdateManager

            settings = self.context.settings
            if repo_root is None:
                repo_root = Path(__file__).resolve().parents[3]
            _doc_store, _doc_note = document_leg(self.context.db)
            snapshots = SnapshotManager(
                home=settings.home_path, db_path=settings.db_path,
                blob_dir=getattr(settings, "blob_dir", None),
                document_store=_doc_store, document_note=_doc_note)
            manager = UpdateManager(repo_root, snapshots)
            receipt = manager.recover_interrupted()
            # Settle the restart journey: if the previous process
            # restarted into an update, THIS process is the only
            # witness that can confirm it came up on the landed
            # version. Its verdict is reported on its own, whatever
            # the journal recovery above found.
            try:
                intent_receipt = manager.consume_restart_intent()
            except Exception:  # noqa: BLE001 - never blocks the boot
                _log.warning("update restart-intent check could not "
                             "run", exc_info=True)
                intent_receipt = None
            # The readiness facts keep the restart verdict beside
            # the journal receipt (an unconfirmed restart is a
            # recovery-required fact about THIS boot).
            self._boot_intent_receipt = intent_receipt
        except Exception as exc:  # noqa: BLE001 - boot must not fail here
            _log.warning("update crash recovery could not run: %s", exc)
            return None
        if intent_receipt is not None:
            self._report_update_recovery(intent_receipt)
            # Restart journey (doc 4): THIS process — never the
            # one that went down — writes the journey card's final
            # state, from the same receipt.
            try:
                self._finalize_restart_card(intent_receipt)
            except Exception as exc:  # noqa: BLE001 - never blocks boot
                _log.warning("restart card not finalized: %s", exc)
        else:
            # No restart intent: a PLAIN restart (or one whose
            # intent write failed) may still have left a journey
            # card open. This process closes it with the only
            # witness it has — its own existence — claiming no
            # version truth.
            try:
                self._finalize_restart_card({})
            except Exception as exc:  # noqa: BLE001 - never blocks boot
                _log.warning("restart card sweep failed: %s", exc)
        if not receipt.get("recovered"):
            return receipt
        self._report_update_recovery(receipt)
        return receipt

    def _report_update_recovery(self, receipt: dict[str, Any]) -> None:
        """Surface an acting update crash recovery to the owner.

        Log at warning level (error for ``rollback_failed`` — Devon
        is then booting on the unrecovered state) plus one durable
        Notifier publish, the same report-once mechanism the
        TrialFlow boot recovery beside this uses: the alert persists
        even if live delivery fails and is redelivered later. Never
        raises.
        """
        title, body = _update_recovery_notice(receipt)
        failed = receipt.get("action") in (
            "rollback_failed", "pending_restore_failed",
            "tree_restore_failed", "restart_unconfirmed")
        if failed:
            _log.error("update crash recovery FAILED: %s", body)
        else:
            _log.warning("update crash recovery acted: %s", body)
        try:
            from ..notifier import Notifier

            Notifier(self.context, gateway=self.gateway).publish(
                "update", title, body, force=True, critical=failed,
                alert_hints=({"failed": True, "subject": "self-update"}
                             if failed else
                             {"notice": True, "subject": "self-update"}))
        except Exception as exc:  # noqa: BLE001 - reporting is best-effort
            _log.warning("update recovery notice not delivered: %s", exc)

    # ── living cards (Living Chat P2) ───────────────────────────

    def _living_card_store(self) -> Any:
        """The durable living-card store over the context db
        (in-memory fallback when the context carries no db)."""
        store = getattr(self, "_living_card_store_obj", None)
        if store is None:
            from ...social.chat.living_cards import CardStore

            store = CardStore(getattr(self.context, "db", None))
            self._living_card_store_obj = store
        return store

    def _living_card_host(self) -> Any:
        """The card host wired to this runtime's real verbs: the
        gateway send for first delivery / superseding sends, and
        the live-session edit verb (the same one interactive
        flows edit through) for in-place updates."""
        host = getattr(self, "_living_card_host_obj", None)
        if host is None:
            from ...social.chat.live_session import edit_session_message
            from ...social.chat.living_cards import CardHost

            def _send(platform: str, chat: Any, text: str,
                      buttons: Any = None, parse_mode: str = ""
                      ) -> tuple[bool, str]:
                try:
                    # The gateway's send declares parse_mode, but an
                    # injected/fake gateway may not — pass it only
                    # when the verb declares it (the live-session
                    # convention: detected by signature).
                    _send_kwargs: dict[str, Any] = {}
                    if parse_mode:
                        try:
                            if "parse_mode" in inspect.signature(
                                    self.gateway.send).parameters:
                                _send_kwargs = {"parse_mode": parse_mode}
                        except (TypeError, ValueError):
                            _send_kwargs = {}
                    res = self.gateway.send(
                        platform, chat, text, buttons=buttons,
                        **_send_kwargs)
                except Exception:  # noqa: BLE001 - host degrades
                    return (False, "")
                if res is None or not getattr(res, "ok", False):
                    return (False, "")
                return (True, str(getattr(res, "message_id", "")
                                  or ""))

            def _edit(chat: Any, message_id: str, text: str,
                      buttons: Any = None, parse_mode: str = ""
                      ) -> bool:
                adapter = self._chat_adapter(chat.platform)
                if adapter is None:
                    return False
                return edit_session_message(
                    adapter, chat, message_id, text, buttons=buttons,
                    parse_mode=parse_mode)

            def _queue_edit(chat: Any, message_id: str, text: str,
                            buttons: Any = None, parse_mode: str = ""
                            ) -> bool:
                # The 1s clock tick's verb: the adapter's async
                # live-edit queue (1/s per message, latest-only),
                # so the ticker never waits on the network.  An
                # adapter without the queue refuses, and the host
                # falls back to the synchronous edit.
                adapter = self._chat_adapter(chat.platform)
                if adapter is None:
                    return False
                queue_live_edit = getattr(adapter, "queue_live_edit",
                                          None)
                if not callable(queue_live_edit):
                    return False
                return bool(queue_live_edit(
                    chat, message_id, text, buttons=buttons,
                    parse_mode=parse_mode))

            def _register_picks(chat_key: str, commands: list,
                                owner_key: str,
                                operation_id: str) -> str:
                # Living Chat P3 (P2 remainder #1): a card that
                # landed in the numbered form registers its
                # actions under its own identity at send time,
                # so a bare number resolves against the card —
                # whichever producer built it.
                return self._button_pick_store().register_operation(
                    chat_key, list(commands), owner_key=owner_key,
                    operation_id=operation_id, kind="living-card")

            host = CardHost(self._living_card_store(),
                            send=_send, edit=_edit,
                            queue_edit=_queue_edit,
                            register_picks=_register_picks)
            self._living_card_host_obj = host
        return host

    @staticmethod
    def _card_chat_ref(card: Any) -> Any:
        from ...social.chat.base import ChatRef

        return ChatRef(platform=card.platform, chat_id=card.chat_id)

    # ── startup journey ─────────────────────────────────────────

    def _readiness_facts(self, started: list[str]) -> dict[str, Any]:
        """The facts the startup readiness card reports — each
        gathered from the subsystem that owns it, at boot."""
        facts: dict[str, Any] = {
            "storage": getattr(self.context, "db", None) is not None,
            "recovery": None, "platforms": [], "brain": None,
            "scheduler": None, "agency": None, "missions": None}
        intent = getattr(self, "_boot_intent_receipt", None)
        journal = getattr(self, "_boot_update_receipt", None)
        if isinstance(intent, dict):
            facts["recovery"] = intent
        elif isinstance(journal, dict) and journal.get("recovered"):
            facts["recovery"] = journal
        try:
            known = list(self.gateway.known_platforms() or [])
        except Exception:  # noqa: BLE001 - facts never break boot
            known = []
        up = {str(s) for s in (started or [])}
        seen = set()
        for name in known:
            seen.add(str(name))
            facts["platforms"].append((
                str(name), "up" if str(name) in up else "down",
                "" if str(name) in up else "not started this boot"))
        for name in sorted(up - seen):
            facts["platforms"].append((name, "up", ""))
        try:
            from ..notifier import resolve_brain_gate

            gate = resolve_brain_gate(self.context)
            if gate is not None and gate.degraded_now:
                facts["brain"] = (
                    "degraded",
                    "the brain's last observed outcome was a "
                    "failure — personal surfaces stay observe-only "
                    "until it answers again")
            else:
                facts["brain"] = ("ready", "")
        except Exception:  # noqa: BLE001 - facts never break boot
            facts["brain"] = None
        scheduler = getattr(self, "_scheduler", None)
        if scheduler is None:
            facts["scheduler"] = ("down", "no scheduler this boot")
        else:
            try:
                running = bool(scheduler.running())
            except Exception:  # noqa: BLE001
                running = False
            facts["scheduler"] = (
                ("running", "") if running else
                ("down", "scheduler not running"))
        agency = getattr(self, "_agency", None)
        if isinstance(agency, dict):
            facts["agency"] = agency.get("readiness")
        return facts

    def _publish_startup_card(self, started: list[str]) -> None:
        """Deliver the boot's ONE readiness surface to the owner
        chats (doc 4): persisted first (the retained record),
        then published through the living-card machinery.
        Never raises."""
        from ...social.chat.living_cards import build_readiness_card

        facts = self._readiness_facts(started)
        store = self._living_card_store()
        host = self._living_card_host()
        for key in _key_set(self.settings.partner.owner_chats):
            plat, _, cid = key.partition(":")
            if not cid:
                continue
            card = build_readiness_card(
                facts, chat_key=key, platform=plat, chat_id=cid)
            store.save(card)  # the retained record, before delivery
            host.publish(card, self._card_chat_ref(card))
            _log.info("startup card %s for %s: verdict %s, "
                      "delivered %s", card.card_id, key,
                      card.status, card.delivered)

    def _deliver_pending_startup_card(self, message: Any) -> None:
        """Show the startup record when the transport actually
        connects (doc 4): an owner chat's first interaction
        delivers any readiness card boot could not. Never
        raises (the caller failure-isolates it too)."""
        chat_key = str(getattr(message.chat, "key", "") or "")
        if not chat_key:
            return
        if chat_key not in _key_set(self.settings.partner.owner_chats):
            return
        store = self._living_card_store()
        pending = [c for c in store.live_for_chat(chat_key)
                   if c.family == "readiness" and not c.delivered]
        if not pending:
            return
        host = self._living_card_host()
        for card in pending:
            host.deliver(card, message.chat)

    # ── restart journey ─────────────────────────────────────────

    def _open_restart_card(self, message: Any, chat_key: str,
                           kind: str) -> Any:
        """Open the restart journey card in the requesting chat.
        Returns the card, or None when this turn has no chat
        surface to hold it. Never raises.

        Exactly once per operation (orphanfix): the card records
        the message that asked for it, and a second opening for
        the SAME message in the SAME boot — an own-echo or
        redelivery of the owner's command reaching the handler
        again — reuses that card (live or just closed) instead
        of publishing a twin.  A genuinely new command (a new
        message) always opens its own journey."""
        if message is None or getattr(message, "chat", None) is None:
            return None
        try:
            from ...social.chat.living_cards import build_restart_card

            store = self._living_card_store()
            origin = str(getattr(message, "message_id", "") or "")
            if origin:
                existing = store.latest("restart", chat_key)
                if existing is not None:
                    state = existing.state or {}
                    if str(state.get("origin_message_id") or "") \
                            == origin and str(
                                state.get("boot_id") or "") \
                            == self._play_dl_boot_id():
                        return existing
            chat = message.chat
            card = build_restart_card(
                chat_key=chat_key,
                owner_key=_pick_owner_key(message),
                platform=str(getattr(chat, "platform", "") or ""),
                chat_id=str(getattr(chat, "chat_id", "") or ""),
                kind=kind)
            card.state = {**card.state,
                          "boot_id": self._play_dl_boot_id(),
                          "origin_message_id": origin}
            store.save(card)
            self._living_card_host().publish(card, chat)
            return card
        except Exception as exc:  # noqa: BLE001 - journey is a surface
            _log.warning("restart card not opened: %s", exc)
            return None

    def _revise_restart_card(self, card: Any, message: Any,
                             **changes: Any) -> Any:
        """Deliver one journey revision to the card's chat.
        Never raises; returns the (possibly revised) card."""
        if card is None or message is None:
            return card
        try:
            return self._living_card_host().revise(
                card, message.chat, **changes)
        except Exception as exc:  # noqa: BLE001 - journey is a surface
            _log.warning("restart card revision failed: %s", exc)
            return card

    def _finalize_restart_card(self, receipt: dict[str, Any]) -> None:
        """Write the restart journey's final state — called by
        the NEW process with the restart-truth receipt (and, for
        a plain restart that left no receipt, by the boot sweep
        below with the process-up witness only)."""
        from ...social.chat.living_cards import (
            finalize_plain_restart_card,
            finalize_restart_card,
        )

        store = self._living_card_store()
        card = store.latest("restart")
        if card is None or card.terminal:
            return
        opened_boot = str((card.state.get("restart") or {})
                          .get("boot_id") or card.state.get(
                              "boot_id") or "")
        if opened_boot and opened_boot == self._play_dl_boot_id():
            return  # opened by THIS process; its journey is live
        if receipt:
            done = finalize_restart_card(card, receipt)
        else:
            done = finalize_plain_restart_card(
                card, boot_id=self._play_dl_boot_id())
        old = done.revision
        done.revision = old + 1
        if not store.save(done, expect_revision=old):
            return
        try:
            self._living_card_host().deliver(
                done, self._card_chat_ref(done))
        except Exception as exc:  # noqa: BLE001 - surface, not boot
            _log.warning("restart card final delivery failed: %s",
                         exc)

    # ── fenced card taps ────────────────────────────────────────

    def _living_card_tap(self, card_id: str, revision: int,
                         index: int, chat_key: str,
                         message: Any = None) -> str:
        """Resolve one ``cardtap`` tap (Living Chat P2 fencing).

        Current revision → the action's command dispatches
        through the ordinary control path (grants re-checked
        there). Superseded revision → the honest stale answer
        with the CURRENT card rendered, and the live card is
        re-delivered so the current state is what is on screen.
        Unknown card → a plain "gone" answer. Nothing stale ever
        executes.
        """
        from ...social.chat.living_cards import (
            STALE_CARD_MESSAGE,
            TapStatus,
            render_card,
            resolve_card_tap,
        )

        owner = _pick_owner_key(message) if message is not None \
            else ""
        out = resolve_card_tap(
            self._living_card_store(), card_id, revision, index,
            chat_key=chat_key, owner_key=owner)
        if out.status is TapStatus.OK and out.command:
            return self.handle_control(
                "/" + out.command.lstrip("/"), chat_key,
                message=message)
        if out.status is TapStatus.STALE and out.card is not None:
            card = out.card
            if message is not None:
                try:
                    self._living_card_host().deliver(
                        card, message.chat)
                except Exception as exc:  # noqa: BLE001
                    _log.debug("stale card re-delivery failed: %s",
                               exc)
            platform = (chat_key or "").partition(":")[0]
            return (STALE_CARD_MESSAGE + "\n"
                    + render_card(card, platform).text)
        if out.status is TapStatus.OUT_OF_RANGE and out.card is not None:
            return (f"that card has {len(out.card.actions)} "
                    "action(s) — the buttons on its current "
                    "version are the ones that work.")
        return ("that card is gone — it was replaced, expired, or "
                "belonged to an earlier run, and nothing was run "
                "from it.")

    # ── boot mission resumption ─────────────────────────────────────────

    def _start_native_build(self) -> None:
        """Spawn the native-accelerator build on a daemon thread.

        The build (and a compiler install on Windows, when none
        exists) takes minutes and must never hold up chat readiness;
        the libraries load lazily, so a build that lands mid-process
        is picked up by the next probe.  One attempt per boot at
        most — ``native.ensure_built`` records failures on disk and
        refuses to retry one for a day.
        """

        def _job() -> None:
            try:
                self._ensure_native_built()
            except Exception:  # noqa: BLE001 - boot continues regardless
                _log.exception("native self-provision failed")

        thread = threading.Thread(target=_job, name="native-boot-build",
                                  daemon=True)
        thread.start()

    def _start_font_stock(self) -> None:
        """Spawn the full font-pack stock on a daemon thread.

        The pack is ~2,000 families / ~2.5 GB at the pinned
        commit and must never hold up chat readiness; the
        stocker runs in bounded resumable batches and lands
        mid-process, after which the next /fonts read sees the
        stocked pack.  One attempt per boot at most — a fatal
        attempt is not retried for an hour unless forced.
        """

        def _job() -> None:
            try:
                self._ensure_font_pack_stocked()
            except Exception:  # noqa: BLE001 - boot continues regardless
                _log.exception("font self-provision failed")

        thread = threading.Thread(target=_job, name="font-boot-stock",
                                  daemon=True)
        thread.start()

    def _start_boot_mission_resume(self) -> None:
        """Spawn the boot mission-resumption sweep on a daemon thread.

        The pass #54 run-claim is the arbiter: the sweep, a chat
        ``/mission resume``, the ops watcher's self-heal and a CLI
        resume can never double-drive a mission — whoever claims it
        first drives it, the rest are refused. This also composes
        with the self-update restart path (:meth:`_recover_interrupted_update`):
        an update restart is just another boot to this sweep, and if
        update recovery later restores a state snapshot, any mission
        this sweep drove reverts with that snapshot and is simply
        resumable again on the next boot.
        """

        def _job() -> None:
            try:
                self._resume_interrupted_missions()
            except Exception:  # noqa: BLE001 - boot continues regardless
                _log.exception("boot mission resumption failed")
            finally:
                self._release_db_thread()

        self._boot_resume_thread = threading.Thread(
            target=_job, name="mission-boot-resume", daemon=True)
        self._boot_resume_thread.start()

    @staticmethod
    def _mission_driver_live(mission: Any) -> bool:
        """True when a live driver holds ``mission``, by the runner's
        own claim-liveness rule (pass #54 ``_claim_is_live``): a
        foreign live pid is a live driver however fresh its heartbeat,
        a dead pid's claim is dead however fresh, and a same-process
        claim is live only while it keeps refreshing. Probes the
        persisted run claim, falling back to the heartbeat (a driver
        that died before its claim write — or an older row — still
        left one)."""
        from ...missions.runner import MissionRunner

        state = mission.state or {}
        claim = state.get("run_claim")
        if not (isinstance(claim, dict) and claim.get("token")):
            hb = state.get("heartbeat") or {}
            claim = {"pid": hb.get("pid"), "at": hb.get("at")}
        return MissionRunner._claim_is_live(claim)

    def _resume_interrupted_missions(self) -> dict[str, Any]:
        """Resume the missions a previous process left interrupted.

        Selection — deliberately narrower than ``MissionStore.resumable()``
        (which is every non-terminal row):

        * RUNNING with a dead/stale driver (per the run-claim liveness
          rule) → driven to completion.
        * PENDING with drive evidence (a heartbeat, a run claim, or
          completed steps — it died between create and its first
          heartbeat flip) → driven; a pristine PENDING was never
          started and is left alone.
        * RUNNING with a live driver → skipped; the claim refuses a
          second driver anyway.
        * PAUSED → left PAUSED (an explicit owner hold is not boot's
          to override).
        * Terminal rows are never revived — including the ones a
          reconcile-on-read already flipped to FAILED (recognizable
          by ``state["status_note"]`` starting ``"reconciled:"``);
          reviving those is the owner's deliberate ``/mission replan``.

        Terminal catch-up rides along first: a mission that finished
        while Devon was down whose terminal push was never marked
        delivered gets it re-delivered exactly once (the runner's
        own catch-up checks the persisted milestone marks).
        Reconcile-marked failures are excluded — a surface already
        surfaced that failure when it flipped the row.

        Drives run one thread + one production wired runner per
        mission (``max_iterations=0``: unlimited, budget-bound — the
        chat spawner's semantics), so a long mission never delays
        the fleet's claims and one bad mission never blocks the
        others. Returns the summary dict; when the sweep actually
        did something it also emits ONE owner summary through the
        durable Notifier (see :meth:`_report_boot_mission_resume`).
        Silence when nothing was resumed.
        """
        from ...core.errors import ValidationError
        from ...missions import MissionStatus, MissionStore, wired_runner

        summary: dict[str, Any] = {
            "resumed": [], "failed": [], "skipped_live": [],
            "held_paused": 0, "terminal_caught_up": []}
        db = getattr(self.context, "db", None)
        if db is None:
            return summary
        store = MissionStore(db)

        # 1) Terminal catch-up.
        for status in sorted(MissionStatus.TERMINAL):
            try:
                rows = store.list(status=status, limit=50)
            except Exception as _partner_exc:
                record_failure("runtime.PartnerRuntime._resume_interrupted_missions", _partner_exc)
                continue
            for mission in rows:
                state = mission.state or {}
                if str(state.get("status_note") or "").startswith(
                        "reconciled:"):
                    continue
                marks = state.get("milestones") or []
                if any(isinstance(e, dict)
                       and e.get("event") == f"terminal:{mission.status}"
                       for e in marks):
                    continue
                try:
                    wired_runner(self.context, store=store).run(mission)
                    summary["terminal_caught_up"].append(mission.id)
                except Exception as exc:  # noqa: BLE001 - isolated per mission
                    summary["failed"].append({
                        "id": mission.id, "name": mission.name,
                        "error": f"terminal catch-up: {exc}"})

        # 2) Select interrupted missions.
        targets: list[Any] = []
        for mission in store.resumable():
            if mission.status == MissionStatus.PAUSED:
                summary["held_paused"] += 1
            elif mission.status == MissionStatus.RUNNING:
                if self._mission_driver_live(mission):
                    summary["skipped_live"].append(mission.id)
                else:
                    targets.append(mission)
            elif mission.status == MissionStatus.PENDING:
                state = mission.state or {}
                driven = bool(state.get("heartbeat")
                              or state.get("run_claim")
                              or state.get("completed_steps"))
                if driven and not self._mission_driver_live(mission):
                    targets.append(mission)

        # 3) Drive them — one thread + wired runner per mission.
        lock = threading.Lock()

        def _drive(mission: Any) -> None:
            try:
                result = wired_runner(self.context, store=store).run(
                    mission, max_iterations=0)
                with lock:
                    summary["resumed"].append({
                        "id": mission.id, "name": mission.name,
                        "goal": mission.goal, "status": result.status})
            except ValidationError:
                # The claim did its job: another driver got there
                # first. Not a failure.
                with lock:
                    summary["skipped_live"].append(mission.id)
            except Exception as exc:  # noqa: BLE001 - isolated per mission
                with lock:
                    summary["failed"].append({
                        "id": mission.id, "name": mission.name,
                        "error": str(exc) or type(exc).__name__})
            finally:
                self._release_db_thread()

        threads = [
            threading.Thread(target=_drive, args=(mission,),
                             name=f"mission-boot-resume-{mission.id[:8]}",
                             daemon=True)
            for mission in targets]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        if (summary["resumed"] or summary["failed"]
                or summary["terminal_caught_up"]):
            self._report_boot_mission_resume(summary)
        else:
            _log.info("boot mission resume: nothing interrupted to resume")
        return summary

    def _report_boot_mission_resume(self, summary: dict[str, Any]) -> None:
        """Surface a boot resumption that acted to the owner: one
        durable Notifier publish (the alert persists even if live
        delivery fails) plus a log line — the same report-once shape
        as :meth:`_report_update_recovery`. Never raises."""
        resumed = summary.get("resumed") or []
        failed = summary.get("failed") or []
        caught = summary.get("terminal_caught_up") or []
        lines: list[str] = []
        for entry in resumed:
            lines.append(
                f"▶ {entry['name']} [{entry['id'][:8]}] — "
                f"{str(entry.get('goal') or '')[:80]} → {entry['status']}")
        for entry in failed:
            lines.append(
                f"✖ {entry['name']} [{entry['id'][:8]}] — resume "
                f"failed: {entry['error']}")
        if caught:
            lines.append(
                f"🔔 {len(caught)} finished mission(s) had an "
                "undelivered completion notice — re-sent.")
        if summary.get("held_paused"):
            lines.append(
                f"⏸ {summary['held_paused']} paused mission(s) left paused.")
        title = f"missions: resumed {len(resumed)} at boot"
        if failed:
            title += f", {len(failed)} failed"
        body = "\n".join(lines)
        if failed:
            _log.warning("boot mission resume acted: %s", title)
        else:
            _log.info("boot mission resume acted: %s", title)
        try:
            from ..notifier import Notifier

            Notifier(self.context, gateway=self.gateway).publish(
                "missions", title, body, force=True,
                alert_hints=({"failed": True,
                              "subject": "boot mission resume"}
                             if failed else
                             {"notice": True,
                              "subject": "boot mission resume"}))
        except Exception as exc:  # noqa: BLE001 - reporting is best-effort
            _log.warning("boot mission resume notice not delivered: %s", exc)

    def _arena_notify(self, text: str) -> None:
        """Deliver an arena build review to the owner, on every live channel."""
        from ...social.chat.base import ChatRef

        for key in _key_set(self.settings.partner.owner_chats):
            plat, _, cid = key.partition(":")
            if not cid:
                continue
            try:
                self.gateway.send(plat, ChatRef(platform=plat, chat_id=cid), text)
            except Exception as e:
                record_failure("runtime.PartnerRuntime._arena_notify", e)

    def _tick_beacon(self, force: bool = False) -> None:
        """Write the status beacon on cadence (wave 94).  Never raises."""
        from ..beacon import BEACON_INTERVAL_S

        now = time.time()
        if not force and now < self._beacon_next:
            return
        self._beacon_next = now + BEACON_INTERVAL_S
        try:
            from ..beacon import build_beacon_state, write_status

            write_status(self.settings.home, build_beacon_state(self))
        except Exception as e:
            record_failure("runtime.PartnerRuntime._tick_beacon", e)
            _log.debug("status beacon write failed", exc_info=True)

    def run(self, *, duration: float | None = None) -> None:
        self._started = time.time()
        self._beacon_next = 0.0  # write one immediately at startup
        # SIGTERM (supervisor stop, `kill`, phone process kill) must take
        # the same path as Ctrl-C: the loop exits and `finally` runs
        # stop(), which writes the final beacon with stopped=True so
        # `nm status` reports a clean stop instead of a stale death.
        from ...core.shutdown import (
            install_sigint_as_interrupt,
            install_sigterm_as_interrupt,
            install_windows_console_handler,
        )

        install_sigterm_as_interrupt()
        # Ctrl-C gets the managed handler too: the interpreter default
        # only fires when the disposition is default, and a launcher
        # that ignores SIGINT hands the ignore down — on the EC2 host
        # Ctrl-C did nothing at all and the owner had to close the
        # console window to stop the runtime (2026-10-26).
        install_sigint_as_interrupt()
        # Windows console reality: Ctrl-Break and the console window's
        # close button are not signals at all — they arrive as console
        # control events on an OS thread. The handler flips the same
        # stop event this loop polls, so it lands even when the main
        # thread is slow to reach a bytecode boundary. (No-op off
        # Windows.)
        install_windows_console_handler(
            lambda _event: self._stopped.set())
        started = self.start()
        _log.info("partner runtime running on: %s (Ctrl-C to stop)", ",".join(started) or "none")
        try:
            if duration is not None:
                deadline = time.time() + duration
                while not self._stopped.is_set() and time.time() < deadline:
                    self._tick_beacon()
                    time.sleep(0.5)
            else:
                while not self._stopped.is_set():
                    self._tick_beacon()
                    time.sleep(0.5)
        except KeyboardInterrupt as e:  # noqa: E103, E106 - interrupt ends the beacon loop; finally stops it
            record_failure("runtime.PartnerRuntime.run", e)
        finally:
            self.stop()

    def _start_download_swarm_pool(self) -> None:
        """Boot the download swarm's daemon pump.

        One shared SwarmPool over the durable queue: crash-orphaned
        running jobs are re-queued for resume first, then the pump
        drains queued jobs on its own clock.  A second call is a
        no-op (SwarmPool.start guards it).  Never raises — a failure
        leaves _swarm_pool None and is recorded, so boot continues.
        """
        from ...media.download_swarm import SwarmPool, SwarmQueue, default_queue_path

        try:
            queue = SwarmQueue(default_queue_path(self.context))
            self._swarm_pool = SwarmPool(queue, context=self.context)
            self._swarm_pool.resume_stale()
            self._swarm_pool.start()
            _log.info("download swarm pump started (queue: %s)",
                      queue.path)
        except Exception as exc:  # noqa: BLE001 - boot never dies here
            record_failure(
                "runtime.PartnerRuntime.start:swarm_pool", exc)
            self._swarm_pool = None

    def _stop_download_swarm_pool(self) -> None:
        """Stop the download swarm's daemon pump.  Idempotent — a
        second call is a no-op.  Runs after the chat pool drains, so
        no in-flight download outlives the runtime's shutdown."""
        pool = getattr(self, "_swarm_pool", None)
        self._swarm_pool = None
        if pool is None:
            return
        try:
            pool.close()
        except Exception as exc:  # noqa: BLE001 - best-effort teardown
            record_failure(
                "runtime.PartnerRuntime.stop:swarm_pool", exc)

    def _start_metrics_exporter(self) -> None:
        """Prometheus export of the shared metrics registry (which
        carries the ``vcpu_spawn_*`` turn-latency / queue-wait /
        worker metrics). Opt-in: ``NM_METRICS_EXPORT_PATH`` names
        the file to snapshot to every 15s; unset means off. Never
        raises — a bad path leaves the exporter off and is recorded.
        """
        import os as _os

        path = _os.environ.get("NM_METRICS_EXPORT_PATH", "").strip()
        self._metrics_exporter = None
        if not path:
            return
        from ...core.observability import MetricsExporter, global_metrics

        try:
            self._metrics_exporter = MetricsExporter(
                global_metrics, path=path).start()
            _log.info("metrics exporter started (path: %s)", path)
        except Exception as exc:  # noqa: BLE001 - exporter is optional
            record_failure(
                "runtime.PartnerRuntime.start:metrics_exporter", exc)
            self._metrics_exporter = None

    def _stop_metrics_exporter(self) -> None:
        """Stop the Prometheus exporter. Idempotent; a second call
        is a no-op. Writes one final snapshot first so the file
        reflects the run's last state."""
        exporter = getattr(self, "_metrics_exporter", None)
        self._metrics_exporter = None
        if exporter is None:
            return
        try:
            exporter.stop()
        except Exception as exc:  # noqa: BLE001 - best-effort teardown
            record_failure(
                "runtime.PartnerRuntime.stop:metrics_exporter", exc)

    def _start_idle_ticker(self) -> list[str]:
        """Start labelled default idle jobs on the shared farm.

        Indexing (``NM_IDLE_ROOT``, else the settings home) builds
        the change-detection/search warm-up index; cache-warming
        pre-imports department modules (``NM_IDLE_WARM_MODULES``
        comma list overrides) so first commands don't pay import
        latency.  Both are cooperative generators: they yield per
        file/module and preempt instantly for owner/real work —
        useful work filling idle slices, never busywork, never
        competing with chat.  ``NM_IDLE_WORK=off`` opts out,
        ``NM_IDLE_INTERVAL_S`` pins the period (default 300s),
        dry-run never starts it.  Returns registered job names."""
        if getattr(self, "_idle_registry", None) is not None:
            return list(getattr(self, "_idle_jobs", []))
        if getattr(self, "dry_run", False):
            return []
        if os.environ.get("NM_IDLE_WORK", "").strip().lower() in (
                "0", "off", "no", "false", "none"):
            _log.info("idle ticker off (NM_IDLE_WORK opt-out)")
            return []
        interval_s = 300.0
        raw_interval = os.environ.get(
            "NM_IDLE_INTERVAL_S", "").strip()
        if raw_interval:
            try:
                interval_s = max(1.0, float(raw_interval))
            except ValueError:
                _log.warning("bad NM_IDLE_INTERVAL_S=%r — using %s",
                             raw_interval, interval_s)
        root = os.environ.get("NM_IDLE_ROOT", "").strip() or str(
            getattr(self.settings, "home_path", "")
            or getattr(self.settings, "home", "") or "")
        raw_modules = os.environ.get(
            "NM_IDLE_WARM_MODULES", "").strip()
        modules = [m.strip() for m in raw_modules.split(",")
                   if m.strip()] if raw_modules else [
            "nomorals.core.lanes",
            "nomorals.core.farm_executor",
            "nomorals.agents.runtime_vcpu",
            "nomorals.agents.partner.department",
            "nomorals.search.federated",
            "nomorals.media.download_swarm",
        ]
        from ...core.lanes import get_shared_farm
        from ..runtime_vcpu import (IdleWorkRegistry, file_index_idle,
                                    module_warm_idle)

        farm = get_shared_farm()
        registry = IdleWorkRegistry(farm)
        names: list[str] = []
        if root:
            registry.register(
                "file-index", category="indexing",
                factory=lambda: file_index_idle(root),
                interval_s=interval_s, label=f"index:{root}")
            names.append("file-index")
        if modules:
            registry.register(
                "module-warm", category="cache_warming",
                factory=lambda: module_warm_idle(list(modules)),
                interval_s=interval_s, label="warm:departments")
            names.append("module-warm")
        # Wave19: anticipation + tech-radar labelled idle work on
        # the same ticker/farm (preemptible, yields to owner work).
        try:
            from ...anticipation.idle import anticipation_idle_schedule
            from ...tech_radar.idle import tech_radar_idle_schedule
            for _spec in (anticipation_idle_schedule()
                          + tech_radar_idle_schedule(
                              include_producers=True)):
                registry.register(
                    _spec.name, category=_spec.category,
                    factory=_spec.make_work,
                    interval_s=max(interval_s, _spec.interval_s),
                    label=_spec.label)
                names.append(_spec.name)
        except Exception as exc:  # noqa: BLE001 idle never breaks boot
            record_failure("runtime.PartnerRuntime.idle_wave19", exc)
        if not names:
            from ...core.lanes import release_shared_farm

            release_shared_farm()
            return []
        tick_s = 1.0
        raw_tick = os.environ.get("NM_IDLE_TICK_S", "").strip()
        if raw_tick:
            try:
                tick_s = max(0.05, float(raw_tick))
            except ValueError:
                pass
        registry.start(tick_s=tick_s)
        self._idle_registry = registry
        self._idle_jobs = names
        try:
            self.context.extras["idle_registry"] = registry
            self.context.extras.setdefault("virtual_farm", farm)
        except Exception as exc:  # noqa: BLE001 - publish best-effort
            record_failure(
                "runtime.PartnerRuntime.idle_publish", exc)
        _log.info("idle ticker started: %s (interval %ss, root %s)",
                  names, interval_s, root or "-")
        return names

    def _stop_idle_ticker(self) -> None:
        """Clean idle shutdown: stop starting new idle runs, join
        the ticker, drop the shared-farm lease.  In-flight idle
        slices are cooperative and finish/yield on the farm."""
        registry = getattr(self, "_idle_registry", None)
        if registry is None:
            return
        self._idle_registry = None
        self._idle_jobs = []
        try:
            registry.stop()
        except Exception as exc:  # noqa: BLE001 - teardown best-effort
            record_failure("runtime.PartnerRuntime.idle_stop", exc)
        try:
            from ...core.lanes import release_shared_farm

            release_shared_farm()
        except Exception as exc:  # noqa: BLE001 - teardown best-effort
            record_failure(
                "runtime.PartnerRuntime.idle_release", exc)

    def stop(self) -> None:
        self._stopped.set()
        self._stop_idle_ticker()
        try:
            self._stop_pump_watchdog()
        except Exception as e:
            record_failure("runtime.PartnerRuntime.stop:pump_watchdog", e)
        if getattr(self, "_arena", None) is not None:
            try:
                self._arena.stop_loop()
            except Exception as e:
                record_failure("runtime.PartnerRuntime.stop", e)
        if getattr(self, "_research", None) is not None:
            try:
                self._research.stop_loop()
            except Exception as e:
                record_failure("runtime.PartnerRuntime.stop:2723", e)
        if self._autonomy is not None:
            try:
                self._autonomy.stop()
            except Exception as e:
                record_failure("runtime.PartnerRuntime.stop:2728", e)
        _ledger = getattr(self, "_autonomy_db_handle", None)
        if _ledger is not None:
            self._autonomy_db_handle = None
            try:
                _ledger.close()
            except Exception as e:  # noqa: BLE001 - best-effort teardown
                record_failure("runtime.PartnerRuntime.stop:ledger", e)
        _shared = getattr(self, "_shared_claims_db_obj", None)
        if _shared is not None:
            self._shared_claims_db_obj = None
            try:
                _shared.close()
            except Exception as e:  # noqa: BLE001 - best-effort teardown
                record_failure("runtime.PartnerRuntime.stop:shared", e)
        if getattr(self, "_scheduler", None) is not None:
            try:
                self._scheduler.stop()
            except Exception as e:
                record_failure("runtime.PartnerRuntime.stop:2733", e)
        if getattr(self, "_trigger_engine", None) is not None:
            try:
                self._trigger_engine.stop()
            except Exception as e:
                record_failure("runtime.PartnerRuntime.stop:2738", e)
        engine = getattr(self, "_game_engine_obj", None)
        if engine is not None:
            try:
                engine.shutdown()
            except Exception as e:
                record_failure("runtime.PartnerRuntime.stop:2744", e)
        self.gateway.stop()
        # Drain (bounded) BEFORE the pool shuts down and the context's DB
        # closes: an in-flight pump writing after db.close() raises
        # StorageError("database is closed") and drops the reply.
        self._drain_chat_pool()
        self._pool.shutdown(wait=False)
        self._owner_pool.shutdown(wait=False)
        router = getattr(self, "_router", None)
        if router is not None:
            try:
                router.shutdown()
            except Exception as e:  # noqa: BLE001 - best-effort teardown
                record_failure("runtime.PartnerRuntime.stop:router", e)
        group_runtime = getattr(self, "_group_runtime", None)
        if group_runtime is not None:
            try:
                group_runtime.shutdown(wait=False)
            except Exception as e:  # noqa: BLE001 - best-effort teardown
                record_failure("runtime.PartnerRuntime.stop:group_lanes", e)
        command_lanes = getattr(self, "_command_lanes", None)
        if command_lanes is not None:
            try:
                command_lanes.shutdown(wait=False)
            except Exception as e:  # noqa: BLE001 - best-effort teardown
                record_failure("runtime.PartnerRuntime.stop:command_lanes", e)
        self._stop_download_swarm_pool()
        self._stop_metrics_exporter()
        # final beacon, marked stopped — `nm status` then reports a clean
        # "stopped" instead of "went stale"
        try:
            from ..beacon import build_beacon_state, write_status

            state = build_beacon_state(self)
            state["stopped"] = True
            write_status(self.settings.home, state)
        except Exception as e:
            record_failure("runtime.PartnerRuntime.stop:2760", e)
        _log.info("partner runtime stopped: %s", self._stats_snapshot())

    def status(self) -> dict[str, Any]:
        return {
            "stats": self._stats_snapshot(),
            "pumps": self.pump_liveness(),
            "mood": self.brain.mood.current().to_dict(),
            "relationship": {
                "stage": self.brain.relationship.stage,
                "trust": self.brain.relationship.trust,
                "milestones": len(self.brain.relationship.milestones),
                "fights": len(self.brain.relationship.fights),
            },
            "platforms": self.gateway.status(),
            # Effective delivery mode (seam A): durable / direct /
            # durable-requested-unavailable — visible here, not just
            # in a log line.
            "delivery": {
                "mode": self.gateway.delivery_mode,
                "durable_outbox": bool(self.gateway.durable_outbox),
                "outbox": self.gateway.outbox is not None,
            },
            # Degradation ladders (llm / telegram / voice): which rung
            # each subsystem is serving from right now. Empty when the
            # error system never wired (shouldn't happen in production).
            "degradation": self._degradation_status(),
            "autonomy": self._autonomy.status() if self._autonomy else "off",
            # Dynamic lexicon voice feed: per-category term counts so the
            # owner can see what the feed is working with (deeper inspection
            # via the research_lexicon tool: action=terms|stats).
            "lexicon": (
                self.brain.lexicon.status()
                if self.brain.lexicon is not None
                else {"available": False, "enabled": False, "module": "partner"}
            ),
            # Partner failure ledger: best-effort fallbacks that fired
            # instead of raising. Additive key; absent when the ledger
            # module is unavailable (never breaks status).
            "failures": _partner_failures_status(),
            # Wave D: how many interactive replies hit the reply budget and
            # fell back instead of stalling the chat.
            "reply_timeouts": self.brain.responder.reply_timeouts,
            # Wave-9 department organ: roster/sizing/learning verdict
            # in one additive key; never breaks status.
            "department": _partner_department_status(),
        }

    def _degradation_status(self) -> dict[str, Any]:
        """Ladder snapshot for status surfaces. Never raises."""
        es = getattr(self.context, "error_system", None)
        if es is None:
            return {"wired": False, "degraded": [], "ladders": {}}
        try:
            return {
                "wired": True,
                "degraded": es.ladders.degraded_subsystems(),
                "ladders": es.ladders.status_all(),
            }
        except Exception as e:
            record_failure("runtime.PartnerRuntime._degradation_status", e)
            return {"wired": True, "degraded": [], "ladders": {}}

    def say(self, chat_key: str, text: str, *, reply_to: str = "") -> Any:
        """Owner-initiated send (CLI `partner --say`): goes through the gateway,
        which keeps it rate-limited and audited like everything else."""
        chat = ChatRef.parse(chat_key)
        return self.gateway.send(chat.platform, chat, text, reply_to=reply_to)

    def _adopt_power_mode(self) -> None:
        """Power mode persists across restarts: re-widen on boot if unlocked."""
        if self.gateway is None:
            # Defensive: the gateway is built in __init__ before this runs,
            # but never crash boot on a None gateway — just skip the widen.
            _log.warning("power-mode restore skipped: gateway not ready")
            return
        try:
            from ..power import power_mode_for

            power = power_mode_for(self.context)
            power.adopt_persisted_state()
            if power.active:
                # unlimited inbound while power is active (0 = no cap)
                self.gateway.set_rate_limit(0)
        except Exception as exc:  # noqa: BLE001
            _log.warning("power-mode restore failed: %s", exc)

    def _apply_persisted_mode(self) -> None:
        """A /mode switch (or `nm partner --mode`) persists; honor it on boot."""
        try:
            data = KVStore(self.context.db).get("partner.autonomy_mode", default={})
            persisted = str(data.get("mode") or "")
            if persisted in {"off", "suggest", "auto"}:
                self.settings.partner.autonomy_mode = persisted
        except Exception as e:
            record_failure("runtime.PartnerRuntime._apply_persisted_mode", e)

    # ── control commands (live steering) ─────────────────────────────────────
    def _immune_event_sink(self):
        """Organ-bus sink for immune events (AA-42).

        Immune events (threat detected / contained, antibody created,
        false positive retired) persist into the cross-organ event bus
        (``organ_events``, dst ``brain`` — the same dst research and
        wisdom emit decision-relevant events to). Returns None when
        the context carries no db; the immune surface then keeps its
        events on its own state record instead.
        """
        db = getattr(self.context, "db", None)
        if db is None:
            return None
        from ... import organs

        def _sink(kind: str, payload: dict) -> None:
            organs.emit(db, "immune", "brain", kind, payload)

        return _sink

    def _immune_police_fns(self):
        """The immune police's teeth (doc 20 P7): the grant
        registry's revoke-by-id and the own-process registry's
        fenced kill, injected into the immune surface at this
        composition point — immune/ imports no core module
        (layering), and injection is its pattern for every
        cross-layer capability (the event sink above is the
        precedent). Fail-open: a wiring failure returns
        (None, None) and the surface keeps its honest unwired
        receipts rather than breaking."""
        try:
            from ...core.grant_registry import police_revoke_fn
            from ...core.own_processes import police_kill_fn

            return police_revoke_fn(), police_kill_fn()
        except Exception as e:  # noqa: BLE001 - unwired beats broken
            record_failure("runtime.PartnerRuntime._immune_police_fns", e)
            return None, None

    def _is_operator(self, message: ChatMessage) -> bool:
        # Identity rule (owner correction, 2026-12-22, replacing the
        # 2026-10-20 surface veto): Devon is Stephanie — the owner is
        # the owner on EVERY surface, public bot and groups included.
        # Identity authorizes personal controls; the audience only
        # decides where a personal reply is delivered (private
        # ephemeral/DM from a group), never whether it runs.
        # Same single owner test as reply gating — a control command from a
        # chat the gating layer doesn't call owner must not run.
        # Prefer the gateway's verdict (stashed in meta) which includes the
        # DB-registered owner chats; fall back to the config-only check.
        meta = getattr(message, "meta", None)
        if isinstance(meta, dict) and meta.get("is_owner") is True:
            return True
        # The WhatsApp self-chat verdict (adapter-stamped): the paired
        # account's own "Message yourself" chat is an owner surface by
        # construction — only the account owner can write there. The
        # gateway's inbound owner test honors the same stamp, so the
        # two can never disagree.
        if isinstance(meta, dict) and meta.get("self_chat") is True:
            return True
        # The WhatsApp owner-command verdict (adapter-stamped): the
        # bridge reported one of the paired account's OWN messages
        # in a group, and the adapter promoted it to a turn because
        # it parses as a registered command. The bridge emits
        # own_message events only for the paired account itself, so
        # the stamp carries the same provenance as the self-chat
        # stamp above — the owner's identity on his own account,
        # proven by the pairing — and the gateway's inbound owner
        # test honors it identically. This is what lets the owner
        # command her from inside a WhatsApp group, exactly as on
        # the userbot. His non-command group text is never promoted
        # (the adapter keeps it persist-only), so no conversation
        # path opens with this — commands only.
        if isinstance(meta, dict) and meta.get("owner_command") is True:
            return True
        # Sender-id allowlist: the owner's Telegram user id, same number
        # on every Telegram surface. Covers the personal bot and userbot,
        # where the chat key carries an adapter prefix the owner never
        # wrote in config. Strangers' sender ids never match.
        sender_id = str(getattr(message, "sender_id", "") or "").strip()
        if sender_id and sender_id in getattr(self, "_owner_sender_ids", set()):
            return True
        # Chat-key proof only in a DM: a group key in owner_chats
        # must never make every member an operator.
        chat = getattr(message, "chat", None)
        if str(getattr(chat, "kind", "") or "") not in ("", ChatKind.DM):
            return False
        return is_owner_chat(chat, owner_chats=self._owner_chats)

    # ── one command, one handling, across surfaces ─────────────
    # (owner order 2026-11-05; see command_claims.py for the
    # incident). A Telegram message reaches this runtime once per
    # attached surface; without arbitration every surface that
    # parses a command handles it. The checkpoints in
    # _process_inner consult _command_stands_down before any
    # command branch runs.

    def _shared_claims_db(self):  # type: ignore[no-untyped-def]
        """The shared claims database both runtimes write
        (groupdup2, 2026-11-12), or None when it cannot be
        opened. Opened once per runtime, closed by :meth:`stop`.
        The file is derived with no new config
        (``~/.nomorals/shared/claims.db``, overridable by
        ``NM_SHARED_CLAIMS``) — both runtimes run as the same OS
        user on one host, so both reach it whatever their own
        ``NM_HOME`` is.

        A failed open is NOT permanent (dupfix4 fix 5): the first
        open can fail on a transient fault (a half-written file,
        a mount that is not ready yet, a lock held by the other
        runtime's first boot), and caching that failure for the
        runtime's life degrades arbitration to the home ledger
        forever. The open is retried, bounded (one attempt per
        minute — the hot path pays a timestamp check), and a late
        success INVALIDATES the ledgers cached against the home
        store so the next claim rebuilds against the shared file.
        The path derivation itself is unchanged."""
        if getattr(self, "_shared_claims_db_obj", None) is not None:
            return self._shared_claims_db_obj
        now = time.time()
        failed_at = float(
            getattr(self, "_shared_claims_db_failed_at", 0.0) or 0.0)
        if now - failed_at < _SHARED_CLAIMS_RETRY_S:
            return None
        from .command_claims import open_shared_claims_db

        db = open_shared_claims_db()
        if db is None:
            self._shared_claims_db_failed_at = now
            return None
        self._shared_claims_db_obj = db
        # A late open means the ledgers cached against the home
        # store are stale — the next claim rebuilds them against
        # the shared file, so a sibling's claim is visible here.
        self._command_claims_obj = None
        self._conversation_claims_obj = None
        from .command_claims import shared_claims_path

        _log.info(
            "shared claims store opened (late retry): %s — "
            "arbitration is shared from here",
            shared_claims_path())
        return db

    def _claims_are_shared(self) -> bool:
        """True when this runtime's claims live in the shared
        file both runtimes write (so a sibling's claim is
        visible here). False = home database only, and
        arbitration must fail to defer on unproven standing."""
        return self._shared_claims_db() is not None

    def _command_claims(self):  # type: ignore[no-untyped-def]
        ledger = getattr(self, "_command_claims_obj", None)
        if ledger is None:
            from .command_claims import (
                CommandClaimLedger,
                DurableCommandClaimLedger,
            )

            # The claim record lives in the home store whenever
            # one is attached: surfaces hosted by other runtime
            # instances/processes claim against the same table
            # (2026-11-11 seam — the in-memory ledger arbitrates
            # only inside one instance). A db-less construction
            # (test doubles, partial boots) keeps the in-memory
            # ledger and its exact legacy behaviour.
            #
            # Groupdup2: the SHARED claims file wins over the
            # home database whenever it opens — the two runtimes
            # (userbot + personal bot, separate homes on one
            # host) then claim against ONE table, so a non-game
            # cross-runtime double in groups is arbitrated, not
            # merely recorded twice. When it cannot open, the
            # home database stands and arbitration fails to
            # defer on unproven standing (rule 3).
            db = self._shared_claims_db()
            if db is None:
                db = getattr(getattr(self, "context", None),
                             "db", None)
            if db is not None and hasattr(db, "query_one") \
                    and hasattr(db, "execute"):
                try:
                    ledger = DurableCommandClaimLedger(db)
                except Exception as exc:  # noqa: BLE001 - degrade
                    record_failure(
                        "runtime.PartnerRuntime._command_claims", exc)
                    ledger = CommandClaimLedger()
            else:
                ledger = CommandClaimLedger()
            self._command_claims_obj = ledger
        return ledger

    def _reply_claims(self):  # type: ignore[no-untyped-def]
        ledger = getattr(self, "_reply_claims_obj", None)
        if ledger is None:
            from .reply_claims import ReplyClaimLedger

            ledger = ReplyClaimLedger()
            self._reply_claims_obj = ledger
        return ledger

    def _reply_already_claimed(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when this message identity already had its
        conversational turn claimed — a redelivery stands down.

        The conversational counterpart of the command claims
        (see :mod:`reply_claims` for the incident and the law).
        Never raises: a ledger fault must not silence chat, so a
        failure here lets the turn proceed unclaimed."""
        try:
            from .reply_claims import (
                CONTENT_WINDOW_S,
                reply_claim_key,
                reply_content_key,
            )

            key = reply_claim_key(message)
            if key and not self._reply_claims().claim(key):
                return True
            # A redelivery that minted a FRESH id wears a new
            # identity — the id key cannot catch it. The content
            # key (same chat, same sender, same words, short
            # window) is the same event under its new name.
            content = reply_content_key(message)
            return bool(content) and not self._reply_claims().claim(
                content, window_s=CONTENT_WINDOW_S)
        except Exception as exc:  # noqa: BLE001 - arbitration
            record_failure(               # never eats a turn
                "runtime.PartnerRuntime._reply_already_claimed", exc)
            return False

    def _shared_conversation_claims(self):  # type: ignore[no-untyped-def]
        """The shared conversational-claim ledger (dupfix3), or
        None when no store is attached. Mirrors
        :meth:`_command_claims`: the shared claims file wins
        whenever it opens, else the home database stands — and a
        db-less construction keeps no ledger (the in-memory seam
        below still guards same-runtime redelivery)."""
        ledger = getattr(self, "_conversation_claims_obj", None)
        if ledger is None:
            from .command_claims import DurableConversationClaimLedger

            db = self._shared_claims_db()
            if db is None:
                db = getattr(getattr(self, "context", None), "db", None)
            if db is not None and hasattr(db, "query_one") \
                    and hasattr(db, "execute"):
                try:
                    ledger = DurableConversationClaimLedger(db)
                except Exception as exc:  # noqa: BLE001 - degrade
                    record_failure(
                        "runtime.PartnerRuntime"
                        "._shared_conversation_claims", exc)
                    ledger = None
            self._conversation_claims_obj = ledger
        return ledger

    def _conversation_already_claimed(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when this conversational turn was already claimed
        by ANY surface in the shared store (dupfix3) — a second
        delivery of the same (chat, sender, words) inside the
        window stands down. Never raises: a ledger fault lets the
        turn proceed unclaimed (the in-memory seam below still
        guards same-runtime redelivery)."""
        try:
            from .reply_claims import reply_content_key

            key = reply_content_key(message)
            if not key:
                return False
            ledger = self._shared_conversation_claims()
            if ledger is None:
                return False
            return not ledger.claim(key, self._claim_surface(
                str(getattr(message.chat, "platform", "") or "")))
        except Exception as exc:  # noqa: BLE001 - arbitration
            record_failure(               # never eats a turn
                "runtime.PartnerRuntime._conversation_already_claimed",
                exc)
            return False

    def _surface_usernames(self) -> dict[str, str]:
        """{username (lowercase, no @): platform} for every
        attached surface that knows its own handle — the bot
        adapters learn theirs from getMe, the userbot from its
        session. Plus the configured main-bot username as a
        fallback for a bot that has not connected yet."""
        out: dict[str, str] = {}
        gateway = getattr(self, "gateway", None)
        adapters = getattr(gateway, "adapters", {}) or {}
        for name, adapter in adapters.items():
            for attr in ("_bot_username", "_me_username"):
                value = getattr(adapter, attr, None)
                if value:
                    out[str(value).strip().lower().lstrip("@")] = \
                        str(name)
        try:
            web = getattr(self.context.settings, "web", None)
            configured = str(
                getattr(web, "bot_username", "") or ""
            ).strip().lower().lstrip("@")
            if configured:
                out.setdefault(configured, "telegram-bot")
        except Exception:  # noqa: BLE001 - a fallback, not a need
            pass
        return out

    def _bot_account_ids(self) -> set[str]:
        """The numeric account ids of Devon's own bots (dupfix3).

        Four sources, merged: each attached bot adapter's own id
        (plus the WhatsApp adapter's provably-bot JID, gapfix170),
        the userbot's companion-bot registry, the shared bot
        registry the bot runtimes write at startup (see
        :meth:`_sync_bot_registry`), and the settings tokens. The
        shared registry is what makes this set true on a runtime
        whose own settings carry no bot tokens — the live shape
        that looped the DM. The sync is TTL-gated, so this stays
        cheap on the hot path."""
        try:
            return set(self._sync_bot_registry())
        except Exception:  # noqa: BLE001 - a guard never eats intake
            return set()

    def _sender_is_bot_account(self, message: Any) -> bool:
        """True iff the message's sender is one of Devon's own bot
        accounts (helpdup2 Q1-1).

        Numeric sender_id against the bot registry — no companion
        set, no Telethon entity, no .bot flag needed. The set
        holds only Bot API adapter ids (from their tokens, the
        shared registry, and the settings tokens), so the owner's
        own account id can never appear here: a bot post is never
        a fresh owner command, and treating it as a peer post
        cannot eat an owner turn. Best-effort: any fault returns
        False and the older grounds decide."""
        try:
            sender_id = getattr(message, "sender_id", None)
            if sender_id is None:
                return False
            return str(sender_id).strip() in self._bot_account_ids()
        except Exception:  # noqa: BLE001 - a guard never eats intake
            return False

    _BOT_REGISTRY_TTL_S = 60.0

    def _sync_bot_registry(self) -> set[str]:
        """Sync this runtime's view of Devon's own bot ids.

        Registers this runtime's bot-adapter ids in the shared
        registry, reads the ids the sibling runtimes registered,
        and pushes the merged set into attached userbot adapters
        (their adapter-level peer guard then holds without
        settings tokens). TTL-gated (60s); never raises. Returns
        the merged set of bot account ids as strings."""
        now = time.time()
        cached = getattr(self, "_bot_registry_ids", None)
        cached_ts = float(getattr(self, "_bot_registry_ts", 0.0) or 0.0)
        if cached is not None and now - cached_ts < self._BOT_REGISTRY_TTL_S:
            return set(cached)
        ids: set[str] = set()
        try:
            gateway = getattr(self, "gateway", None)
            adapters = getattr(gateway, "adapters", {}) or {}
            to_register: list[tuple[str, str]] = []
            for name, adapter in adapters.items():
                bot_id = getattr(adapter, "_bot_id", None)
                if bot_id:
                    ids.add(str(bot_id))
                    to_register.append((str(name), str(bot_id)))
                # gapfix170: the WhatsApp adapter carries no
                # _bot_id at all, so the bot's WhatsApp JID never
                # reached the registry on any runtime — and
                # _sender_is_bot_account could never fire for a
                # WhatsApp group post. The provably-bot JID
                # (this runtime's own account, when the owner
                # registry proves it is NOT the owner's) registers
                # the same way. Fails closed when the owner
                # registry is unseeded: an unprovable JID is
                # never registered.
                if str(name) == "whatsapp":
                    try:
                        wa_bot = self._whatsapp_bot_account_id(
                            adapter)
                    except Exception:  # noqa: BLE001 - unproven
                        wa_bot = None
                    if wa_bot:
                        ids.add(str(wa_bot))
                        to_register.append(("whatsapp", str(wa_bot)))
                companions = getattr(adapter, "companion_bot_ids", None)
                if companions:
                    for cand in companions:
                        try:
                            ids.add(str(int(cand)))
                        except (TypeError, ValueError):
                            continue
            # Shared registry: this runtime's bot ids go in, the
            # siblings' ids come out. Best-effort — a store fault
            # leaves the settings-derived set standing.
            try:
                from .command_claims import load_bot_ids, register_bot_id

                db = self._shared_claims_db()
                if db is not None:
                    for name, bot_id in to_register:
                        register_bot_id(db, str(name), bot_id)
                    ids |= load_bot_ids(db)
            except Exception as exc:  # noqa: BLE001 - registry is best-effort
                record_failure(
                    "runtime.PartnerRuntime._sync_bot_registry", exc)
            # helpdup2: the bot ids straight from this runtime's own
            # settings tokens — no adapter state, no companion set,
            # no Telethon sender resolution needed. The live double
            # happened with a guard resting on exactly those three
            # sources; the settings derivation is the independent
            # fourth source that keeps peer recognition true even
            # when the adapters never learned their ids and the
            # shared registry is empty.
            try:
                _chat_settings = getattr(
                    getattr(self, "settings", None), "chat", None)
                for _token in (
                        getattr(_chat_settings,
                                "telegram_bot_token", "") or "",
                        getattr(_chat_settings,
                                "telegram_personal_bot_token", "") or ""):
                    _head = str(_token).split(":")[0].strip()
                    if _head.isdigit():
                        ids.add(_head)
            except Exception as exc:  # noqa: BLE001 - settings read never dies
                record_failure(
                    "runtime.PartnerRuntime._sync_bot_registry:settings",
                    exc)
            # Push the merged set into attached userbot adapters.
            for adapter in adapters.values():
                push = getattr(adapter, "note_companion_bot_ids", None)
                if callable(push):
                    # push never dies
                    with contextlib.suppress(Exception):
                        push(ids)
            # Loud failure (dupfix3): a userbot surface with NO bot
            # id from any source has a peer guard running on the
            # .bot flag alone — the live loop shape. Once per
            # runtime life, so the log stays readable.
            has_userbot = any(str(name) == "telegram"
                              for name in adapters)
            if has_userbot and not ids \
                    and not getattr(self, "_bot_registry_empty_warned",
                                    False):
                self._bot_registry_empty_warned = True
                _log.error(
                    "bot registry: userbot attached but NO bot account "
                    "id is known from settings, adapters or the shared "
                    "registry — the peer-bot guard degrades to the .bot "
                    "flag alone and the DM can loop")
                record_failure(
                    "runtime.PartnerRuntime._sync_bot_registry:empty",
                    RuntimeError("no bot account id known"))
        except Exception as exc:  # noqa: BLE001 - a guard never eats intake
            record_failure(
                "runtime.PartnerRuntime._sync_bot_registry", exc)
        self._bot_registry_ids = set(ids)
        self._bot_registry_ts = now
        return set(ids)

    def _surface_account_id(self, platform: str) -> str:
        """This runtime's own account id on ``platform`` — the
        bot adapter's id for a Bot API surface, the userbot's own
        user id for the MTProto surface — or "" when the surface
        is not attached or has not learned it yet. The DM half of
        the canonical command-claim key: a surface names a DM by
        the pair (its own id, the peer's id), which is the same
        pair from both sides of the chat."""
        gateway = getattr(self, "gateway", None)
        adapters = getattr(gateway, "adapters", {}) or {}
        adapter = adapters.get(str(platform or ""))
        if adapter is None:
            return ""
        for attr in ("_bot_id", "_me_id"):
            value = getattr(adapter, attr, None)
            if value:
                return str(value)
        return ""

    def _own_account_ids(self, platform: str) -> list[str]:
        """This runtime's own account ids on ``platform`` — every
        id shape the adapters carry. Bot API surfaces carry
        ``_bot_id``/``_me_id``; WhatsApp carries ``user_jid`` /
        ``user_lid`` (the adapter has no ``_bot_id`` at all —
        see :meth:`_whatsapp_bot_account_id`)."""
        gateway = getattr(self, "gateway", None)
        adapters = getattr(gateway, "adapters", {}) or {}
        adapter = adapters.get(str(platform or ""))
        if adapter is None:
            return []
        ids: list[str] = []
        for attr in ("_bot_id", "_me_id", "user_jid", "user_lid"):
            value = getattr(adapter, attr, None)
            if value and str(value) not in ids:
                ids.append(str(value))
        return ids

    def _claim_surface(self, platform: str) -> str:
        """The claimant identity for rule (4) claims: the
        platform plus this runtime's own account id on it.
        The claim contract is per-SURFACE — a surface
        re-checking its OWN claim still owns it, a twin
        surface stands down — and both WhatsApp runtimes used
        to claim as the bare platform ``"whatsapp"``, so the
        second runtime's claim read as its own and the shared
        file alone could never arbitrate them. ``whatsapp:<bot
        jid>`` vs ``whatsapp:<owner jid>`` are different
        surfaces; the same account re-checking is still its
        own. Falls back to the bare platform when this runtime
        has not learned its own id — the legacy shape."""
        platform = str(platform or "")
        own = self._own_account_ids(platform)
        if own:
            return f"{platform}:{own[0]}"
        return platform

    def _is_owner_surface(self, platform: str,
                          message=None) -> bool:  # type: ignore[no-untyped-def]
        """True when THIS runtime is the owner's surface on
        ``platform`` — the side that waits (8s) while the bot
        surface answers first (3s) on a deferred group command.
        Decided by role, not by probe state: the shipped
        blocked-based window diverged only when the bot-claim
        probe had stamped the bot side during the turn, and
        with the owner registry unseeded the probe stays silent
        on BOTH sides, both took 8s, and both sweepers answered
        together (groupdup2 rig). Grounds: (a) or (b)
        prove the owner side; (c) or (d) prove the bot side.

        (a) the owner registry knows one of this runtime's own
        account ids is the owner's;
        (b) this runtime IS the command's sender — the owner
        typed on his own account (WhatsApp JID/LID folded to
        the canonical form, so either addressing names him);
        (c) the adapter that RECEIVED this command operates
        a Bot API account — it carries a _bot_id (Telegram
        Bot API surfaces), or it is WhatsApp and its own JID
        is provably the bot's — so THIS copy is a bot surface.
        An adapter on another platform proves nothing about
        this copy.

        No ground fires, no own id at all, or any error, fails
        SLOW (True) — the fast window is taken only on positive
        proof of a bot surface; fail to defer, never to
        double-handle."""
        try:
            own_ids = self._own_account_ids(platform)
            if not own_ids:
                return True
            try:
                registry = self._owner_registry()
            except Exception:  # noqa: BLE001 - unproven: fall through
                registry = None
            if registry is not None:
                for own in own_ids:
                    try:
                        if registry.is_owner(platform, own):
                            return True
                    except Exception:  # noqa: BLE001 - try the next id
                        continue
            if message is not None:
                sender_id = str(
                    getattr(message, "sender_id", "") or "")
                alt_id = ""
                meta = getattr(message, "meta", None)
                if isinstance(meta, dict):
                    alt_id = str(
                        meta.get("sender_alt_id") or "").strip()
                if sender_id or alt_id:
                    from ...games.players import canonical_whatsapp_sender_id

                    # Both sides folded to the canonical phone
                    # form: a LID sender and a phone-JID own
                    # account are the same human.
                    folded_sender = canonical_whatsapp_sender_id(
                        sender_id, alt_id) or sender_id
                    folded_own = canonical_whatsapp_sender_id(
                        *own_ids) or own_ids[0]
                    if folded_own and folded_own == folded_sender:
                        return True
                    if sender_id and sender_id in own_ids:
                        return True
                    # (d) the OWNER sent this command and this
                    # runtime's own account is provably NOT the
                    # sender: this copy is the OTHER surface (the
                    # bot side of the pair), so it may take the
                    # fast window while the sender's own copy
                    # waits slow and observes. Without this, an
                    # unseeded WhatsApp pair both fail slow and
                    # both sweepers fire together on a broken
                    # shared store — the both-unknown double.
                    # A member's command proves nothing here
                    # (is_owner false): both sides stay slow and
                    # the shared claim arbitrates.
                    if isinstance(meta, dict) and (
                            meta.get("is_owner")
                            or meta.get("from_owner")):
                        return False
            # (c) this COPY operates a Bot API account — the
            # adapter that RECEIVED the command carries a
            # _bot_id — so it IS a bot surface, even when the
            # owner registry is unseeded and the command came
            # from a member (the live /help double: neither (a)
            # nor (b) can fire for a member's command on the
            # userbot, and the old fall-through took the bot's
            # fast window there, so both sweepers failed over
            # together). The fast window is taken ONLY on this
            # positive proof, from the receiving adapter alone.
            # Settings tokens do NOT prove it — the userbot
            # runtime can carry bot tokens (helpdup2 rig) — and
            # neither does the shared bot registry, which those
            # tokens feed; only the receiving adapter's own
            # _bot_id counts. MTProto userbot adapters carry
            # _me_id, not _bot_id.
            # The a1776071 shape scanned EVERY adapter in the
            # gateway, so in a gateway holding the userbot AND
            # both bots at once (build_adapters builds every
            # enabled platform into one gateway — the live box
            # shape, and the documented telegram,telegram-bot
            # shape) the userbot's copy took the bot's 3s
            # window beside the bot copy, and with Bot API poll
            # lag its failover fired before the bot's answer
            # landed — every group command doubled, not only
            # /help. Only the receiving adapter counts: the
            # same platform-role rule the plain-text path
            # already uses (BOT_PLATFORMS).
            # WhatsApp adapters carry no _bot_id at all, so the
            # WhatsApp proof is the adapter's own JID when the
            # owner registry proves it is not the owner's
            # (_whatsapp_bot_account_id) — the box side of the
            # WhatsApp pair; the owner's own WhatsApp account
            # stays slow. Unproven stays slow, as always.
            gateway = getattr(self, "gateway", None)
            adapters = getattr(gateway, "adapters", {}) or {}
            plat = str(platform or "")
            adapter = adapters.get(plat)
            if adapter is not None and getattr(
                    adapter, "_bot_id", None):
                return False
            if plat in ("whatsapp", "wa"):
                wa_adapter = (adapter if plat == "whatsapp"
                              else adapters.get("whatsapp"))
                try:
                    if self._whatsapp_bot_account_id(
                            wa_adapter) is not None:
                        return False
                except Exception:  # noqa: BLE001 - unproven: slow
                    pass
            return True
        except Exception:  # noqa: BLE001 - fail slow, never double
            return True

    def _open_chat_document_for(self, message) -> None:  # type: ignore[no-untyped-def]
        """Open a document attachment for this turn (gapfix191).

        Document media in this message is parsed through the real
        ``read_document`` engine and kept open in this chat (in-memory,
        replaced by a newer document) so follow-up questions are
        answered from the parsed content. With no new document media,
        the chat's open document (if any) is re-set on the turn's
        context so the brain still sees it. An unopenable document
        stamps an honest error instead of silence. Never raises —
        a document never breaks intake.
        """
        try:
            from .chat_documents import (
                ChatDocumentError,
                is_document_media,
                open_chat_document,
            )
        except Exception:  # noqa: BLE001 - documents stay optional
            return
        try:
            store = getattr(self, "_open_chat_documents", None)
            if store is None:
                store = self._open_chat_documents = {}
            docs = [m for m in (getattr(message, "media", None) or [])
                    if is_document_media(m)]
            if not docs:
                opened = store.get(message.chat.key)
                if opened is not None:
                    self.context.extras["open_document"] = \
                        opened.to_note_dict()
                else:
                    self.context.extras.pop("open_document", None)
                self.context.extras.pop("document_error", None)
                return
            first = docs[0]
            try:
                opened = open_chat_document(
                    path=str(getattr(first, "path", "") or ""),
                    name=str(getattr(first, "name", "") or ""),
                    mime=str(getattr(first, "mime", "") or ""))
            except ChatDocumentError as exc:
                store.pop(message.chat.key, None)
                self.context.extras.pop("open_document", None)
                self.context.extras["document_error"] = {
                    "name": str(getattr(first, "name", "") or ""),
                    "reason": str(exc),
                }
                _log.info("chat document in %s unopenable: %s",
                          message.chat.key, exc)
                return
            except Exception as exc:  # noqa: BLE001 - honest, never silent
                store.pop(message.chat.key, None)
                self.context.extras.pop("open_document", None)
                self.context.extras["document_error"] = {
                    "name": str(getattr(first, "name", "") or ""),
                    "reason": f"I couldn't open it ({exc}).",
                }
                return
            store[message.chat.key] = opened
            self.context.extras["open_document"] = opened.to_note_dict()
            self.context.extras.pop("document_error", None)
            if len(docs) > 1:
                _log.info("chat document in %s: %d documents, "
                          "opened the first (%s)",
                          message.chat.key, len(docs), opened.name)
        except Exception:  # noqa: BLE001 - a document never breaks intake
            return

    def _open_chat_link_for(self, message) -> None:  # type: ignore[no-untyped-def]
        """Open a link pasted in this message (reliability sweep).

        A URL in the message text is fetched through the real HTTP
        path and kept open in this chat (in-memory, replaced by a
        newer link) so follow-up questions are answered from the
        fetched content. With no new link, the chat's open link (if
        any) is re-set on the turn's context so the brain still sees
        it. A slash-led message is skipped — the command owns its URL
        (/scan, /webnav...). An unopenable link stamps an honest
        error instead of silence. Never raises — a link never breaks
        intake.
        """
        try:
            from .chat_links import (
                ChatLinkError,
                find_links,
                open_chat_link,
            )
        except Exception:  # noqa: BLE001 - links stay optional
            return
        try:
            store = getattr(self, "_open_chat_links", None)
            if store is None:
                store = self._open_chat_links = {}
            text = str(getattr(message, "text", "") or "")
            if text.strip().startswith("/"):
                return
            links = find_links(text)
            if not links:
                opened = store.get(message.chat.key)
                if opened is not None:
                    self.context.extras["open_link"] = \
                        opened.to_note_dict()
                else:
                    self.context.extras.pop("open_link", None)
                self.context.extras.pop("link_error", None)
                return
            first = links[0]
            try:
                opened = open_chat_link(url=first)
            except ChatLinkError as exc:
                store.pop(message.chat.key, None)
                self.context.extras.pop("open_link", None)
                self.context.extras["link_error"] = {
                    "url": first,
                    "reason": str(exc),
                }
                _log.info("chat link in %s unopenable: %s",
                          message.chat.key, exc)
                return
            except Exception as exc:  # noqa: BLE001 - honest, never silent
                store.pop(message.chat.key, None)
                self.context.extras.pop("open_link", None)
                self.context.extras["link_error"] = {
                    "url": first,
                    "reason": f"I couldn't open it ({exc}).",
                }
                return
            store[message.chat.key] = opened
            self.context.extras["open_link"] = opened.to_note_dict()
            self.context.extras.pop("link_error", None)
            if len(links) > 1:
                _log.info("chat link in %s: %d links, opened the first (%s)",
                          message.chat.key, len(links), opened.url)
        except Exception:  # noqa: BLE001 - a link never breaks intake
            return

    def _command_stands_down(self, message, command) -> bool:  # type: ignore[no-untyped-def]
        """True when THIS surface must not handle ``command`` right
        now: another surface owns it, or the command is deferred
        (dupfix2 — this surface waits to see the primary's answer
        before deciding). Silent by design — standing down never
        replies; the owning surface's answer is the only one the
        room sees. Never raises."""
        try:
            return self._command_arbitration(message, command) != "handle"
        except Exception as exc:  # noqa: BLE001 - arbitration
            record_failure(               # never eats a command
                "runtime.PartnerRuntime._command_stands_down", exc)
            return False

    def _group_bot_verified_present(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when the bot's presence in this group is VERIFIED
        (a probe stamped membership or admin standing) — the
        userbot must not handle a group command here even when
        its deferral could not be registered (an unkeyable copy
        whose deferral fails). The bot's own copy of the same
        command carries the message id and will answer it, so
        standing down loses nothing. False on any doubt: the
        no-vanish rule keeps its old shape where presence is
        unproven. Never raises."""
        try:
            if getattr(message.chat, "kind", None) != ChatKind.GROUP:
                return False
            if str(getattr(message.chat, "platform", "") or "") \
                    in ("telegram-bot", "telegram-personal"):
                return False
            state = self._group_surface().claim_state(
                message.chat.key)
            return (state.get("bot_present") is True
                    or state.get("bot_admin") is True)
        except Exception:  # noqa: BLE001 - unproven: not present
            return False

    def _bot_proven_down(self) -> bool:
        """True only when every configured Telegram bot is PROVEN down.

        The down-detector's sustained verdict (bot_down.py): at
        least ``NM_TELEGRAM_BOT_DOWN_PROBES`` consecutive failed
        probe rounds, each failing BOTH the poll-liveness and the
        getMe round-trip. A slow or busy bot is never down; a
        suspect bot (one failed round) is never down; an unknown
        bot (never started, no adapter) is never down; no bot
        configured at all is never down. A missing detector or
        gateway reads as "not down" — the stand-down rules keep
        their old shape rather than failing open. Never raises.
        """
        try:
            gateway = getattr(self, "gateway", None)
            detector = getattr(gateway, "bot_down", None)
            if detector is None:
                return False
            return bool(detector.bots_down())
        except Exception:  # noqa: BLE001 - unknown is not down
            return False

    def _secondary_failover_allowed(
            self, platform: str) -> tuple[bool, str]:
        """(may_failover, reason) for a deferred command on
        ``platform`` — the proven-down gate (double-send-still).

        A secondary surface (the userbot) may fail over onto the
        primary's command ONLY when the bot is PROVEN down. "No
        live claim and no proven answer" is not proof the bot is
        down: a starved-but-alive bot never claimed (it hadn't
        started — queued behind a backlog), and failing over onto
        its unstarted work is the double the owner screenshotted
        (2026-12-19, /learn). The gate applies ONLY to the
        userbot surface (``"telegram"``): a bot surface failing
        over answers its own command — never a double — and a
        non-Telegram surface has no down-detector signal, so both
        keep the old behaviour. Fail-open cases, recorded in the
        failover log line's reason: no gateway / no detector
        (a missing detector must never silence a command), and
        no bot adapter configured (the userbot is the only sender
        here). Never raises.
        """
        try:
            if str(platform or "") != "telegram":
                return True, "primary_or_unprobed_surface"
            gateway = getattr(self, "gateway", None)
            if gateway is None:
                return True, "no_gateway"
            detector = getattr(gateway, "bot_down", None)
            if detector is None:
                return True, "no_detector"
            has_bots = getattr(detector, "has_bots", None)
            if callable(has_bots) and not has_bots():
                return True, "no_bots_configured"
            if self._bot_proven_down():
                return True, "bots_proven_down"
            return False, "bots_not_proven_down"
        except Exception:  # noqa: BLE001 - fail open on a probe fault
            return True, "gate_fault"

    def _answered_by_other_surface(self, message) -> bool:
        """True when ANOTHER surface provably answered this
        command — an answer claim in the shared ledger whose
        holder is not this surface (double-send-still,
        belt-and-braces for :meth:`_send_control_reply`).

        A claim by THIS surface is not foreign (a live-session
        flow renders twice, a media head is followed by its text
        — the same surface answering its own command twice is
        one answer, not a double). An empty holder is unprovable
        and reads as not-foreign: fail open, never suppress on
        ambiguity. The in-room observation memory is deliberately
        NOT read here: it cannot name the holder, and this
        surface's own group answer self-observes into it — a
        second render of the same command would read as foreign
        and freeze the flow. The ledger names the holder; that
        is the proof this check trusts. Never raises."""
        try:
            if message is None:
                return False
            platform = str(getattr(message.chat, "platform", "") or "")
            own = self._claim_surface(platform)
            ledger = self._command_claims()
            if ledger is None:
                return False
            for key in self._candidate_claim_keys(message, ""):
                info = ledger.answer_info(key)
                if info is None:
                    continue
                holder = str(info[0] or "")
                if holder and holder != own:
                    return True
            return False
        except Exception:  # noqa: BLE001 - unproven: do not suppress
            return False

    def _operates_public_bot(self, platform: str) -> bool | None:  # type: ignore[no-untyped-def]
        """True when THIS copy provably operates the public bot
        account on ``platform``; False when it provably does NOT
        (it operates the owner's own account); None when it
        cannot be told. Ground (c) of :meth:`_is_owner_surface`
        as a tri-state, without the sender ground — the
        command's sender says nothing about which account this
        copy operates.

        Telegram: the receiving adapter's ``_bot_id`` proves the
        bot; ``_me_id`` without ``_bot_id`` proves the userbot
        (a Bot API surface with no id learned yet is still the
        bot — the platform name is the surface type). WhatsApp:
        the adapter's JID is the bot's
        (:meth:`_whatsapp_bot_account_id`) or the owner's
        (the owner registry proves it). None fails toward
        defer, never toward a stand-down: an unproven copy must
        not silence a command no other surface may answer.
        Never raises."""
        try:
            gateway = getattr(self, "gateway", None)
            adapters = getattr(gateway, "adapters", {}) or {}
            adapter = adapters.get(str(platform or ""))
            if adapter is None:
                return None
            if getattr(adapter, "_bot_id", None):
                return True
            if str(platform or "") in ("telegram-bot",
                                       "telegram-personal"):
                return True
            if getattr(adapter, "_me_id", None):
                return False
            if str(platform or "") in ("whatsapp", "wa"):
                wa_adapter = (adapter if platform == "whatsapp"
                              else adapters.get("whatsapp"))
                try:
                    if self._whatsapp_bot_account_id(
                            wa_adapter) is not None:
                        return True
                except Exception:  # noqa: BLE001 - unproven
                    pass
                try:
                    registry = self._owner_registry()
                    own = str(getattr(
                        wa_adapter, "user_jid", "")
                        or "").strip()
                    if own and registry is not None \
                            and registry.is_owner("whatsapp", own):
                        return False
                except Exception:  # noqa: BLE001 - unproven
                    pass
                return None
            return None
        except Exception:  # noqa: BLE001 - unproven: not the bot
            return None

    def _peer_bot_dm(self, message) -> str | None:  # type: ignore[no-untyped-def]
        """The bot account id when ``message`` sits in a DM with
        one of Devon's own bots on a NON-bot surface, else None.

        The peer is identified WITHOUT configuration luck: the
        adapter stamps ``peer_is_bot`` from the peer entity it
        already resolved (the only signal that survives split
        hosting with no shared config), or the peer id is one this
        runtime knows as a bot account (companion ids, sibling
        bot adapters). A DM with a bot is the primary's room — a
        second surface must never answer in it at once."""
        chat = message.chat
        platform = str(chat.platform or "")
        if platform in ("telegram-bot", "telegram-personal"):
            return None
        if not platform.startswith("telegram"):
            return None
        if chat.kind != ChatKind.DM:
            return None
        peer = str(getattr(chat, "chat_id", "") or "")
        if not peer:
            return None
        meta = getattr(message, "meta", None) or {}
        if meta.get("peer_is_bot"):
            return peer
        if peer in self._bot_account_ids():
            return peer
        # Sibling adapters (video-defects, 2026-11-19): the bot
        # adapter attached to THIS gateway owns the peer id even
        # when the companion/registry seeding has missed — the
        # registry is a cache of a live fact, not the fact itself.
        if self._sibling_bot_owns(peer):
            return peer
        return None

    def _sibling_bot_owns(self, peer_id: str) -> bool:
        """True when a bot adapter attached to THIS gateway owns
        ``peer_id`` — the primary is a sibling in this runtime,
        so its claim (when it lands) is in-process and instant."""
        gateway = getattr(self, "gateway", None)
        adapters = getattr(gateway, "adapters", {}) or {}
        for adapter in adapters.values():
            bot_id = getattr(adapter, "_bot_id", None)
            if bot_id is not None and str(bot_id) == str(peer_id):
                return True
        return False

    def _peer_dm_owns_command(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when a deferred command belongs to an identified peer
        bot's DM, so an unkeyable deferral stands down instead of
        handling (video-defects, 2026-11-19): the peer IS the DM's
        other participant and its own intake handles the command —
        handling here as well is the double the owner screenshotted.
        A "defer" verdict on any other surface keeps the old
        fall-through to handle (the command could vanish with no
        sibling to take it)."""
        try:
            return self._peer_bot_dm(message) is not None
        except Exception:  # noqa: BLE001 - unproven: do not stand down
            return False

    def _is_peer_dm_sender(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when a DM message's sender is the peer surface,
        not the owner (dupfix4, DM commands). The owner is
        excluded by the owner registry AND by this runtime's own
        account id (on the userbot the owner IS its own id); a
        sender that is neither is the peer — a DM has no third
        participant. A registry fault fails closed: an unprovable
        sender is not a peer post. Only ever called where a
        pending deferral already certifies the chat is a bot DM.
        """
        try:
            platform = str(getattr(message.chat, "platform", "") or "")
            sender_id = str(getattr(message, "sender_id", "") or "")
            if not sender_id:
                return False
            try:
                if self._owner_registry().is_owner(
                        platform, sender_id):
                    return False
            except Exception:  # noqa: BLE001 - registry fault: fall through
                pass
            own = str(self._surface_account_id(platform) or "")
            return not (own and sender_id == own)
        except Exception:  # noqa: BLE001 - unprovable: not a peer post
            return False

    def _is_own_surface_group_post(self, message) -> bool:  # type: ignore[no-untyped-def]
        """Unconditional group peer recognition (dupfix4 fix 1):
        True when a group post comes from one of Devon's own
        surfaces — the bot's own id (the userbot sees the bot's
        group posts as sender=bot id), or an owner-account post
        while THIS runtime holds a live conversational claim in
        the chat (the bot runtime sees the userbot's answer as
        its owner's account posting). Runs for EVERY group post:
        no pending deferral, no shared store, no companion set
        needed. Slash-led posts are never peer answers (a command
        must reach arbitration), and a live game room means the
        owner's post may be a game move, never a peer answer.
        Deliberately narrower than _is_peer_surface_group_post:
        the roster ground is NOT here — an admin member's message
        must stay a turn.
        """
        try:
            text = str(getattr(message, "text", "") or "")
            if text.strip().startswith("/"):
                return False
            platform = str(getattr(message.chat, "platform", "") or "")
            sender_id = str(getattr(message, "sender_id", "") or "")
            if not sender_id:
                return False
            # Ground (i): the bot's own id.
            try:
                if sender_id in {str(x) for x in
                                 self._bot_account_ids()}:
                    return True
            except Exception:  # noqa: BLE001 - registry fault: try ground (ii)
                pass
            # Ground (ii): the owner's account, while this runtime
            # holds a live conversational claim in this chat.
            try:
                if not self._owner_registry().is_owner(
                        platform, sender_id):
                    return False
            except Exception:  # noqa: BLE001 - registry fault: not a peer post
                return False
            try:
                if self._game_engine().live(message.chat.key):
                    return False
            except Exception:  # noqa: BLE001 - engine fault: not a peer post
                return False
            try:
                ledger = self._shared_conversation_claims()
                if ledger is not None:
                    family = ("telegram" if platform.startswith("telegram")
                              else platform)
                    if ledger.has_live_claim_in_chat(
                            family, str(message.chat.chat_id or ""),
                            self._claim_surface(platform)):
                        return True
            except Exception:  # noqa: BLE001 - probe fault: next ground
                pass
            # helpdup2 Q2-4b: the same post, quoting a command the
            # shared command ledger already carries — a live claim
            # for the quoted command, or a fresh recorded answer
            # for it — is a sibling surface's answer, even when
            # no conversational claim is live (slash commands are
            # exempt from the conversational claim ground, so a
            # /help answer could never satisfy it). The key is the
            # group command key family:chat_id:quoted_id — the
            # same shape command_claim_key builds for a group
            # command. Both accessors are expiry-aware (a claim
            # past its window reads as no claim; an answer past
            # ANSWER_WINDOW_S reads as no answer), so a stale
            # /help can never bless a later post. Trade-off,
            # recorded: an owner follow-up that quotes /help
            # itself inside the window reads the same way — the
            # existing ground (ii) already makes that trade.
            try:
                quoted = str((message.meta or {}).get("reply_to")
                             or getattr(message, "reply_to", "") or "")
                if quoted:
                    family = ("telegram"
                              if platform.startswith("telegram")
                              else platform)
                    qkey = (f"{family}:"
                            f"{message.chat.chat_id or ''}:{quoted}")
                    claims = self._command_claims()
                    if claims is not None:
                        cinfo = claims.claim_info(qkey)
                        if cinfo is not None and cinfo[0]:
                            return True
                        if claims.answer_info(qkey) is not None:
                            return True
            except Exception:  # noqa: BLE001 - probe fault: not a peer post
                pass
            return False
        except Exception:  # noqa: BLE001 - recognition never eats a turn
            return False

    def _is_peer_surface_group_post(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when ``message`` is a post by one of Devon's own
        surfaces in a group — the bot account, or the owner's
        account (the userbot surface) — as observed on THIS
        runtime's stream. The WhatsApp equivalent of the
        Telegram ``peer_post`` observation: both runtimes see
        the same group traffic, so a sibling's answer landing
        in the room resolves a deferral here.

        Identification, strongest first:
        (a) the sender's id is the durable group-claims
            record's ``bot_jid`` for this group (a probe stamped
            it in a shared home store);
        (b) the sender is the owner — the userbot surface IS the
            owner's account, so its answers arrive on the bot
            runtime as the owner posting;
        (c) the sender is a group admin who is neither the owner
            nor this runtime's own account (the bot is an admin
            in the groups it serves; the roster is cached per
            chat, 5 minutes).

        Guards, both load-bearing: a slash-led post is a NEW
        command, never a peer answer — eating it would swallow
        the owner's next command (the supersede path must see
        it); and an owner post is a peer answer only when this
        runtime holds NO live game room for the chat — with a
        room live the owner's plain words are moves, and eating
        a move would unplay his turn. The residual risk is
        bounded and named: the owner chatting plain text within
        the 3–8s window while no game is live resolves the
        deferral early and the command goes unanswered until he
        retypes. The resolution basis is logged, so a false
        resolution is diagnosable, never silent. Never raises.
        """
        try:
            chat = message.chat
            chat_key = str(chat.key or "")
            if not chat_key:
                return False
            text = str(getattr(message, "text", "") or "").strip()
            if text.startswith("/"):
                return False
            sender = str(getattr(message, "sender_id", "") or "")
            meta = getattr(message, "meta", None) or {}
            alt = str(meta.get("sender_alt_id") or "") \
                if isinstance(meta, dict) else ""
            if not sender and not alt:
                return False
            platform = str(getattr(chat, "platform", "") or "")

            def _same(a: str, b: str) -> bool:
                if not a or not b:
                    return False
                if platform.startswith("whatsapp"):
                    from ...social.chat.owner_system import same_person

                    return same_person("whatsapp", a, b)
                return a.strip().lower() == b.strip().lower()

            # (a) the durable record's bot JID.
            try:
                surface = self._group_surface()
                durable = getattr(surface, "durable_claims", None)
                rec = durable.record(chat_key) \
                    if durable is not None else None
            except Exception:  # noqa: BLE001 - next ground
                rec = None
            bot_jid = str((rec or {}).get("bot_jid") or "")
            if bot_jid and (_same(sender, bot_jid)
                            or _same(alt, bot_jid)):
                _log.info("peer surface post in %s: sender matches "
                          "durable bot_jid", chat_key)
                return True
            # (b) the owner (the userbot surface).
            try:
                registry = self._owner_registry()
                if registry.is_owner(platform, sender) \
                        or (alt and registry.is_owner(platform, alt)):
                    try:
                        live = self._game_engine().live(chat_key)
                    except Exception:  # noqa: BLE001 - no room
                        live = None
                    if live is not None:
                        return False
                    _log.info("peer surface post in %s: sender is "
                              "the owner, no live room", chat_key)
                    return True
            except Exception:  # noqa: BLE001 - next ground
                pass
            # (c) a group admin who is neither the owner nor us.
            try:
                roster = self._peer_group_roster(chat)
            except Exception:  # noqa: BLE001 - no roster, no peer
                roster = []
            for row in roster or []:
                jid = str((row or {}).get("jid") or "")
                if not jid or not (_same(sender, jid)
                                  or _same(alt, jid)):
                    continue
                role = str((row or {}).get("role") or "").lower()
                if role not in ("admin", "superadmin"):
                    return False
                try:
                    registry = self._owner_registry()
                    if registry.is_owner(platform, jid):
                        return False
                except Exception:  # noqa: BLE001 - not the owner
                    pass
                adapter = (getattr(self.gateway, "adapters", {})
                           or {}).get(platform)
                own = str(getattr(adapter, "user_jid", "")
                          or "") if adapter is not None else ""
                if own and _same(jid, own):
                    return False
                _log.info("peer surface post in %s: roster-admin "
                          "sender %s", chat_key, jid)
                return True
            return False
        except Exception:  # noqa: BLE001 - never eats a turn
            return False

    def _peer_group_roster(self, chat) -> list:  # type: ignore[no-untyped-def]
        """The group roster for ``chat``, cached 5 minutes per
        chat (one bridge round-trip per group per window, only
        ever called while a deferral is pending there). [] when
        the adapter cannot say."""
        cache = getattr(self, "_peer_roster_cache", None)
        if cache is None:
            cache = self._peer_roster_cache = {}
        import time as _time

        now = _time.time()
        key = str(getattr(chat, "key", "") or "")
        held = cache.get(key)
        if held is not None and now - held[0] < 300.0:
            return held[1]
        roster: list = []
        try:
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(str(getattr(chat, "platform", "")
                                     or ""))
            fn = getattr(adapter, "group_participants", None) \
                if adapter is not None else None
            if callable(fn):
                roster = list(fn(chat) or [])
        except Exception:  # noqa: BLE001 - no roster, no peer
            roster = []
        cache[key] = (now, roster)
        return roster

    def _command_arbitration(self, message, command, *,  # type: ignore[no-untyped-def]
                           claim: bool = True) -> str:
        """One of ``"handle"`` | ``"down"`` | ``"defer"`` for
        ``command`` on this surface.

        ``"down"``: the command is not ours at all (addressed to
        a foreign account) — stand down silently. It never fires
        on a claim or a standing: a claim is not proof of an
        answer, so no rule stands down on one. ``"defer"``
        (dupfix2): this surface cannot prove the primary answered
        — register a deferral and watch the room for the primary's
        answer instead of guessing; the sweeper fails over if no
        answer ever comes (re-arming at claim expiry so a dead
        claimant cannot mute the command forever), and the sweep
        stands the failover down on a PROVEN answer (the answer
        claim) or on the observed answer. ``claim=False`` is the
        read-only verdict for an echo branch: the echo must never
        TAKE the key — the primary's incoming copy must still be
        able to claim and handle it — so rule (4) reads the
        holder instead of claiming."""
        chat = message.chat
        platform = str(chat.platform or "")
        # (1) Addressed commands belong to the addressed account's
        # surface, everywhere: /cmd@Nomorals_bot is the bot's, on
        # the userbot's copy too — and a command addressed to an
        # account that is not one of ours is not ours at all.
        # A DM has two participants: the addressed bot can never
        # see a DM it is not part of, so standing a DM command
        # down on its addressee silences it forever — the
        # surface in front of the owner handles it. In a group
        # the addressed bot may still answer, so defer and watch
        # for its answer (the sweep fails over if none comes).
        addressee = str(getattr(command, "addressee", "")
                        or "").strip().lower()
        if addressee:
            owners = self._surface_usernames()
            if owners:
                owner_surface = owners.get(addressee)
                if owner_surface is None:
                    return "down"
                if owner_surface != platform:
                    if chat.kind == ChatKind.DM:
                        return "handle"
                    # gapfix192: addressed to the bot in a group
                    # where the bot is verified present — stand
                    # down, no failover; the bot's own copy
                    # answers. Unproven keeps the defer.
                    # duplicate-sends fix: the stand-down holds
                    # only while the bot is alive. A bot PROVEN
                    # really down (sustained down-detector verdict)
                    # cannot answer — the command defers instead,
                    # and the sweep fails over to this surface.
                    if (self._operates_public_bot(platform)
                            is False
                            and self._group_bot_verified_present(
                                message)
                            and not self._bot_proven_down()):
                        return "down"
                    return "defer"
        # (1.5) A group game command belongs to the runtime that
        # OWNS the live room in that chat — it answers at once,
        # because only it can end the game (the /game quit trap:
        # a deferral here would leave the room playing while
        # another surface answered "no game is live here"). A
        # runtime with NO live room defers instead: a sibling may
        # own the room, and its answer in the room is the one
        # that counts. The deferral window is set at registration
        # (known side waits, stateless side fails over first).
        # Non-game commands and DMs never reach this rule.
        if chat.kind == ChatKind.GROUP and command is not None:
            from ...social.chat.control import GAME_COMMANDS

            if command.kind == "game" \
                    or command.kind in GAME_COMMANDS:
                try:
                    from ..features import feature_enabled

                    games_on = feature_enabled(
                        self.context, "games")
                except Exception:  # noqa: BLE001 - unproven: defer
                    games_on = True
                if games_on:
                    try:
                        live = self._game_engine().live(chat.key)
                    except Exception:  # noqa: BLE001 - unproven
                        live = None
                    if live is not None:
                        return "handle"
                    # gapfix192: no live room here — a non-bot
                    # surface in a bot-present group stands down
                    # rather than deferring a game command it
                    # cannot end; the bot's own copy defers (and
                    # fails over) as before, and a bot-less group
                    # keeps the defer + failover. Unproven
                    # bot-ness defers too.
                    # duplicate-sends fix: as in rule (1) — a bot
                    # PROVEN really down cannot end the game, so
                    # the stand-down does not fire and the defer +
                    # sweep failover covers instead.
                    if (self._operates_public_bot(platform)
                            is False
                            and self._group_bot_verified_present(
                                message)
                            and not self._bot_proven_down()):
                        return "down"
                    return "defer"
        # (2) A bot's DM belongs to that bot: a non-bot surface
        # never handles commands in a DM whose peer is one of
        # Devon's bots at once (the userbot sees the owner's bot
        # chats in his dialogs). The verdict is "down" ONLY when
        # the primary provably ANSWERED (the answer claim) — a
        # claim proves the bot saw the command, never that it
        # answered it, and a bot that claimed then died or hung
        # would silence the command for the claim's whole window
        # if this stood down on the claim. Otherwise it is
        # "defer": watch the room for the primary's answer
        # (dupfix2 — the old unconditional stand-down was ALSO
        # the silence hole: a bot that never answers left the
        # echo muted forever, and a split-hosted surface whose
        # claim lives in a store the primary never sees handled
        # the command anyway, duplicating it).
        peer_bot_id = self._peer_bot_dm(message)
        if peer_bot_id is not None:
            # A proven answer under ANY key shape stands this
            # surface down (dupfix6, mode 4); a claim alone
            # never does.
            proven, _stamp = self._answer_proof(message)
            if proven:
                return "down"
            return "defer"
        # (3) In a group where the bot is VERIFIED present (the
        # probe stamped its membership — admin or plain member),
        # group systems speak through the bot: a non-bot surface
        # leaves group commands to it. Designated rooms without
        # a bot keep their personal-surface handling — designation
        # is not bot standing, and those rooms have no bot copy
        # coming. Where the bot is VERIFIED ABSENT (the probe
        # found it is not a member at all) there is no twin copy
        # coming either, so the claim race below decides.
        # Unproven standing is the shape the old code got wrong:
        # it fell through to the race, and the userbot — whose
        # MTProto copy routinely arrives before the bot's Bot API
        # poll — claimed first and answered group commands while
        # the bot was in the room, prompt or slow. An unproven
        # room DEFERS instead of racing: the sweep fails over if
        # the bot never claims or answers, so a bot-less group
        # still gets its answer, just after the short window.
        # Game commands never reach this rule — (1.5) above
        # already decided them, and the peer-observation channel
        # is what keeps a game command to one answer across
        # surfaces.
        # gapfix192: the gate is per-COPY, by account — never the
        # bare platform name. On WhatsApp both runtimes are
        # platform "whatsapp", so the name test would stand the
        # WhatsApp BOT runtime down too and silence the group.
        # _operates_public_bot answers by account id instead
        # (Telegram _bot_id vs _me_id; WhatsApp bot JID vs owner
        # JID); an unproven copy still enters the rule, and the
        # verified-present branch below only stands down a copy
        # that is PROVABLY not the bot. Which copies skip this
        # rule: a Telegram bot surface ALWAYS skips it, as
        # before (rule (4) claims and handles at once — the
        # helpdouble_repair mixed-gateway shape). A WhatsApp
        # bot copy skips it only when the bot is verified
        # present (it is the answerer); when presence is
        # unproven — or the shared store is broken — it enters
        # the rule exactly as before: the both-unknown
        # coordination needs both copies to defer, never a
        # blind per-home claim (groupdup2 broken-store law).
        # The verified read here is the claim state directly —
        # _group_bot_verified_present returns False on bot
        # platforms by design, so it cannot serve as this gate.
        bot_surface = platform in ("telegram-bot",
                                   "telegram-personal")
        try:
            _cs = self._group_surface().claim_state(chat.key)
            _verified = (_cs.get("bot_present") is True
                         or _cs.get("bot_admin") is True)
        except Exception:  # noqa: BLE001 - unproven: not present
            _verified = False
        _bot_skip = bot_surface or (
            str(platform) == "whatsapp"
            and self._operates_public_bot(platform) is True
            and _verified)
        if chat.kind == ChatKind.GROUP and not _bot_skip:
            try:
                surface = self._group_surface()
                state = surface.claim_state(chat.key)
            except Exception:  # noqa: BLE001 - unproven, no down
                state = None
            present = (state or {}).get("bot_present")
            admin = (state or {}).get("bot_admin")
            if present is True or admin is True:
                # gapfix192: the public bot owns group commands
                # in a room it is verified in — a non-bot surface
                # stands down silently, NO deferral is armed, NO
                # failover exists. The proven-answer check below
                # survives only for the two shapes that must NOT
                # take the stand-down: a copy whose bot-ness is
                # unproven (it defers, as before — an unproven
                # copy never silences a command), and a command
                # addressed to THIS surface (a member naming the
                # owner's own account wants the userbot, not the
                # bot; it falls through to the defer, as before).
                addressed_here = False
                _addr = str(getattr(command, "addressee", "")
                            or "").strip().lower()
                if _addr:
                    _owners = self._surface_usernames()
                    if _owners and _owners.get(_addr) == platform:
                        addressed_here = True
                if (not addressed_here
                        and self._operates_public_bot(platform)
                        is False
                        and not self._bot_proven_down()):
                    return "down"
                proven, _stamp = self._answer_proof(message)
                if proven:
                    return "down"
                return "defer"
            if not self._claims_are_shared():
                return "defer"
            if present is False:
                # Verified absent: the probe stamped the bot
                # not-a-member, so no bot copy is coming — the
                # claim race in rule (4) decides, as before.
                # ``admin is False`` alone is NOT absence: it
                # only says the bot is not an admin, and a
                # member-but-not-admin bot is present and answers
                # commands. An admin stamp without a presence
                # fact (a durable admin-only record on a runtime
                # whose local store never learned the presence)
                # leaves presence unknown, and unknown defers.
                pass
            else:
                # Unproven: the bot may be in this room. Never
                # race it for the claim.
                return "defer"
        # (4) One handling: claim this message identity. The same
        # message carries the same platform message id on every
        # surface; the family collapses Telegram's three platform
        # names. The key is canonical (command_claim_key): a DM
        # keys on BOTH participant ids, so the bot's copy and the
        # owner's own echo name the same claim from opposite
        # sides of the chat — the perspective-shaped key they
        # used before could never collide in a DM. The ledger is
        # the home store's, so the claim binds across runtime
        # instances too. A prior claim by another surface stands
        # this one down; this surface's own claim re-checks as
        # its own. The claimant is the runtime's own account on
        # the platform (``platform:own-id``), not the bare
        # platform: two runtimes on one platform (the bot and
        # the userbot, both ``whatsapp``) are different
        # surfaces, and only a distinct claimant lets the
        # ledger stand the second one down.
        from .command_claims import command_claim_key

        key = command_claim_key(
            message, self._surface_account_id(platform))
        if not key:
            return "handle"
        if not claim:
            # Read-only verdict (echo branch): never TAKE the
            # key — the primary's incoming copy must still be
            # able to claim and handle it. A live claim by
            # another surface means defer (watch for its
            # answer); a free key, or this surface's own claim,
            # means handle. The live-claim check covers every
            # key shape (dupfix6, mode 4): a primary that
            # claimed under a fallback key still owns it.
            if self._live_foreign_claim(message, key) is not None:
                return "defer"
            return "handle"
        # A live foreign claim under ANY key shape defers first:
        # claiming the canonical key while a twin holds a
        # fallback key would succeed wrongly and double-handle
        # at intake (dupfix6, mode 4).
        if self._live_foreign_claim(message, key) is not None:
            return "defer"
        if not self._command_claims().claim(
                key, self._claim_surface(platform),
                build_stamp=self._claim_build_stamp()):
            # Another surface holds a live claim — but a claim
            # is not proof of an answer. Defer and watch for it;
            # the sweep re-arms at claim expiry and fails over
            # if the claimant never answers.
            return "defer"
        return "handle"

    # ── peer-answer deferral (dupfix2) ──────────────────────────
    # A command in a bot's DM on a non-bot surface is deferred,
    # not dropped: this surface watches the room for the primary's
    # answer and fails over if none ever comes (see
    # :mod:`peer_deferral`). The observation channel is the
    # MTProto stream itself, so the mechanism works when the
    # surfaces share no store and no config at all.

    def _peer_deferral(self):  # type: ignore[no-untyped-def]
        registry = getattr(self, "_peer_deferral_obj", None)
        if registry is None:
            from .peer_deferral import PeerAnswerDeferral

            registry = PeerAnswerDeferral(
                window_s=float(
                    getattr(self, "_peer_answer_window_s", 20.0)))
            self._peer_deferral_obj = registry
        return registry

    def _command_claim_key_for(self, message) -> str:  # type: ignore[no-untyped-def]
        """The canonical command-claim key for ``message`` (dupfix4
        D4): the same key _command_arbitration claims at intake, so
        an async answer can re-check it at send time. "" when the
        message is unkeyable — the send-time gate then stays open
        (fail open, never silence a download on a key fault)."""
        try:
            from .command_claims import command_claim_key

            platform = str(getattr(message.chat, "platform", "") or "")
            return str(command_claim_key(
                message, self._surface_account_id(platform)) or "")
        except Exception:  # noqa: BLE001 - unkeyable: gate stays open
            return ""

    # ── dupfix6: failover only on provable absence ──────────────
    # The f624063a silence fix made a deferring surface fail over
    # whenever it could not PROVE the primary answered — and the
    # proof has two guards (the shared answer claim, the observed
    # answer in the room), both of which can fail while the
    # primary is alive and answering. The helpers below read the
    # guard state instead of guessing it: every candidate key
    # shape (a primary that had not learned its own id claims
    # under a perspective-split fallback), the build stamp on
    # every claim and answer, and the shared-store state. The
    # sweep decides on this state and logs it, so a double is
    # never a silent "the bot never answered" again.

    def _claim_build_stamp(self) -> str:
        """This build's claim stamp (dupfix6): stamped on every
        claim and answer this runtime writes, so a twin surface
        can tell a current claim from a pre-dupfix6 one (whose
        missing answer proves nothing). Never raises."""
        try:
            from .command_claims import claim_build_stamp

            return str(claim_build_stamp() or "")
        except Exception:  # noqa: BLE001 - unstamped is the old shape
            return ""

    def _candidate_claim_keys(self, message, stored_key: str = "") -> list[str]:
        """Every key shape this command may have been claimed or
        answered under (dupfix6, mode 4): the canonical key
        derived fresh from the message (its own account id may
        have been learned since intake), the stored key the
        deferral registered under, and each one's DM fallback
        variants. Deduplicated, canonical first. [] when the
        message is unkeyable under every shape. Never raises."""
        try:
            from .command_claims import (
                command_claim_key,
                command_claim_key_variants,
            )

            platform = str(getattr(message.chat, "platform", "") or "")
            out: list[str] = []
            for base in (
                    command_claim_key(
                        message, self._surface_account_id(platform)),
                    str(stored_key or "")):
                for cand in command_claim_key_variants(base):
                    if cand and cand not in out:
                        out.append(cand)
            return out
        except Exception:  # noqa: BLE001 - unkeyable: no candidates
            return []

    def _claim_key_reliable(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when the canonical claim key for ``message`` is
        trustworthy (dupfix6, mode 4): a Telegram DM key needs
        this runtime's own account id — without it the key is the
        perspective-split fallback and store evidence under it
        proves nothing about the primary's copy. Every other
        shape is perspective-independent and always reliable.
        Never raises."""
        try:
            chat = message.chat
            platform = str(getattr(chat, "platform", "") or "")
            family = ("telegram" if platform.startswith("telegram")
                      else platform)
            if family != "telegram":
                return True
            if getattr(chat, "kind", None) != ChatKind.DM:
                return True
            own = str(self._surface_account_id(platform) or "").strip()
            return bool(own)
        except Exception:  # noqa: BLE001 - unproven: unreliable
            return False

    def _answer_proof(self, message, stored_key: str = "", *,
                      now: float | None = None) -> tuple[bool, str]:
        """(proven, answering build stamp) — True when ANY
        candidate key carries a fresh answer claim. A proven
        answer stands a failover down whatever key shape the
        primary answered under. Never raises."""
        try:
            ledger = self._command_claims()
            if ledger is None:
                return False, ""
            for key in self._candidate_claim_keys(message, stored_key):
                info = ledger.answer_info(key, now=now)
                if info is not None:
                    return True, str(info[2] or "")
            return False, ""
        except Exception:  # noqa: BLE001 - unproven on a probe fault
            return False, ""

    def _live_foreign_claim(self, message, stored_key: str = "", *,
                            now: float | None = None) -> dict[str, Any] | None:
        """The live claim by ANOTHER surface on any candidate
        key — {"holder", "expires_at", "stamp", "key"} — or None.
        A claim by this surface is not foreign (its own re-check
        still owns it). Never raises."""
        try:
            platform = str(getattr(message.chat, "platform", "") or "")
            own = self._claim_surface(platform)
            ledger = self._command_claims()
            if ledger is None:
                return None
            for key in self._candidate_claim_keys(message, stored_key):
                holder, _claimed_at, stamp = ledger.claim_info(
                    key, now=now)
                if holder and holder != own:
                    return {"holder": holder,
                            "expires_at": ledger.claim_expires_at(
                                key, now=now),
                            "stamp": str(stamp or ""),
                            "key": key}
            return None
        except Exception:  # noqa: BLE001 - unproven on a probe fault
            return None

    def _last_claim(self, message, stored_key: str = "") -> \
            tuple[str, float, str] | None:
        """(holder, claimed_at, build_stamp) for the most recent
        claim row on any candidate key, live or expired — or None
        when the command was never claimed under any shape. The
        sweep reads this at claim expiry to tell a current claim
        from a pre-dupfix6 one. Never raises."""
        try:
            ledger = self._command_claims()
            if ledger is None:
                return None
            best: tuple[str, float, str] | None = None
            for key in self._candidate_claim_keys(message, stored_key):
                row = ledger.last_claim_info(key)
                if row is None:
                    continue
                if best is None or row[1] > best[1]:
                    best = row
            return best
        except Exception:  # noqa: BLE001 - unproven on a probe fault
            return None

    def _note_answered_command(self, chat_key: str,
                               command_id: str) -> None:
        """Remember that a command was answered in ``chat_key``,
        keyed by (chat, command id) in the observation memory
        (double-send-apps, 2026-12-06): the sweep proved the
        answer from the ledger or the room, and a late copy of
        the answer post must still read as the primary's answer,
        never a turn. Same keying and 300s window as the
        observation memory below. Never raises."""
        try:
            chat_key = str(chat_key or "")
            command_id = str(command_id or "")
            if not chat_key or not command_id:
                return
            now = time.time()
            mem = getattr(self, "_recent_peer_answers", None)
            if mem is None:
                mem = self._recent_peer_answers = {}
            mem[(chat_key, command_id)] = now
            for old_key in [k for k, ts in mem.items()
                            if now - ts > 300.0]:
                mem.pop(old_key, None)
        except Exception as exc:  # noqa: BLE001 - memory never dies
            record_failure(
                "runtime.PartnerRuntime._note_answered_command",
                exc)

    def _note_peer_answer_observed(self, message) -> None:  # type: ignore[no-untyped-def]
        """Remember a peer post that answered a command, keyed by
        (chat, reply_to) (dupfix6): the fast-bot/late-echo race —
        the primary's answer can land BEFORE the echo registers
        its deferral, and the observation is otherwise dropped
        with no pending record to resolve. The memory lets a
        later echo stand down without arming a failover for a
        command that is already answered. Exact reply_to match
        only: a bot post that does not quote the command is not
        proof it answered it. Entries live 300s. Never raises."""
        try:
            reply_to = str((message.meta or {}).get("reply_to") or "")
            if not reply_to:
                # gapfix170: an edit carries no quote — recover
                # the command it answers from the journal, so the
                # memory fills even when the first observation
                # was the edit, not the ack.
                reply_to = self._room_peer_edit_reply_to(message)
            if not reply_to:
                return
            chat_key = str(getattr(message.chat, "key", "") or "")
            if not chat_key:
                return
            self._note_answered_command(chat_key, reply_to)
        except Exception as exc:  # noqa: BLE001 - memory never dies
            record_failure(
                "runtime.PartnerRuntime._note_peer_answer_observed",
                exc)

    def _quotes_pending_command(self, message) -> bool:
        """True when this post quotes a command this runtime has
        a deferral pending for, in this chat (double-send-apps,
        2026-12-06): the quote is the proof — the primary's
        answer is recognisable from the room itself, without the
        sender registry, the companion set, the .bot flag, or
        the shared store. The reply_to is resolved the same way
        _peer_post_observed resolves it (meta, else the gapfix170
        journal edit link). A slash-led post quoting the command
        is a new command, never an answer — it never matches
        here, so it still reaches arbitration. Never raises."""
        try:
            text = str(getattr(message, "text", "") or "")
            if text.strip().startswith("/"):
                return False
            reply_to = str((message.meta or {}).get("reply_to") or "")
            if not reply_to:
                reply_to = self._room_peer_edit_reply_to(message)
            if not reply_to:
                return False
            chat_key = str(getattr(message.chat, "key", "") or "")
            if not chat_key:
                return False
            return bool(self._peer_deferral().has_pending_for_reply(
                chat_key, reply_to))
        except Exception:  # noqa: BLE001 - unproven: not an answer
            return False

    def _quotes_answered_command(self, message) -> bool:
        """True when this post quotes a command the observation
        memory knows was answered in this chat (double-send-apps):
        a late primary answer — it landed after the deferral was
        already stood down, so no deferral is pending, but the
        quote still proves it is the primary's answer, never a
        turn. A normal comment quotes the ANSWER, not the
        command, so it is untouched. A slash-led post quoting
        the command is a new command, never an answer — it never
        matches here, so it still reaches arbitration. Never
        raises."""
        try:
            text = str(getattr(message, "text", "") or "")
            if text.strip().startswith("/"):
                return False
            reply_to = str((message.meta or {}).get("reply_to") or "")
            if not reply_to:
                reply_to = self._room_peer_edit_reply_to(message)
            if not reply_to:
                return False
            chat_key = str(getattr(message.chat, "key", "") or "")
            if not chat_key:
                return False
            return bool(self._already_answered_in_room(
                chat_key, reply_to))
        except Exception:  # noqa: BLE001 - unproven: not an answer
            return False

    def _already_answered_in_room(self, chat_key: str,
                                  message_id: str) -> bool:
        """True when a peer post quoting ``message_id`` was
        observed in ``chat_key`` inside the memory window
        (dupfix6): the primary already answered this command in
        the room, so a deferral for it must never be armed.
        Never raises."""
        try:
            mem = getattr(self, "_recent_peer_answers", None)
            if not mem:
                return False
            ts = mem.get((str(chat_key or ""),
                          str(message_id or "")))
            if ts is None:
                return False
            return time.time() - float(ts) <= 300.0
        except Exception:  # noqa: BLE001 - unproven: not answered
            return False

    # ── room journal (helpdup2 Q1-4) ───────────────────────────────
    # A bounded, in-memory record of every incoming GROUP post —
    # (chat_key, sender_id, reply_to, message_id, is_command, ts)
    # — kept 300s. The sweep's second proof source: when peer-post
    # recognition missed a bot's answer entirely (no companion
    # set, no entity, no claim), the room's own history still
    # proves it answered the command it quotes. Deliberately
    # separate from _recent_peer_answers (which only fills when a
    # post is RECOGNISED as a peer post): the journal fills for
    # every group post, recognised or not, so it is the proof that
    # survives a total recognition miss. gapfix170: the quote is
    # the proof, not the sender — the journal carries the post's
    # own message id so an EDIT of it inherits the proof, and a
    # slash flag so a slash-led quote never reads as an answer.
    _ROOM_JOURNAL_TTL_S = 300.0
    _ROOM_JOURNAL_MAXLEN = 500

    def _journal_room_post(self, message) -> None:  # type: ignore[no-untyped-def]
        """Append one incoming group OR DM post to the room journal.
        Never raises. DMs journal too (dm-proof-gap): the room
        journal is the sweep's (1b-bis) proof channel, and in a DM
        it is the ONLY room-side proof when the observation
        misses and the ledger is invisible across the split — a
        DM answer post that quotes a command proves the answer
        whoever sent it, exactly as a group post does. The same
        trade as groups: any post quoting the command proves the
        answer, including the ⏳ working message (it quotes the
        command it is working on), and the ⏳'s own entry is
        what the sweep stands down on."""
        try:
            chat = getattr(message, "chat", None)
            if chat is None or getattr(chat, "kind", None) \
                    not in (ChatKind.GROUP, ChatKind.DM):
                return
            chat_key = str(getattr(chat, "key", "") or "")
            if not chat_key:
                return
            sender_id = str(getattr(message, "sender_id", "") or "")
            reply_to = str((message.meta or {}).get("reply_to") or "")
            post_id = str(getattr(message, "message_id", "") or "")
            # gapfix170: an edit reuses the edited message's id
            # and carries no quote — journaling it would shadow
            # the original post's entry under the same id, and
            # the edit adds no proof of its own (the journal
            # stores no text). The original's entry is the proof;
            # the edit inherits it through _room_journal_entry.
            if (message.meta or {}).get("edited"):
                return
            text = str(getattr(message, "text", "") or "")
            journal = getattr(self, "_room_posts", None)
            if journal is None:
                journal = self._room_posts = deque(
                    maxlen=self._ROOM_JOURNAL_MAXLEN)
            now = time.time()
            journal.append((chat_key, sender_id, reply_to, post_id,
                            text.strip().startswith("/"), now))
            while journal and now - journal[0][5] > self._ROOM_JOURNAL_TTL_S:
                journal.popleft()
        except Exception:  # noqa: BLE001 - the journal never dies
            pass

    def _room_journal_entry(self, chat_key: str,
                            message_id: str) -> tuple | None:
        """The newest journal entry for one posted message id in
        ``chat_key`` that QUOTES a command (gapfix170): the ack an
        edit inherits from. None when no such entry exists — an
        edit of a post that quoted nothing proves nothing. Never
        raises."""
        try:
            journal = getattr(self, "_room_posts", None)
            if not journal:
                return None
            chat_key = str(chat_key or "")
            message_id = str(message_id or "")
            if not chat_key or not message_id:
                return None
            for entry in reversed(journal):
                if len(entry) < 6:
                    continue
                if entry[0] == chat_key and entry[3] == message_id \
                        and entry[2]:
                    return entry
            return None
        except Exception:  # noqa: BLE001 - unproven: no entry
            return None

    def _room_peer_edit_reply_to(self, message) -> str:  # type: ignore[no-untyped-def]
        """The command id an EDIT answers, recovered from the room
        journal (gapfix170): the edit carries the edited message's
        id but no quote, so the journal entry for that id names
        the command the original post quoted. "" when the edited
        message was never observed quoting a command, or the quote
        was slash-led. Never raises."""
        try:
            chat = getattr(message, "chat", None)
            chat_key = str(getattr(chat, "key", "") or "") if chat else ""
            post_id = str(getattr(message, "message_id", "") or "")
            entry = self._room_journal_entry(chat_key, post_id)
            if entry is None or len(entry) < 6:
                return ""
            if entry[4]:
                return ""
            return str(entry[2] or "")
        except Exception:  # noqa: BLE001 - unproven: no link
            return ""

    def _room_has_peer_answer(self, chat_key: str,
                              message_id: str) -> bool:
        """True when the room journal holds a post in ``chat_key``
        quoting ``message_id`` inside the window (helpdup2 Q1-4,
        gapfix170): the primary answered this command in the room,
        whatever the peer-post recognition above concluded. The
        QUOTE is the proof, not the sender — the sender registry
        is empty for WhatsApp (the adapter carries no bot id), so
        demanding the sender be in it made this channel dead for
        exactly the surface that needs it. A slash-led quote is
        still a new command, never an answer. Documented trade,
        same class as the owner-quote ground: any member quoting
        the command to comment on it resolves the deferral and the
        command goes unanswered until retyped — the cost of one
        missed answer in a 3–8s window, against the live double.
        Never raises."""
        try:
            journal = getattr(self, "_room_posts", None)
            if not journal:
                return False
            now = time.time()
            chat_key = str(chat_key or "")
            message_id = str(message_id or "")
            for entry in journal:
                if len(entry) < 6:
                    continue
                (entry_chat, _entry_sender, entry_reply,
                 _entry_id, entry_slash, entry_ts) = entry
                if now - float(entry_ts) > self._ROOM_JOURNAL_TTL_S:
                    continue
                if entry_chat != chat_key:
                    continue
                if entry_reply != message_id:
                    continue
                if entry_slash:
                    continue
                return True
            return False
        except Exception:  # noqa: BLE001 - unproven: not answered
            return False

    def _honest_line_stays_in_room(self, message) -> bool:  # type: ignore[no-untyped-def]
        """True when the room a deferred command came from IS itself
        one of the owner's own destinations, so an honest-failure
        line about it may stay in-room: a self-chat (the DM peer IS
        the owner — the chat id equals the sender id) or a DM with
        one of Devon's bots. Anything else — a third person's DM, a
        group — is not an owner destination, and the line must go to
        the owner's own destinations instead (owner-delivery,
        2026-12-06: the line reached a third person's DM
        four times). Unproven standing routes owner-only: a peer
        that cannot be shown to be the owner or one of Devon's bots
        is treated as a third person. Never raises."""
        try:
            chat = getattr(message, "chat", None)
            if chat is None or getattr(chat, "kind", None) != ChatKind.DM:
                return False
            peer = str(getattr(chat, "chat_id", "") or "")
            sender = str(getattr(message, "sender_id", "") or "")
            if peer and sender and peer == sender:
                return True
            if self._peer_bot_dm(message) is not None:
                return True
            return bool(peer and peer in self._bot_account_ids())
        except Exception:  # noqa: BLE001 - unproven: route owner-only
            return False

    def _send_owner_only_line(self, text: str, *, platform: str,
                              message) -> bool:  # type: ignore[no-untyped-def]
        """Send an owner-directed line to the owner's own
        destinations ONLY — never to another person's chat. Saved
        Messages on the record's platform first, else the bot DM
        via the owner registry, else nothing (the line is already
        journaled by the caller). The room itself counts only when
        it IS an owner destination
        (:meth:`_honest_line_stays_in_room`). Returns True when the
        line was sent. Never raises."""
        try:
            if self._honest_line_stays_in_room(message):
                self.gateway.send(platform, message.chat, text)
                return True
        except Exception:  # noqa: BLE001 - fall through to owner routes
            pass
        try:
            adapters = getattr(getattr(self, "gateway", None),
                               "adapters", {}) or {}
            adapter = adapters.get(str(platform or ""))
            saved = getattr(adapter, "saved_messages_ref", None)
            if callable(saved):
                ref = saved()
                if ref is not None:
                    self.gateway.send(platform, ref, text)
                    return True
        except Exception:  # noqa: BLE001 - fall through to the bot DM
            pass
        try:
            if self._notify_owner(text, platform=platform):
                return True
        except Exception:  # noqa: BLE001 - journal-only below
            pass
        return False

    def _honest_failover_failure(self, record, message, *,  # type: ignore[no-untyped-def]
                                 reason: str) -> None:
        """End a blind deferral in an honest failure (dupfix6):
        the command was never answered and this surface cannot
        prove the primary is down, so it must not answer — but
        the owner ordered that a command never vanish silently.
        One line to the OWNER, naming the reason (a down shared
        store, an unreliable key, or a stale build that cannot
        prove its answers), plus the failure journal. The line
        goes to the owner's own destinations only — Saved
        Messages, else the bot DM — never to the triggering chat
        when that chat belongs to another person (owner-delivery,
        2026-12-06). Never raises."""
        kind = str(record.get("kind") or "command")
        chat_key = str(record.get("chat_key") or "")
        self._bump_arbitration("deferral_honest_failure")
        if reason == "bot_alive_no_answer":
            # The proven-down gate's bound: the bot is up but
            # never answered within the claim window, so this
            # surface stood down rather than risk replying
            # twice. The wording names what is known — the bot
            # did NOT answer — not what is unknown.
            text = (f"⚠️ The bot is up but never answered /{kind} "
                    f"within the claim window, so I stood down "
                    f"rather than risk replying twice. If you "
                    f"don't see an answer above, send it again.")
        elif reason == "stale_build":
            why = ("the other surface runs an older build that "
                   "can't prove whether it answered")
            text = (f"⚠️ I couldn't tell whether the bot already "
                    f"answered /{kind} — {why}, so I won't risk "
                    f"replying twice. If you don't see an answer "
                    f"above, send it again.")
        elif reason == "key_unreliable":
            why = ("I couldn't pin this command to one claim — "
                   "my own account id was unknown when it arrived")
            text = (f"⚠️ I couldn't tell whether the bot already "
                    f"answered /{kind} — {why}, so I won't risk "
                    f"replying twice. If you don't see an answer "
                    f"above, send it again.")
        else:
            why = ("the shared claims store is unreachable from "
                   "here")
            text = (f"⚠️ I couldn't tell whether the bot already "
                    f"answered /{kind} — {why}, so I won't risk "
                    f"replying twice. If you don't see an answer "
                    f"above, send it again.")
        _log.warning(
            "dupfix6 honest failure: deferred /%s in %s ends "
            "unanswered — reason=%s shared=%s key=%s",
            kind, chat_key, reason, self._claims_are_shared(),
            str(record.get("claim_key") or ""))
        with contextlib.suppress(Exception):  # noqa: BLE001 - journaling never dies
            record_failure(
                "runtime.PartnerRuntime._sweep_peer_deferrals:"
                "honest_failure",
                RuntimeError(
                    f"deferred /{kind} in {chat_key} ended "
                    f"unanswered: {reason}"))
        try:
            platform = str(record.get("platform") or "")
            if not self._send_owner_only_line(
                    text, platform=platform, message=message):
                _log.warning(
                    "dupfix6 honest failure: no owner-only "
                    "destination for /%s in %s — line journaled "
                    "only, never sent to the triggering chat",
                    kind, chat_key)
        except Exception as exc:  # noqa: BLE001 - the line is best-effort
            record_failure(
                "runtime.PartnerRuntime._sweep_peer_deferrals:"
                "honest_failure_send", exc)

    def _command_claim_lost(self, claim_key: str, chat) -> bool:  # type: ignore[no-untyped-def]
        """True when ANOTHER surface now holds a live claim on
        ``claim_key`` (dupfix4 D4): an async answer must stand
        down. False when this surface holds it, when no surface
        holds it (expired, or never claimed), or when no ledger
        exists — all fail open, the download proceeds. The check
        covers every key shape (dupfix6, mode 4): a primary that
        claimed under a perspective-split fallback key still owns
        the command. Never raises."""
        try:
            if not claim_key:
                return False
            ledger = self._command_claims()
            if ledger is None:
                return False
            platform = str(getattr(chat, "platform", "") or "")
            own = self._claim_surface(platform)
            from .command_claims import command_claim_key_variants

            for key in command_claim_key_variants(claim_key):
                holder = str(ledger.claimed_by(key) or "")
                if holder and holder != own:
                    return True
            return False
        except Exception:  # noqa: BLE001 - probe fault: fail open
            return False

    def _defer_peer_text(self, message) -> bool:  # type: ignore[no-untyped-def]
        """Register a plain-text group turn as deferred (dupfix4
        fix 2). Mirrors _defer_peer_command but for text: the
        record carries turn_kind="text" (the sweep re-queues it
        instead of running a command) and the window is by
        PLATFORM role, not by sender — the bot surface fails over
        fast (3s) and answers; every other surface waits (8s)
        and observes the answer in the room. Role by platform
        because a group text is often a MEMBER's, and the
        sender-based _is_owner_surface cannot stagger a member's
        turn when the owner registry is unseeded. True when the
        deferral exists — registered now, or already pending from
        an identical turn (safe to stand down: the sweeper will
        fail over and answer once). False ONLY when the record is
        unkeyable (no chat_key or no message_id) and was never
        registered — the caller then answers at once (a failed
        deferral never silences a turn)."""
        try:
            from ...social.chat.group_surface import BOT_PLATFORMS
            from .peer_deferral import (
                GROUP_PEER_ANSWER_WINDOW_FAST_S,
                GROUP_PEER_ANSWER_WINDOW_S,
            )

            platform = str(message.chat.platform or "")
            record = {
                "turn_kind": "text",
                "chat_key": message.chat.key,
                "platform": platform,
                "chat_id": str(message.chat.chat_id or ""),
                "kind": "",
                "arg": "",
                "text": str(message.text or ""),
                "message_id": str(
                    getattr(message, "message_id", "") or ""),
                "message": message,
                "window_s": (
                    GROUP_PEER_ANSWER_WINDOW_FAST_S
                    if platform in BOT_PLATFORMS
                    else GROUP_PEER_ANSWER_WINDOW_S),
            }
            # dupfix6: the sibling's answer may already have been
            # observed in the room before this deferral was
            # registered (fast sibling, late turn) — then no
            # failover must ever be armed for it. Standing down
            # here is safe: the answer exists. True without
            # registering.
            if self._already_answered_in_room(
                    str(record.get("chat_key") or ""),
                    str(record.get("message_id") or "")):
                _log.info(
                    "dupfix6: group text in %s already answered "
                    "in-room — standing down without arming "
                    "failover", record.get("chat_key"))
                return True
            # Keyability is decided BEFORE register(): the registry
            # refuses an unkeyable record (no chat_key or no
            # message_id) and returns False — but a duplicate
            # (already pending) ALSO returns False, and those are
            # opposites. A duplicate IS registered (by the earlier
            # identical turn), so standing down is safe: the
            # sweeper will fail over and answer once. An unkeyable
            # record was NEVER registered, so standing down would
            # vanish it. Return True for a duplicate, False only
            # for unkeyable. (Mirrors _defer_peer_command.)
            if not record["chat_key"] or not record["message_id"]:
                return False
            registered = self._peer_deferral().register(record)
            if registered:
                self._peer_deferral().supersede(
                    record["chat_key"], record["message_id"])
                self._start_peer_deferral_sweeper()
            return True
        except Exception as exc:  # noqa: BLE001 - deferral never eats a turn
            record_failure(
                "runtime.PartnerRuntime._defer_peer_text", exc)
            return False

    def _defer_peer_command(self, message, command) -> bool:  # type: ignore[no-untyped-def]
        """Register this echo command as deferred. True when the
        deferral exists — registered now, or already pending from
        an identical echo (safe to stand down: the sweeper will
        fail over). False ONLY when the record is unkeyable (no
        chat_key or no message_id) and was never registered — the
        caller must NOT stand down; it handles the command at
        once instead of vanishing (a "defer" verdict is NOT a
        stand-down when the deferral was never registered)."""
        try:
            from .command_claims import command_claim_key

            platform = str(message.chat.platform or "")
            record = {
                "turn_kind": "command",
                "chat_key": message.chat.key,
                "platform": platform,
                "chat_id": str(message.chat.chat_id or ""),
                "kind": str(getattr(command, "kind", "") or ""),
                "arg": str(getattr(command, "arg", "") or ""),
                "text": str(message.text or ""),
                "message_id": str(
                    getattr(message, "message_id", "") or ""),
                "claim_key": command_claim_key(
                    message, self._surface_account_id(platform)),
                "message": message,
            }
            # Group deferrals run on the short windows, not the
            # DM's 20s — and the windows diverge BY ROLE, not by
            # the §33 gate: the bot surface fails over fast (3s)
            # and answers; the owner surface waits (8s) and
            # observes the answer in the room. The shipped
            # gate-based split (known-blocked waits, stateless
            # fails over first) only diverged when the bot-claim
            # probe had stamped the bot side during the turn —
            # with the owner registry unseeded the probe stays
            # silent on BOTH sides, both took 8s, and both
            # sweepers answered together (groupdup2). Role is
            # decided from this runtime's own account and the
            # command's sender, so it holds with no registry, no
            # probe, and no shared store; on any doubt the side
            # waits slow.
            if message.chat.kind == ChatKind.GROUP:
                from .peer_deferral import (
                    GROUP_PEER_ANSWER_WINDOW_FAST_S,
                    GROUP_PEER_ANSWER_WINDOW_S,
                )

                try:
                    owner_side = self._is_owner_surface(
                        platform, message)
                except Exception:  # noqa: BLE001 - unknown side
                    owner_side = True
                record["window_s"] = (
                    GROUP_PEER_ANSWER_WINDOW_S if owner_side
                    else GROUP_PEER_ANSWER_WINDOW_FAST_S)
            # Keyability is decided BEFORE register(): the registry
            # refuses an unkeyable record (no chat_key or no
            # message_id) and returns False — but a duplicate
            # dupfix6: the primary's answer may already have been
            # observed in the room before this deferral was
            # registered (fast bot, late echo) — then no failover
            # must ever be armed for it. Standing down here is
            # safe: the answer exists. True without registering.
            if self._already_answered_in_room(
                    str(record.get("chat_key") or ""),
                    str(record.get("message_id") or "")):
                _log.info(
                    "dupfix6: /%s in %s already answered in-room "
                    "— standing down without arming failover",
                    record.get("kind"), record.get("chat_key"))
                return True
            # dupfix6: stamp the guard state at registration, so
            # the sweep and the log can tell what this deferral
            # knew when it armed — whether the shared store was
            # open, whether the claim key is reliable (a Telegram
            # DM key without this runtime's own id is the
            # perspective-split fallback), and which bot peer
            # owns the room.
            try:
                record["shared_at_register"] = \
                    self._claims_are_shared()
                record["key_reliable"] = self._claim_key_reliable(
                    message)
                record["peer_bot_id"] = str(
                    self._peer_bot_dm(message) or "")
            except Exception:  # noqa: BLE001 - stamps never die
                record["shared_at_register"] = False
                record["key_reliable"] = False
                record["peer_bot_id"] = ""
            # Keyability is decided BEFORE register(): the registry
            # refuses an unkeyable record (no chat_key or no
            # message_id) and returns False — but a duplicate
            # (already pending) ALSO returns False, and those are
            # opposites. A duplicate IS registered (by the earlier
            # identical command), so standing down is safe: the
            # sweeper will fail over. An unkeyable record was NEVER
            # registered, so standing down would vanish it. Return
            # True for a duplicate, False only for unkeyable.
            if not record["chat_key"] or not record["message_id"]:
                return False
            registered = self._peer_deferral().register(record)
            if registered:
                # A newer command supersedes older pendings in
                # this chat — the sweep must never re-apply them.
                self._peer_deferral().supersede(
                    record["chat_key"], record["message_id"])
                self._start_peer_deferral_sweeper()
            return True
        except Exception as exc:  # noqa: BLE001 - deferral never eats a turn
            record_failure(
                "runtime.PartnerRuntime._defer_peer_command", exc)
            return False

    def _peer_post_observed(self, message) -> None:  # type: ignore[no-untyped-def]
        """The primary posted in this chat: resolve every deferral
        its post answers (standing down silently), and mirror any
        owner start/stop intent the deferred command carried into
        THIS instance's durable registry — the primary answered
        it, but this surface's reconcile must honor the same stop
        (personal-surface law: the stop stays sticky across both
        surfaces). Never raises."""
        try:
            # dupfix6: remember the observation even when no
            # deferral is pending — the answer may have landed
            # before the echo registered one (fast bot, late
            # echo), and the memory is what stands that echo
            # down without arming a failover.
            self._note_peer_answer_observed(message)
            chat_key = message.chat.key
            reply_to = str((message.meta or {}).get("reply_to") or "")
            if not reply_to:
                # gapfix170: resolve the exact command the edited
                # post quoted, not the chat's newest pending one
                # (an edit carries no quote of its own).
                reply_to = self._room_peer_edit_reply_to(message)
            resolved = self._peer_deferral().resolve_for_chat(
                chat_key, reply_to=reply_to)
            for record in resolved:
                if record.get("kind") in ("stop", "start") \
                        and record.get("arg"):
                    try:
                        self._set_platform_owner_stopped(
                            str(record["arg"]),
                            record["kind"] == "stop")
                    except Exception as exc:  # noqa: BLE001 - mirror never dies
                        record_failure(
                            "runtime.PartnerRuntime._peer_post_observed:mirror",
                            exc)
                _log.info(
                    "peer answer in %s resolved deferred /%s — "
                    "standing down", chat_key, record.get("kind"))
        except Exception as exc:  # noqa: BLE001 - observation never eats a turn
            record_failure(
                "runtime.PartnerRuntime._peer_post_observed", exc)

    def _sweep_peer_deferrals(self, *, now: float | None = None) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
        """Failover clock (dupfix6): a deferred command fails over
        ONLY on positive evidence the primary is absent — never
        merely on unprovable absence. The guard state decides,
        and every outcome is logged with it (claim visible /
        invisible, answer proven / unproven, store state, build
        stamp), so the live state reads off the log instead of
        being guessed:

        * a PROVEN answer (any key shape) stands the failover
          down for good;
        * a live claim by another surface RE-ARMS to the claim's
          expiry (the primary may still be working) — the claim
          is read in REAL time, as the old code did: the pinned
          silence tests seed claims in real time and cross
          expiry with a real sleep, so an injected sweep time
          must never decide claim liveness;
        * with the shared store OPEN and a reliable key, no live
          claim and no answer at the short window means the
          primary never claimed — fail over; at a re-armed
          firing, a claim stamped by a pre-dupfix6 build (""
          — a build that never writes answer claims, so its
          missing answer proves nothing) ends in an honest
          failure naming the stale build, never in a failover
          onto an answer it cannot prove;
        * with the store DOWN, or an unreliable key, an ECHO
          deferral is BLIND: it waits to the claim window's
          bound and then ends in an honest failure naming the
          store, never in a second answer — a blind echo
          failover is the double the owner screenshotted (DM
          20s, group 3s/8s, and the ~601s claim-expiry re-arm
          alike). An INCOMING deferral is not blinded: both
          surfaces saw it directly and neither handled it, so
          the stagger (fast side fires, slow side observes)
          orders the race — the pinned group game test
          requires the fast side to fail over on a broken
          store, and the observation channel is that path's
          guard. The echo is the shape that doubled live.
        The silence law still holds: every deferred command ends
        answered, failed over, or honestly failed — never silent.
        Returns the records that were due."""
        from .command_claims import WINDOW_S

        sweep_now = time.time() if now is None else float(now)
        due = self._peer_deferral().expire(now=now)
        for record in due:
            try:
                message = record.get("message")
                answer_key = str(record.get("claim_key") or "")
                platform = str(record.get("platform") or "")
                if record.get("turn_kind") == "text":
                    # Plain-text failover (dupfix4 fix 2): the
                    # sibling never answered, so this surface
                    # answers once. Re-queue through on_message
                    # (per-chat serialised, the safe re-entry
                    # path) with the bypass flag, so the re-queued
                    # turn never re-defers — it claims fresh at
                    # the conversational seam, and a sibling that
                    # claimed meanwhile stands it down there.
                    # Unchanged by dupfix6 (its tests pin it, and
                    # plain text carries no silence law): the
                    # re-queue is the pre-existing behaviour, and
                    # its blind case is recorded in the survey as
                    # the known remainder, not silently kept.
                    if message is None:
                        continue
                    meta = getattr(message, "meta", None)
                    if not isinstance(meta, dict):
                        meta = {}
                        # The bypass flag rides on the message; if
                        # it cannot be attached, the flag stays on
                        # the local dict and the re-queued turn
                        # re-defers instead of failing the sweep.
                        with contextlib.suppress(Exception):
                            message.meta = meta
                    meta["dupfix4_text_failover"] = True
                    self.on_message(message)
                    _log.info(
                        "deferred group text in %s failed over — "
                        "the sibling never answered "
                        "[dupfix6 shared=%s]",
                        record.get("chat_key"),
                        self._claims_are_shared())
                    continue
                if message is None:
                    _log.warning(
                        "dupfix6: deferred /%s in %s has no "
                        "message — dropping without answering",
                        record.get("kind"), record.get("chat_key"))
                    continue
                # (1) A proven answer stands the failover down
                # for good — answered is answered, whatever the
                # claim says (a slow primary whose claim lapsed
                # before it answered still counts). Checked
                # under every key shape (dupfix6, mode 4). The
                # ledger is read in REAL time (no injected now):
                # the pinned silence tests seed claims in real
                # time and cross expiry with a real sleep, so
                # the sweep's injected clock must never decide
                # whether a claim is live — threading it through
                # here failed S2/S4 over (a claim seeded 595s
                # ago reads expired at injected +25s while it
                # is live for 5 more real seconds).
                proven, ans_stamp = self._answer_proof(
                    message, answer_key)
                if proven:
                    _log.info(
                        "deferred /%s in %s already answered — "
                        "standing down [dupfix6 shared=%s "
                        "answer_stamp=%s]",
                        record.get("kind"), record.get("chat_key"),
                        self._claims_are_shared(), ans_stamp)
                    # double-send-apps: the proof outlives the
                    # deferral — a late copy of the answer post
                    # must still read as the primary's answer.
                    self._note_answered_command(
                        str(record.get("chat_key") or ""),
                        str(getattr(message, "message_id", "")
                            or ""))
                    continue
                # (1b) The same proof, read off the room instead
                # of the ledger (helpdup): a peer post quoting
                # this command was observed in this chat — the
                # primary answered in the room, even when the
                # shared store is down, the key is unreliable,
                # or the answer's claim has not landed yet (a
                # long answer's claim is recorded only after its
                # last chunk; the first chunk quoting the command
                # is already proof). The observation memory is
                # the second proof channel; the sweep must read
                # it, not only the ledger.
                if self._already_answered_in_room(
                        str(record.get("chat_key") or ""),
                        str(getattr(message, "message_id", "")
                            or "")):
                    _log.info(
                        "deferred /%s in %s already answered "
                        "in-room — standing down [dupfix6 "
                        "shared=%s]",
                        record.get("kind"), record.get("chat_key"),
                        self._claims_are_shared())
                    self._note_answered_command(
                        str(record.get("chat_key") or ""),
                        str(getattr(message, "message_id", "")
                            or ""))
                    continue
                # (1b-bis) The same proof, read off the room
                # journal (helpdup2 Q1-4): the journal fills for
                # EVERY incoming group post, recognised as a peer
                # post or not — so a bot's answer quoting this
                # command is provable from the room's own history
                # even when recognition missed it entirely (empty
                # companion set, unresolved sender, no claim).
                # A distinct log line so the live log can say
                # which proof channel stood the sweep down.
                if self._room_has_peer_answer(
                        str(record.get("chat_key") or ""),
                        str(getattr(message, "message_id", "")
                            or "")):
                    _log.info(
                        "deferred /%s in %s already answered "
                        "in-room (room journal) — standing down "
                        "[helpdup2 shared=%s]",
                        record.get("kind"), record.get("chat_key"),
                        self._claims_are_shared())
                    self._note_answered_command(
                        str(record.get("chat_key") or ""),
                        str(getattr(message, "message_id", "")
                            or ""))
                    continue
                # (2) A live claim by another surface — but a
                # claim is not an answer. Re-arm the deferral to
                # the claim's expiry (plus one second) and retry
                # then; dropping it here is the silence hole. A
                # re-arm refused (superseded by a newer command)
                # drops it. The holder's build stamp rides the
                # record, so the expiry decision below can tell
                # a current claim from a pre-dupfix6 one even
                # after the row itself is swept.
                live = self._live_foreign_claim(
                    message, answer_key)
                if live is not None:
                    record["holder"] = live["holder"]
                    record["holder_stamp"] = live["stamp"]
                    expires = float(live.get("expires_at") or 0.0)
                    deadline = ((expires + 1.0) if expires > 0
                                else sweep_now + WINDOW_S)
                    rearmed = self._peer_deferral().rearm(
                        record, deadline=deadline, now=sweep_now)
                    self._bump_arbitration("deferral_rearm")
                    _log.info(
                        "deferred /%s in %s expired but another "
                        "surface claimed it meanwhile — %s "
                        "[dupfix6 shared=%s holder=%s stamp=%s]",
                        record.get("kind"), record.get("chat_key"),
                        "re-armed to claim expiry" if rearmed
                        else "superseded, dropping",
                        self._claims_are_shared(),
                        live["holder"], live["stamp"])
                    continue
                # (2.5) Group presence gate (arbitration-stress):
                # the bot's membership in this room is a
                # probe-stamped fact, independent of the claims
                # store — and a slow bot outlives its 600 s claim,
                # so "claim expired + no answer" must never read
                # as "the bot is down" while the bot is still in
                # the room AND took this command. Presence alone
                # is not evidence the bot took it: a member bot
                # that never claimed the command is not working
                # on it, and standing is not an answer — the
                # sweep must still answer such a command
                # (cmdsilence S3). Re-probe best-effort
                # (TTL-gated, so the hot path pays a timestamp
                # check when the standing is fresh) and read the
                # fresh standing: present + a claim row from
                # another surface on this key (live or expired)
                # → hold the deferral, however slow the bot is;
                # present but never claimed → the existing steps
                # decide; provably absent → fail over below, even
                # past the echo-blind rule (a probe stamp is
                # positive proof from a channel the store outage
                # cannot touch); unproven → the existing steps
                # decide. Only group commands on a non-bot
                # surface are gated — DMs and the bot's own
                # deferrals keep their pinned behaviour.
                presence_absent = False
                if (record.get("turn_kind") == "command"
                        and getattr(message.chat, "kind", None)
                        == ChatKind.GROUP
                        and platform not in ("telegram-bot",
                                             "telegram-personal")):
                    _present: Any = None
                    _admin: Any = None
                    try:
                        _surface = self._group_surface()
                        _probe = getattr(
                            self, "_probe_bot_claim", None)
                        if callable(_probe):
                            with contextlib.suppress(Exception):
                                _probe(_surface, str(
                                    record.get("chat_key") or ""),
                                    message)
                        _state = _surface.claim_state(str(
                            record.get("chat_key") or ""))
                        _present = _state.get("bot_present")
                        _admin = _state.get("bot_admin")
                    except Exception:  # noqa: BLE001 - unproven
                        _present = None
                        _admin = None
                    if _present is True or _admin is True:
                        # Hold only when the bot took THIS
                        # command: a claim row from another
                        # surface on this key, live or expired
                        # (the bot claimed and may still be
                        # working past its claim's expiry), or a
                        # holder this sweep itself recorded on
                        # an earlier firing. A current-build
                        # stamp is required — a pre-dupfix6
                        # claim's missing answer proves nothing,
                        # and the stale-build honest failure in
                        # step (3) must still run for it.
                        _own = self._claim_surface(platform)
                        _took = False
                        _holder = str(record.get("holder") or "")
                        _hstamp = str(
                            record.get("holder_stamp") or "")
                        if (_holder and _holder != _own
                                and _hstamp):
                            _took = True
                        else:
                            _last = self._last_claim(
                                message, answer_key)
                            if (_last is not None
                                    and str(_last[0] or "") not in (
                                        "", _own)
                                    and str(_last[2] or "")):
                                _took = True
                        if _took:
                            rearmed = self._peer_deferral().rearm(
                                record,
                                deadline=sweep_now + WINDOW_S,
                                now=sweep_now)
                            self._bump_arbitration("deferral_rearm")
                            _log.info(
                                "dupfix7 hold: deferred /%s in "
                                "%s not failing over — the bot "
                                "is still in the room and took "
                                "this command (%s)",
                                record.get("kind"),
                                record.get("chat_key"),
                                "re-armed" if rearmed
                                else "superseded, dropping")
                            continue
                    if _present is False:
                        presence_absent = True
                # (3) No live claim. The claim window bounds the
                # wait: a primary that claimed at intake had
                # until its claim's expiry to answer.
                created = float(record.get("created_at") or sweep_now)
                bound = created + WINDOW_S + 1.0
                post_expiry = sweep_now >= created + WINDOW_S
                shared = self._claims_are_shared()
                key_ok = self._claim_key_reliable(message)
                # An echo is a backup, not a race: this surface's
                # copy exists only because the primary received
                # the same message as an incoming copy and is
                # expected to handle it. With the store down (or
                # an unreliable key) this surface is BLIND — no
                # store evidence here proves the primary is down,
                # and failing over would be the double. Wait to
                # the claim window's bound, then end in an honest
                # failure naming the store. An INCOMING deferral
                # is not blinded (see the docstring: the pinned
                # game stagger orders that race). A group command
                # whose probe stamped the bot ABSENT is not blind
                # either (gate 2.5 above): the probe is positive
                # proof from outside the store, so it fails over
                # below instead of waiting out the bound.
                is_echo = not bool(
                    getattr(message, "incoming", True))
                if (not shared or not key_ok) and is_echo \
                        and not presence_absent:
                    if sweep_now < bound:
                        rearmed = self._peer_deferral().rearm(
                            record, deadline=bound, now=sweep_now)
                        self._bump_arbitration("deferral_rearm")
                        _log.warning(
                            "dupfix6 blind wait: deferred /%s in "
                            "%s has no shared store (shared=%s) "
                            "or an unreliable key "
                            "(key_reliable=%s) — waiting to the "
                            "claim window, never failing over "
                            "blind (%s)",
                            record.get("kind"),
                            record.get("chat_key"), shared, key_ok,
                            "re-armed to bound" if rearmed
                            else "superseded, dropping")
                        continue
                    self._honest_failover_failure(
                        record, message,
                        reason=("store_down" if not shared
                                else "key_unreliable"))
                    continue
                # A claim stamped by a pre-dupfix6 build ("") is a
                # build that never writes answer claims — its
                # missing answer proves nothing, so this surface
                # must not fail over onto it. End in an honest
                # failure naming the stale build. A stamped
                # (current) claim, or no claim ever, fails over
                # below: a current build would have recorded its
                # answer. This fires whenever step (2) found no
                # live claim in real time — the claim, if any,
                # has genuinely expired — not on the record's
                # age: the pinned S2/S4 sweeps re-fire at
                # injected +25s after a real sleep, long before
                # the record is 600s old.
                own = self._claim_surface(platform)
                stale = False
                if "holder_stamp" in record:
                    stale = str(
                        record.get("holder_stamp") or "") == ""
                else:
                    last = self._last_claim(message, answer_key)
                    if last is not None and last[0] != own:
                        stale = str(last[2] or "") == ""
                if stale:
                    self._honest_failover_failure(
                        record, message, reason="stale_build")
                    continue
                # (3.5) Proven-down gate (double-send-still): the
                # shared store says nobody holds this command —
                # but "nobody claimed" is not "the bot is down".
                # A starved-but-alive bot never claimed (it hadn't
                # started — queued behind a backlog), and failing
                # over onto its unstarted work is the double the
                # owner screenshotted (2026-12-19, /learn). Fail
                # over only when the gate allows it; otherwise
                # re-arm to the next detector probe and let the
                # bot answer. A bot that stays up but never
                # answers ends at the claim window's bound in an
                # honest failure naming the cause — never a
                # double, never silent. The group presence gate
                # above already proved the bot absent
                # (presence_absent), so that shape fails over
                # below even past this gate.
                #
                # The gate applies ONLY to the shape above: the
                # primary NEVER took the command (no claim row at
                # all). A primary that took it — a claim row from
                # another surface on this key, live or expired,
                # with a current-build stamp — had its window,
                # and the claim's expiry is the designed handover
                # (dupfix6; the stale build above already ended
                # the pre-dupfix6 shape in an honest failure).
                # Holding that shape past expiry would leave a
                # command the primary took and dropped
                # unanswered. The holder the sweep itself
                # recorded on an earlier firing, or the ledger's
                # last claim row, proves the take; neither
                # existing means it never took.
                _gate_own = self._claim_surface(platform)
                _took = False
                _holder = str(record.get("holder") or "")
                if (_holder and _holder != _gate_own
                        and str(record.get("holder_stamp") or "")):
                    _took = True
                else:
                    _last = self._last_claim(message, answer_key)
                    if (_last is not None
                            and str(_last[0] or "") not in (
                                "", _gate_own)
                            and str(_last[2] or "")):
                        _took = True
                if _took:
                    _log.info(
                        "deferred /%s in %s failing over past the "
                        "proven-down gate — the primary took this "
                        "command and its claim expired",
                        record.get("kind"), record.get("chat_key"))
                else:
                    allowed, gate_reason = \
                        self._secondary_failover_allowed(platform)
                    if not allowed and not presence_absent:
                        if sweep_now >= bound:
                            self._honest_failover_failure(
                                record, message,
                                reason="bot_alive_no_answer")
                            continue
                        _interval = 30.0
                        try:
                            _det = getattr(
                                getattr(self, "gateway", None),
                                "bot_down", None)
                            if _det is not None:
                                _interval = float(
                                    getattr(_det, "probe_interval_s",
                                            30.0) or 30.0)
                        except Exception:  # noqa: BLE001 - default interval
                            _interval = 30.0
                        _deadline = sweep_now + max(
                            _interval, _PROBE_REARM_MIN_S)
                        rearmed = self._peer_deferral().rearm(
                            record, deadline=_deadline, now=sweep_now)
                        self._bump_arbitration("deferral_rearm")
                        _log.info(
                            "deferred /%s in %s not failing over — "
                            "the bot is not proven down (%s) — %s",
                            record.get("kind"),
                            record.get("chat_key"),
                            gate_reason,
                            "re-armed to next probe" if rearmed
                            else "superseded, dropping")
                        continue
                # (4) Fail over: the shared store says nobody
                # holds this command and nobody answered it, on a
                # reliable key. Take the canonical key (a twin
                # that took it between the check and the claim
                # re-arms instead) and run the command. The
                # claim is taken in REAL time, as the old code
                # did — an injected sweep time must never stamp
                # the claim into the future.
                key = self._command_claim_key_for(message) \
                    or answer_key
                if key and not self._command_claims().claim(
                        key, self._claim_surface(platform),
                        build_stamp=self._claim_build_stamp()):
                    expires = self._command_claims().claim_expires_at(
                        key)
                    deadline = ((expires + 1.0) if expires > 0
                                else sweep_now + WINDOW_S)
                    rearmed = self._peer_deferral().rearm(
                        record, deadline=deadline, now=sweep_now)
                    self._bump_arbitration("deferral_rearm")
                    _log.info(
                        "deferred /%s in %s expired but another "
                        "surface claimed it meanwhile — %s "
                        "[dupfix6 shared=%s]",
                        record.get("kind"), record.get("chat_key"),
                        "re-armed to claim expiry" if rearmed
                        else "superseded, dropping",
                        self._claims_are_shared())
                    continue
                from ...social.chat.control import parse_control

                parsed = parse_control(str(record.get("text") or ""))
                if parsed is None:
                    continue
                self._bump_arbitration("deferral_failover")
                self._run_control_command(message, parsed)
                _log.info(
                    "deferred /%s in %s failed over — the bot "
                    "never answered [dupfix6 shared=%s "
                    "key_reliable=%s post_expiry=%s]",
                    record.get("kind"), record.get("chat_key"),
                    shared, key_ok, post_expiry)
            except Exception as exc:  # noqa: BLE001 - a sweep never dies
                record_failure(
                    "runtime.PartnerRuntime._sweep_peer_deferrals", exc)
        return due

    def _start_peer_deferral_sweeper(self) -> None:  # type: ignore[no-untyped-def]
        """One daemon thread per runtime, started lazily on the
        first deferral: the failover clock. Exits with the
        runtime's stop event — or, when the runtime has none
        (a partially-built rig), with a dedicated event, so the
        thread still starts: a missing stop event must never
        leave a deferred command with no failover clock (the
        message-cycle sweep below is the second clock)."""
        thread = getattr(self, "_peer_deferral_thread", None)
        if thread is not None and thread.is_alive():
            return
        stop = getattr(self, "_stopped", None)
        if stop is None:
            stop = getattr(self, "_peer_deferral_stop", None)
            if stop is None:
                import threading as _threading

                stop = self._peer_deferral_stop = _threading.Event()

        def _loop() -> None:
            while not stop.wait(1.0):
                try:
                    self._sweep_peer_deferrals()
                except Exception as exc:  # noqa: BLE001 - the loop never dies
                    record_failure(
                        "runtime.PartnerRuntime.peer_deferral_sweep", exc)

        thread = threading.Thread(
            target=_loop, name="peer-deferral-sweeper", daemon=True)
        self._peer_deferral_thread = thread
        thread.start()

    def _run_control_command(self, message, command) -> bool:  # type: ignore[no-untyped-def]
        """Run one parsed control command and send its reply
        (the dispatch the 2099 checkpoint used to inline — the
        failover sweep re-enters through this same path, so a
        deferred command is answered exactly like a live one).
        Returns True when the command was handled (reply sent, or
        an honest failure reply sent); False when the handler
        escalated (``_NeedsBrain``) — the caller falls through to
        the brain turn instead. Never raises."""
        self._bump("controls")
        # Feed the arena's interest profiler: what the owner runs
        # most shapes future topic picks. Never raises.
        try:
            from ..arena import activity as _arena_activity

            verb = message.text.strip().split()[0].lstrip("/").lower()
            _arena_activity.record(self.context.db, "command", verb)
        except Exception as e:
            record_failure("runtime.PartnerRuntime._process_inner:1318", e)
        # The kind is parsed HERE, in this scope: the
        # exception path below names it, and it used to read
        # a stale `command` left over from an earlier scope
        # (a NameError waiting inside the error handler).
        from ...social.chat.control import parse_control

        _cmd = parse_control(message.text)
        _kind = _cmd.kind if _cmd is not None else "command"
        try:
            reply = self.handle_control(message.text, message.chat.key,
                                        message=message)
        except _NeedsBrain as esc:
            # Escalation (command router, two paths): this command
            # needs the brain's judgment — the cheap path stands
            # down WITHOUT sending anything, and the caller falls
            # through to the brain turn. Never silent: the brain
            # turn answers.
            _log.info("control /%s escalates to the brain: %s",
                      _kind, esc.reason)
            return False
        except Exception as exc:  # noqa: BLE001
            _log.exception("control command failed: %s", exc)
            try:
                from ...core.error_doctor import diagnose as _diagnose
                _diag = _diagnose(exc, context={"command": f"/{_kind}"})
                _log.info("error diagnosis for /%s: %s",
                          _kind, _diag["summary"])
                _why = _diag["summary"]
            except Exception as e:
                record_failure("runtime.PartnerRuntime._process_inner:1331", e)
                _why = f"{type(exc).__name__}: {exc}"
            reply = (f"/{_kind} blew up on my end: {_why} — "
                     f"/help {_kind} shows the right usage")
            # DESTINATION VALIDATION (2026-12-06, owner error dumps
            # in other people's DMs): the blew-up reply carries the
            # exception type, message and diagnosis — system
            # internals. It may land ONLY in an owner chat (Saved
            # Messages / the owner's bot DM). In any other chat the
            # full error goes owner-only and the room gets a neutral
            # line with no internals.
            from ...social.chat.base import is_owner_chat

            if not is_owner_chat(message.chat,
                                 owner_chats=self._owner_chats):
                with contextlib.suppress(Exception):
                    self._send_owner_only_line(
                        reply, platform=message.chat.platform,
                        message=message)
                reply = (f"/{_kind} didn't go through — the details "
                         "are in your Saved Messages.")
        if reply:
            try:
                # Bare /start and /menu carry the bottom menu
                # keyboard on operator chats too (any platform).
                # Retired 2026-11-06 (menufix): the grid is
                # abolished — the inline menu is the action
                # surface; bare-menu replies clear any grid a
                # client still holds, once per chat.
                if message.text.strip() in ("/start", "/menu"):
                    self._clear_menu_grid_once(message)
                _okind, _ometa = self._control_output_kind(_cmd)
                self._send_control_reply(
                    message, reply, output_kind=_okind,
                    output_meta=_ometa, command_kind=_kind)
            except Exception as exc:  # noqa: BLE001
                _log.warning("control reply send failed: %s", exc)
        return True

    def _money_send_hook(self, message: ChatMessage) -> str | None:
        """Build-map #49: "send 5k to Mama" → staged transfer + guard.

        Returns a reply string when a money-send intent fired, else None.
        Never raises — failures return honest error strings.
        """
        from ...finance.send import parse_send_request, send_money
        req = parse_send_request(message.text)
        if req is None:
            return None
        _log.info("money-send intent: %s → %s", req["amount_kobo"], req["to"])
        # Explicit "send it anyway" after a warning → override the guard.
        override = "send it anyway" in message.text.lower()
        result = send_money(req["to"], req["amount_kobo"], context=self.context,
                            override_warning=override)
        if result.get("warning"):
            w = result["warning"]
            return (w["message"] + "\n\nReply 'send it anyway' to proceed, "
                    "or 'cancel' to drop it.")
        if result.get("needs") == "recipient":
            return result["ask"]
        if result.get("needs") == "biometric":
            return (result["prompt"] + " (confirm on your phone to complete)")
        if result.get("error"):
            return f"couldn't send: {result['error']}"
        return None

    def _snapshot_hook(self, message: ChatMessage) -> str | None:
        """Archive.ph (#27): "snapshot this page <url>" → her own
        receipt for the page as it rendered, with its hashes.

        Returns a reply string when a snapshot intent fired, else
        None. Runs before the flight track hook. Never raises.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        from ...browser.snapshot import (
            SnapshotStore,
            capture,
            format_snapshot_reply,
            parse_snapshot_request,
        )
        parsed = parse_snapshot_request(text)
        if parsed is None:
            return None
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            store = getattr(self, "_snapshots", None)
            if store is None:
                store = (SnapshotStore(str(home)) if home
                         else SnapshotStore())
                self._snapshots = store
            try:
                snap = capture(parsed["url"], store=store)
            except ValueError as exc:
                return f"couldn't snapshot that page: {exc}"
            return format_snapshot_reply(snap)
        except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
            record_failure("runtime.PartnerRuntime._snapshot_hook", exc)
            return "the snapshot failed — try the link again?"

    def _radio_hook(self, message: ChatMessage) -> str | None:
        """52-websites #29 Radio.Garden: "play a radio station from
        Tokyo", "jazz stations in New Orleans", "what's on in
        Accra?" → the radio organ.

        Returns a reply string when a radio intent fired, else None.
        Runs after the snapshot hook, before the flight track hook.
        Never raises. A play intent captures a bounded live sample
        and SENDS the audio file itself; the returned string is then
        the caption the caller sends — None when the audio plus its
        caption already went out as one media message.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        from ...music_sources.radio import (
            StationStore,
            capture_sample,
            default_store_path,
            format_radio_reply,
            parse_radio_request,
            search_stations,
        )
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            store = getattr(self, "_radio_stations", None)
            if store is None:
                store = (StationStore(default_store_path(str(home)))
                         if home else StationStore())
                self._radio_stations = store
            parsed = parse_radio_request(text, store.all())
            if parsed is None:
                return None
            if parsed["intent"] == "stations":
                found = search_stations(
                    store, place=parsed["place"] or None,
                    genre=parsed["genre"] or None, limit=20)
                return format_radio_reply(found, place=parsed["place"],
                                          genre=parsed["genre"])
            if parsed["station_id"]:
                station = store.get(parsed["station_id"])
                candidates = [station] if station is not None else []
            else:
                candidates = search_stations(
                    store, place=parsed["place"] or None,
                    genre=parsed["genre"] or None, limit=3)
            if not candidates:
                return format_radio_reply([], place=parsed["place"],
                                          genre=parsed["genre"])
            errors: list[str] = []
            from pathlib import Path as _RadioPath

            for station in candidates:
                sample = capture_sample(station, dest_dir=(
                    str(_RadioPath(home) / "radio_samples")
                    if home else None))
                if not sample.ok:
                    errors.append(f"{station.name}: {sample.error}")
                    continue
                caption = (
                    f"🔴 LIVE {station.name} — {station.city}, "
                    f"{station.country}\n"
                    f"{sample.seconds}s live sample — the full live "
                    f"stream is at {station.stream_url}")
                if self._send_audio_media(message, sample.path, caption):
                    return None
                return (f"{caption}\n(the sample is saved at "
                        f"{sample.path} — this chat could not take "
                        f"the audio file)")
            return ("📻 every station tried was down — "
                    + "; ".join(errors))
        except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
            record_failure("runtime.PartnerRuntime._radio_hook", exc)
            return "the radio lookup failed — try the place again?"

    def _focus_mix_player(self, chat_key: str) -> Any | None:
        """Play-path for a focus mix's first track, via the play spine.

        Returns a ``player(track)`` callable for
        :func:`start_focus_session_with_mix`, or None when this
        runtime has no play control (the mix is then planned and the
        session runs, and the reply says so honestly).
        """
        play_fn = getattr(self, "_control_play", None)
        if not callable(play_fn) or not chat_key:
            return None

        def _play(track: Any) -> dict[str, Any]:
            query = (str(getattr(track, "url", "") or "").strip()
                     or f"{track.title} — {track.artist}".strip(" —"))
            ack = play_fn("play " + query, chat_key=chat_key)
            return {"status": "queued", "detail": str(ack or "")}

        return _play

    def _focus_mix_hook(self, message: ChatMessage) -> str | None:
        """MusicForProgramming (#31): "put on a coding mix" /
        "focus music, darker" / "put on episode 79" → a focus session
        with a mix attached, first track playing via the play spine.

        The mix comes from the owner's library first (assembled from
        listening history, sequenced by the DJ engine); with no
        library to assemble from, the Music For Programming series
        itself is the fallback, named as such. Returns a reply string
        when a focus-mix intent fired, else None. Never raises.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        from ...music_sources.focus_mixes import (
            MOOD_TAGS,
            FocusMixStore,
            assemble_mix,
            find_mix,
            format_mix_reply,
            parse_focus_mix_request,
            refresh_from_series,
            start_focus_session_with_mix,
        )
        from ...tools.focus_mix import dj_planner, read_owner_taste

        parsed = parse_focus_mix_request(text)
        if parsed is None:
            return None
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            store = getattr(self, "_focus_mixes", None)
            if store is None:
                store = (FocusMixStore(str(home)) if home
                         else FocusMixStore())
                self._focus_mixes = store
            timer = self._focus_timer()
            chat_key = getattr(getattr(message, "chat", None), "key", "")
            maker = getattr(self, "_focus_mix_player", None)
            player = maker(chat_key) if callable(maker) else None
            if parsed["kind"] == "episode":
                number = int(parsed["episode"])
                mix = find_mix(store, f"episode {number}")
                if mix is None:
                    refreshed = refresh_from_series(store)
                    if refreshed.get("error"):
                        return ("couldn't pull the series to find "
                                f"episode {number}: {refreshed['error']}")
                    mix = find_mix(store, f"episode {number}")
                if mix is None:
                    total = 0
                    for candidate in store.list():
                        if candidate.id.startswith("mfp-"):
                            total += 1
                    return (f"episode {number} isn't in the Music For "
                            "Programming series I know "
                            f"({total} episodes) — try an episode "
                            "number the series actually has.")
            else:
                mood = parsed.get("mood")
                tags = dict(MOOD_TAGS[mood]) if mood in MOOD_TAGS else {}
                library = None
                db = getattr(self.context, "db", None)
                if db is not None:
                    try:
                        from ...media.library import MusicLibrary

                        library = MusicLibrary(self.context)
                    except Exception:  # noqa: BLE001 - no library, fallback
                        library = None
                try:
                    mix = assemble_mix(
                        store, library=library,
                        feedback_rows=read_owner_taste(), tags=tags,
                        planner=dj_planner)
                except ValueError:
                    refreshed = refresh_from_series(store)
                    if refreshed.get("error"):
                        return ("no tracks in your library to assemble "
                                "a mix from, and the series feed "
                                f"didn't answer: {refreshed['error']}")
                    series = [m for m in store.list()
                              if m.id.startswith("mfp-")]
                    if not series:
                        return ("no tracks in your library to assemble "
                                "a mix from, and the series came back "
                                "with no episodes.")
                    series.sort(key=lambda m: m.id)
                    mix = series[-1]
                    note = ("no library tracks to assemble from — "
                            "playing the latest Music For Programming "
                            "episode instead")
                    if not any(note in n for n in mix.notes):
                        mix.notes.append(note)
            result = start_focus_session_with_mix(
                timer, store, mix, player=player,
                label=mix.title if parsed["kind"] == "episode" else "")
            return format_mix_reply(mix, result["session"],
                                    result["play"])
        except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
            record_failure("runtime.PartnerRuntime._focus_mix_hook", exc)
            return "the focus mix failed — try it again?"

    def _price_watch_hook(self, message: ChatMessage) -> str | None:
        """CamelCamelCamel (#22): "watch this on Amazon, tell me
        under $50" → retail price watch; "price history of X" →
        the chart from her own journal.

        Returns a reply string when a price intent fired, else
        None. Runs before the flight track hook: a product
        "track the price ..." line would otherwise be eaten by it.
        Never raises.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        from ...commerce.price_history import (
            PriceHistoryStore,
            _db_path_for,
            parse_price_request,
        )
        parsed = parse_price_request(text)
        if parsed is None:
            return None
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            store = getattr(self, "_price_history", None)
            if store is None:
                store = PriceHistoryStore(
                    _db_path_for(str(home)) if home else "")
                self._price_history = store
            if parsed["kind"] == "history":
                return self._price_history_reply(store, parsed, message)
            product = (parsed.get("product_ref") or "").strip()
            if not product:
                return ("sure — which product? e.g. 'watch the "
                        "iPhone 15 on Amazon under $900'.")
            marketplace = parsed.get("marketplace") or ""
            if not marketplace:
                return ("which marketplace — Amazon, Jumia, Konga, "
                        "Jiji, Kara, SLOT, Temu, AliExpress, eBay or "
                        "Banggood?")
            try:
                watch = store.watch(
                    product, marketplace,
                    series=parsed.get("series") or "",
                    target_minor=int(parsed.get("target_minor") or 0),
                    currency=parsed.get("currency") or "")
            except ValueError as exc:
                return f"couldn't start the watch: {exc}"
            try:
                from ...tools.price_history import build_fetcher
                fetcher = build_fetcher()
            except Exception:  # noqa: BLE001 - watch stands without a live fetcher
                fetcher = None
            try:
                result = store.check(watch, fetcher)
            except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
                record_failure("runtime.PartnerRuntime._price_watch_hook",
                               exc)
                result = None
            msg = (f"👀 watching {watch.label} "
                   f"(id {watch.id}).")
            if watch.target_minor:
                from ...commerce.price_history import format_minor
                msg += (f" I'll tell you when it drops to "
                        f"{format_minor(watch.target_minor, watch.currency)}.")
            if result is not None:
                alert = result.get("alert")
                if alert is not None:
                    msg += "\n" + alert.text
                elif result.get("fetch_error"):
                    msg += f"\nfirst check: {result['fetch_error']}"
            return msg
        except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
            _log.exception("price watch hook failed: %s", exc)
            return None

    def _price_history_reply(self, store: Any, parsed: dict[str, Any],
                             message: ChatMessage) -> str | None:
        """Render + send the price-history chart for a watch."""
        product = (parsed.get("product_ref") or "").strip()
        if not product:
            return ("which product's history? e.g. 'price history "
                    "of the iPhone 15 on Amazon'.")
        found = store.find_by_product(
            product, parsed.get("marketplace") or "")
        if not found:
            return (f"no price watch for {product!r} yet — say "
                    f"'watch {product} on amazon under $50' to "
                    f"start one.")
        if len(found) > 1:
            lines = [f"a few watches match {product!r}:"]
            for w in found:
                lines.append(f"• {w.label} (id {w.id})")
            lines.append("say the full name or the marketplace to pick one.")
            return "\n".join(lines)
        watch = found[0]
        points = store.history(watch.id)
        if not points:
            return (f"watching {watch.label} but no price points "
                    f"yet — the first check is pending.")
        chart = store.chart_for(watch.id)
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            from ...commerce.price_history import format_history
            from ...tools.price_history import _chart_path
            chart_path = _chart_path(
                str(home) if home else None, watch.id, watch.product_ref)
            if chart is not None:
                from pathlib import Path as _Path
                _Path(chart_path).write_bytes(chart.png)
                # The media rides with a one-line caption; the full
                # summary comes back as the hook's text reply.
                self._send_chart_media(
                    message, chart_path, f"📈 {watch.label}")
            return format_history(watch, points, chart_path=chart_path
                                  if chart is not None else "")
        except Exception:  # noqa: BLE001 - a failed chart never kills the reply
            _log.debug("price history chart failed", exc_info=True)
            return format_history(watch, points)

    def _send_audio_media(self, message: ChatMessage, path: str,
                          caption: str) -> bool:
        """Send a live-radio sample (or any audio file) to the chat
        that asked. False → text only."""
        try:
            from pathlib import Path as _AudioPath

            from ...social.chat.base import MediaRef
            platform = str(message.chat.platform or "")
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(platform)
            fn = getattr(adapter, "send_media", None) \
                if adapter is not None else None
            if fn is None:
                return False
            mime = {".mp3": "audio/mpeg", ".aac": "audio/aac",
                    ".ogg": "audio/ogg", ".wav": "audio/wav",
                    ".flac": "audio/flac"}.get(
                        _AudioPath(path).suffix.lower(), "audio/mpeg")
            ref = MediaRef(path=str(path), kind="audio", mime=mime)
            result = fn(message.chat, ref, caption=caption)
            if isinstance(result, dict):
                return bool(result.get("ok"))
            return bool(getattr(result, "ok", False))
        except Exception:  # noqa: BLE001 - media failure is text-only
            _log.debug("radio audio send failed", exc_info=True)
            return False

    def _send_chart_media(self, message: ChatMessage, path: str,
                          caption: str) -> bool:
        """Send a chart PNG to the chat that asked. False → text only."""
        try:
            from ...social.chat.base import MediaRef
            platform = str(message.chat.platform or "")
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(platform)
            fn = getattr(adapter, "send_media", None) \
                if adapter is not None else None
            if fn is None:
                return False
            ref = MediaRef(path=str(path), kind="image",
                           mime="image/png")
            result = fn(message.chat, ref, caption=caption)
            if isinstance(result, dict):
                return bool(result.get("ok"))
            return bool(getattr(result, "ok", False))
        except Exception:  # noqa: BLE001 - media failure is text-only
            _log.debug("price chart send failed", exc_info=True)
            return False

    def _delete_guide_hook(self, message: ChatMessage) -> str | None:
        """AccountKiller (#28): "how do I delete my X account?" → the
        runbook; "close my X" → walk it with the owner; a bare "done"
        / "next" advances the walk in progress.

        Returns a reply string when a deletion intent fired, else
        None. Owner only, non-slash, never eats chat. Never raises.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        from ...accounts.deletion import (
            DeletionStore,
            parse_delete_request,
            render_guide,
            walk_advance,
            walk_current,
        )
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            store = (DeletionStore(str(home)) if home
                     else DeletionStore(""))
            parsed = parse_delete_request(text, store.known_names())
            if parsed is None:
                # A bare "done" / "next" advances the walk in progress.
                if text.lower() not in ("done", "next", "next step"):
                    return None
                guide = store.active_walk()
                if guide is None:
                    return None
                return walk_advance(store, guide)
            guide = store.get(parsed["service"])
            if guide is None:
                if not parsed.get("has_account_word"):
                    return None
                return (
                    f"I don't have a deletion guide for "
                    f"{parsed['service']} yet — deletion flows churn, "
                    "so I won't invent one. Tell me the service and "
                    "I'll look into adding it."
                )
            if parsed["kind"] == "walk":
                store.reset_walk(guide.service)
                return walk_current(store, guide)
            return render_guide(guide)
        except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
            record_failure("runtime.PartnerRuntime._delete_guide_hook", exc)
            return None

    def _union_catalog_hook(self, message: ChatMessage) -> str | None:
        """Anna's Archive (#33): "find me <title>, any format" /
        "find the book <title>" / "where can I read <title>" → the
        union catalogue, answering which sources hold it and which are
        alive right now.

        Returns a reply string when a catalogue intent fired, else
        None. Owner only, non-slash, never eats chat. Never raises.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        from ...books.union_catalog import (
            UnionCatalog,
            format_catalog_reply,
            parse_catalog_request,
        )
        parsed = parse_catalog_request(text)
        if parsed is None:
            return None
        try:
            settings = getattr(self.context, "settings", None)
            home = getattr(settings, "home", None) if settings else None
            library = None
            try:
                from ...books.library import Library

                library = Library(self.context)
            except Exception:  # noqa: BLE001 — a broken library leg degrades
                library = None
            catalog = UnionCatalog(
                str(home) if home else None, library=library)
            works = catalog.find(parsed["query"], live=True, limit=8)
            return format_catalog_reply(parsed["query"], works)
        except Exception as exc:  # noqa: BLE001 - the hook must never eat chat
            record_failure("runtime.PartnerRuntime._union_catalog_hook", exc)
            return None

    def _track_hook(self, message: ChatMessage) -> str | None:
        """Build-map #71: "track LOS LHR flights for me" → price watcher.

        Returns a reply string when a tracking intent fired, else None.
        Never raises.
        """
        import re
        text = (message.text or "").strip()
        low = text.lower()
        if not re.search(r"\btrack\b.*\b(flight|fare|price)", low):
            return None
        from ...travel.watchers import PriceWatcher, parse_watch_request
        parsed = parse_watch_request(text)
        if parsed is None or not parsed.get("departure_date"):
            return ("sure — which route and date? e.g. "
                    "'track LOS to LHR on 2026-12-01 under 400k'.")
        try:
            watcher = getattr(self, "_price_watcher", None)
            if watcher is None:
                watcher = PriceWatcher()
                self._price_watcher = watcher
            w = watcher.watch(
                parsed["origin"], parsed["destination"],
                parsed["departure_date"],
                target_kobo=parsed["target_kobo"])
        except ValueError as exc:
            return f"couldn't start the watch: {exc}"
        try:
            alert = watcher.check(w)
        except Exception as e:
            record_failure("runtime.PartnerRuntime._track_hook", e)
            alert = None
        msg = f"👀 watching {w.route} on {w.departure_date} (id {w.id})."
        if alert is not None:
            msg += "\n" + alert.text
        return msg

    def _trip_hook(self, message: ChatMessage) -> str | None:
        """Build-map #72: forwarded booking confirmation → auto itinerary.

        Returns a reply string when confirmation-like text was ingested,
        else None. Never raises.
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        try:
            from ...travel.itinerary import (
                ItineraryBuilder,
                added_message,
                confirmation_hook,
            )
        except Exception as e:
            record_failure("runtime.PartnerRuntime._trip_hook", e)
            return None
        if not confirmation_hook(text):
            return None
        try:
            builder = getattr(self, "_trip_builder", None)
            if builder is None:
                builder = ItineraryBuilder()
                self._trip_builder = builder
            trip = builder.ingest_email(text)
        except Exception:  # noqa: BLE001
            _log.exception("trip hook ingest failed")
            return None
        if trip.is_empty():
            return None
        return added_message(trip) + f"\n(trip id: {trip.id})"

    def _film_surface_hook(self, message: ChatMessage) -> str | None:
        """Artist studio / film editor / motion compositor, in plain
        words: "show me the film project <name>" / "render the film
        <name>" / "show the motion composition <name>" / "show the
        artist scene <name>" / "compose the scene <name>" / "list my
        film projects" — routed to the matching /filmcraft, /effect
        or /artist verb.

        Returns a reply string when one of the three parsers matched
        a KNOWN project/composition/scene, else None. Owner only,
        non-slash, never eats chat. Never raises. The match is
        deliberately narrow — a known name, or the list/effects
        phrasing — so ordinary conversation never lands here; the
        brain owns everything else. (An earlier revision put these
        parsers inside _handle_control_inner, where they could never
        fire: plain text never reaches the control dispatch — the
        brain owns it — so the hooks live here, where NL flows.)
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        if message is not None and not self._is_operator(message):
            return None
        try:
            from ...tools.artist import parse_artist_request
            from ...tools.filmcraft import parse_effect_request, parse_filmcraft_request
            settings = getattr(self.context, "settings", None)
            try:
                from ...media.film.store import FilmStore, film_path

                film_parsed = parse_filmcraft_request(
                    text, FilmStore(film_path(settings)).list_names())
            except Exception:  # noqa: BLE001 — no store, no hook
                film_parsed = None
            if film_parsed is not None:
                verb, ref = film_parsed
                return self._control_filmcraft(
                    f"{verb} {ref}".strip(), message)
            try:
                from ...media.effects.store import CompositionStore, effects_path

                effect_parsed = parse_effect_request(
                    text, CompositionStore(
                        effects_path(settings)).list_names())
            except Exception:  # noqa: BLE001 — no store, no hook
                effect_parsed = None
            if effect_parsed is not None:
                verb, ref = effect_parsed
                return self._control_effect(
                    f"{verb} {ref}".strip(), message)
            try:
                from ...media.artist.store import ArtistStore, artist_path

                known = [(row.get("id", ""), row.get("title") or "")
                         for row in ArtistStore(
                             artist_path(settings)).list()]
                artist_parsed = parse_artist_request(text, known)
            except Exception:  # noqa: BLE001 — no store, no hook
                artist_parsed = None
            if artist_parsed is not None:
                verb, ref = artist_parsed
                return self._control_artist(
                    f"{verb} {ref}".strip(), message)
        except Exception as exc:  # noqa: BLE001 - never eat chat
            record_failure("runtime.PartnerRuntime._film_surface_hook", exc)
            return None
        return None

    def _photo_surface_hook(self, message: ChatMessage) -> str | None:
        """Studio photo editor, in plain words: "open this photo
        <path.psd>" / "edit this photo <name>" / "show this photo
        <name>" — routed to the matching /photo verb.

        Returns a reply string when the text names a ``.psd`` path
        or an already-open document, else None. Owner only,
        non-slash, never eats chat. (An earlier revision put this
        parser inside _handle_control_inner, where it could never
        fire: plain text never reaches the control dispatch — and
        it intercepted slash "/photo edit <id> <op> ..." first,
        truncating it to "edit <id>" before the dispatch ever saw
        the op. The hook lives here, where NL flows, and slash
        text goes through the slash dispatch untouched.)
        """
        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return None
        if message is not None and not self._is_operator(message):
            return None
        try:
            from ...media.photo_editor.store import PhotoStore
            from ...tools.photo_editor import parse_photo_request

            _home = getattr(
                getattr(self.context, "settings", None), "home", None)
            _store = PhotoStore(
                home=str(_home) if _home else None)
            _known = [(row.get("id", ""),
                       row.get("title") or "")
                      for row in _store.list_docs()]
            _parsed = parse_photo_request(text, _known)
        except Exception:  # noqa: BLE001 — no store, no hook
            return None
        if _parsed is None:
            return None
        _verb, _ref = _parsed
        return self._control_photo(f"{_verb} {_ref}", message)

    def _music_full_hook(self, message: ChatMessage) -> str | None:
        """Build-map #58: "make me a song about X" → full vocal pipeline.

        Returns a reply string when a full-song intent fired, else None.
        Never raises — failures return honest error strings.
        """
        from ...media.music import STYLES
        from ...media.vocals import RVCVoiceRegistry, make_full_song, parse_full_request
        req = parse_full_request(message.text, STYLES)
        if req is None:
            return None
        _log.info("music-full intent: %s [%s]", req["topic"], req["style"])
        registry = RVCVoiceRegistry()
        default = registry.default()
        # No RVC voice? No problem — make_full_song falls back to TTS
        # vocals automatically (the phone path). Never dead-end.
        voice_id = default.voice_id if default is not None else ""
        try:
            res = make_full_song(req["topic"], style=req["style"],
                                 voice_id=voice_id,
                                 audience="private", context=self.context)
        except Exception as exc:  # noqa: BLE001 - both model errors
            return f"🎵 couldn't make the full song:\n{exc}"
        vlabel = voice_id or "tts vocals"
        text = (f"🎵 “{res.title}” — full song [{vlabel}]\n"
                f"{res.note}")
        if res.master_path:
            vocal_txt = "AI vocals" if res.vocal_path else "instrumental"
            try:
                self.gateway.send_file(
                    message.chat.platform,
                    f"{message.chat.platform}:{message.chat.chat_id}",
                    res.master_path,
                    caption=f"🎵 {res.title} — AI instrumental + {vocal_txt}", kind="audio")
                text += "\nsent the master to this chat."
            except Exception as e:
                record_failure("runtime.PartnerRuntime._music_full_hook", e)
                text += f"\nmaster: {res.master_path}"
        return text

    def _explicit_post_override(self, message: ChatMessage) -> str | None:
        """Build-map #43: the owner's explicit post instruction = execute.

        Returns a reply string when explicit-post intent fired (the post or
        schedule already happened), else None so the message falls through
        to the normal pipeline. Never raises — failures return an honest
        error string, never silence.
        """
        from ...social.drafts import (
            DraftQueue,
            detect_explicit_post,
            execute_post,
            media_notes,
            schedule_post,
        )
        intent = detect_explicit_post(message.text)
        if intent is None:
            return None
        _log.info("explicit-post override fired (%r) in %s",
                  intent.get("matched"), message.chat.key)
        try:
            queue = DraftQueue()
        except Exception as exc:  # noqa: BLE001
            return f"couldn't open the draft queue: {exc}"
        try:
            from ...social import SocialManager
            manager = SocialManager(self.context).register_builtins()
        except Exception as exc:  # noqa: BLE001
            return f"can't post — no publisher wired: {exc}"
        # Prefer the owner's pending draft; otherwise the message text
        # after the command is the content ("post this: <text>").
        pending = [d for d in queue.pending()
                   if d.status in ("pending_review", "approved", "draft")]
        draft = pending[0] if pending else None
        if draft is not None:
            content, platforms, draft_id = (
                draft.content, draft.platforms or None, draft.id)
        else:
            content = re.sub(r"(?i)^(post|publish|send|reply)\b[^:]*:?\s*",
                             "", message.text.strip()).strip()
            if not content or detect_explicit_post(content) is not None:
                return ("what should I post? Send the text first, then say"
                        " 'post this'.")
            platforms, draft_id = None, None
        try:
            if intent["action"] == "schedule" and intent.get("at"):
                if draft is None:
                    new_draft = queue.create_draft(content, list(platforms or []))
                    queue.propose(new_draft.id)
                    draft_id = new_draft.id
                scheduler = getattr(self, "_scheduler", None) or \
                    self.context.extras.get("scheduler")
                if scheduler is None:
                    return "can't schedule — the scheduler isn't running."
                schedule_post(scheduler, queue, draft_id, intent["at"],
                              platforms=platforms)
                when = datetime.fromtimestamp(intent["at"]).strftime(
                    "%I:%M %p, %b %d")
                return f"scheduled for {when} — it'll go out on its own."
            outcome = execute_post(manager, content, platforms=platforms,
                                   draft_id=draft_id, queue=queue)
            posted = len(getattr(outcome, "posted", []) or [])
            failed = len(getattr(outcome, "failed", []) or [])
            note = media_notes(outcome)
            suffix = f"\n{note}" if note else ""
            if posted and not failed:
                return f"posted to {posted} platform(s).{suffix}"
            if posted:
                return (f"posted to {posted}, {failed} failed: "
                        f"{getattr(outcome, 'error', '')[:120]}{suffix}")
            return (f"post failed: "
                    f"{getattr(outcome, 'error', 'unknown error')[:160]}")
        except Exception as exc:  # noqa: BLE001
            return f"post failed: {exc}"
        finally:
            queue.close()

    def _progression_gate(self, kind: str, message: Any) -> str | None:
        """Locked-command reply when a player lacks a progression unlock.

        Returns the reply text to send instead of dispatching, or None when
        the command is open / unlocked / the sender is the owner. Never
        raises — on any failure the command dispatches normally (fail-open
        for the gate itself; the unlock check inside is fail-closed).
        """
        try:
            from ...games.unlocks import command_unlock_required, locked_reply

            required = command_unlock_required(kind)
            if required is None:
                return None
            if message is not None and self._is_operator(message):
                return None  # owner bypass: progression never gates the owner
            player = None
            try:
                player = self._game_player(message)
            except Exception as e:
                record_failure("runtime.PartnerRuntime._progression_gate", e)
                player = None
            if player is None:
                # No resolvable player (e.g. console call without a sender):
                # treat as locked only when a sender exists, else let the
                # command's own handler complain about the missing player.
                if message is None or not getattr(message, "sender", None):
                    return None
                player_key = "unknown"
            else:
                player_key = player.key
            db = getattr(self.context, "db", None)
            return locked_reply(kind, db, player_key)
        except Exception as e:
            record_failure("runtime.PartnerRuntime._progression_gate:3112", e)
            return None

    def _build_adapter(self, name: str) -> Any:
        """Factory for hot starts. Returns the adapter, None for an unknown
        or disabled platform, and raises with a readable message when a
        platform is enabled but unavailable (missing dependency/credentials) —
        the gateway reports that message to the owner."""
        from ...social.chat import build_adapter

        adapter = build_adapter(self.settings, name)
        try:
            self._wire_custom_emoji_weaving(adapter)
        except Exception as exc:  # noqa: BLE001 - never blocks a start
            record_failure("runtime.PartnerRuntime.weave_wire", exc)
        return adapter

    def _confirm_gate(self, kind: str, tail: str, chat_key: str,
                      message: Any = None,
                      ) -> tuple[Any, bool, str]:
        """Confirm-flow gate for CONFIRMABLE commands.

        Returns ``(reply, proceed, effective_tail)``: ``proceed`` False
        means handle_control should return ``reply`` (confirm prompt, or
        cancel/expired/nothing-to-confirm message); True means dispatch
        with ``effective_tail`` (the ORIGINAL tail stored when the
        request was first made — so ``/forget abc`` + ``/forget confirm``
        forgets ``abc``). Pending confirmations are keyed by chat_key,
        expire after CONFIRM_TTL_S, and are single-use. The prompt
        DECLARES its Confirm / Cancel buttons (presentation
        architecture — an ActionableMessage, no longer derived from
        the ``⚠️ confirm: /<kind>`` text by the adapter); typed
        ``/<kind> confirm`` / ``/<kind> cancel`` resolve identically.
        The prompt also carries a visible countdown rendered from
        the stored ``expires_at`` (design absorption #4 — see
        :mod:`...social.chat.confirm_live`): the send channel
        registers the sent prompt with the countdown ticker, which
        edits the countdown down as the window burns and settles
        the message (expired / confirmed / cancelled, buttons
        removed) when the pending resolves or the window closes.
        """
        import time as _time

        from ...social.chat.control import CONFIRM_TTL_S

        pending: dict = getattr(self, "_pending_confirms", None)
        if pending is None:
            pending = self._pending_confirms = {}
        # Privacy without refusal: a confirmable personal command
        # asked in a group has its prompt delivered privately
        # (ephemeral/DM), so the pending must ALSO answer to the
        # owner's DM key on that platform — the Confirm tap lands
        # there, not in the room. Both keys hold the same token;
        # resolving pops both (single-use preserved).
        keys = [chat_key]
        chat = getattr(message, "chat", None)
        sender = str(getattr(message, "sender_id", "") or "")
        platform = str(getattr(chat, "platform", "") or "")
        if (message is not None and sender and platform
                and str(getattr(getattr(chat, "kind", None),
                                "value", getattr(chat, "kind", ""))
                        ).lower() in ("group", "channel")):
            dm_key = f"{platform}:{sender}"
            if dm_key != chat_key:
                keys.append(dm_key)
        verb = (tail or "").strip().lower()
        if verb == "confirm":
            # Peek, don't pop: a confirm for the WRONG kind must neither
            # authorize anything nor destroy the pending request (a
            # mismatched "/quit confirm" after "/forget abc" used to eat
            # the forget confirmation). Only a kind-matching confirm
            # consumes the token — single-use, exact-bound (§5.3).
            stored = next((pending[k] for k in keys
                           if k in pending), None)
            if stored is None or stored[0] != kind:
                return (f"nothing to confirm — send /{kind} … first, "
                        f"then /{kind} confirm within 5 minutes.", False, "")
            _, original_tail, expires_at = stored
            if expires_at < _time.time():
                for k in keys:
                    pending.pop(k, None)
                self._mark_confirm_live(chat_key, kind, expires_at,
                                        "expired")
                return (f"that confirmation expired — send /{kind} … again "
                        f"if you still want it.", False, "")
            for k in keys:
                pending.pop(k, None)
            self._mark_confirm_live(chat_key, kind, expires_at,
                                    "confirmed")
            return (None, True, original_tail)
        if verb == "cancel":
            stored = next((pending[k] for k in keys
                           if k in pending), None)
            if stored is None or stored[0] != kind:
                return (f"nothing to cancel — no pending /{kind}.",
                        False, "")
            for k in keys:
                pending.pop(k, None)
            self._mark_confirm_live(chat_key, kind, stored[2],
                                    "cancelled")
            return (f"cancelled — /{kind} did not run.", False, "")
        # Fresh request: /quit takes no arguments, so a non-verb tail is
        # a usage error, not a confirmable request.
        if kind == "quit" and tail.strip():
            return ("usage: /quit — no arguments (confirm with "
                    "/quit confirm).", False, "")
        now = _time.time()
        expires_at = now + CONFIRM_TTL_S
        for k in keys:
            pending[k] = (kind, tail, expires_at)
        if kind == "quit":
            what = "shut Devon down"
        else:
            what = f"forget {tail.strip()!r}"
        from ...social.chat.confirm_live import prompt_text
        from ...social.chat.tgbot_buttons import actionable

        # The prompt carries the countdown from birth (design
        # absorption #4): the visible window is rendered from the
        # SAME expires_at stored above — the gate's real expiry,
        # never a second timer. The send channel registers the
        # sent message with the countdown ticker, which edits this
        # line down as the window burns (confirm_live).
        return (
            actionable(
                prompt_text(kind, what, expires_at, now),
                [[("❌ Cancel", f"{kind} cancel"),
                  ("✅ Confirm", f"{kind} confirm")]]),
            False, "")

    # ── confirm countdown (design absorption #4) ─────────────────
    #
    # The live half of social/chat/confirm_live: when the send
    # channel delivers a confirm prompt, it registers the sent
    # message here; a daemon ticker re-renders the prompt's
    # countdown line from the pending's REAL expires_at as the
    # window burns, and settles the message — expired (the action
    # did NOT run), confirmed, or cancelled, keyboard removed —
    # when the pending resolves or the window closes. Everything
    # degrades silently: a surface that cannot edit text never
    # registers, a refused edit drops the registration, and the
    # typed /<kind> confirm path is untouched throughout — the
    # countdown is presentation, never a second enforcement.

    def _confirm_live_map(self) -> dict:  # type: ignore[no-untyped-def]
        live = getattr(self, "_confirm_live", None)
        if live is None:
            live = self._confirm_live = {}
        return live

    def _mark_confirm_live(self, chat_key: str, kind: str,
                           expires_at: float, resolved: str) -> None:
        """Record how a pending resolved (called by the gate at
        the moment it consumes/expires the pending) so the ticker
        settles the prompt message with the true outcome."""
        entry = self._confirm_live_map().get(chat_key)
        if entry is not None and entry.get("kind") == kind \
                and entry.get("expires_at") == expires_at:
            entry["resolved"] = resolved

    def _register_confirm_live(self, message, result, text,  # type: ignore[no-untyped-def]
                               buttons) -> None:
        """Register a just-sent confirm prompt for countdown
        edits. Called by the send channel after a successful
        send; registers only when the sent text IS the prompt of
        the pending staged for this chat and the surface can
        edit text. Never raises."""
        try:
            from ...social.chat.confirm_live import is_confirm_prompt
            from ...social.chat.platform_limits import for_platform

            chat = getattr(message, "chat", None)
            chat_key = str(getattr(chat, "key", "") or "")
            if not chat_key or result is None \
                    or not getattr(result, "ok", False):
                return
            message_id = str(getattr(result, "message_id", "") or "")
            if not message_id:
                return
            pending = getattr(self, "_pending_confirms", None) or {}
            stored = pending.get(chat_key)
            if not stored:
                return
            kind, _tail, expires_at = stored
            if not is_confirm_prompt(text, kind):
                return
            limits = for_platform(getattr(chat, "platform", ""))
            if limits is None or not limits.supports_text_edit:
                return
            import time as _time

            if expires_at <= _time.time():
                return
            self._confirm_live_map()[chat_key] = {
                "kind": kind,
                "expires_at": expires_at,
                "chat": chat,
                "message_id": message_id,
                "text": str(text),
                "buttons": buttons,
                "resolved": "",
            }
            self._ensure_confirm_ticker()
        except Exception as e:  # noqa: BLE001 - countdown is best-effort
            record_failure(
                "runtime.PartnerRuntime._register_confirm_live", e)

    def _ensure_confirm_ticker(self) -> None:
        """Start the countdown daemon thread (once per runtime)."""
        if getattr(self, "_confirm_ticker_on", False):
            return
        self._confirm_ticker_on = True
        import threading
        import time as _time

        from ...social.chat.confirm_live import DEFAULT_TICK_S

        def _loop() -> None:
            while True:
                _time.sleep(DEFAULT_TICK_S)
                try:
                    self._confirm_live_tick()
                except Exception as e:  # noqa: BLE001 - never dies
                    record_failure(
                        "runtime.PartnerRuntime._confirm_ticker", e)

        threading.Thread(target=_loop, name="confirm-countdown",
                         daemon=True).start()

    def _edit_confirm_live(self, entry: dict, text: str,  # type: ignore[no-untyped-def]
                           buttons) -> bool:
        """One countdown/settled edit through the surface's own
        edit verb. True only when the edit landed. Prefers the
        adapter's queued verb when it exposes one (gapfix151
        follow-up): the countdown thread used to block here on
        the synchronous edit, so the tick cadence was tick_s +
        the edit round-trip — the same 1s, 5s, 9s lapse. An
        accepted queue submit counts as landed: the queue owns
        delivery from there, and the tick advances its stored
        text; the entry's expiry still bounds a dead message."""
        try:
            chat = entry["chat"]
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(getattr(chat, "platform", ""))
            if adapter is None:
                return False
            queue_live_edit = getattr(adapter, "queue_live_edit", None)
            if callable(queue_live_edit):
                return bool(queue_live_edit(
                    chat, entry["message_id"], text))
            from ...social.chat.live_session import edit_session_message

            return bool(edit_session_message(
                adapter, chat, entry["message_id"], text,
                buttons=buttons))
        except Exception as e:  # noqa: BLE001 - degrade to no countdown
            record_failure(
                "runtime.PartnerRuntime._edit_confirm_live", e)
            return False

    def _confirm_live_tick(self, now: float | None = None) -> None:
        """One pass over the registered live prompts: burn the
        countdown down, settle resolved prompts, expire closed
        windows (popping the pending exactly as the gate's own
        late-confirm path would). Driven by the ticker thread in
        production and directly by tests."""
        import time as _time

        from ...social.chat import confirm_live as _cl

        if now is None:
            now = _time.time()
        live = self._confirm_live_map()
        pending: dict = getattr(self, "_pending_confirms", None) or {}
        for chat_key, entry in list(live.items()):
            try:
                kind = entry["kind"]
                expires_at = entry["expires_at"]
                resolved = entry.get("resolved") or ""
                stored = pending.get(chat_key)
                live_pending = stored is not None \
                    and stored[0] == kind and stored[2] == expires_at
                if not resolved and not live_pending:
                    # Superseded by a newer staged prompt, or the
                    # pending vanished without a gate mark: this
                    # message is not the live window anymore. Drop
                    # it silently — never invent an outcome for it.
                    live.pop(chat_key, None)
                    continue
                if resolved:
                    text = (_cl.expired_text(kind)
                            if resolved == "expired"
                            else _cl.settled_text(kind, resolved))
                    self._edit_confirm_live(entry, text, [])
                    live.pop(chat_key, None)
                    continue
                if now >= expires_at:
                    # The window closed unused: the pending dies
                    # here exactly as it would at a late confirm,
                    # and the prompt settles in the open — the
                    # action did NOT run.
                    pending.pop(chat_key, None)
                    self._edit_confirm_live(
                        entry, _cl.expired_text(kind), [])
                    live.pop(chat_key, None)
                    continue
                new_text = _cl.with_countdown(
                    entry["text"], kind, expires_at, now)
                if new_text != entry["text"]:
                    if self._edit_confirm_live(
                            entry, new_text, entry.get("buttons")):
                        entry["text"] = new_text
                    else:
                        # The surface refused the edit (window,
                        # reach): stop tracking rather than edit
                        # at a dead message forever.
                        live.pop(chat_key, None)
            except Exception as e:  # noqa: BLE001 - one bad entry
                record_failure(
                    "runtime.PartnerRuntime._confirm_live_tick", e)
                live.pop(chat_key, None)

    def _run_command_stack(self, segments: list[str], chat_key: str,
                           message: Any = None) -> str:
        """Run a validated command stack in order; one combined reply.

        Pre-validation runs FIRST: every step's kind is checked for
        stackability, the caller's per-command grant, the SMS surface
        and the progression lock — before anything runs. A single bad
        step rejects the whole stack with an explicit message and
        nothing runs, so an outsider can never smuggle an owner-only
        command behind a public one.

        Steps then run in order via :meth:`handle_control` with
        ``_no_stack=True`` (a ``{prev}`` expansion carries the previous
        step's output, newlines included — it must be one command's
        argument, never fresh commands). A step that raises, is denied,
        or asks for confirmation stops the stack: the failure is
        reported with its step header and the remaining steps are named
        as not run. Commands return prose, not exit codes, so a step
        that ran and reported its own problem in its reply is shown
        verbatim under its header and the stack continues — nothing is
        ever silent, because every step's output is in the reply.
        """
        from ...social.chat.control import (
            NON_STACKABLE_COMMANDS,
            STACK_DENIAL_REPLY,
            caller_may_run,
            expand_prev_placeholders,
            parse_control,
        )
        from ...social.chat.sms import SMS_BLOCKED_REPLY, sms_allows

        is_owner = True if message is None else self._is_operator(message)
        platform = (chat_key or "").partition(":")[0].strip().lower()
        parsed = []
        for i, seg in enumerate(segments):
            cmd = parse_control(seg)
            if cmd is None or cmd.kind == "error":
                return (f"stack stopped before it started — step {i + 1} "
                        "did not parse as a command. Nothing ran.")
            if cmd.kind in NON_STACKABLE_COMMANDS:
                return (f"stack stopped before it started — step {i + 1} "
                        f"/{cmd.kind} can't be stacked (games, confirmations "
                        "and lifecycle commands go one per message). "
                        "Nothing ran — send it on its own.")
            if not caller_may_run(cmd.kind, is_owner, cmd.tail):
                return (f"stack stopped before it started — step {i + 1} "
                        f"/{cmd.kind} is owner-only, and you're not the "
                        "owner. Nothing ran.")
            if platform == "sms" and not sms_allows(cmd.kind):
                return (SMS_BLOCKED_REPLY + " — stack stopped before it "
                        "started. Nothing ran.")
            locked = self._progression_gate(cmd.kind, message)
            if locked is not None:
                return (locked + "\n— stack stopped before it started. "
                        "Nothing ran.")
            parsed.append(cmd)

        total = len(segments)
        outputs: list[str] = []
        parts: list[str] = []
        for i, (seg, cmd) in enumerate(zip(segments, parsed)):
            expanded = expand_prev_placeholders(seg, outputs)
            try:
                reply = self._handle_control_inner(
                    expanded, chat_key, message=message, _no_stack=True)
                # A stacked reply is composite TEXT — a step that
                # returned an ActionableMessage contributes its text;
                # its buttons belong to its own send, not the stack.
                if hasattr(reply, "text"):
                    reply = str(reply.text)
            except Exception as exc:  # noqa: BLE001 - one bad step stops the stack, loudly
                parts.append(
                    f"── {i + 1}/{total} /{cmd.kind} ──\n"
                    f"⛔ failed: {type(exc).__name__}: {exc}")
                if i + 1 < total:
                    parts.append(
                        f"— stack stopped at step {i + 1}/{total}; "
                        f"steps {i + 2}–{total} did not run —")
                return "\n".join(parts)
            if reply == STACK_DENIAL_REPLY:
                parts.append(
                    f"── {i + 1}/{total} /{cmd.kind} ──\n"
                    "⛔ denied — that one's just for the owner.")
                if i + 1 < total:
                    parts.append(
                        f"— stack stopped at step {i + 1}/{total}; "
                        f"steps {i + 2}–{total} did not run —")
                return "\n".join(parts)
            if isinstance(reply, str) and reply.startswith("⚠️ confirm:"):
                # A bespoke confirm prompt inside a step (e.g. a
                # multi-step subcommand): never auto-answer it, and do
                # not echo the prompt line — the adapter turns it into
                # Confirm/Cancel buttons for a confirmation that was
                # never armed.
                parts.append(
                    f"── {i + 1}/{total} /{cmd.kind} ──\n"
                    "⛔ needs confirmation — send it on its own, then "
                    "answer its confirm prompt.")
                if i + 1 < total:
                    parts.append(
                        f"— stack stopped at step {i + 1}/{total}; "
                        f"steps {i + 2}–{total} did not run —")
                return "\n".join(parts)
            outputs.append(reply or "")
            parts.append(
                f"── {i + 1}/{total} /{cmd.kind} ──\n"
                f"{reply if reply else '(no output)'}")
        return "\n".join(parts)

    def _menu_session_reply(self, message, chat_key, command):  # type: ignore[no-untyped-def]
        """The live menu render for /menu, /list, /commands and bare
        /help — or None when this surface keeps the catalog text path.

        The session render applies only where the one-live-message
        law can hold: a real inbound message, a DM or a group (the
        2026-11-07 paging law moved groups onto the session too —
        the catalog pages inside the one live message there as
        well), and a platform whose limits support buttons AND
        text edit. WhatsApp takes the session render too since
        the buttons completion (2026-11-08): its catalog was
        authored per-platform all along (menu_session_render
        renders the whatsapp section tree), its keyboards ride
        the bridges' interactive form (3 native + text-line
        overflow), and its edits now carry keyboards — the
        text-only whatsapp_menu() frame remains the fallback for
        buttonless contexts below. Buttonless surfaces and
        internal (message=None) calls keep the text path. An
        unknown topic also falls back — the catalog's "no group"
        reply stays the answer. Channels never reach dispatch at
        all.
        """
        if message is None:
            return None
        platform = (chat_key or "").partition(":")[0].strip().lower()
        chat = getattr(message, "chat", None)
        if chat is None or getattr(chat, "kind", None) not in (
                ChatKind.DM, ChatKind.GROUP):
            return None
        from ...social.chat.control import menu_session_render
        from ...social.chat.platform_limits import for_platform
        limits = for_platform(platform)
        if limits is None or not (limits.supports_buttons
                                  and limits.supports_text_edit):
            return None
        tail = str(command.tail or "").split()
        topic = (command.arg or "").strip()
        page = 1
        if len(tail) > 1 and tail[1].isdigit():
            page = max(1, int(tail[1]))
        meta = getattr(message, "meta", None) or {}
        tapped = bool(meta.get("tapped_message_id"))
        public_only = self._audience_public_only(message, chat_key)
        if topic.lower() in ("home", "index"):
            return menu_session_render(
                platform=platform, public_only=public_only,
                home=True, continuation=True,
                media=self._menu_head_media(platform))
        if not topic:
            if tapped and command.kind in ("list", "commands"):
                # The category menu's "All commands" tap: start the
                # linear page walk at the first section, editing the
                # menu message — never a fresh catalog wall.
                return menu_session_render(
                    platform=platform, public_only=public_only)
            return menu_session_render(
                platform=platform, public_only=public_only,
                home=True, continuation=tapped,
                media=self._menu_head_media(platform))
        return menu_session_render(
            topic, page, platform=platform, public_only=public_only,
            continuation=True)

    def _menu_head_media(self, platform: str):  # type: ignore[no-untyped-def]
        """The menu home's picture head (owner, 2026-11-07:
        "no pic no vid" — the working menu was media-dead):
        her banner, from her media library (rendered by her
        own studio the first time, then shelved).  The Telegram
        surfaces take it natively; WhatsApp takes it since the
        buttons completion (2026-11-08) — its media sends carry
        the keyboard under the adapter's form policy (on the
        media's interactive header when the whole keyboard fits
        the native set, else as a follow-up list message), so
        photo + caption + buttons is a real form there too. The MTProto
        menu keeps the text head (capability-checked, never
        faked).  None on any failure: the menu never breaks for
        its picture."""
        if platform not in ("telegram-bot", "telegram-personal",
                            "whatsapp"):
            return None
        try:
            item = self._expression_service().menu_banner_item()
        except Exception as exc:  # noqa: BLE001 - menu survives it
            record_failure(
                "runtime.PartnerRuntime._menu_head_media", exc)
            return None
        if not item or not item.get("path"):
            return None
        return {"path": str(item["path"]), "kind": "image"}

    def _clear_menu_grid_once(self, message) -> None:
        """Retire the persistent catalog reply keyboard in this chat.

        The grid attached on every bare /start|/menu reply until the
        2026-11-06 menufix; a persistent keyboard survives in the
        client until a remove lands, so the first bare-menu reply in
        each Telegram chat carries one short carrier message with
        the remove verb (an empty reply_keyboard), KV-flagged so it
        happens exactly once per chat, ever. Best-effort: a failed
        send leaves the flag unset and the next menu retries; a
        failure here never breaks the menu reply itself.
        """
        try:
            chat = getattr(message, "chat", None)
            if chat is None:
                return
            platform = str(getattr(chat, "platform", "") or "")
            if platform not in ("telegram", "telegram-bot",
                                "telegram-personal"):
                return
            kv = KVStore(self.context.db)
            flag = f"menu.grid_cleared:{chat.key}"
            if kv.get(flag, default=False):
                return
            result = self.gateway.send(
                platform, chat,
                "⌨️ the bottom command grid is retired — "
                "the menu carries the buttons now.",
                reply_keyboard=[])
            if result is not None and getattr(result, "ok", False):
                kv.set(flag, True)
        except Exception as exc:  # noqa: BLE001 - cosmetic cleanup
            record_failure(
                "runtime.PartnerRuntime._clear_menu_grid_once", exc)

    def _record_command_answer(self, message) -> None:  # type: ignore[no-untyped-def]
        """Record the proof this surface ANSWERED the command in
        ``message`` (cmdsilence): the failover sweep stands down
        on a proven answer, never on a bare claim. Unconditional
        — the caller already sent the reply. Never raises:
        answer bookkeeping must not eat a reply."""
        try:
            from .command_claims import command_claim_key

            platform = str(getattr(message.chat, "platform", "") or "")
            key = command_claim_key(
                message, self._surface_account_id(platform))
            if not key:
                return
            self._command_claims().record_answer(
                key, self._claim_surface(platform),
                build_stamp=self._claim_build_stamp())
        except Exception as exc:  # noqa: BLE001 - bookkeeping never eats a reply
            record_failure(
                "runtime.PartnerRuntime._record_command_answer", exc)

    def _note_control_answer(self, message, result) -> None:  # type: ignore[no-untyped-def]
        """Record the proof this surface answered, when a control
        reply's send actually succeeded (cmdsilence). Success is
        a non-None result whose ``ok`` is not False (dicts check
        ``.get("ok")``; objects default True when they carry no
        ``.ok`` — session-edit and media results). A failed send
        records nothing: the failover must still be able to
        answer. Never raises."""
        try:
            if result is None:
                return
            if isinstance(result, dict):
                if result.get("ok") is False:
                    return
            elif getattr(result, "ok", True) is False:
                return
            self._record_command_answer(message)
            # helpdup2 Q1-2 (self-observe): the send just proved
            # this surface answered the command in this chat, so
            # record the observation directly — in the same
            # memory the sweep's step (1b) reads — instead of
            # waiting for the Telethon round-trip to deliver our
            # own post back to us. Keyed on the COMMAND id, so
            # the session-edit staleness hazard cannot poison it:
            # the edit path re-uses the same command id.
            # GROUP chats only: the observation memory is the
            # group-deferral proof channel; DM answers resolve
            # through the shared ledger alone.
            try:
                chat = getattr(message, "chat", None)
                if chat is not None and getattr(
                        chat, "kind", None) == ChatKind.GROUP:
                    reply_to = str(
                        getattr(message, "message_id", "") or "")
                    chat_key = str(getattr(chat, "key", "") or "")
                    if reply_to and chat_key:
                        mem = getattr(self, "_recent_peer_answers", None)
                        if mem is None:
                            mem = self._recent_peer_answers = {}
                        now = time.time()
                        mem[(chat_key, reply_to)] = now
                        for old_key in [k for k, ts in mem.items()
                                        if now - ts > 300.0]:
                            mem.pop(old_key, None)
                        # helpdup2 Q1-4: the room journal is the
                        # sweep's second proof source and it fills
                        # from incoming posts — but a surface's own
                        # send never arrives as an incoming post,
                        # so journal it here too: the same tuple
                        # the journal holds for a bot's post
                        # quoting the command.
                        journal = getattr(self, "_room_posts", None)
                        if journal is None:
                            journal = self._room_posts = deque(
                                maxlen=self._ROOM_JOURNAL_MAXLEN)
                        journal.append((
                            chat_key,
                            str(self._surface_account_id(
                                str(getattr(
                                    message.chat, "platform", "")
                                    or "")) or ""),
                            reply_to,
                            str(getattr(result, "message_id", "")
                                or ""),
                            False, now))
                        while (journal and now - journal[0][5]
                               > self._ROOM_JOURNAL_TTL_S):
                            journal.popleft()
            except Exception:  # noqa: BLE001 - self-observe is best-effort
                pass
            # helpdup2 Q2-4a: a group control answer also leaves a
            # CONVERSATIONAL claim in this chat, so the sibling's
            # peer-post ground (ii) — a live claim by another
            # surface — fires when the sibling's own failover
            # answer arrives a few seconds later. The command
            # ledger is separate and untouched: the sweep's step
            # (2) foreign-claim logic keeps reading command
            # claims, never conversational ones. The claim
            # window is 30s and the failover lands ~8s after
            # the command, so it is inside the window when it
            # matters. Best-effort: a claim fault never eats
            # the answer's own proof above.
            try:
                chat = getattr(message, "chat", None)
                if chat is not None and getattr(
                        chat, "kind", None) == ChatKind.GROUP:
                    platform = str(getattr(
                        message.chat, "platform", "") or "")
                    surface = self._claim_surface(platform)
                    ledger = self._shared_conversation_claims()
                    if ledger is not None:
                        from .reply_claims import reply_content_key

                        key = reply_content_key(message)
                        ledger.claim(key, surface)
            except Exception as exc:  # noqa: BLE001 - claims never eat replies
                record_failure(
                    "runtime.PartnerRuntime._note_control_answer:claim",
                    exc)
        except Exception as exc:  # noqa: BLE001 - bookkeeping never eats a reply
            record_failure(
                "runtime.PartnerRuntime._note_control_answer", exc)

    def _control_reply_preferred_message(self, message, reply):
        """The message :meth:`_send_control_reply` sends for — on
        the preferred Telegram sender when a redirect applies, else
        the message as received (double-send-still).

        Redirects only when every condition holds: the chat is a
        Telegram chat; the gateway names a different preferred
        sender; the preferred sender can provably reach this room
        (a DM whose peer is one of Devon's own bots — the reply
        goes out on that bot; a group where the primary bot is
        present or admin, probe-stamped); the reply declares no
        live session (the flow's live message is on this surface);
        and no working message is posted here (one is taken and
        deleted first — a delete that fails keeps this surface,
        and the state is put back so the normal path settles it).
        Explicit platform:id sends and non-Telegram chats never
        redirect: the helper only ever runs on the message this
        runtime received, and it returns it unchanged unless all
        of the above hold. Never raises: any fault keeps the
        message as received. The redirect is recorded in the
        metrics, never announced to the chat."""
        try:
            import copy as _copy
            import dataclasses as _dc

            if message is None:
                return message
            chat = getattr(message, "chat", None)
            if chat is None:
                return message
            platform = str(getattr(chat, "platform", "") or "")
            if not platform.startswith("telegram"):
                return message
            gateway = getattr(self, "gateway", None)
            if gateway is None:
                return message
            preferred = getattr(gateway,
                                "preferred_telegram_sender", None)
            if not callable(preferred):
                return message
            target = preferred(chat)
            if not target or str(target) == platform:
                return message
            # Reachability: the preferred sender must provably be
            # able to post in this room — a wrong redirect is
            # silence, a missed one is at worst a double the
            # answer-claim suppress catches.
            kind = getattr(chat, "kind", None)
            if kind == ChatKind.DM:
                peer_bot = self._peer_bot_dm(message)
                if not peer_bot:
                    return message
                adapter = (getattr(gateway, "adapters", {})
                           or {}).get(str(target))
                bot_id = (getattr(adapter, "_bot_id", None)
                          if adapter is not None else None)
                if not bot_id or str(bot_id) != str(peer_bot):
                    return message
            elif kind == ChatKind.GROUP:
                if str(target) != "telegram-bot":
                    # The room probe stamps the primary bot's
                    # standing, not the personal bot's — only the
                    # primary is a provable redirect here.
                    return message
                try:
                    state = self._group_surface().claim_state(
                        str(getattr(chat, "key", "") or ""))
                except Exception:  # noqa: BLE001 - unproven: no redirect
                    return message
                if not (state.get("bot_present") is True
                        or state.get("bot_admin") is True):
                    return message
            else:
                return message
            # A live session's renders belong on this surface.
            if str(getattr(reply, "session", "") or ""):
                return message
            # A working message posted here would be left beside
            # the bot's answer. Take the turn state first (the
            # take is atomic against the post — a working message
            # can never land after it), delete a posted one, and
            # put the state back when the delete fails so the
            # normal path settles it (edit, delete, or terminal
            # line) instead of leaving a frozen ⏳.
            chat_key = str(getattr(chat, "key", "") or "")
            try:
                state = self._take_command_progress(chat_key)
            except Exception:  # noqa: BLE001 - no state: redirect
                state = None
            if state is not None and state.get("message_id"):
                if not self._delete_command_progress(message, state):
                    try:
                        with self._command_progress_lock():
                            self._command_progress_turns()[
                                chat_key] = state
                    except Exception:  # noqa: BLE001 - state is best-effort
                        pass
                    return message
            # Swap the chat ref on a shallow copy, so the caller's
            # message is untouched and every send path below rides
            # the preferred platform.
            new_message = _copy.copy(message)
            new_message.chat = _dc.replace(chat, platform=str(target))
            self._bump_arbitration("preferred_sender_redirect")
            _log.info(
                "control reply in %s redirected %s -> %s "
                "(preferred sender)",
                chat_key, platform, target)
            return new_message
        except Exception:  # noqa: BLE001 - any fault keeps the message
            return message

    def _send_control_reply(self, message, reply, *,  # type: ignore[no-untyped-def]
                            reply_keyboard=None, command_kind=None,
                            output_kind=None, output_meta=None):
        """The ONE send channel for control-command replies, on
        every bot and surface (presentation build, owner order
        2026-11-03: buttons + formatting are platform-wide, not a
        per-surface improvisation).

        A handler returns either a plain string or an
        ActionableMessage (tgbot_buttons.actionable): text and its
        buttons authored together from the same state that
        rendered the display, so the buttons always match what's
        on screen.  Platforms without buttons ignore the keyboard.
        A reply may also carry a ``mentions`` ping list (the
        ActionableMessage slot): it rides the final gateway
        send below, forwarded only to adapters whose ``send``
        declares it — the claim replies tag their claimer
        through it (owner order 2026-11-29).

        ``output_kind`` / ``output_meta`` (from
        :func:`_control_output_kind`, at the dispatch call sites)
        name what this reply IS for adapters that derive content
        keyboards from the output's kind; they never override
        authored buttons.

        Formatting convention: reply text carrying <b> or <code>
        goes out as HTML (the adapter falls back to plain text if
        the platform rejects the markup — formatting never eats
        the message).  A <blockquote> counts the same way, so a
        collapsed detail block rides HTML on surfaces that take
        it."""
        # Double-send-still, belt-and-braces: another surface may
        # already have answered this command (its answer claim is
        # in the shared ledger) while this surface was still
        # working on it. Sending now would double. Stand down —
        # recorded as stood-down in the metrics, never silent
        # (the answer exists). A working message this turn posted
        # is cleaned up first, so no ⏳ is left beside the other
        # surface's answer.
        if message is not None and self._answered_by_other_surface(
                message):
            self._bump_arbitration("control_reply_stood_down")
            _log.info(
                "control reply for /%s in %s stood down — "
                "another surface already answered it",
                str(command_kind or ""),
                str(getattr(getattr(message, "chat", None),
                            "key", "") or ""))
            try:
                _state = self._take_command_progress(
                    str(getattr(getattr(message, "chat", None),
                                "key", "") or ""))
                if _state is not None and _state.get("message_id"):
                    if not self._delete_command_progress(
                            message, _state):
                        _reporter = _state.get("reporter")
                        if _reporter is not None:
                            _reporter.finish("")
                        self._live_tick_update(
                            _state, done=True, ok=True)
            except Exception:  # noqa: BLE001 - cleanup never breaks the stand-down
                pass
            return None
        # Double-send-still, preferred sender: a reply composed
        # on the userbot surface goes out on the bot when the bot
        # is the preferred sender for this chat and can provably
        # reach it — one sender per chat. The swap happens here,
        # before any send or edit, so every path below rides the
        # preferred platform.
        message = self._control_reply_preferred_message(message, reply)
        text, buttons = reply, None
        if hasattr(reply, "text") and hasattr(reply, "buttons"):
            text, buttons = str(reply.text), reply.buttons
        # Live-session declaration (presentation architecture):
        # an interactive flow's renders belong to ONE live message
        # per chat, edited in place — see social/chat/live_session.
        session = str(getattr(reply, "session", "") or "")
        session_edit = bool(getattr(reply, "session_edit", False))
        # A declared media head (the menu's picture): the fresh
        # send goes out as a media message — photo + this text
        # as its caption + the same keyboard — where the
        # surface's adapter carries it; session renders then
        # edit the caption in place.  Any failure falls through
        # to the plain text send below, unchanged.
        media = getattr(reply, "media", None)
        if not isinstance(media, dict) or not media.get("path"):
            media = None
        # The reply's ping list (ActionableMessage.mentions):
        # platform ids to notify, carried to the final gateway
        # send below. A plain string reply tags nobody.
        mentions = [str(m) for m in
                    (getattr(reply, "mentions", None) or []) if m]
        text = str(text or "")
        # The origin command this reply answers (the inbound turn's
        # text, or the command kind): the edit paths thread it to
        # the adapter so an edit with no authored buttons derives
        # its keyboard exactly like a fresh send — a working-message
        # edit used to land keyboardless and the /status card
        # arrived with no buttons at all.
        _origin = ""
        if message is not None:
            _origin = str(getattr(message, "text", "") or "").strip()
        if not _origin and command_kind:
            _origin = "/" + str(command_kind)
        # gapfix144 funnel progress: the turn's working message, if
        # the timer posted one, is consumed here — the final render
        # replaces it in place below. Taking the state disarms the
        # timer, so a late fire posts nothing.
        _progress_state = None
        _progress_id = ""
        if message is not None:
            _progress_id = str(
                (getattr(message, "meta", None) or {}).get(
                    "command_progress_id") or "")
            # Take the turn unconditionally: a fast command's timer
            # is still armed (no ⏳ posted yet) and must be
            # cancelled here — otherwise it fires after the answer
            # and posts a zombie ⏳. The edit below only runs when
            # a working message actually exists.
            _progress_state = self._take_command_progress(
                str(getattr(getattr(message, "chat", None),
                            "key", "") or ""))
        if not text and not buttons:
            if _progress_state is not None:
                # No render to replace it with (a self-sent turn):
                # the working message gets its terminal line.
                _reporter = _progress_state.get("reporter")
                if _reporter is not None:
                    _reporter.finish("")
                self._live_tick_update(
                    _progress_state, done=True, ok=True)
            return None
        # The status card's TRAFFIC (owner screenshot 2026-12-06):
        # a control reply IS a reply — "replies" counted only
        # brain-turn replies, so the bot reported 0 replies while
        # actively replying. Count every control reply here, once
        # per logical reply (one _send_control_reply call), at the
        # point a non-empty reply is definitely going out: every
        # return below this point sends (tap edit, working-message
        # edit, session edit, fresh send). "controls" keeps its
        # own count at the dispatch sites; this is the reply
        # counter the card and /ping read.
        self._bump("replies")
        # The proof (helpdup): a control reply quotes the command
        # it answers, on EVERY send path below — the sibling
        # proves the primary answered by observing a post that
        # quotes the command (the dupfix6 observation memory
        # keys on reply_to, and resolve_for_chat resolves the
        # pending deferral on it), so the proof lands for every
        # command on every surface, not just the ones whose
        # answer claim the shared store can prove. One rule for
        # all commands — no per-command list, no timer, no cap.
        # The gateway quotes the FIRST chunk of a split answer
        # (gateway.py), which is the proof: the deferral resolves
        # on chunk one, before the whole answer has landed and
        # its claim is recorded.
        reply_to = str(getattr(message, "message_id", "") or "")
        # Button honesty (register #27, 2026-11-05): copy may claim
        # buttons only when buttons actually ride this send. When
        # the platform cannot take them (limits say so, or none were
        # attached to a reply whose copy claims them), the copy is
        # rewritten HERE — before the gateway — to an honest
        # numbered action list, and the picks are registered so a
        # bare-number reply executes the same command a tap would.
        # The failure this kills: /toolhub on WhatsApp said "tap a
        # button below" while the gateway stripped the bundle.
        btn_rows = None
        if buttons:
            try:
                btn_rows = [
                    [(str(label), str(data))
                     for label, data in row]
                    for row in buttons if row]
            except Exception:  # noqa: BLE001 - malformed bundle -> honesty path
                btn_rows = None
            btn_rows = [r for r in (btn_rows or []) if r] or None
        _limits = None
        try:
            from ...social.chat.platform_limits import for_platform
            _limits = for_platform(message.chat.platform)
        except Exception:  # noqa: BLE001 - unknown platform: honesty by copy
            _limits = None
        _takes_buttons = bool(
            _limits is not None and _limits.supports_buttons)
        if _claims_buttons(text) and not (btn_rows and _takes_buttons):
            if btn_rows:
                text = _numbered_button_fallback(self, message, text,
                                                 btn_rows)
                btn_rows = None
                buttons = None
            elif _limits is not None and not _takes_buttons:
                text = _strip_button_claims(text) or (
                    "buttons don't exist on this surface — the same "
                    "actions run by typing their commands "
                    "(/help lists them).")
            # A button-capable platform with claim copy but no
            # authored buttons is the adapter-derivation path
            # (Telegram derives hub keyboards from the text):
            # the claim stays, the adapter owns the buttons.
        # The stamp (owner law, 2026-11-05): always present on
        # presented output — this channel is where control replies
        # become output, so it stamps here, once (the transports
        # render it down: Telegram italic entity, WhatsApp _…_,
        # plain = the bare line).  Cards already stamped upstream
        # pass unchanged.  A plain unadorned reply (no markup, no
        # buttons) takes the stamp's LIGHTEST form — one line,
        # no blank-line ceremony.
        #
        # Convert the house dialect FIRST (owner screenshot
        # 2026-12-06: /status arrived with literal ``**`` markers):
        # canonical-dialect text (``**bold**``, ```code```) is
        # converted to Telegram HTML by the gateway's F1
        # presentation only while parse_mode is empty — but the
        # stamp below appends an ``<i>`` tag, which flips
        # parse_mode to HTML and makes the gateway only *repair*
        # the markup, shipping the markers literally. Converting
        # here — exactly what the gateway would have done — keeps
        # the markers from ever reaching the wire. Plain text
        # (no dialect signal) passes through byte-identical.
        try:
            from ...social.chat.gateway import present_outbound as _present_outbound
            text, _ = _present_outbound(
                str(getattr(message.chat, "platform", "") or ""), text)
        except Exception as e:  # noqa: BLE001 - conversion never eats a reply
            record_failure(
                "runtime.PartnerRuntime._send_control_reply.present",
                e)
        # The command frame (format sweep phase 2, owner order
        # 2026-12-06 — every output wears the design): a qualifying
        # multi-line control reply opens with its command name as
        # the design header plus the house divider. Applied here —
        # after the dialect conversion, before the stamp — so every
        # downstream send/edit path carries the same framed text.
        # Replies that already wear the design, one-line acks, game
        # replies and replies with no command kind pass through
        # unchanged (see design.frame_command_reply).
        try:
            from ...social.chat.design import frame_command_reply as _frame_command_reply
            text = _frame_command_reply(
                text, str(command_kind or ""),
                game=(output_kind == "game"))
        except Exception as e:  # noqa: BLE001 - framing never eats a reply
            record_failure(
                "runtime.PartnerRuntime._send_control_reply.frame", e)
        try:
            text = apply_stamp(
                text, light=not buttons and "<" not in text)
        except Exception as e:  # noqa: BLE001 - the reply must land
            record_failure("runtime.PartnerRuntime._send_control_reply.stamp", e)
        parse_mode = "HTML" if ("<b>" in text or "<code>" in text
                                or "<i>" in text) else ""
        if parse_mode:
            # A stray <name> (prose placeholder) in an HTML send
            # refuses the whole message — escape what Telegram
            # does not allow, keep the authored markup.
            text = escape_unknown_html_tags(text)
        if _progress_state is not None:
            # The turn posted a working message: the final render
            # replaces it in place — one message for the whole
            # command, whatever session the render declares (or
            # none). A render that declares a session adopts the
            # working message as the flow's live message, so the
            # next render in the flow keeps editing it.
            _reporter = _progress_state.get("reporter")
            _eph = (getattr(message, "meta", None) or {}).get(
                "ephemeral_reply")
            # A tap's answer belongs on the TAPPED message, not
            # on the working message: a tap that deferred and
            # failed over here (handle_control arms progress;
            # the game branch never does) would otherwise edit
            # the working message into the answer and spawn a
            # second message beside the tapped one. Try the
            # tapped message first; on success the working
            # message is deleted, never left beside the answer.
            # Media-headed answers skip this (a text working
            # message cannot become a photo — the media branch
            # below owns that shape); ephemeral answers skip it
            # too (they go elsewhere by design).
            _tapped = (getattr(message, "meta", None) or {}).get(
                "tapped_message_id")
            if (_tapped and session and media is None
                    and not isinstance(_eph, dict)):
                _tap_edited = self._try_session_edit(
                    message, session, session_edit=True,
                    text=text, buttons=btn_rows,
                    parse_mode=parse_mode, media=False,
                    origin_command=_origin)
                if _tap_edited is not None:
                    if not self._delete_command_progress(
                            message, _progress_state):
                        if _reporter is not None:
                            _reporter.finish("")
                        self._live_tick_update(
                            _progress_state, done=True, ok=True)
                    self._note_control_answer(message, _tap_edited)
                    return _tap_edited
                # Tap edit refused: fall through to the
                # working-message path below, which deletes it
                # on refusal too — one visible message either way.
            if media is not None:
                # A media-headed answer cannot edit a text working
                # message into a photo (no such Telegram edit): the
                # working message is DELETED and the media goes out
                # fresh below — the chat holds one message. When
                # the delete fails, the working message is edited
                # to the text answer instead (same card, picture
                # dropped) — never a second message.
                if self._delete_command_progress(
                        message, _progress_state):
                    _progress_state = None
                else:
                    _edited = self._edit_command_progress(
                        message, _progress_state, text,
                        btn_rows, parse_mode,
                        origin_command=_origin)
                    if _edited:
                        if session:
                            self._live_session_registry().record(
                                str(message.chat.key or ""), session,
                                _progress_id)
                        from ...social.chat.base import SendResult

                        _done = SendResult(
                            ok=True, platform=message.chat.platform,
                            message_id=_progress_id)
                        self._note_control_answer(message, _done)
                        return _done
                    if _reporter is not None:
                        _reporter.finish("")
                    self._live_tick_update(
                        _progress_state, done=True, ok=True)
                    _progress_state = None
            elif not isinstance(_eph, dict):
                # Over-long renders must never ride the plain edit:
                # the adapter's edit verb hard-truncates at the
                # platform cap (telegram.py edit_message
                # [:max_text]) and the reader route below — the
                # Next — never runs (group /help, owner 2026-12-06:
                # cut mid-word, no Next; b718eec6 working-message
                # path). Delete the working message and fall
                # through to the long route instead. The guard
                # mirrors the long route's own condition below, so
                # exactly the replies it owns skip the edit.
                _over_long = (_limits is not None
                              and len(text) > _limits.max_text)
                _edited = False
                if not _over_long:
                    _edited = self._edit_command_progress(
                        message, _progress_state, text,
                        btn_rows, parse_mode,
                        origin_command=_origin)
                if _edited:
                    if session:
                        self._live_session_registry().record(
                            str(message.chat.key or ""), session,
                            _progress_id)
                    from ...social.chat.base import SendResult

                    _done = SendResult(
                        ok=True, platform=message.chat.platform,
                        message_id=_progress_id)
                    self._note_control_answer(message, _done)
                    return _done
                # The edit was refused: delete the working message
                # instead of leaving it beside the fresh send —
                # one visible message either way. When the delete
                # fails too, the working message gets its terminal
                # line and the normal paths below own the answer.
                if self._delete_command_progress(
                        message, _progress_state):
                    _progress_state = None
                else:
                    if _reporter is not None:
                        _reporter.finish("")
                    self._live_tick_update(
                        _progress_state, done=True, ok=True)
                    _progress_state = None
            else:
                # The answer goes elsewhere (ephemeral DM): the
                # working message gets its terminal line and the
                # normal paths below own the answer.
                if _reporter is not None:
                    _reporter.finish("")
                self._live_tick_update(
                    _progress_state, done=True, ok=True)
                _progress_state = None
        # §16 ephemeral answers: handle_control stamps replies
        # of sensitive kinds in groups that opted in (p5
        # ephemeral).  The ladder, in order: the adapter's
        # ephemeral send (visible only to the asker + the bot
        # in-group) → the same text by DM → a bare pointer in
        # the group.  The content itself is NEVER posted
        # publicly as a fallback — that would defeat the point
        # silently.
        _eph = (getattr(message, "meta", None) or {}).get(
            "ephemeral_reply")
        if isinstance(_eph, dict) and text:
            _uid = str(_eph.get("user_id") or "")
            _adapter = (getattr(self.gateway, "adapters", {})
                        or {}).get(message.chat.platform)
            _verb = getattr(_adapter, "send_ephemeral", None)
            if _uid and callable(_verb):
                try:
                    _out = _verb(message.chat, _uid, text)
                except Exception:  # noqa: BLE001 - fall to DM
                    _out = None
                if isinstance(_out, dict) and _out.get("ok"):
                    self._note_control_answer(message, _out)
                    return _out
            if _uid:
                from ...social.chat.base import ChatKind as _CK
                from ...social.chat.base import ChatRef as _CR
                try:
                    _sent = self.gateway.send(
                        message.chat.platform,
                        _CR(platform=message.chat.platform,
                            chat_id=_uid, kind=_CK.DM),
                        text, fresh=True, reply_to=reply_to)
                except Exception:  # noqa: BLE001 - fall to pointer
                    _sent = None
                if _sent is not None and getattr(_sent, "ok", False):
                    self._note_control_answer(message, _sent)
                    return _sent
            _pointer = self.gateway.send(
                message.chat.platform, message.chat,
                "that's yours alone — check your DMs with me.",
                fresh=True, reply_to=reply_to)
            self._note_control_answer(message, _pointer)
            return _pointer
        # Tagging, generalized (owner 2026-12-02): a control
        # reply in a group tags its addressee -- the sender,
        # unless the reply already carries authored mentions
        # (the claim case) -- so the room sees who the answer
        # is for and the user is actually told. DMs and
        # channels tag nobody; a reply that already tags keeps
        # its own tag. Tagging never eats an answer.
        try:
            from ...social.chat.mentions import tag_for_reply

            text, _tagged_pings, _tagged_real = tag_for_reply(
                str(message.chat.platform or ""),
                str(getattr(message.chat, "kind", "") or ""),
                str(getattr(message, "sender_id", "") or ""),
                sender_username=str(
                    getattr(message, "sender_username", "") or ""),
                sender_name=str(getattr(message, "sender", "") or ""),
                body=text,
                existing_mentions=mentions or None)
            if _tagged_pings:
                mentions = list(dict.fromkeys(
                    list(mentions) + list(_tagged_pings)))
        except Exception as e:  # noqa: BLE001 - tagging never eats a reply
            record_failure(
                "runtime.PartnerRuntime._send_control_reply.tag", e)
        self._typing_for(message.chat, text)
        parse_mode = "HTML" if ("<b>" in text or "<code>" in text
                                or "<i>" in text or "<a " in text
                                or "<a>" in text
                                or "<blockquote" in text) else ""
        if parse_mode:
            # Same guard as the progress branch above: a stray
            # <name> in an HTML send refuses the whole message.
            text = escape_unknown_html_tags(text)
        if session:
            _was_media = self._live_session_registry().is_media(
                str(message.chat.key or ""), session)
            edited = self._try_session_edit(
                message, session, session_edit=session_edit,
                text=text, buttons=btn_rows,
                parse_mode=parse_mode, media=_was_media,
                origin_command=_origin)
            if edited is not None:
                self._note_control_answer(message, edited)
                return edited
        if media is not None:
            _cap = _limits.max_caption if _limits is not None else 1024
            if len(text) > _cap and isinstance(media, dict) \
                    and str(media.get("caption") or "").strip():
                # The full text cannot ride as a photo caption
                # (Telegram caps it at 1024) — the photo goes
                # first with the caller's short headline, and the
                # full text follows as the reply below. ``media``
                # is consumed so the long-text route still applies
                # to that reply. Best-effort: a failed photo send
                # still leaves the text standing. Only callers
                # that pass a "caption" headline take this branch
                # — every existing media head (short text, no
                # headline) behaves exactly as before.
                self._send_reply_media_head(
                    message, media, str(media["caption"]), [],
                    parse_mode="", reply_to=reply_to,
                    origin_command=_origin)
                media = None
            else:
                sent_media = self._send_reply_media_head(
                    message, media, text, btn_rows,
                    parse_mode=parse_mode, reply_to=reply_to,
                    origin_command=_origin)
                if sent_media is not None:
                    if session:
                        _mid = str(getattr(sent_media, "message_id", "")
                                   or "")
                        if _mid:
                            self._live_session_registry().record(
                                str(message.chat.key or ""), session,
                                _mid, media=True)
                    self._note_control_answer(message, sent_media)
                    return sent_media
        # Doc-16 route for long composed control replies
        # Stale battle keyboard (owner order 2026-12-07): a game
        # action menu showing in this chat does not belong under a
        # reply that isn't a battle turn — the keyboard follows the
        # message or it clears. This runs BEFORE the long branch:
        # the long route bypasses the deferred-hide consumer below,
        # and a buttoned reply can never carry the remove in-message
        # (one reply_markup per message), so the hide rides a short
        # carrier sent first when the reply cannot carry it.
        reply_keyboard = self._game_clear_stale_menu(
            message, reply_keyboard, buttons, text)
        # (presentation Phase 2): a reply — no live session, no
        # media head, no reply keyboard to carry — longer than the
        # surface's per-message cap used to leave through the
        # gateway send below and arrive as (i/n)-labelled chunks.
        # It now rides _send_long_checked first: the output
        # router's reader/edition routes for medium and long
        # output, the unlabelled chunker underneath — the (i/n)
        # flood is unreachable for composed replies.  Buttoned
        # and markup-bearing replies route too (helpdouble,
        # 2026-12-02: the group help carries buttons AND markup
        # and was the last command still arriving as two
        # messages): the reader introduction carries the authored
        # buttons after the pager's own, the command quote (the
        # 192 proof — a sibling resolves its deferral on it), the
        # ping list and the HTML parse mode.  The intro send is
        # safe for markup: the gateway repairs the HTML up front
        # and re-chunks with the markup-balanced splitter.  A
        # routed failure note is itself delivered as the reply;
        # everything else keeps the gateway path below.
        if not session and media is None and reply_keyboard is None \
                and _limits is not None \
                and len(text) > _limits.max_text:
            _note = self._send_long_checked(
                message.chat.platform, message.chat, text,
                title="control reply", buttons=btn_rows,
                parse_mode=parse_mode, reply_to=reply_to,
                origin_command=_origin,
                mentions=mentions or None)
            if not _note:
                from ...social.chat.base import SendResult

                result = SendResult(
                    ok=True, platform=message.chat.platform)
                self._register_confirm_live(
                    message, result, text, buttons)
                self._note_control_answer(message, result)
                return result
            result = self.gateway.send(
                message.chat.platform, message.chat, _note,
                fresh=True, reply_to=reply_to)
            self._register_confirm_live(
                message, result, text, buttons)
            self._note_control_answer(message, result)
            return result
        # Deferred action-menu hide (game-end lane, 2026-12-04):
        # a finish message defers its hide so its inline strip
        # owns the message; the hide lands here, on the next
        # control reply that carries no buttons of its own. Any
        # other reply leaves the flag alone — see
        # RuntimeGamesMixin._game_consume_pending_hide.
        reply_keyboard = self._game_consume_pending_hide(
            message, reply_keyboard, buttons, text)
        result = self.gateway.send(message.chat.platform, message.chat,
                                   text, buttons=buttons,
                                   parse_mode=parse_mode,
                                   reply_keyboard=reply_keyboard,
                                   # The proof (helpdup): the answer
                                   # quotes the command it answers —
                                   # see the reply_to note above.
                                   reply_to=reply_to,
                                   # Solicited control reply to a live
                                   # turn: its first dispatch attempt is
                                   # fresh — a send-once guard may hold
                                   # retries, never the answer itself.
                                   fresh=True,
                                   # The producer's output kind (from
                                   # the parsed command, via
                                   # _control_output_kind): adapters
                                   # that derive content keyboards use
                                   # it; authored buttons above still
                                   # win wherever they exist.
                                   output_kind=output_kind,
                                   output_meta=output_meta,
                                   # The origin command this reply
                                   # answers: adapters that derive
                                   # keyboards prefer it over their own
                                   # tracked origin, so a reply whose
                                   # turn the intake never recorded
                                   # still earns its keyboard instead
                                   # of going out bare.
                                   origin_command=_origin,
                                   # The reply's ping list (from the
                                   # ActionableMessage slot above):
                                   # the gateway forwards it only to
                                   # adapters whose send declares it.
                                   mentions=mentions or None)
        if session and result is not None \
                and getattr(result, "ok", False):
            _mid = str(getattr(result, "message_id", "") or "")
            if _mid:
                self._live_session_registry().record(
                    str(message.chat.key or ""), session, _mid)
        # Confirm countdown (design absorption #4): if this send
        # was a confirm gate prompt, register the delivered
        # message so the ticker can burn its countdown down and
        # settle it at resolution/expiry (confirm_live).
        self._register_confirm_live(message, result, text, buttons)
        self._note_control_answer(message, result)
        return result

    def _live_session_registry(self):  # type: ignore[no-untyped-def]
        """The runtime's one live-session map (presentation
        architecture): (chat, session) → the platform id of the
        session's ONE live message. Lazily built like the other
        runtime registries; in-memory — a restart forgets it and
        the next render posts fresh (see live_session)."""
        registry = getattr(self, "_live_sessions_obj", None)
        if registry is None:
            from ...social.chat.live_session import LiveSessionRegistry

            registry = self._live_sessions_obj = LiveSessionRegistry()
        return registry

    def _send_reply_media_head(self, message, media, text,  # type: ignore[no-untyped-def]
                               buttons, *, parse_mode="",
                               reply_to="", origin_command=""):
        """Send a reply's declared media head through the
        surface adapter's native media verb — photo with the
        reply text as caption and the reply's keyboard riding
        it.  Returns the SendResult on success, None to fall
        back to the text send: a caption over the surface's
        caption limit, an adapter without a button-carrying
        media verb, or a failed send all degrade honestly —
        the reply still lands as text, never lost.  ``reply_to``
        (helpdup) quotes the command the media answers, on
        adapters whose media verb declares it — the same proof
        as the text sends, so a picture-headed answer is
        observable by the sibling too.  ``origin_command`` rides
        the same way: an adapter whose media verb declares it
        derives the media's keyboard from the turn's command
        when the reply authored none."""
        try:
            from ...social.chat.base import MediaRef
            from ...social.chat.platform_limits import for_platform

            platform = str(message.chat.platform or "")
            limits = for_platform(platform)
            if limits is not None and len(text) > limits.max_caption:
                return None
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(platform)
            fn = getattr(adapter, "send_media", None) \
                if adapter is not None else None
            if fn is None:
                return None
            import inspect as _inspect

            params = _inspect.signature(fn).parameters
            if "buttons" not in params:
                return None
            ref = MediaRef(path=str(media.get("path") or ""),
                           kind=str(media.get("kind") or "image"),
                           name="menu")
            _media_kwargs: dict[str, Any] = {}
            if reply_to and "reply_to" in params:
                _media_kwargs["reply_to"] = reply_to
            if origin_command and "origin_command" in params:
                _media_kwargs["origin_command"] = origin_command
            result = fn(message.chat, ref, caption=text,
                        buttons=buttons or None,
                        parse_mode=parse_mode, **_media_kwargs)
            if result is not None and getattr(result, "ok", False):
                return result
            return None
        except Exception as exc:  # noqa: BLE001 - degrade to text
            record_failure(
                "runtime.PartnerRuntime._send_reply_media_head", exc)
            return None

    # ── funnel progress (gapfix144) ─────────────────────────────────
    # Every long-running control command gets a live progress
    # message automatically — the proxy flow's pattern, generalized
    # into the shared funnel instead of hand-wired per command:
    # handle_control starts a timer when a turn begins; if the
    # dispatch is still running after _COMMAND_PROGRESS_DELAY_S,
    # the timer posts ONE working message (recorded under the
    # turn) and a titled ProgressReporter ticks its elapsed clock
    # and any milestones the command reports through
    # _note_command_progress; _send_control_reply then replaces
    # that same message with the final render. Commands opt OUT,
    # never in: a fast command never triggers the timer, and the
    # kinds in _NO_COMMAND_PROGRESS_KINDS own their own progress
    # already (the toolhub proxy flow, webshot/webrec captures).
    # Nothing here is per-command — a new command inherits it
    # by being dispatched through handle_control.
    _COMMAND_PROGRESS_DELAY_S = 2.0
    _NO_COMMAND_PROGRESS_KINDS = frozenset(
        {"toolhub", "webshot", "webrec"})

    def _command_progress_turns(self):  # type: ignore[no-untyped-def]
        """Per-chat live-progress turn state: chat_key → dict
        (title, message_id, reporter, latest milestone, done
        event, timer). Lazily built; in-memory — a restart forgets
        it and the next render posts fresh."""
        turns = getattr(self, "_command_progress_turns_obj", None)
        if turns is None:
            turns = self._command_progress_turns_obj = {}
        return turns

    def _command_progress_lock(self):  # type: ignore[no-untyped-def]
        """One lock serializing a progress turn's post vs take:
        _post's check+send+bookkeeping and _take's pop+done are
        atomic against each other, so a working message can never
        land after its turn already ended (the zombie ⏳)."""
        lock = getattr(self, "_command_progress_lock_obj", None)
        if lock is None:
            import threading

            lock = self._command_progress_lock_obj = threading.Lock()
        return lock

    def _begin_command_progress(self, message, chat_key,  # type: ignore[no-untyped-def]
                                command):
        """Arm funnel progress for one control turn. Returns the
        turn state, or None when this turn gets none (opted-out
        kind, a surface that cannot edit text, a turn already
        armed for this chat, or — presence rule — an audience
        that is not the owner). Never raises."""
        try:
            import threading

            from ...social.chat.platform_limits import for_platform

            kind = str(getattr(command, "kind", "") or "")
            if kind in self._NO_COMMAND_PROGRESS_KINDS:
                return None
            # Presence-aware (identity principle, 2026-12-19): a
            # status message is acceptable ONLY with the owner, in
            # the owner's own chats — the owner knows it's a
            # system. Everywhere else Devon is a person in the
            # room, never a system announcing its workings: no
            # working message on the gated public surface, in
            # groups, or in other people's DMs. _is_owner_pump is
            # exactly that boundary (owner DM on a non-gated
            # surface; the public-bot owner DM is outside it by
            # design — that case is fixed by speed, never by
            # narration).
            if not self._is_owner_pump(message):
                return None
            chat = getattr(message, "chat", None)
            if chat is None:
                return None
            turns = self._command_progress_turns()
            limits = for_platform(getattr(chat, "platform", ""))
            if limits is None or not limits.supports_text_edit:
                return None
            tail = str(getattr(command, "tail", "") or "").strip()
            first = tail.split(None, 1)[0].lower() if tail else ""
            title = f"{kind} {first}".strip() if first else kind
            state: dict = {
                "title": title,
                "message_id": None,
                "reporter": None,
                "latest": None,
                "done": threading.Event(),
                "timer": None,
            }
            with self._command_progress_lock():
                if chat_key in turns:
                    # A turn is already armed for this chat (a nested
                    # dispatch): the outer turn owns the progress.
                    return None
                turns[str(chat_key)] = state

            def _post() -> None:
                try:
                    with self._command_progress_lock():
                        if state["done"].is_set():
                            return
                        if turns.get(str(chat_key)) is not state:
                            return
                        sent = self.gateway.send(
                            getattr(chat, "platform", ""), chat,
                            f"⏳ {title}…", fresh=True,
                            reply_to=str(
                                getattr(message, "message_id", "") or ""))
                        if sent is None or not getattr(sent, "ok", False):
                            return
                        mid = str(getattr(sent, "message_id", "") or "")
                        if not mid:
                            return
                        state["message_id"] = mid
                        meta = getattr(message, "meta", None)
                        if isinstance(meta, dict):
                            meta["command_progress_id"] = mid
                        from ...social.chat.live_session import (
                            edit_session_message,
                        )
                        from ...social.chat.progress import (
                            LIVE_TICK_S,
                            ProgressReporter,
                        )

                        adapter = (getattr(self.gateway, "adapters", {})
                                   or {}).get(getattr(chat, "platform", ""))

                        def _emit(text: str) -> None:
                            try:
                                # The ticker must never wait on the
                                # network: prefer the adapter's queued
                                # progress verb (the LiveEditQueue —
                                # one edit per second per message,
                                # latest wins), so the tick cadence
                                # is the ticker's own again, not
                                # tick_s + the edit round-trip. A
                                # refused or raising queue falls back
                                # to the synchronous edit, so a tick
                                # is never lost to a queue fault.
                                queued = getattr(
                                    adapter, "queue_live_edit", None)
                                if callable(queued):
                                    try:
                                        if queued(chat, mid, text):
                                            return
                                    except Exception as exc:  # noqa: BLE001 - fall through to the sync edit
                                        record_failure(
                                            "runtime.PartnerRuntime._command_progress.queue",
                                            exc)
                                edit_session_message(
                                    adapter, chat, mid, text)
                            except Exception as exc:  # noqa: BLE001 - progress never breaks the command
                                record_failure(
                                    "runtime.PartnerRuntime._command_progress",
                                    exc)

                        # The self-ticking page (live_tick): when a
                        # public base is configured, this turn gets
                        # a page whose clock counts on the phone
                        # itself — the link rides the reporter's
                        # running render. No base, no link: the
                        # text tick is the whole story, never a
                        # dead loopback URL. Best-effort throughout:
                        # the live view is never worth breaking a
                        # command over.
                        live_url = ""
                        try:
                            from ...social.chat import live_tick as _lt

                            _base = _lt.public_base_url(
                                getattr(self, "settings", None))
                            if _base:
                                _home = _lt.home_dir(
                                    getattr(self, "settings", None))
                                if _home:
                                    import time as _time

                                    _token = _lt.mint_token()
                                    _started_ms = int(
                                        _time.time() * 1000)
                                    _milestone = str(
                                        state.get("latest") or "")
                                    if _lt.write_state(_home, _token, {
                                            "title": title,
                                            "started_at_ms": _started_ms,
                                            "milestone": _milestone,
                                            "done": False, "ok": True,
                                            "final": ""}):
                                        state["live_tick_token"] = _token
                                        live_url = _lt.page_url(
                                            _base, _token, title=title,
                                            started_at_ms=_started_ms,
                                            milestone=_milestone)
                        except Exception as exc:  # noqa: BLE001 - the live view never breaks the command
                            record_failure(
                                "runtime.PartnerRuntime._command_progress.live_tick",
                                exc)
                        # The ticker's cadence is LIVE_TICK_S (1s):
                        # the finest the edit gate allows (Telegram
                        # ~1 edit/s per message, enforced by the
                        # throttler and the queue's per-message
                        # interval) — a literal 2.0 here made the
                        # live readout skip seconds the owner could
                        # see. The queue, not the ticker, absorbs
                        # the edit round-trip (measured ~0.44s on a
                        # keep-alive connection), so 1s landings
                        # have headroom and never queue up.
                        reporter = ProgressReporter(
                            _emit, title=title, tick_s=LIVE_TICK_S,
                            live_url=live_url)
                        state["reporter"] = reporter
                        if state.get("latest"):
                            reporter.milestone(str(state["latest"]))
                        else:
                            # No milestone yet: start the clock
                            # anyway — the elapsed readout IS the
                            # live tick, and a slow command that
                            # reports no milestones must still show
                            # its seconds moving instead of a static
                            # working message.
                            reporter.start()
                except Exception as exc:  # noqa: BLE001 - progress never breaks the command
                    record_failure(
                        "runtime.PartnerRuntime._command_progress_post",
                        exc)

            delay = float(getattr(
                self, "_command_progress_delay_s",
                self._COMMAND_PROGRESS_DELAY_S))
            timer = threading.Timer(max(0.0, delay), _post)
            timer.daemon = True
            state["timer"] = timer
            timer.start()
            return state
        except Exception as exc:  # noqa: BLE001 - degrade to no progress
            record_failure(
                "runtime.PartnerRuntime._begin_command_progress", exc)
            return None
    def _note_command_progress(self, chat_key, text):  # type: ignore[no-untyped-def]
        """Report one REAL milestone for the running control turn
        (the shared milestone channel — any handler or organ
        reports here; the funnel owns the message). Before the
        working message exists the milestone is stashed and
        replayed when it posts; with no turn armed this is a
        no-op. Never raises."""
        try:
            state = self._command_progress_turns().get(str(chat_key))
            if state is None:
                return
            reporter = state.get("reporter")
            if reporter is not None:
                reporter.milestone(str(text))
            else:
                state["latest"] = str(text)
            # The live-tick page picks the milestone up on its
            # next 5s poll; without a token this is a no-op.
            self._live_tick_update(state, milestone=str(text))
        except Exception as exc:  # noqa: BLE001 - progress never breaks the command
            record_failure(
                "runtime.PartnerRuntime._note_command_progress", exc)

    def _take_command_progress(self, chat_key):  # type: ignore[no-untyped-def]
        """Pop the turn state for the send step (the timer is
        disarmed with it — a late fire finds the state gone and
        posts nothing). Cancels the timer outright, so a fast
        command whose answer already went out never grows a
        zombie ⏳ after it, and the state never leaks to block
        the next turn's arming. Returns the state, or None."""
        try:
            with self._command_progress_lock():
                state = self._command_progress_turns().pop(
                    str(chat_key), None)
                if state is None:
                    return None
                state["done"].set()
                timer = state.get("timer")
                if timer is not None:
                    timer.cancel()
                return state
        except Exception as exc:  # noqa: BLE001 - degrade to no progress
            record_failure(
                "runtime.PartnerRuntime._take_command_progress", exc)
            return None

    def _live_tick_update(self, state, **fields):  # type: ignore[no-untyped-def]
        """Merge fields into a turn's live-tick state file (the
        page's 5s poll picks them up). No live-tick token, no
        home, or a failed write all degrade to nothing — the
        message is the answer, the page is only a view. Never
        raises."""
        try:
            from ...social.chat.live_tick import (
                home_dir,
                read_state,
                write_state,
            )

            if not isinstance(state, dict):
                return
            token = str(state.get("live_tick_token") or "")
            if not token:
                return
            home = home_dir(getattr(self, "settings", None))
            if not home:
                return
            current = read_state(home, token) or {}
            current.update(fields)
            write_state(home, token, current)
        except Exception as exc:  # noqa: BLE001 - best-effort only
            record_failure(
                "runtime.PartnerRuntime._live_tick_update", exc)

    def _finish_command_progress(self, chat_key, *,  # type: ignore[no-untyped-def]
                                 ok: bool, summary: str = "") -> None:
        """Settle a turn's working message WITHOUT a final render
        — the self-sent and failure paths: the command completed
        (or failed) elsewhere, so the message gets its truthful
        terminal line instead of ticking forever. Never raises."""
        try:
            state = self._take_command_progress(chat_key)
            if state is None:
                return
            reporter = state.get("reporter")
            if reporter is None:
                return
            if ok:
                reporter.finish(summary)
            else:
                reporter.fail(summary)
            # The live-tick page stops its clock on the outcome.
            self._live_tick_update(
                state, done=True, ok=bool(ok),
                final=str(summary or "")[:200])
        except Exception as exc:  # noqa: BLE001 - progress never breaks the command
            record_failure(
                "runtime.PartnerRuntime._finish_command_progress", exc)

    def _edit_command_progress(self, message, state, text,  # type: ignore[no-untyped-def]
                               buttons, parse_mode, origin_command=""):
        """Replace a turn's working message with the final render.
        Stops the reporter's ticker first (no terminal emit — the
        render IS the terminal state — and no tick can land after
        the edit and overwrite it). The render rides the adapter's
        live-edit queue when it has one: the queue is the single
        writer for this message, so a tick already queued can never
        land after the render and overwrite the answer. True when
        the edit landed or was accepted by the queue. Never raises."""
        try:
            from ...social.chat.live_session import edit_session_message

            reporter = state.get("reporter")
            if reporter is not None:
                reporter.stop()
            mid = str(state.get("message_id") or "")
            if not mid:
                return False
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(getattr(message.chat, "platform", ""))
            if adapter is None:
                return False
            queued = getattr(adapter, "queue_live_edit", None)
            if callable(queued):
                try:
                    if queued(message.chat, mid, text,
                              buttons=buttons, parse_mode=parse_mode,
                              origin_command=origin_command):
                        # The answer landed (or is queued to): the
                        # live-tick page stops its clock on it.
                        self._live_tick_update(
                            state, done=True, ok=True,
                            final=str(text or "")[:200])
                        return True
                except Exception as exc:  # noqa: BLE001 - fall through to the sync edit
                    record_failure(
                        "runtime.PartnerRuntime._edit_command_progress.queue",
                        exc)
            landed = bool(edit_session_message(
                adapter, message.chat, mid, text,
                buttons=buttons, parse_mode=parse_mode,
                origin_command=origin_command))
            if landed:
                self._live_tick_update(
                    state, done=True, ok=True,
                    final=str(text or "")[:200])
            return landed
        except Exception as exc:  # noqa: BLE001 - degrade to the normal send
            record_failure(
                "runtime.PartnerRuntime._edit_command_progress", exc)
            return False

    def _delete_command_progress(self, message, state):  # type: ignore[no-untyped-def]
        """Delete a turn's working message (media-headed answers:
        a text message cannot be edited into a photo, so the
        working message goes away and the media answer is the
        one message the chat holds). Stops the reporter's ticker
        first — a deleted message must never be ticked. True
        only when the delete landed. Never raises."""
        try:
            reporter = state.get("reporter")
            if reporter is not None:
                reporter.stop()
            mid = str(state.get("message_id") or "")
            if not mid:
                return False
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(getattr(message.chat, "platform", ""))
            if adapter is None:
                return False
            fn = getattr(adapter, "delete_message", None)
            if not callable(fn):
                return False
            result = fn(message.chat, mid)
            if result is None:
                return False
            landed = bool(result.get("ok", True)) \
                if isinstance(result, dict) else True
            if landed:
                # The media answer follows the delete: the
                # live-tick page stops its clock here (no text
                # final — the media IS the answer).
                self._live_tick_update(state, done=True, ok=True)
            return landed
        except Exception as exc:  # noqa: BLE001 - degrade to the edit path
            record_failure(
                "runtime.PartnerRuntime._delete_command_progress", exc)
            return False

    def _discard_command_progress(self, message, chat_key):  # type: ignore[no-untyped-def]
        """Settle a turn whose answer was already sent during
        dispatch (media-delivered kinds): take the turn (the
        timer is cancelled with it), delete the working message
        when one posted — the media IS the answer, so the chat
        holds one message — and fall back to the terminal line
        when the delete fails. Never raises."""
        try:
            state = self._take_command_progress(chat_key)
            if state is None or not state.get("message_id"):
                return
            if self._delete_command_progress(message, state):
                return
            reporter = state.get("reporter")
            if reporter is not None:
                reporter.finish("")
        except Exception as exc:  # noqa: BLE001 - progress never breaks the command
            record_failure(
                "runtime.PartnerRuntime._discard_command_progress", exc)

    def _try_session_edit(self, message, session, *,  # type: ignore[no-untyped-def]
                          session_edit, text, buttons, parse_mode,
                          media=False, origin_command=""):
        """Render a live-session state change by EDITING the
        session's live message instead of posting a follow-up.
        Returns a SendResult when the edit landed; None falls
        through to the fresh send — a refused edit is never
        reported as an edit (the fallback send re-records the
        live message). Never raises."""
        try:
            from ...social.chat.base import SendResult
            from ...social.chat.live_session import edit_session_message, edit_target
            from ...social.chat.platform_limits import for_platform

            limits = for_platform(message.chat.platform)
            if limits is None or not limits.supports_text_edit:
                return None
            registry = self._live_session_registry()
            target = edit_target(registry, message, session,
                                 session_edit=session_edit)
            if not target:
                return None
            adapter = (getattr(self.gateway, "adapters", {})
                       or {}).get(message.chat.platform)
            if adapter is None:
                return None
            if not edit_session_message(
                    adapter, message.chat, target, text,
                    buttons=buttons, parse_mode=parse_mode,
                    media=media, origin_command=origin_command):
                # A refused edit is journaled with its reason,
                # never silently degraded to a fresh send: the
                # refusal is the live defect's fingerprint (a
                # not-modified / rate-limited / gone message
                # reads differently from a missing target), and
                # the fresh send below must not hide it.
                _reason = str(
                    getattr(adapter, "_last_edit_error", "") or "")
                record_failure(
                    "runtime.PartnerRuntime._try_session_edit.refused",
                    RuntimeError(
                        f"session {session!r} target {target}: "
                        f"edit refused"
                        + (f": {_reason}" if _reason else "")))
                return None
            registry.record(str(message.chat.key or ""), session,
                            target, media=media)
            return SendResult(ok=True,
                              platform=message.chat.platform,
                              message_id=target)
        except Exception as exc:  # noqa: BLE001 - degrade to the send
            record_failure(
                "runtime.PartnerRuntime._try_session_edit", exc)
            return None

    # ── helpdesk (help bot + onboarding) ────────────────────────
    # Search-by-intent, how-do-I, unknown-slash suggestions,
    # first-run Start-here, next-step rows, usage ledger and
    # onboarding progress. Ranking/config live in
    # social/chat/helpdesk.py; this is only the runtime wiring.
    # Public safety: every surface here filters public_only on
    # gated surfaces and for non-operators, so owner commands
    # never leak into a suggestion.

    def _help_ledger(self):  # type: ignore[no-untyped-def]
        ledger = getattr(self, "_helpdesk_ledger", None)
        if ledger is None:
            from ...social.chat.helpdesk import HelpLedger
            home = None
            settings = getattr(getattr(self, "context", None),
                               "settings", None)
            if settings is not None:
                home = getattr(settings, "home_path", None) or \
                    getattr(settings, "home", None)
            ledger = HelpLedger(
                path=(str(home) + "/helpdesk.json") if home else None)
            self._helpdesk_ledger = ledger
        return ledger

    def _audience_public_only(self, message, chat_key: str = "") -> bool:  # type: ignore[no-untyped-def]
        """True when this reply's AUDIENCE may only see the public
        catalog: a group/channel room (whoever asked — the room can
        read it) or a non-owner caller. The owner's DM on ANY
        surface (public bot included) is a private audience and
        gets the full catalog. Internal calls (message=None) are
        the owner's own probes. Identity + audience, never surface
        alone (2026-12-22)."""
        if message is None:
            return False
        chat = getattr(message, "chat", None)
        if str(getattr(chat, "kind", "") or "") in (
                ChatKind.GROUP, ChatKind.CHANNEL):
            return True
        return not self._is_operator(message)

    def _help_public_only(self, message, chat_key: str) -> bool:  # type: ignore[no-untyped-def]
        return self._audience_public_only(message, chat_key)

    def _help_search_reply(self, query: str, chat_key: str,
                           message=None):  # type: ignore[no-untyped-def]
        """Actionable search-results reply for /help <words> and
        the NL hook. Logs a help gap when nothing (confident)
        matched. Text-only when there is no real message."""
        from ...social.chat.helpdesk import (
            help_config, render_search_page, search_button_rows,
            search_commands)
        public_only = self._help_public_only(message, chat_key)
        platform = (chat_key or "").partition(":")[0].strip().lower()
        hits = search_commands(query, public_only=public_only,
                               platform=platform, limit=8)
        threshold = help_config()["nl_threshold"]
        if not hits or hits[0].confidence < threshold:
            with contextlib.suppress(Exception):
                self._help_ledger().record_gap(
                    query, chat_key=chat_key,
                    public_only=public_only,
                    best_kind=hits[0].doc.kind if hits else "",
                    confidence=hits[0].confidence if hits else 0.0)
        text = render_search_page(query, hits,
                                  public_only=public_only)
        if message is None:
            return text
        from ...social.chat.tgbot_buttons import actionable
        return actionable(text, search_button_rows(
            hits, public_only=public_only, platform=platform))

    def _help_unknown_reply(self, text: str, chat_key: str,
                            message=None):  # type: ignore[no-untyped-def]
        """Did-you-mean card for an unknown slash command, or
        None when the mode is off / nothing is close."""
        from ...social.chat.helpdesk import (
            help_config, search_button_rows, suggest_unknown)
        if help_config()["unknown_mode"] == "off":
            return None
        typed = text.strip().lstrip("/").split()[0] \
            if text.strip().lstrip("/") else ""
        if not typed or "/" in typed:
            return None
        public_only = self._help_public_only(message, chat_key)
        platform = (chat_key or "").partition(":")[0].strip().lower()
        hits = suggest_unknown(typed, public_only=public_only,
                               platform=platform, limit=4)
        if not hits:
            with contextlib.suppress(Exception):
                self._help_ledger().record_gap(
                    "/" + typed, chat_key=chat_key,
                    public_only=public_only)
            return None
        from ...social.chat.style import cmd, escape, section
        lines = [section("🤔", f"unknown command /{typed}"), "",
                 "did you mean:"]
        for hit in hits:
            lines.append(
                f"• {cmd('/' + hit.doc.kind)} — "
                f"{escape(hit.doc.oneliner)}")
        lines.append("")
        lines.append(f"{cmd('/help')} <words> — search by intent · "
                     f"{cmd('/menu')} — Home")
        body = "\n".join(lines)
        if message is None:
            return body
        from ...social.chat.tgbot_buttons import actionable
        return actionable(body, search_button_rows(
            hits, public_only=public_only, platform=platform))

    def _help_nl_reply(self, message):  # type: ignore[no-untyped-def]
        """How-do-I hook: plain-text help questions get the
        command, not a brain guess. Modes off|suggest|auto;
        below the confidence threshold it stays conversation
        (and the gap is logged). Never plain-chat hijack: only
        explicit how/can-you framing fires."""
        from ...social.chat.helpdesk import (
            help_config, is_how_question, search_commands)
        text = (message.text or "").strip()
        if not is_how_question(text):
            return None
        config = help_config()
        if config["nl_mode"] == "off":
            return None
        chat_key = str(getattr(message.chat, "key", "") or "")
        public_only = self._help_public_only(message, chat_key)
        platform = (chat_key or "").partition(":")[0].strip().lower()
        hits = search_commands(text, public_only=public_only,
                               platform=platform, limit=5)
        if not hits or hits[0].confidence < config["nl_threshold"]:
            with contextlib.suppress(Exception):
                self._help_ledger().record_gap(
                    text, chat_key=chat_key,
                    public_only=public_only,
                    best_kind=hits[0].doc.kind if hits else "",
                    confidence=hits[0].confidence if hits else 0.0)
            return None
        if config["nl_mode"] == "auto":
            # Answer directly with the best command's page.
            from ...social.chat.control import detailed_help
            from ...social.chat.helpdesk import (
                related_button_row, safe_run_example)
            from ...social.chat.tgbot_buttons import actionable
            best = hits[0].doc
            rows = []
            run = safe_run_example(best)
            if run:
                rows.append([(f"▶️ Run /{run}", run)])
            rows.append(related_button_row(
                best.kind, public_only=public_only,
                platform=platform) or [("🏠 Home", "menu")])
            return actionable(
                detailed_help(best.kind, public_only=public_only),
                rows)
        return self._help_search_reply(text, chat_key, message)

    def _help_note_use(self, kind: str, chat_key: str,
                       message=None) -> None:  # type: ignore[no-untyped-def]
        """Usage ledger + onboarding progress for a command that
        really ran. Best-effort; never eats a reply."""
        if message is None or not kind or kind in ("error",):
            return
        with contextlib.suppress(Exception):
            self._help_ledger().record_use(chat_key, kind)
        with contextlib.suppress(Exception):
            from ...social.chat import packs as _packs
            pack = _packs.pack_by_id("getting-started")
            scope = _packs.scope_key(
                pack, chat_key, _pick_owner_key(message))
            _packs.note_command_for_onboarding(
                _packs.get_pack_store(), scope, kind)

    def _help_first_run_row(self, reply, chat_key: str, message):  # type: ignore[no-untyped-def]
        """Start-here row on a chat's first /start (once ever per
        chat; onboarding mode off suppresses it)."""
        from ...social.chat.helpdesk import help_config
        if message is None or help_config()["onboarding"] == "off":
            return reply
        try:
            if not self._help_ledger().mark_first_run(chat_key):
                return reply
        except Exception:  # noqa: BLE001 — cosmetic
            return reply
        public_only = self._help_public_only(message, chat_key)
        if public_only:
            # /pack is owner-surface; public first wins are the
            # public commands themselves.
            row = [("🌱 Start here: /joke", "joke"),
                   ("🎵 Play a song", "help play a song"),
                   ("🏠 Home", "menu")]
            note = ("🌱 new here? Start with <code>/joke</code>, "
                    "<code>/play lofi beats</code>, or ask "
                    "<code>/help make a sticker</code> — help "
                    "search finds commands by intent.")
        else:
            row = [("🌱 Start here", "pack open getting-started"),
                   ("🔎 Help search", "help make a sticker"),
                   ("🏠 Home", "menu")]
            note = ("🌱 new here? <code>/pack open "
                    "getting-started</code> walks five real first "
                    "wins — progress persists, skip any time.")
        if hasattr(reply, "text") and hasattr(reply, "buttons"):
            from ...social.chat.tgbot_buttons import actionable
            return actionable(
                str(reply.text) + "\n\n" + note,
                list(reply.buttons or []) + [row],
                session=str(getattr(reply, "session", "") or ""),
                session_edit=bool(
                    getattr(reply, "session_edit", False)),
                media=getattr(reply, "media", None))
        return str(reply) + "\n\n" + note

    def _help_next_step(self, reply, kind: str, chat_key: str,
                        message):  # type: ignore[no-untyped-def]
        """Next-step suggestion row on actionable control replies
        (never plain chat, never on help/menu themselves).
        related = the related graph; smart = related re-ranked
        by this chat's frequent/recent use."""
        from ...social.chat.helpdesk import (
            help_config, related_button_row, suggest_for)
        mode = help_config()["next_step"]
        if mode == "off" or message is None:
            return reply
        if kind in ("help", "menu", "list", "commands", "start",
                    "pack", "error", "quit"):
            return reply
        if not (hasattr(reply, "text") and hasattr(reply, "buttons")):
            return reply
        public_only = self._help_public_only(message, chat_key)
        platform = (chat_key or "").partition(":")[0].strip().lower()
        if mode == "smart":
            docs = suggest_for(kind, public_only=public_only,
                               platform=platform, limit=None)
            if not docs:
                return reply
            ledger = self._help_ledger()
            frequent = dict(ledger.frequent(chat_key))
            recent = ledger.recent(chat_key)
            docs.sort(key=lambda d: (
                -frequent.get(d.kind, 0),
                recent.index(d.kind) if d.kind in recent else 999))
            row = [(f"➡️ /{d.kind}", f"help {d.kind}")
                   for d in docs[:3]] + [("🏠 Home", "menu")]
        else:
            row = related_button_row(kind, public_only=public_only,
                                     platform=platform)
        if not row:
            return reply
        # Don't duplicate a row the reply already carries.
        existing = {str(data) for r in (reply.buttons or [])
                    for _label, data in r}
        row = [(label, data) for label, data in row
               if data not in existing or data == "menu"]
        if len(row) <= 1:
            return reply
        from ...social.chat.tgbot_buttons import actionable
        return actionable(
            str(reply.text), list(reply.buttons or []) + [row],
            session=str(getattr(reply, "session", "") or ""),
            session_edit=bool(getattr(reply, "session_edit", False)),
            media=getattr(reply, "media", None))

    def _record_command_outcome(self, kind: str, success: bool,
                                latency_s: float,
                                status: str = "") -> None:
        """Living-learning journal: one row per finished command.

        ``status="denied"`` records the access-path slice (true
        label: permission is never competence success/failure).
        Fail-open — learning telemetry never eats a reply."""
        try:
            from ...cognition.living_learning import record_action
            record_action(self.context, kind="command", name=kind,
                          success=success, latency_s=latency_s,
                          surface="chat", status=status)
        except Exception:  # noqa: BLE001
            pass

    def handle_control(self, text: str, chat_key: str,
                       message: Any = None, _no_stack: bool = False) -> str:
        """Control-command entry point: every PARSED command answers.

        The dispatch lives in :meth:`_handle_control_inner`; this
        wrapper is the no-empty class fix (owner order 2026-11-05,
        register #32: ``/sudo`` met total silence in the owner's
        WhatsApp self-chat — the kind had no parse entry, and several
        handler shapes return ``""` as a success sentinel). A parsed
        command whose dispatch produced an empty reply gets an
        honest plain-words fallback — named, journaled, never
        silent. The ``""` contract for a NON-command (parse None —
        ordinary chat text) is preserved untouched.
        """
        # Wave19 parity funnel: pending-input capture + no-silence
        # guard wrap the whole dispatch (handler re-enters here with
        # the guard set, so brain/help/empty post-processing stays).
        if message is not None and not _parity_inside.get():
            try:
                from ...social.chat.parity import (
                    DispatchContext, ParityDispatcher,
                    PendingCaptureStore)
                _disp = getattr(self, "_parity_dispatcher", None)
                if _disp is None:
                    def _parity_handler(_text, _ctx):
                        _msg = getattr(self, "_parity_message", None)
                        _tok = _parity_inside.set(True)
                        try:
                            return self.handle_control(
                                _text, _ctx.chat_id, message=_msg)
                        finally:
                            _parity_inside.reset(_tok)
                    def _parity_private_sender(_ctx, _text, _key):
                        # Wave20 remedy wiring: personal reply to the
                        # caller's private lane on the same platform
                        # (TG DM chat id == user id; WA DM == sender
                        # jid). Definitive False on a refused send;
                        # exceptions propagate as delivery-unknown so
                        # the dispatcher parks, never blind-resends.
                        _msg = getattr(self, "_parity_message", None)
                        _chat = getattr(_msg, "chat", None)
                        _plat = str(getattr(_chat, "platform", "") or "")
                        _uid = str(getattr(_msg, "sender_id", "") or "")
                        if not _plat or not _uid:
                            return False
                        _res = self.gateway.send(
                            _plat, ChatRef(platform=_plat, chat_id=_uid),
                            _text)
                        if getattr(_res, "ok", False):
                            return str(getattr(_res, "message_id", "")
                                       or True)
                        return False
                    # Wave23: NO room_sender here. handle_control's
                    # contract is return-the-reply: every caller
                    # (_run_control_command, card taps, button
                    # picks, pack dispatch, coremind, tools/control)
                    # delivers the return value, and the production
                    # caller sends it via _send_control_reply — the
                    # one lane that renders buttons/actionable
                    # payloads, replaces the progress message, honors
                    # the answer claim, and lets the gateway split
                    # long answers losslessly. Wiring a room sender
                    # (wave 21) self-delivered plain text around all
                    # of that, returned "" to callers, and on a
                    # non-delivering gateway replaced the reply with
                    # a held-parts notice — 48 suite failures + the
                    # WhatsApp menu session frame. The dispatcher
                    # still computes lossless parts/remedy flags;
                    # private/card remedy lanes stay wired below.
                    _ledger = None
                    try:
                        from ...core.failure_store import home_dir as _hd
                        from ...social.chat.route_router import (
                            SqliteDedupeLedger)
                        _state = _hd() / "state"
                        _state.mkdir(parents=True, exist_ok=True)
                        _ledger = SqliteDedupeLedger(
                            _state / "route_dedupe.db")
                    except Exception:  # noqa: BLE001 in-memory fallback
                        _ledger = None
                    _disp = self._parity_dispatcher = ParityDispatcher(
                        _parity_handler,
                        pending_store=PendingCaptureStore(),
                        delivered_probe=lambda _ctx: _control_deliveries.get(),
                        private_sender=_parity_private_sender,
                        card_sender=_parity_private_sender,
                        dedupe_ledger=_ledger)
                _plat = str(getattr(message.chat, "platform", "") or "").lower()
                _kind = str(getattr(message.chat, "kind", "") or "").lower()
                if "whatsapp" in _plat or _plat == "wa":
                    _surf = "whatsapp-group" if "group" in _kind else "whatsapp-dm"
                elif "discord" in _plat:
                    _surf = "discord"
                elif "telegram" in _plat or _plat.startswith("tg"):
                    _surf = "telegram-public" if "group" in _kind else "telegram-personal"
                else:
                    _surf = "cli"
                _known: tuple = ()
                try:
                    _known = self._group_surface().known_groups_for(
                        str(getattr(message, "sender_id", "") or ""))
                except Exception:  # noqa: BLE001 name-the-group optional
                    _known = ()
                _ctx = DispatchContext(
                    surface=_surf, tenant_id=chat_key, chat_id=chat_key,
                    user_id=str(getattr(message, "sender_id", "") or ""),
                    is_owner=self._is_operator(message),
                    is_group_admin=bool("group" in _kind
                                        and self._group_admin_ok(message)),
                    message_id=str(getattr(message, "message_id", "")
                                   or ""),
                    known_groups=_known)
                self._parity_message = message
                _outcome = _disp.handle(text, _ctx)
                return _outcome.reply
            except Exception as exc:  # noqa: BLE001 parity never eats dispatch
                record_failure("runtime.PartnerRuntime.parity_funnel", exc)
        from ...social.chat.control import parse_control as _parse
        delivered_before = _control_deliveries.get()
        # gapfix144 funnel progress: the timer arms before the
        # dispatch and the send step consumes the turn — a slow
        # command's working message is replaced in place by its
        # final render; a command that answered by sending during
        # dispatch settles the working message here instead.
        _command = _parse(text)
        _control_denied.set(False)
        _ll_started = time.monotonic()
        _progress_armed = False
        if _command is not None and _command.kind != "error" \
                and message is not None:
            _progress_armed = self._begin_command_progress(
                message, chat_key, _command) is not None
        # Wave17: plain (non-command) text may be an armed pulse
        # free-text edit answer; consume before brain, only when armed.
        if _command is None and message is not None and text.strip() \
                and not text.strip().startswith("/"):
            try:
                from ..morning_pulse import consume_pulse_edit_answer
                _grp = self._group_key_or_none(message)
                _res = consume_pulse_edit_answer(
                    self.context, text,
                    scope=f"group:{chat_key}" if _grp else "owner",
                    chat_key=chat_key,
                    actor_id=str(getattr(message, "sender_id", "") or ""))
                if _res.get("status") != "none":
                    if _res.get("buttons"):
                        from ...social.chat.tgbot_buttons import actionable
                        return actionable(_res["text"], _res["buttons"],
                                          session=_res.get("session", ""),
                                          session_edit=bool(_res.get("session")))
                    return _res.get("text", "")
            except Exception:  # noqa: BLE001 - never eat plain chat
                pass
        try:
            if _command is not None and message is not None:
                from ...social.chat.handler_containment import (
                    frame_for_command, handler_audience)
                _grp = self._group_key_or_none(message)
                _frame = frame_for_command(
                    _command.kind, _command.tail,
                    actor_id=str(getattr(message, "sender_id", "") or ""),
                    origin_chat_key=chat_key,
                    origin_kind="group" if _grp else "dm",
                    platform=(chat_key or "").partition(":")[0],
                    is_owner=self._is_operator(message),
                    is_group_admin=bool(_grp and self._group_admin_ok(message)))
                with handler_audience(_frame):
                    reply = self._handle_control_inner(
                        text, chat_key, message=message, _no_stack=_no_stack)
            else:
                reply = self._handle_control_inner(
                    text, chat_key, message=message, _no_stack=_no_stack)
        except Exception:
            if _progress_armed:
                self._finish_command_progress(
                    chat_key, ok=False, summary="interrupted")
            if _command is not None and _command.kind != "error":
                self._record_command_outcome(
                    _command.kind, False,
                    time.monotonic() - _ll_started)
            raise
        # Brain-gate central post-processing (H-1 / H-2): this wrapper
        # is the ONE return point for parsed commands, so the honest
        # note and the digest pass live here — not in each of the
        # chain's handlers (499 kind branches at 95452d6). Needs-brain + no model: append no_model_note(kind)
        # once (handlers that already appended it are not doubled).
        # Needs-brain + model + a DIGEST_PASS_KIND (search/research/
        # download/play): run the generic digest/repair pass; a failed
        # pass keeps the raw reply plus digest_failed_note.
        if isinstance(reply, str) and reply.strip():
            try:
                from .brain_dispatch import (
                    apply_brain_pass,
                    digest_failed_note,
                    digest_applies,
                    gate_decision,
                    no_model_note,
                )
                _dec = gate_decision(self.context)
                if _dec is not None and _dec.mode == "needs_brain":
                    if not _dec.brain_available:
                        _note = no_model_note(_dec.kind)
                        if _note not in reply:
                            reply = f"{reply}\n\n{_note}"
                    elif digest_applies(_dec.kind, reply,
                                        self.context,
                                        mode=_dec.mode):
                        try:
                            _chat = self._ref_from_key(chat_key)
                        except Exception:  # noqa: BLE001 - chat ref is a bonus
                            _chat = None
                        _digested, _attempted = apply_brain_pass(
                            _dec.kind, self, self.context, reply,
                            chat=_chat, question=text)
                        if _digested is not None:
                            reply = _digested
                        elif _attempted:
                            _fnote = digest_failed_note()
                            if _fnote not in reply:
                                reply = f"{reply}\n\n{_fnote}"
            except Exception:  # noqa: BLE001 - post-processing never eats a reply
                pass
        command = _command
        if command is None:
            # Unknown slash: a did-you-mean card when configured
            # (plain text keeps the "" contract — conversation).
            # But NOT when the inner dispatch already answered:
            # a button stamp (draft/cardtap — the stamp is one
            # "word", not a catalog kind, so parse_control returns
            # None for it) or a plugin-claimed kind routes in the
            # inner dispatch and produces a reply, and a
            # send-during-dispatch answer ("") is an answer too.
            # Overwriting either with the unknown card made every
            # /draft:<action>:<id> review tap a dead tap. Only a
            # dispatch that produced nothing at all falls through
            # to the card — a genuinely unknown slash still gets
            # it (the inner dispatch returns "" for one).
            _answered = (
                (isinstance(reply, str) and reply.strip())
                or (not isinstance(reply, str)
                    and str(getattr(reply, "text", "") or "").strip())
                or _control_deliveries.get() > delivered_before)
            if not _answered and text.strip().startswith("/") \
                    and message is not None:
                with contextlib.suppress(Exception):
                    unknown = self._help_unknown_reply(
                        text, chat_key, message)
                    if unknown is not None:
                        return unknown
            return reply
        if command.kind == "error":
            # Bare /start parses as an arity error (it needs a
            # platform) but the inner dispatch serves it as the
            # menu trigger — its first-run row still applies.
            if text.strip() == "/start" and reply:
                with contextlib.suppress(Exception):
                    reply = self._help_first_run_row(
                        reply, chat_key, message)
            return reply
        empty = reply is None or (
            isinstance(reply, str) and not reply.strip()) or (
            not isinstance(reply, str)
            and not str(getattr(reply, "text", "") or "").strip())
        if not empty:
            # Helpdesk bookkeeping: usage ledger + onboarding
            # progress, first-run Start-here, next-step row.
            # Best-effort — never eats or breaks a reply.
            with contextlib.suppress(Exception):
                self._help_note_use(command.kind, chat_key, message)
            if text.strip() == "/start":
                with contextlib.suppress(Exception):
                    reply = self._help_first_run_row(
                        reply, chat_key, message)
            with contextlib.suppress(Exception):
                reply = self._help_next_step(
                    reply, command.kind, chat_key, message)
            self._record_command_outcome(
                command.kind, not _control_denied.get(),
                time.monotonic() - _ll_started,
                status="denied" if _control_denied.get() else "")
            return reply
        if _control_deliveries.get() > delivered_before:
            # The handler answered by SENDING during this dispatch
            # (the _send_long_checked discipline: "" means the answer
            # was delivered; a failed delivery returns its own ⚠️
            # note, never ""). The #32 law targets silence, not a
            # delivered answer — converting this "" would post a
            # false "bug on my end" after a successful send (the
            # self-sending shape: /vision, /code, /search, /swarm,
            # /evolve, long reports — nav audit, Devon half).
            # modnoreply: a send-during-dispatch answer must also
            # leave an ANSWER CLAIM in the shared ledger, so the
            # sibling's failover sweep (step 1) can prove it. The
            # text-reply path records its claim in
            # _send_control_reply; this branch is the "" shape, so
            # without this call a theatre answer (mute/kick/ban)
            # is unprovable and the sweep re-executes it on the
            # sibling once the claim expires. Recording never
            # raises and never eats the reply.
            if message is not None:
                with contextlib.suppress(Exception):  # bookkeeping never eats a reply
                    self._record_command_answer(message)
            if _progress_armed:
                # The answer is in the messages the handler sent;
                # the working message gets its terminal line.
                self._finish_command_progress(chat_key, ok=True)
            self._record_command_outcome(
                command.kind, not _control_denied.get(),
                time.monotonic() - _ll_started,
                status="denied" if _control_denied.get() else "")
            return reply
        from ...social.chat.expression import (
            MEDIA_DELIVERED_KINDS,
            REACTION_GIF_COMMANDS,
        )

        if command.kind in MEDIA_DELIVERED_KINDS \
                or command.kind in REACTION_GIF_COMMANDS:
            # These handlers answer by SENDING media — the
            # GIF / sticker / reaction WAS the reply, and ""
            # is the only shape their success takes (see
            # expression.MEDIA_DELIVERED_KINDS).  The #32 law
            # targets silence, not a delivered media message;
            # converting this "" into the fallback text would
            # post a false "bug on my end" after every
            # successful send (probe-proven on /gif, 2026-11-05).
            if _progress_armed:
                # The media WAS the reply: settle the funnel's
                # working message (delete it when posted, cancel
                # the timer when not) instead of leaving a zombie
                # ⏳ after the media.
                self._discard_command_progress(message, chat_key)
            return reply
        try:
            record_failure(
                "runtime.PartnerRuntime.handle_control:empty_reply",
                ValueError(
                    f"/{command.kind} produced an empty control reply "
                    f"(chat {chat_key})"))
        except Exception as exc:  # noqa: BLE001 - journaling never breaks a reply
            _log.debug("empty-reply journal failed: %s", exc)
        return (
            f"/{command.kind} ran but produced no reply — that's a "
            f"bug on my end, not something you did. "
            f"/help {command.kind} shows what it should do.")

    def _handle_control_inner(self, text: str, chat_key: str,
                              message: Any = None,
                              _no_stack: bool = False) -> str:
        """Parse + dispatch one control command (or a stack). Returns the reply.

        A stacked message (one command per line — see
        ``split_command_stack``) runs its steps in order via
        :meth:`_run_command_stack` and returns one combined reply.
        ``_no_stack`` is set by the stack runner itself: a ``{prev}``
        expansion may contain newlines from a previous step's output,
        and those must never re-split into injected commands.

        A registered kind that has no dispatch branch can only happen through
        a code inconsistency (``parse_control`` only returns registered kinds);
        it falls back to an ``"unknown command /<kind>"`` reply rather than
        raising, so chat never dies on a dispatch-table gap.
        """
        from ...social.chat.control import (
            CONFIRMABLE_COMMANDS,
            GAME_START_COMMANDS,
            TELEGRAM_CLEANUP_KINDS,
            TELEGRAM_P5_KINDS,
            WHATSAPP_UNSUPPORTED_KINDS,
            ControlCommand,
            caller_may_run,
            detailed_help,
            parse_control,
            public_menu_text,
        )
        from ..power import power_mode_for

        # Bare /start is a menu trigger, not the /start <platform>
        # hot-start (which needs an argument). Checked before
        # parse_control, which would error on the missing argument.
        if text.strip() == "/start":
            # Personal bot (owner-only surface): the hub card, whose
            # inline buttons the adapter derives from the card's
            # header (gated path) / the hub origin (personal path).
            # Everywhere else the public menu stays — the gated bot
            # never shows owner-only tools to anyone.
            _platform = (chat_key or "").partition(":")[0].strip().lower()
            if _platform == "telegram-personal":
                from ...social.chat.hub import hub_text
                return hub_text()
            if _platform in ("whatsapp", "wa"):
                # WhatsApp /start lands on the same live menu
                # session as /menu (buttons completion repair,
                # 2026-11-11): the session render is authored
                # per-platform (the whatsapp section tree), its
                # keyboards ride the bridges' interactive form, and
                # it is the button-bearing frame — the text-only
                # WhatsApp menu below is the fallback for contexts
                # the session cannot serve (no inbound message,
                # buttonless surface), never the /start answer a
                # real message gets.
                _menu_cmd = parse_control("/menu")
                if _menu_cmd is not None:
                    _home = self._menu_session_reply(
                        message, chat_key, _menu_cmd)
                    if _home is not None:
                        return _home
                from ...social.chat.control import help_menu
                return help_menu("whatsapp")
            # Telegram /start is the same front door as /menu
            # (presentation Phase 2, 2026-11-11): the live session
            # home serves it wherever the session can serve — the
            # helper applies the gated/public split, so a stranger
            # on the gated bot gets the public subset composed the
            # same way — and the designed text menu
            # (public_menu_text, the same composition in text
            # form) remains the answer where it cannot (no inbound
            # message, buttonless surface).
            _menu_cmd = parse_control("/menu")
            if _menu_cmd is not None:
                _home = self._menu_session_reply(
                    message, chat_key, _menu_cmd)
                if _home is not None:
                    return _home
            return public_menu_text()

        # Natural phrasing for the representation review: "/how did I do"
        # Natural phrasing for the representation review: "/how did I do"
        # (and variants) routes to the review command.  Checked before
        # parse_control because multi-word kinds aren't slash commands.
        _how = text.strip().lower().rstrip("?").rstrip()
        if _how in ("/how did i do", "/how did i do?",
                    "how did i do", "how did i do?"):
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_review("", chat_key=chat_key)

        # Natural phrasing for the representation lookup: "what did you
        # tell X for me?" (and variants) routes to the ledger lookup.
        # Same owner-only gate as /review — the ledger is the owner's
        # private record of what Devon did on their behalf.
        from ...tools.representation import (
            format_lookup,
            parse_representation_lookup,
        )
        _who = parse_representation_lookup(text)
        if _who is not None:
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...cognition.representation import _ledger_for

            try:
                ledger = _ledger_for(
                    getattr(self, "context", None)
                    and getattr(self.context, "settings", None))
                recs = ledger.lookup(counterparty=_who, limit=10)
                ledger.audit(None, "owner", "read",
                             f"lookup counterparty={_who}:"
                             f" {len(recs)} records")
                return format_lookup(recs, _who)
            except Exception as exc:  # noqa: BLE001 — never breaks chat
                return f"couldn't pull that up: {exc}"

        # Natural phrasing for group health: "how is <group>
        # doing?" / "is <group> growing?" / "what is <group>
        # talking about?" — the group must be one Devon serves,
        # checked against the store, so the question never steals
        # an unrelated one. Routes to /ghealth, so the same admin
        # gate applies.
        from ...tools.group_health import parse_group_health_question

        _gh_parsed = None
        try:
            _gh_surface = self._group_surface()
            _gh_known: list[str] = []
            for _gh_key in (
                    getattr(_gh_surface.store, "data", None) or {}):
                _gh_entry = _gh_surface.store.group(_gh_key)
                _gh_known.append(str(
                    _gh_entry.get("title")
                    or _gh_entry.get("name") or _gh_key))
                _gh_known.append(str(_gh_key))
            _gh_parsed = parse_group_health_question(text, _gh_known)
        except Exception:  # noqa: BLE001 — no surface, no hook
            _gh_parsed = None
        if _gh_parsed is not None:
            # Every intent routes to the same report — it carries
            # the growth numbers and the topic clusters alike.
            _, _gh_name = _gh_parsed
            return self._control_ghealth(_gh_name, message)

        # The photo NL hook used to live here — but plain text
        # never reaches the control dispatch, so "open this photo
        # ..." did nothing, and the parser intercepted slash
        # "/photo edit <id> <op> ..." first, truncating it to
        # "edit <id>" before the dispatch ever saw the op. It now
        # lives in _photo_surface_hook, called from _process_inner
        # where NL flows; slash /photo goes through the kind
        # dispatch below, untouched.

        # Natural phrasing for the Studio extensions: "install this
        # extension <path.zip>" / "studio theme <name>" / "studio
        # extensions" — matched only when the text names the
        # Studio's extensions or a theme, or a .zip package to
        # install, so the question never steals an unrelated one.
        # Owner-only, like /extensions.
        from ...tools.studio_extensions import parse_studio_request

        _studio_parsed = None
        try:
            from ...studio.store import StudioStore

            _home = getattr(
                getattr(self.context, "settings", None), "home", None)
            _reader = StudioStore(
                home=str(_home) if _home else None).reader()
            _known = [(str(row.id), row.name)
                      for row in _reader.installed()]
            _studio_parsed = parse_studio_request(text, _known)
        except Exception:  # noqa: BLE001 — no store, no hook
            _studio_parsed = None
        if _studio_parsed is not None:
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            _verb, _ref = _studio_parsed
            if _verb == "install":
                return self._control_extensions(
                    f"install {_ref}", message)
            if _verb == "theme":
                return self._control_extensions(
                    f"theme {_ref}", message)
            return self._control_extensions("", message)

        # Natural phrasing for the wiki: "what does the wiki say
        # about <page>?" / "search the wiki for <words>" — a read
        # matches only a page the wiki actually holds, so the
        # question never steals an unrelated one. Owner-only, like
        # /wiki.
        from ...tools.wiki import parse_wiki_question

        _wiki_parsed = None
        try:
            from pathlib import Path as _Path

            from ...wiki.store import WikiStore

            _home = getattr(
                getattr(self.context, "settings", None), "home_path", None)
            _wstore = (WikiStore(_Path(_home) / "wiki" / "wiki.json")
                       if _home else WikiStore())
            _known = [(page.slug, page.title)
                      for page in _wstore.list_pages()]
            _wiki_parsed = parse_wiki_question(text, _known)
        except Exception:  # noqa: BLE001 — no store, no hook
            _wiki_parsed = None
        if _wiki_parsed is not None:
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            _verb, _ref = _wiki_parsed
            if _verb == "search":
                return self._control_wiki(f"search {_ref}", message)
            return self._control_wiki(f"read {_ref}", message)

        # Film / motion / artist in plain words live in
        # _film_surface_hook, not here: plain text never reaches
        # the control dispatch, so a hook here could never fire
        # for natural language (it only ever saw slash text).

        # Living-card taps (Living Chat P2): a card button's
        # payload is a fencing stamp, not a command —
        # "cardtap <card_id> <revision> <index>". Checked before
        # the catalog parse (the stamp is deliberately NOT a
        # catalog kind): resolution reads the DURABLE card, so a
        # tap cut at a superseded revision answers with the
        # current card state instead of executing stale intent,
        # and the first tap after a restart resolves exactly
        # like the last one before it.
        _tap = _CARD_TAP_RE.match(text.strip())
        if _tap is not None:
            return self._living_card_tap(
                _tap.group(1), int(_tap.group(2)),
                int(_tap.group(3)), chat_key, message=message)

        # Draft-review taps (WS3 P2): a review card's button payload
        # — "draft:<action>:<id>" — is a button stamp, not a catalog
        # command (same shape as cardtap above). The tap routes to
        # the drafts organ's own callback router with the runtime's
        # queue/publisher/scheduler. Owner-only: a tap never grants
        # more than typing would, and posting is the owner's act.
        if _DRAFT_CALLBACK_RE.match(text.strip()):
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._draft_callback(
                text.strip(), chat_key, message=message)

        # /proposals <verb> …: see _PROPOSALS_SUB_RE — the
        # subcommands (including the list buttons' taps, which
        # re-enter as exactly this text) are routed here so the
        # FULL tail reaches _proposals_command; the parse
        # dispatch below would hand it only the first word.
        # Owner-only, same refusal as the draft taps: deciding a
        # proposal is the owner's act.
        _prop = _PROPOSALS_SUB_RE.match(text.strip())
        if _prop is not None and _prop.group(1).split(None, 1)[0].lower() \
                in _PROPOSALS_VERBS:
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            # A deny of an upgrade ticket with no reason in the
            # tail cannot complete — UpgradeQueue.deny requires
            # one, and the proposals list's Deny button carries
            # only "deny <id>" (its payload budget has no room
            # for a reason). Arm the reason ask for this chat
            # instead of failing the tap: the prompt names the
            # ticket, and the owner's next message completes the
            # denial through deny() itself (see
            # _proposal_ask_answer — the draft Schedule/Edit
            # two-step shape). A typed bare deny arms the same
            # ask: one handler, one behaviour.
            _ask = self._proposal_deny_ask_prompt(_prop.group(1),
                                                  chat_key)
            if _ask is not None:
                return _ask
            _handled = self._proposals_command(_prop.group(1))
            if _handled is not None:
                return _handled

        # /cognition, /agency, /autonomy, /braineval (+ the
        # failure-loop proposals under /proposals cognition): control-
        # catalog kinds (CONTROL_COMMANDS + COMMAND_DETAILS), routed
        # through this pre-parse interception — the same shape as
        # /proposals above — so the FULL tail reaches the handler
        # instead of only the first word the parse dispatch would
        # hand it. Owner-only: these inspect/act on Devon's own
        # cognition and autonomy dial.
        _cog = re.match(
            r"^/(cognition|agency|autonomy|braineval)\b\s*(.*)$",
            text.strip(), re.IGNORECASE | re.DOTALL)
        if _cog is not None:
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            _verb, _tail = _cog.group(1).lower(), _cog.group(2).strip()
            if _verb == "cognition":
                return self._control_cognition(_tail, chat_key=chat_key)
            if _verb == "agency":
                return self._control_agency(_tail, chat_key=chat_key)
            if _verb == "autonomy":
                return self._control_autonomy(_tail, chat_key=chat_key)
            return self._control_braineval(_tail, chat_key=chat_key)
        _prop_cog = re.match(r"^/proposals\s+cognition\b\s*(.*)$",
                             text.strip(), re.IGNORECASE | re.DOTALL)
        if _prop_cog is not None:
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_cognition(
                "proposals " + _prop_cog.group(1).strip(),
                chat_key=chat_key)

        # Command stacking: one message, one command per line (see
        # split_command_stack). Checked before the single-command parse
        # so a stack whose first line would fail the whole-text arg
        # count (e.g. /status followed by /mood) still stacks.
        if not _no_stack:
            from ...social.chat.control import MAX_STACK_DEPTH, split_command_stack
            _segments = split_command_stack(text)
            if _segments is not None and len(_segments) > 1:
                if MAX_STACK_DEPTH and len(_segments) > MAX_STACK_DEPTH:
                    return (f"stack too deep: {len(_segments)} commands, "
                            f"max is {MAX_STACK_DEPTH} — split it into "
                            "smaller stacks. Nothing ran.")
                return self._run_command_stack(_segments, chat_key, message)

        command = parse_control(text)
        if command is None:
            # Plugin-contributed commands the bridge never registered
            # into CONTROL_COMMANDS (register_dynamic_command is the
            # bridge's sync-time option, not a requirement): if the
            # bridge claims this /kind, it is a command, not chat.
            _stripped = text.strip()
            if _stripped.startswith("/"):
                _rest = _stripped[1:].strip()
                _words = _rest.split(None, 1)
                if _words:
                    _kind = _words[0].lower().partition("@")[0]
                    _tail = _words[1].strip() if len(_words) > 1 else ""
                    _arg = _tail.split()[0] if _tail else ""
                    _is_owner = True if message is None \
                        else self._is_operator(message)
                    _reply = self._plugin_dispatch(
                        _kind, _arg, _tail, message,
                        is_owner=_is_owner)
                    if _reply is not None:
                        return _reply
            return ""  # not actually a control command; let normal flow handle it
        kind, arg = command.kind, command.arg
        if kind == "error":
            return arg

        # Bare /menu is a menu trigger, not /list (which would leak the
        # owner-only catalog to non-owners). /menu <group> still goes to
        # list_catalog below — and the telegram-bot gate redirects it.
        if kind == "menu" and not command.tail:
            # The live menu session's home is the /menu answer on
            # every button surface, WhatsApp included (buttons
            # completion repair, 2026-11-11): the session render
            # was authored per-platform all along and WhatsApp's
            # keyboards ride the bridges' interactive form — but
            # this branch used to return the text-only WhatsApp
            # frame BEFORE the session was consulted, so the exact
            # command the owner uses never carried a button there.
            # The session helper self-gates (no inbound message,
            # buttonless surface → None); only then do the text
            # paths below answer.
            home = self._menu_session_reply(message, chat_key, command)
            if home is not None:
                return home
            # WhatsApp keeps its OWN text menu as that fallback
            # (owner rule): never the Telegram-shaped public menu
            # on this surface.
            if (chat_key or "").partition(":")[0].strip().lower() \
                    in ("whatsapp", "wa"):
                from ...social.chat.control import help_menu
                return help_menu("whatsapp")
            return public_menu_text()

        # The originating surface, from the chat key — one computation,
        # used by the grant denial below, the SMS surface gate and the
        # catalog dispatch (all surface decisions key off it).
        platform = (chat_key or "").partition(":")[0].strip().lower()

        # Capability grant: every command checks the caller's grant —
        # deny without grant. message=None means an internal call
        # (tour/heal/self-heal probe), which runs as the owner.
        is_owner = True if message is None else self._is_operator(message)
        # Group governance decisions (approve/deny of treasury
        # proposals) are the GROUP's commands, not the owner's: in
        # a group chat the grant passes and the handler enforces
        # the admin rule — a proposal the bot itself posted in the
        # room must be decidable in the room (owner report
        # 2026-11-07: the public surface refused the very /approve
        # its own gift proposal instructed). Group-admin commands
        # (/vcf) pass the same way, for the same reason: the
        # handler's admin gate is the authority in the room —
        # without this pass a non-owner admin's handler path is
        # unreachable and the command is dead for admins
        # (owner report 2026-11-10).
        from ...social.chat.control import (
            GROUP_ADMIN_COMMANDS,
            GROUP_DECISION_COMMANDS,
            private_reply_required,
        )

        _group_decision = (
            kind in GROUP_DECISION_COMMANDS
            and message is not None
            and self._group_key_or_none(message) is not None)
        _group_admin = (
            kind in GROUP_ADMIN_COMMANDS
            and message is not None
            and self._group_key_or_none(message) is not None)
        if not caller_may_run(kind, is_owner, command.tail) \
                and not _group_decision and not _group_admin:
            # Stranger + personal scope: honest denial naming the
            # real reason (the command is the owner's), on every
            # surface alike. The owner never reaches here — identity
            # authorizes her controls everywhere. True-label mark
            # for the learning journal (access-path slice).
            _control_denied.set(True)
            return "that one's just for the owner."

        # Privacy without refusal: a personal reply asked for in a
        # group still RUNS — its answer is delivered privately
        # (ephemeral in-group → DM → pointer, the ladder in
        # _send_control_reply) instead of landing in the room.
        # Public commands and document continuations answer in
        # place; their content already belongs to the room.
        if message is not None \
                and self._group_key_or_none(message) is not None \
                and private_reply_required(kind, command.tail) \
                and isinstance(getattr(message, "meta", None), dict) \
                and str(getattr(message, "sender_id", "") or ""):
            message.meta["ephemeral_reply"] = {
                "user_id": str(message.sender_id)}

        # Per-chat feature gate: the shared choke point for every slash
        # command that reaches dispatch — owner DM, public bot, stack
        # steps (each re-enters here), direct handle_control calls. A
        # disabled feature in this chat never runs; the caller gets the
        # honest refusal, not silence and not a run. /chatmode itself is
        # exempt (it is the control plane). message=None is an internal
        # probe (tour/heal), not chat traffic — it bypasses the gate so
        # probes measure the command, not the chat's toggles.
        if message is not None and kind != "chatmode":
            _feature = _chat_modes_feature_for(kind)
            if (_feature is not None
                    and _chat_modes_is_feature_disabled(chat_key, _feature)):
                return _chat_modes_disabled_reply(_feature)
            # Per-game toggle (D5): a single game off in this chat —
            # the game-specific slash command (e.g. /chess) is refused
            # honestly; /game <name> is gated in _control_game, plain
            # moves in _route_game_move.
            from ...social.chat.control import GAME_COMMANDS as _GAME_CMDS
            if (kind in _GAME_CMDS
                    and _chat_modes_is_game_disabled(chat_key, kind)):
                return _chat_modes_game_disabled_reply(kind)

        # Confirm-flow gate for CONFIRMABLE commands (quit/forget):
        # bare request → prompt + store; confirm → dispatch with the
        # stored original tail; cancel/expired → honest message.
        if kind in CONFIRMABLE_COMMANDS:
            reply, proceed, effective = self._confirm_gate(
                kind, command.tail, chat_key, message=message)
            if not proceed:
                return reply or ""
            command = ControlCommand(
                kind=kind,
                arg=effective.split()[0] if effective.strip() else "",
                tail=effective)

        # Progression-gated commands: beating challenges unlocks commands.
        # Checked before dispatch; the owner bypasses (their capabilities
        # come from role config — progression is additive for players only).
        locked = self._progression_gate(kind, message)
        if locked is not None:
            return locked

        # WhatsApp has no per-person mute (owner ruling
        # 2026-11-04): the mute family's handlers bottom out in
        # admin_restrict / admin_unrestrict, which WhatsApp
        # cannot execute — a command the platform can't run
        # doesn't sit on its surface.  Typed anyway (group or
        # DM), it gets the platform truth in one line, here at
        # dispatch: it never enters _mod_run or the warn
        # machinery, and no moderation attempt is audited for
        # an execution the platform cannot perform.
        if platform in ("whatsapp", "wa") \
                and kind in WHATSAPP_UNSUPPORTED_KINDS:
            if kind in TELEGRAM_CLEANUP_KINDS:
                # Member cleanup is Telegram machinery: it
                # reads Telegram's member list and its
                # deleted-account markers.  WhatsApp exposes
                # neither — same platform-truth treatment as
                # the mute family, its own line.
                return ("group cleanup is a Telegram tool — "
                        "WhatsApp gives me no member list to "
                        "scan and no deleted-account markers "
                        "to find.")
            if kind in TELEGRAM_P5_KINDS:
                # The §16 P5 kinds are Telegram affordances
                # (member tags, channel-identity bans, reaction
                # wipes, boosts) — WhatsApp has none of the
                # four systems underneath them.
                return ("that's a Telegram tool — WhatsApp "
                        "has no member tags, channel posts, "
                        "reaction wipes or boosts to run it on.")
            if kind == "slowmode":
                # Slow mode is a Telegram group setting —
                # WhatsApp groups don't have it at all.
                return ("WhatsApp groups don't have slow mode — "
                        "that's a Telegram setting. Nothing "
                        "changed.")
            return ("WhatsApp has no per-person mute — a "
                    "member here can only be removed, or left "
                    "as they are.")

        # SMS fallback surface (build-map #19): restricted command set over
        # SMS — games, media, exec and everything heavy get an honest
        # "needs the app" reply instead of running.
        if platform == "sms":
            from ...social.chat.sms import SMS_BLOCKED_REPLY, sms_allows

            if not sms_allows(kind):
                return SMS_BLOCKED_REPLY

        # Brain gate (braindispatch, gapfix159): the brain in front of
        # dispatch. Classifies this kind from the live chain + live
        # registry and records the decision on context.extras for the
        # handler to read. Standalone kinds run exactly as before —
        # the gate itself makes zero model calls and never changes a
        # reply. Needs-brain kinds with no model follow the owner's
        # no-model ruling (NO_MODEL_BEHAVIOUR in brain_dispatch.py:
        # "answer" — deterministic part + honest note). The HOLD
        # branch below is the one-line flip: it only fires when the
        # switch is set to "hold".
        from .brain_dispatch import consult_brain
        # A runtime assembled without __init__ (a test fixture that
        # hand-wires a brain — the same case _get_brain_gate covers)
        # has no .context; consult_brain is built to take None (no
        # router reads as no brain, and there are no extras to record
        # the decision on), so read it defensively instead of dying
        # here. With a context present the decision is unchanged.
        _brain_decision = consult_brain(
            kind, self, getattr(self, "context", None))
        if _brain_decision.hold:
            return ""

        # Default chat ref for every dispatch branch.  Several branches
        # (miniapp/gtrip/upgrade/...) rebind `chat` from the message for a
        # richer ref; branches that don't (watch/aeo/passport/...) previously
        # crashed with UnboundLocalError.  This default keeps them working.
        chat = self._ref_from_key(chat_key)

        # Reply-first long verbs (slice 36): a live chat turn never
        # blocks on a minutes-long verb — the job runs on a background
        # thread behind one ack and the result lands in this chat when
        # it finishes. Internal calls (message=None: tour/heal probes,
        # CLI, tests) and an explicit --sync stay synchronous, as do
        # the fast sub-paths (see chat_jobs.LONG_CHAT_VERBS). This
        # sits after every gate above (grant, feature, confirm,
        # progression, platform, SMS, brain) so a backgrounded verb
        # went through exactly the checks the sync path would.
        if kind in LONG_CHAT_VERBS:
            command, text, _sync = strip_sync_flag(command, text)
            kind, arg = command.kind, command.arg
            if not _sync:
                _async_ack = maybe_async_chat_job(
                    self, command, text, chat_key, message)
                if _async_ack is not None:
                    return _async_ack

        if kind == "jobs":
            # Background chat jobs (slice 36): status / cancel / collect.
            return self._control_jobs(command.tail or arg, chat_key=chat_key)

        if kind in {"list", "commands", "menu"}:
            # wave 68: /list — every executable chat command, categorized
            # with a one-line "what it does"; /list <group> filters.
            # The render is audience-filtered: a group/stranger sees
            # the PUBLIC list only (the full catalog names owner-only
            # commands that must never be advertised to a room); the
            # owner's DM on any surface sees the full catalog.
            #
            # Surfaces with buttons + text edit get the LIVE menu
            # instead (2026-11-06 menufix; groups joined it under
            # the 2026-11-07 paging law): one message, paged in
            # place via the menu session — the catalog text below
            # stays the path for WhatsApp and buttonless surfaces.
            session_reply = self._menu_session_reply(
                message, chat_key, command)
            if session_reply is not None:
                return session_reply
            from ...social.chat.control import list_catalog
            return list_catalog(
                arg, public_only=self._audience_public_only(
                    message, chat_key))
        if kind == "help":
            # wave 67: detailed help — /help for the catalog,
            # /help <command> for one command's full page, /help budget
            # etc. for topic pages.
            # Bare /help inside a GROUP lists what is available in
            # that group — member and admin surfaces alike, from the
            # group's live state (owner order 2026-11-03).  A topic
            # still gets its full command page.  The group check
            # comes FIRST on every surface: on WhatsApp the
            # platform check below used to pre-empt it, so a
            # WhatsApp group got the DM menu and group help was
            # unreachable there (command census, gap #5).
            if not (arg or command.tail) \
                    and self._group_key_or_none(message) is not None:
                return self._control_group_help(message)
            # A bare /help on a buttons+edit surface opens the same
            # live menu home as /menu (2026-11-07 paging law): the
            # catalog's front door pages inside one message instead
            # of arriving as the multi-message text dump. A topic
            # keeps its full command page below; the session helper
            # self-gates (WhatsApp, buttonless, message=None keep
            # the paths they have always had).
            if not (arg or command.tail):
                session_reply = self._menu_session_reply(
                    message, chat_key, command)
                if session_reply is not None:
                    return session_reply
            # WhatsApp gets its OWN menu (owner rule): the bare catalog
            # on WhatsApp serves the WhatsApp-native, text-first menu —
            # control.help_menu existed for exactly this but had no
            # production caller, so WhatsApp users got the
            # Telegram-styled catalog. Topic pages stay detailed_help
            # (content; the outbound formatter converts per platform).
            if platform in ("whatsapp", "wa") and not (arg or command.tail):
                from ...social.chat.control import help_menu
                return help_menu("whatsapp")
            # The FULL tail is the topic (arg is only its first
            # word — /help save a song used to search "save").
            topic = (command.tail or arg or "").strip()
            public_only = self._audience_public_only(message, chat_key)
            if topic.lower() == "gaps":
                if public_only:
                    return detailed_help(
                        topic, public_only=True)
                from ...social.chat.helpdesk import render_gaps
                return render_gaps(self._help_ledger())
            from ...social.chat.control import COMMAND_DETAILS
            if topic and topic.lower().lstrip("/") \
                    not in COMMAND_DETAILS:
                # Multi-word / unknown topic: intent search with
                # actionable buttons per hit (+ Home).
                return self._help_search_reply(
                    topic, chat_key, message)
            return detailed_help(topic, public_only=public_only)

        if kind == "tour":
            # smoke-test every command with safe read-only probes.
            return self._control_tour(command.tail or arg, chat_key=chat_key)

        if kind == "heal":
            # self-healing loop: diagnose + auto-fix broken commands.
            return self._control_heal(command.tail or arg, chat_key=chat_key)

        if kind == "errors":
            # error ledger + learned-fix KB, human-readable (owner-only).
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_errors(command.tail or arg,
                                        chat_key=chat_key)

        if kind == "diagnose":
            # error doctor over a pasted traceback or the last incident.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_diagnose(command.tail or arg,
                                          chat_key=chat_key)

        if kind == "profile" and (command.tail or arg or "").strip().split(
                maxsplit=1)[0:1] and (command.tail or arg).strip().split(
                maxsplit=1)[0].lower() in (
                "list", "show", "switch", "create", "delete"):
            # profile-runtime: switchable per-person profile verbs;
            # bare /profile keeps the env-tune meaning below.
            return self._control_profile(command.tail or arg, chat_key=chat_key)
        if kind == "profile":
            # wave 86: the profile-aware runtime, in chat (owner-only —
            # control commands never reach non-operators)
            from ...core.runtune import build_tune

            tune = self.context.extras.get("tune") or build_tune(self.settings)
            p = tune.profile
            lines = [
                f"running on: {p.kind} ({p.detail}) — {p.cpu} cores, "
                f"{p.memory_mb // 1024 if p.memory_mb else '?'} GB",
                f"threads {tune.threads} · vcpus {tune.vcpu_min}/{tune.vcpu_target}/{tune.vcpu_max} "
                f"· chats {tune.max_parallel_chats} · downloads "
                f"{tune.max_concurrent_downloads}×{tune.max_download_mb:g}MB",
                f"memory {tune.context_budget_tokens:,} tokens ({tune.memory_pressure}) · "
                f"missions {tune.mission_max_concurrent}@{tune.mission_autonomy:.0%} · "
                f"model pref {tune.model_pref}",
                "override: runtime.<knob> in config or NM_RUNTIME_<KNOB>",
            ]
            return "\n".join(lines)

        if kind == "quit":
            threading.Thread(target=self.stop, name="partner-quit", daemon=True).start()
            return "shutting down. the rest of you is on disk."

        if kind == "status":
            return self._control_status(command.tail or "")

        if kind == "syshealth":
            # System health is owner-only, like /errors: it names
            # live infrastructure state. NOT /health — that is
            # patient health.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_syshealth(command.tail or "")

        if kind == "ping":
            return self._control_ping(message)

        if kind == "sudo":
            return self._control_sudo(command.tail, message)

        if kind == "pair":
            return self._control_pair(command.tail, chat_key=chat_key,
                                      message=message)

        if kind in ("massreact", "pollvote", "chfollow"):
            # §14 mass tools over the §15 pool — owner-only like
            # /pair (control dispatch never reaches non-operators).
            return self._control_mass(kind, command.tail)

        if kind == "obroadcast":
            # §20b owner broadcast — owner-only like the mass tools.
            return self._control_obroadcast(command.tail)

        if kind == "relay":
            # Cross-platform relay (§6 #2) — owner-only like the
            # mass tools; needs the message for the source.
            return self._control_relay(command.tail, message)

        if kind == "radar":
            # Status/story radar (census §6 #3) — owner-only like
            # the mass tools; a read of the local vault, so the
            # standing stop does not halt it.
            return self._control_radar(command.tail)

        if kind == "contact":
            # Per-contact total recall brief (census §6 #5) —
            # owner-only like the mass tools; a read of the vault
            # + live per-chat history, so the standing stop does
            # not halt it.
            return self._control_contact(command.tail, message)

        if kind == "rules":
            return self._control_rules(message)

        if kind == "member":
            return self._control_member(arg, message)

        if kind == "glog":
            return self._control_glog(arg, message)

        if kind == "setlog":
            return self._control_setlog(arg, message)

        if kind == "unsetlog":
            return self._control_unsetlog(arg, message)

        if kind == "log":
            return self._control_log(arg, message)

        if kind == "nolog":
            return self._control_nolog(arg, message)

        if kind == "lock":
            return self._control_lock(arg, message)

        if kind == "unlock":
            return self._control_unlock(arg, message)

        if kind == "locks":
            return self._control_locks(arg, message)

        if kind == "strikes":
            return self._control_strikes(arg, message)

        if kind == "recheck":
            return self._control_recheck(message)

        if kind == "joinq":
            return self._control_joinq(command.tail, message)
        if kind == "captcha":
            return self._control_captcha(command.tail, message)
        if kind == "raidtime":
            return self._control_raidtime(command.tail, message)
        if kind == "raidactiontime":
            return self._control_raidactiontime(command.tail,
                                                message)
        if kind == "autoantiraid":
            return self._control_autoantiraid(command.tail,
                                              message)
        if kind == "console":
            return self._control_console(command.tail, message)
        if kind == "groups":
            return self._control_groups(command.tail, message)
        if kind == "ghealth":
            return self._control_ghealth(command.tail, message)
        if kind == "digest":
            return self._control_digest(command.tail, message)
        if kind == "museum":
            return self._control_museum(command.tail, message)
        if kind == "library":
            return self._control_library(command.tail, message)
        if kind == "analytics":
            return self._control_analytics(command.tail, message)
        if kind == "airports":
            return self._control_airports(command.tail, message)
        if kind == "flight":
            return self._control_flight(command.tail, message)
        if kind == "soundscape":
            return self._control_soundscape(command.tail, message)
        if kind == "papergraph":
            return self._control_papergraph(command.tail, message)
        if kind == "scholar":
            return self._control_scholar(command.tail)
        if kind == "readpaper":
            return self._control_readpaper(command.tail)
        if kind == "burn":
            return self._control_burn(command.tail, message)
        if kind == "share":
            return self._control_share(command.tail, message)
        if kind == "arena-research":
            return self._control_arena_research(command.tail, message)
        if kind == "community":
            return self._control_community(command.tail, message)
        if kind == "gbackup":
            return self._control_gbackup(command.tail, message)
        if kind == "lookup":
            return self._control_lookup(command.tail, message)
        if kind == "phone":
            return self._control_phone(command.tail, message)
        if kind == "undonotice":
            return self._control_undonotice(command.tail, message)
        if kind == "flag":
            return self._control_flag(command.tail, message)
        if kind == "rep":
            return self._control_rep(command.tail, message)
        if kind == "repclear":
            return self._control_repclear(command.tail, message)
        if kind == "repdismiss":
            return self._control_repdismiss(command.tail, message)

        if kind == "gsettings":
            return self._control_gsettings(command.tail, message)

        if kind == "balance":
            # Sensitive public kind: the central private-reply stamp
            # above (private_reply_required) already marked a group
            # ask for ephemeral/DM delivery — never silently public.
            return self._control_balance(message)

        if kind == "mine":
            return self._control_mine(message)

        if kind == "work":
            return self._control_work(message)

        if kind == "thanks":
            return self._control_thanks(command.tail, message)

        if kind == "pay":
            return self._control_pay(command.tail, message)

        if kind == "gshop":
            return self._control_gshop(command.tail, message)

        if kind == "quests":
            return self._control_quests(command.tail, message)

        if kind == "welcomequests":
            return self._control_welcomequests(command.tail, message)

        if kind == "referral":
            return self._control_referral(command.tail, message)

        if kind == "directory":
            return self._control_directory(command.tail, message)

        if kind == "motw":
            return self._control_motw(command.tail, message)

        if kind == "addbot":
            return self._control_addbot(command.tail, message)

        if kind == "modsync":
            return self._control_modsync(command.tail, message)

        if kind == "tokens":
            return self._control_tokens(command.tail, message)

        if kind == "treasury":
            return self._control_treasury(message)

        if kind == "drop":
            return self._control_drop(command.tail, message)

        if kind == "claim":
            return self._control_claim(message)

        if kind == "deposit":
            return self._control_deposit(command.tail, message)

        if kind == "withdraw":
            return self._control_withdraw(command.tail, message)

        # /convert is a CONTEXT kind (§17 pattern): the §21
        # media command owns it everywhere — except in a group,
        # where an amount-shaped tail is the §25 currency
        # exchange (games coins ⇄ group sparks).  Media tails
        # name a conversion and never match the guard, so the
        # media meaning is untouched in groups too.
        if kind == "convert" \
                and self._group_key_or_none(message) is not None \
                and self._convert_tail_is_currency(command.tail):
            return self._control_exchange_convert(command.tail,
                                                  message)

        # daily / slots / approve are CONTEXT kinds: in a group
        # they are the economy's (daily claim, purse slots,
        # treasury approvals); everywhere else the existing
        # owners of those names (arena daily, game slots,
        # proposal approvals) keep them — fall through untouched.
        if kind == "daily" \
                and self._group_key_or_none(message) is not None:
            return self._control_group_daily(message)

        if kind == "rob":
            return self._control_rob(command.tail, message)

        if kind == "bail":
            return self._control_bail(message)

        # The conflict layer (§23/§24/§35): group-only kinds —
        # in DM they meet the economy gate's group text like
        # every other group kind.
        if kind == "gear":
            return self._control_conflict_gear(command.tail, message)

        if kind == "heist":
            return self._control_heist(command.tail, message)

        if kind == "bunker":
            return self._control_bunker(command.tail, message)

        if kind == "shoot":
            return self._control_shoot(command.tail, message)

        if kind == "kill":
            return self._control_kill(command.tail, message)

        if kind == "assassinate":
            return self._control_assassinate(command.tail,
                                             message)

        if kind == "sabotage":
            return self._control_sabotage(command.tail, message)

        if kind == "gang":
            return self._control_gang(command.tail, message)

        if kind == "war":
            return self._control_war(command.tail, message)

        if kind == "police":
            return self._control_police(command.tail, message)

        if kind == "bounty":
            return self._control_bounty(command.tail, message)

        if kind == "claimdrop":
            return self._control_claimdrop(command.tail, message)

        if kind == "poll":
            return self._control_poll(command.tail, message)

        if kind == "vote":
            return self._control_vote(command.tail, message)

        if kind == "milestones":
            return self._control_milestones(command.tail, message)

        if kind == "contributions":
            return self._control_contributions(command.tail, message)

        if kind == "boards":
            return self._control_boards(command.tail, message)

        if kind == "webshot":
            return self._control_webshot(command.tail, message)

        if kind == "webrec":
            return self._control_webrec(command.tail, message)

        if kind == "audit":
            return self._control_audit(command.tail, message)

        if kind == "owner":
            return self._control_owner(command.tail, message)

        if kind == "slots" \
                and self._group_key_or_none(message) is not None:
            return self._control_slots(command.tail, message)

        if kind == "coinflip":
            return self._control_coinflip(command.tail, message)

        if kind == "top":
            return self._control_top(message)

        if kind == "tax":
            return self._control_tax(message)

        if kind == "grant":
            return self._control_grant(command.tail, message)

        if kind == "approve" \
                and self._group_key_or_none(message) is not None:
            return self._control_approve(command.tail, message)

        if kind == "deny" \
                and self._group_key_or_none(message) is not None:
            return self._control_deny(command.tail, message)

        # Real estate (§17 slice 2 / §20): group-only kinds —
        # in DM they fall to the unknown-command honesty like
        # every other group kind's gate text.
        if kind == "property":
            return self._control_property(command.tail, message)

        if kind == "buyproperty":
            return self._control_buyproperty(command.tail, message)

        if kind == "sellproperty":
            return self._control_sellproperty(command.tail,
                                              message)

        if kind == "rent":
            return self._control_rent(message)

        if kind == "listproperty":
            return self._control_listproperty(command.tail,
                                              message)

        if kind == "auctions":
            return self._control_auctions(command.tail, message)

        if kind == "mortgage":
            return self._control_mortgage(command.tail, message)

        if kind == "insure":
            return self._control_insure(command.tail, message)

        if kind == "mute":
            return self._control_mute(command.tail, message)

        if kind == "unmute":
            return self._control_unmute(command.tail, message)

        if kind == "ban":
            return self._control_ban(command.tail, message)

        if kind == "unban":
            return self._control_unban(command.tail, message)

        if kind == "kick":
            return self._control_kick(command.tail, message)

        if kind == "warn":
            return self._control_warn(command.tail, message)

        if kind == "unwarn":
            return self._control_unwarn(command.tail, message)

        if kind == "perms":
            return self._control_perms(command.tail, message)

        if kind == "tban":
            return self._control_tban(command.tail, message)

        if kind == "resetwarns":
            return self._control_resetwarns(command.tail, message)

        if kind == "newfed":
            return self._control_newfed(command.tail, message)

        if kind == "delfed":
            return self._control_delfed(command.tail, message)

        if kind == "fban":
            return self._control_fban(command.tail, message)

        if kind == "funban":
            return self._control_funban(command.tail, message)

        if kind == "myfeds":
            return self._control_myfeds(command.tail, message)

        if kind == "fedinfo":
            return self._control_fedinfo(command.tail, message)

        if kind == "fedjoin":
            return self._control_fedjoin(command.tail, message)

        if kind == "fedleave":
            return self._control_fedleave(command.tail, message)

        if kind == "fedadmin":
            return self._control_fedadmin(command.tail, message)

        if kind == "fedsync":
            return self._control_fedsync(command.tail, message)

        if kind == "fedauto":
            return self._control_fedauto(command.tail, message)

        if kind == "fedban":
            return self._control_fedban(command.tail, message)

        if kind == "pin":
            return self._control_pin(command.tail, message)

        if kind == "unpin":
            return self._control_unpin(command.tail, message)

        if kind == "purge":
            return self._control_purge(command.tail, message)

        if kind == "slowmode":
            return self._control_slowmode(command.tail, message)

        if kind == "report":
            return self._control_report(command.tail, message)

        if kind == "appeal":
            return self._control_appeal(command.tail, message)

        if kind == "massreport":
            return self._control_massreport(command.tail, message)

        if kind == "tag":
            return self._control_tag(command.tail, message)

        if kind in ("bansender", "unbansender"):
            return self._control_bansender(command.tail, message,
                                           unban=kind == "unbansender")

        if kind == "reactwipe":
            return self._control_reactwipe(command.tail, message)

        if kind == "boosters":
            return self._control_boosters(command.tail, message)

        if kind == "cleanup":
            return self._control_cleanup(command.tail, message)

        if kind == "rmdeleted":
            return self._control_rmdeleted(command.tail, message)

        if kind == "rminactive":
            return self._control_rminactive(command.tail, message)

        if kind == "platforms":
            # The listing wears the PLATFORMS surface's own fonts
            # (owner correction, 2026-12-06 — per-surface fonts,
            # never the games map): sans-bold header, liveness mark
            # + sans-bold-italic name per platform, plain state
            # words. The /start way back stays plain ASCII — the
            # reader must type it.
            from ...social.chat.design import divider as _divider
            from ...social.chat.design import liveness_mark as _live
            from ...social.chat.design import surface_header as _header
            from ...social.chat.design import surface_name as _pname

            def _pline(pname: str, phrase: str,
                       running: bool = False) -> str:
                return (f"  {_live(running)} "
                        f"{_pname('platforms', pname)}: "
                        f"{phrase}")

            lines = [_header("platforms", "Platforms"), _divider()]
            status = self.gateway.status()
            # Platforms under an owner stop order render AS stopped
            # — a distinct truth from merely "not running": the
            # reconcile is holding them down on purpose, and only
            # an owner start lifts it.
            stopped_by_owner: set[str] = set()
            try:
                registry = self._pairing_supervisor().registry
                for pname in status:
                    if not pname.startswith("_") and \
                            registry.owner_stopped(pname):
                        stopped_by_owner.add(pname)
            except Exception:  # noqa: BLE001 - listing never dies
                stopped_by_owner = set()
            # WhatsApp's truth includes its bridge: an adapter can
            # be "running" (thread alive, reconnecting) while the
            # bridge process behind it is dead — the boot that
            # live-attached to a dead port read exactly like a
            # healthy surface here.  When the pool's resolved
            # account has no serving bridge, the line says
            # "bridge down" with the reason, never a bare
            # "running" / "not running".
            wa_bridge_down = ""
            try:
                from ...social.pairing import resolve_account

                sup = self._pairing_supervisor()
                wa_rec = resolve_account(sup.registry, "whatsapp")
                if wa_rec is not None \
                        and "whatsapp" not in stopped_by_owner \
                        and not sup.bridge_serving(wa_rec):
                    reason = sup.pairing_error(wa_rec.id) \
                        or (wa_rec.last_error or "")
                    prefix = getattr(
                        self, "_WA_SURFACE_NOTE_PREFIX", "")
                    if prefix and reason.startswith(prefix):
                        reason = reason[len(prefix):]
                    wa_bridge_down = reason or (
                        "the bridge process is not running")
            except Exception:  # noqa: BLE001 - listing never dies
                wa_bridge_down = ""
            # Telegram's truth is its session: an adapter can be
            # "running" (thread alive) while the session behind it
            # is dead — the reconcile + sweep keep the record
            # honest, so a resolved account sitting at "down"
            # means the session is known-unauthorized.  The line
            # says "session down" with the reason, never a bare
            # "running" / "not running".  The adapter-session guard
            # matters: a boot adapter on a session OUTSIDE the pool
            # (the live userbot, never paired) is a healthy surface
            # even while some other paired account is down — the
            # line only fires when the running adapter serves the
            # down record's session, or when no adapter runs at
            # all.  Stored truth only — no MTProto probe in a
            # listing.
            tg_session_down = ""
            try:
                from ...social.pairing import resolve_account, same_session_path

                sup = self._pairing_supervisor()
                tg_rec = resolve_account(sup.registry, "telegram")
                if tg_rec is not None \
                        and tg_rec.status == "down" \
                        and "telegram" not in stopped_by_owner:
                    running = self.gateway.adapters.get("telegram")
                    desired = self._pairing_personal()["pairer"] \
                        .session_path_for(tg_rec)
                    if running is None or same_session_path(
                            getattr(running, "session_path", "") or "",
                            desired):
                        reason = tg_rec.last_error or ""
                        prefix = getattr(
                            self, "_TG_SURFACE_NOTE_PREFIX", "")
                        if prefix and reason.startswith(prefix):
                            reason = reason[len(prefix):]
                        tg_session_down = reason or (
                            "the saved session no longer authorizes "
                            "— re-pair it")
            except Exception:  # noqa: BLE001 - listing never dies
                tg_session_down = ""
            seen: set[str] = set()
            for name, info in sorted(status.items()):
                if name.startswith("_") or not isinstance(info, dict):
                    continue
                seen.add(name)
                if name in stopped_by_owner and \
                        not info.get("running_in_session"):
                    lines.append(_pline(
                        name, f"stopped (by you) — "
                        f"/start {name} to resume"))
                    continue
                if name == "whatsapp" and wa_bridge_down and \
                        not info.get("connected"):
                    lines.append(_pline(
                        "whatsapp", "bridge down — "
                        f"{wa_bridge_down}"))
                    continue
                if name == "telegram" and tg_session_down and \
                        not info.get("connected"):
                    lines.append(_pline(
                        "telegram", "session down — "
                        f"{tg_session_down}"))
                    continue
                state = "running" if info.get("running_in_session") else "not running"
                suffix = "" if info.get("running") else " (adapter thread down)"
                if (state == "running" and is_personal_platform(name)
                        and self._get_brain_gate().episode_open):
                    # Competence gate state, honestly on the surface:
                    # the platform runs, but personal replies are held
                    # while no model rung answers (brain_gate).
                    suffix += " — observe-only (brain unavailable)"
                if is_personal_platform(name):
                    # Always-online truth (§15 presence pack) rides
                    # the same line when the owner flagged the
                    # platform's account — asserted, or why not.
                    presence_suffix = getattr(
                        self, "_presence_suffix", None)
                    if callable(presence_suffix):
                        suffix += presence_suffix(name)
                if name == "whatsapp":
                    # Bridge build identity (2026-11-12
                    # view-once diagnostic): the running
                    # binary's commit + built time, so the owner
                    # can prove which bridge is live.  An older
                    # bridge sends no build block: the line says
                    # the build is unknown instead of borrowing
                    # the program marker.
                    build = info.get("bridge_build")
                    if isinstance(build, dict) and build.get("commit"):
                        suffix += (
                            f" — bridge {build.get('program') or ''} "
                            f"commit {build.get('commit')} "
                            f"built {build.get('built')}")
                    elif info.get("bridge_program"):
                        suffix += (
                            f" — bridge {info.get('bridge_program')} "
                            "(build unknown)")
                lines.append(_pline(name, f"{state}{suffix}",
                                    running=state == "running"))
            # Known-but-never-built platforms (not in the boot set,
            # never hot-started) are invisible in gateway.status()
            # — list them from the catalogue with the way to start
            # them, so the switch is findable from this surface.
            try:
                known = self.gateway.known_platforms()
            except Exception:  # noqa: BLE001 - listing never dies
                known = []
            try:
                registry = self._pairing_supervisor().registry
                for pname in known:
                    if registry.owner_stopped(pname):
                        stopped_by_owner.add(pname)
            except Exception:  # noqa: BLE001 - listing never dies
                pass
            for name in known:
                if name not in seen:
                    if name in stopped_by_owner:
                        lines.append(_pline(
                            name, f"stopped (by you) — "
                            f"/start {name} to resume"))
                    elif name == "whatsapp" and wa_bridge_down:
                        lines.append(_pline(
                            "whatsapp", "bridge down — "
                            f"{wa_bridge_down}"))
                    elif name == "telegram" and tg_session_down:
                        lines.append(_pline(
                            "telegram", "session down — "
                            f"{tg_session_down}"))
                    else:
                        lines.append(_pline(
                            name, "not running — "
                            f"start with /start {name}"))
            return "\n".join(lines)

        if kind == "start":
            result = self.start_platform(arg)
            return (f"{arg}: started" if result.get("ok")
                    else f"{arg}: {result.get('error', 'could not start')}")

        if kind == "stop":
            # Bare /stop stops the platform this command arrived on;
            # "/stop all" stops every running platform. Extra words
            # after the platform are ignored (the platform is one
            # word) — a stop that refuses to stop is the bug
            # (owner 2026-11-14: "/stop takes at most 1 argument(s)").
            #
            # The confirmation must go out BEFORE the stop, not
            # after: gateway.stop_one pops the adapter out of
            # gateway.adapters, and _send_control_reply delivers
            # through that same adapter — so a reply returned the
            # normal way after a self-stop can never land: the
            # owner sees nothing, the platform is dead without a
            # word, and no /start can reach it from that surface
            # (the stop itself is sticky, so it stays dead). The
            # handler therefore sends the confirmation first and
            # returns "" — the no-empty law keeps "" when a
            # delivery was recorded during the dispatch
            # (_note_control_delivery). A stop aimed at another
            # platform keeps the normal return path: its adapter
            # is still alive when the reply goes out.
            target = (arg or "").strip().lower()
            arriving = ""
            if message is not None:
                try:
                    arriving = str(
                        getattr(message.chat, "platform", "") or ""
                    ).strip().lower()
                except Exception:  # noqa: BLE001 - no message shape, no stop
                    arriving = ""
            if not target:
                target = arriving
                if not target:
                    return ("stop what? /stop <platform> — "
                            "/platforms lists what's running")
            if target == "all":
                try:
                    names = list(self.gateway._snapshot_adapters().keys())
                except Exception:  # noqa: BLE001 - no gateway, nothing to stop
                    names = []
                if not names:
                    return "nothing is running to stop"
                if message is not None and arriving in names:
                    # Stop every other platform first, then confirm
                    # with the exact stopped set before stopping
                    # the arriving one last.
                    stopped = [n for n in names if n != arriving
                               and self.stop_platform(n).get("ok")]
                    text = "stopped: " + ", ".join(
                        n for n in names if n in stopped or n == arriving)
                    try:
                        sent = self._send_control_reply(message, text)
                    except Exception:  # noqa: BLE001 - confirmation
                        # channel unavailable (a partial runtime in a
                        # probe or test has no send stack): the stop
                        # below still runs and the text goes out the
                        # normal way. Never let the confirmation
                        # eat the stop.
                        sent = None
                    result = self.stop_platform(arriving)
                    if result.get("ok"):
                        landed = sent is not None and (
                            getattr(sent, "ok", False)
                            or (isinstance(sent, dict)
                                and bool(sent.get("ok"))))
                        if landed:
                            self._note_control_delivery()
                            return ""
                        _log.warning(
                            "stop-all confirmation did not land on %s",
                            arriving)
                        return text
                    return (f"{arriving}: "
                            f"{result.get('error', 'could not stop')}")
                stopped = [n for n in names if self.stop_platform(n).get("ok")]
                if not stopped:
                    return "nothing is running to stop"
                return f"stopped: {', '.join(stopped)}"
            if message is not None and target == arriving:
                try:
                    sent = self._send_control_reply(
                        message, f"{target}: stopped")
                except Exception:  # noqa: BLE001 - confirmation
                    # channel unavailable (a partial runtime in a
                    # probe or test has no send stack): the stop
                    # below still runs and the text goes out the
                    # normal way. Never let the confirmation eat
                    # the stop.
                    sent = None
                result = self.stop_platform(target)
                if result.get("ok"):
                    landed = sent is not None and (
                        getattr(sent, "ok", False)
                        or (isinstance(sent, dict)
                            and bool(sent.get("ok"))))
                    if landed:
                        self._note_control_delivery()
                        return ""
                    _log.warning(
                        "stop confirmation did not land on %s", target)
                    return f"{target}: stopped"
                return (f"{target}: "
                        f"{result.get('error', 'could not stop')}")
            result = self.stop_platform(target)
            return (f"{target}: stopped" if result.get("ok")
                    else f"{target}: {result.get('error', 'could not stop')}")

        if kind in {"update", "pull", "deploy", "restart"}:
            # Step 9: chat self-update — drain → checkpoint → restart → resume.
            # Owner-only: caller_may_run already denied non-owners above
            # (these kinds are absent from PUBLIC_COMMANDS).
            from pathlib import Path

            from ...missions.mission import MissionStore
            from ...os.snapshots import SnapshotManager, document_leg
            from ...os.update import UpdateManager
            from ...social.chat.update_control import ChatUpdateController

            try:
                settings = self.context.settings
                repo_root = Path(__file__).resolve().parents[3]
                _doc_store, _doc_note = document_leg(self.context.db)
                snapshots = SnapshotManager(
                    home=settings.home_path, db_path=settings.db_path,
                    blob_dir=getattr(settings, "blob_dir", None),
                    document_store=_doc_store, document_note=_doc_note)
                # Media-cache sweep (disk discipline, 2026-11-27):
                # the update's self-clear runs the personal
                # service's cache sweep before the disk preflight
                # measures, so a blocked update can free its own
                # cache pile instead of refusing on it. Same idiom
                # as the quiesce above — a bundle that cannot be
                # built leaves the sweeper unwired and the update
                # still prunes its snapshots; the step records
                # exactly that.
                media_sweeper = None
                try:
                    _svc = self._pairing_personal()
                    _personal = (_svc.get("personal")
                                 if isinstance(_svc, dict) else None)
                    _sweep = getattr(_personal, "cycle_media_cache",
                                     None)
                    if callable(_sweep):
                        media_sweeper = _sweep
                except Exception:  # noqa: BLE001 - no sweeper, prune only
                    media_sweeper = None
                # Font-pack prune (gapfix 164): the same idiom —
                # the typography pruner runs before the disk
                # preflight measures, so a blocked update can
                # free the fonts pile itself instead of refusing
                # on it. An import failure leaves the pruner
                # unwired and the step records exactly that.
                font_pruner = None
                try:
                    from ...media.typography import prune_library

                    font_pruner = prune_library
                except Exception:  # noqa: BLE001 - no pruner
                    font_pruner = None
                updater = UpdateManager(
                    repo_root, snapshots,
                    quiesce=self._quiesce_bridges_for_update,
                    media_cache_sweeper=media_sweeper,
                    font_pruner=font_pruner)
                controller = ChatUpdateController(
                    mission_store=MissionStore(self.context.db),
                    update_runner=lambda pull: updater.run(pull=pull))
                # Restart journey (doc 4, Living Chat P2): the
                # journey card opens BEFORE the work, at preflight,
                # in the chat that asked — every later phase
                # revises this one card.
                journey = self._open_restart_card(
                    message, chat_key, kind)
                try:
                    result = controller.execute(kind)
                finally:
                    # The update is over either way: bridge
                    # relaunches are the reconcile's business again
                    # (on success the restart below replaces this
                    # process and the hold would die with it).
                    self._release_bridge_launch_hold()
            except Exception as exc:  # noqa: BLE001 - update wiring failure is a reply
                return f"/{kind} failed to start: {type(exc).__name__}: {exc}"
            # The journey follows the outcome: the report advances
            # preflight/swap; a journey that ends WITHOUT a restart
            # (a pull, an up-to-date tree, a refusal) closes here,
            # honestly — only a restart handoff stays open, and
            # only the NEXT process may close that.
            if journey is not None:
                from ...social.chat.living_cards import advance_restart_card

                _report = result.get("update_report")
                if _report is not None:
                    advance_restart_card(journey, _report)
                if not result.get("restart_requested"):
                    # The journey ENDS here (a pull, an up-to-date
                    # tree, a refusal): exactly ONE closing
                    # revision carries the report advance AND the
                    # close.  This used to revise twice back to
                    # back, and for this family the two revisions
                    # render identically (the phase render never
                    # shows the body) — so one refused edit turned
                    # the second into a fresh, identical message:
                    # the owner's 2026-11-09 /update showed its
                    # "Devon restart" card twice.
                    if _report is None and not result.get("ok"):
                        journey = self._revise_restart_card(
                            journey, message, status="attention",
                            terminal=True,
                            body=("the update did not run: "
                                  + str(result.get("message", ""))
                                  ),
                            state=journey.state)
                    elif _report is not None:
                        journey = self._revise_restart_card(
                            journey, message,
                            status=("applied" if result.get("ok")
                                    else "attention"),
                            terminal=True,
                            body=(str(result.get("message", ""))
                                  ),
                            state=journey.state)
                elif _report is not None:
                    journey = self._revise_restart_card(
                        journey, message, body=journey.body,
                        status=journey.status, state=journey.state)
            if result.get("restart_requested"):
                # Record the restart intent BEFORE this process dies:
                # the reply below promises a restart, and only the
                # NEXT process can confirm it actually came up on the
                # version the update landed (boot consumes the intent
                # in _recover_interrupted_update). A plain /restart
                # carries no update report and writes no intent.
                report_obj = result.get("update_report")
                if report_obj is not None:
                    try:
                        updater.note_restart_intent(report_obj)
                    except Exception:  # noqa: BLE001 - never blocks the restart
                        _log.warning("could not record the update "
                                     "restart intent", exc_info=True)
                # The handoff lands on the journey card BEFORE
                # this process dies — and that is as far as this
                # process may write: the confirmed phase belongs
                # to the process that comes up (advance_restart_card
                # structurally cannot write it).
                if journey is not None:
                    from ...social.chat.living_cards import advance_restart_card

                    advance_restart_card(journey, phase="restart")
                    self._revise_restart_card(
                        journey, message, body=journey.body,
                        status=journey.status, state=journey.state)
                # The reply goes out first; the restart thread stops the
                # runtime and re-execs the same argv. Boot resumes from
                # the checkpoints the controller just took.
                def _restart() -> None:
                    try:
                        time.sleep(2.0)
                        self.stop()
                    finally:
                        # Never a half-stopped zombie: if the re-exec
                        # fails the process exits instead of serving
                        # with a closed database.
                        _reexec_or_exit()
                threading.Thread(target=_restart, name="partner-restart",
                                 daemon=True).start()
            # A refusal that names something the owner can act on
            # carries the action as buttons (mission gate: Cancel per
            # live mission + View missions; lock refusal: Retry) — the
            # text stays the refusal, the buttons ride with it.
            _buttons = result.get("buttons")
            if _buttons:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(str(result.get("message", "")),
                                  _buttons)
            return str(result.get("message", ""))

        if kind == "mood":
            return self._control_mood(command.tail or arg)

        if kind == "mode":
            return self._control_mode(arg)

        if kind == "agent":
            return self._control_agent(command.tail or arg, chat_key)

        if kind == "chatmode":
            return self._control_chatmode(command, chat_key, message)

        if kind == "style":
            return self._control_style(command, chat_key, message)

        if kind == "stylepin":
            return self._control_stylepin(command.tail or "", message)

        if kind == "pack":
            return self._control_pack(command.tail or "", message)

        if kind == "skills":
            return self._control_skillbook(command.tail or "", message)

        if kind in {"plugin", "plugins"}:
            return self._control_plugin(command.tail or "", message)

        if kind == "delegate":
            return self._control_delegate(command.tail or "", message)

        if kind == "workflow":
            return self._control_workflow(command.tail or "", message)

        if kind == "plan":
            return self._control_plan(command.tail or "", message)

        if kind == "grill-me":
            return self._control_grill_me(command.tail or "", message)

        if kind == "computer":
            return self._control_computer(command.tail or "", message)

        if kind == "installed":
            return self._control_installed(command.tail or "", message)

        if kind == "doctor":
            return self._control_doctor()

        if kind == "registry":
            return self._control_registry(command.tail or "")

        if kind == "core":
            return self._control_core(command.tail or "")

        if kind == "context":
            return self._control_context(command.tail or "")

        if kind == "organs":
            return self._control_organs(command.tail or "")

        if kind == "model":
            return self._control_model(command.tail, chat_key=chat_key)

        if kind == "providers":
            return self._control_providers()

        if kind == "say":
            # ONE branch for all three /say forms (a second
            # `if kind == "say"` below would be unreachable — the first
            # branch always returns). Routed on the tail shape:
            #   [direction] / accent=… / ambient=… / room=… / emotion=…
            #       → rich voice (_control_say)
            #   <platform:chat> <text> → gateway send as her
            #   <voice> <text> → named-voice TTS (_control_say_tts)
            _tail = (command.tail or "").strip()
            _first = _tail.split(None, 1)[0] if _tail else ""
            _rich = _tail.startswith("[") or (
                "=" in _first
                and _first.split("=", 1)[0].lower()
                in {"accent", "ambient", "room", "emotion", "direction"})
            if _rich:
                return self._control_say(command.tail or arg,
                                         chat_key=chat_key)
            target, sep, payload = command.tail.partition(" ")
            payload = payload.strip()
            if not sep or not payload:
                return ("usage: /say telegram:123 the text to send — "
                        "or /say <voice> <text> to speak it as a voice note — "
                        "or /say [direction] [accent=…] <text> for rich voice")
            if ":" not in target:
                # TTS path: /say <voice> <text> — voice names never contain ":"
                return self._control_say_tts(target, payload, chat_key,
                                             message=message)
            platform, _, chat_id = target.partition(":")
            if not chat_id:
                return "usage: /say telegram:123 the text to send"
            from ...social.chat.base import ChatRef

            result = self.gateway.send(
                platform, ChatRef(platform=platform, chat_id=chat_id), payload
            )
            return "sent." if result.ok else f"send failed: {result.error}"

        if kind == "proposals":
            # Subcommands (show / approve / deny) live in
            # _proposals_command — reached from chat through the
            # pre-parse interception, which carries the full tail
            # this branch's first-word `arg` would truncate; this
            # call keeps any other route that lands here with an
            # argument on the same one implementation.
            _handled = self._proposals_command(arg)
            if _handled is not None:
                return _handled
            rows = self.proposals()
            if not rows:
                return "no pending proposals."
            lines = [f"pending proposals ({len(rows)}):"]
            upgrades = [r for r in rows if r.get("queue") == "upgrade"]
            proactive = [r for r in rows if r.get("queue") != "upgrade"]
            if upgrades:
                lines.append("  upgrade proposals (research → approve → evolve):")
                for row in upgrades[:10]:
                    lines.append(f"    {row.get('id')} {str(row.get('title') or '')[:70]}")
                lines.append("  tip: /upgrade show <id> | /upgrade diff <id> | /upgrade approve <id>")
            if proactive:
                lines.append("  proactive actions:")
                for row in proactive[:10]:
                    lines.append(f"    {row['id']} [{row['kind']}→{row['platform']}:{row['chat_id']}] {str(row['content'])[:70]}")
            lines.append("tip: /proposals show <id> reads one in full  ·  /proposals approve <id> or /approve <id>  ·  /proposals deny <id> <reason>")
            text = "\n".join(lines)
            # Telegram: the list itself carries the actions — one row
            # per proposal (Inspect / Approve / Deny), each button the
            # very command it names, run through this same dispatch and
            # the shared approve/deny engine on tap. The callback
            # budget is why Approve/Deny ride the short /approve and
            # /deny verbs: "proposals approve upg_<ULID>" overflows
            # Telegram's 47-byte payload limit, "approve upg_<ULID>"
            # fits. Other surfaces keep the text list (the send
            # channel's numbered fallback covers buttonless forms of
            # this same reply where the platform takes buttons at all).
            platform = str(
                getattr(getattr(message, "chat", None), "platform", "")
                or chat_key.split(":")[0] or "")
            if platform.startswith("telegram") or platform in (
                    "tg", "tgbot", "tgpersonal"):
                try:
                    from ...social.chat.tgbot_buttons import actionable

                    btn_rows = []
                    for row in upgrades[:10] + proactive[:10]:
                        pid = str(row.get("id") or "")
                        if not pid:
                            continue
                        btn_rows.append([
                            (f"🔍 {pid}"[:28],
                             f"proposals show {pid}"),
                            ("✅ Approve", f"approve {pid}"),
                            ("⛔ Deny", f"deny {pid}")])
                    if btn_rows:
                        return actionable(text, btn_rows,
                                          session="proposals")
                except Exception as e:  # noqa: BLE001 - text list still lands
                    record_failure(
                        "runtime.PartnerRuntime.proposals.buttons", e)
            return text

        if kind == "approve":
            result = self.approve(arg)
            if result.get("ok"):
                return f"approved {arg} → {result.get('status', 'sent')}"
            err = result.get("error") or "no reason given"
            return f"approve failed: {err} — /proposals to check what's still pending"

        if kind == "deny":
            sub = (arg or "").strip().split(None, 1)
            pid = sub[0] if sub else ""
            reason = sub[1] if len(sub) > 1 else ""
            if pid and not reason and chat_key \
                    and self._is_pending_upgrade(pid):
                # The proposals list's Deny tap re-enters as
                # exactly this text ("/deny <id>", no reason) and
                # an upgrade denial cannot complete without one —
                # arm the reason ask; the owner's next message
                # completes it (see _proposal_ask_answer).
                return self._deny_ask_prompt(pid, chat_key)
            result = self.deny(pid, reason)
            if result.get("ok"):
                return "denied."
            err = result.get("error") or "no reason given"
            return f"deny failed: {err} — /proposals to check what's still pending"

        if kind == "stage":
            rel = self.brain.relationship
            if not arg:
                return f"stage: {rel.stage} (trust {rel.trust:.0f})"
            from ...partner.relationship import STAGES

            arg = arg.strip().lower()
            if arg not in STAGES:
                return f"unknown stage {arg!r}. use one of: {', '.join(STAGES)}"
            from ...partner.relationship import STAGE_ORDER

            target = STAGE_ORDER[arg]
            current = STAGE_ORDER.get(rel.stage, 1)
            while target > current and rel.stage_index < len(STAGES) - 1:
                rel.advance_stage(reason="owner command")
                current += 1
            while target < current and rel.stage_index > 0:
                rel.regress_stage(reason="owner command")
                current -= 1
            try:
                rel.save(self.context.db)
            except Exception as e:
                record_failure("runtime.PartnerRuntime.handle_control", e)
            return f"stage: {rel.stage}"

        if kind == "power":
            power = power_mode_for(self.context)
            parts = (command.tail or arg).split()
            verb = parts[0].lower() if parts else ""
            if verb == "on":
                if len(parts) < 2:
                    return ("usage: /power on <owner-key> — or: "
                            "/power on <identity> <passphrase>  (owner seal; "
                            "safer via `nm power unlock`, which hides input)")
                if len(parts) >= 3:
                    result = power.unlock(parts[2], actor=chat_key,
                                          identity=parts[1])
                else:
                    result = power.unlock(parts[1], actor=chat_key)
                if result.get("ok"):
                    # Power mode = unlimited: the inbound rate cap lifts too.
                    self.gateway.set_rate_limit(0)
                return result.get("message", "")
            if verb == "off":
                result = power.lock(actor=chat_key)
                self.gateway.set_rate_limit(self._base_rate_limit())
                return result.get("message", "")
            if verb == "status":
                s = power.status()
                if not s["key_configured"]:
                    return "power mode: locked (no owner key configured)"
                if not s["active"]:
                    return "power mode: locked"
                if not s.get("applied_in_process"):
                    return f"power mode: active (persisted, by {s['unlocked_by']}; this process has the base dials)"
                fields = ", ".join(c["field"] for c in s["changes"])
                return f"power mode: ACTIVE (by {s['unlocked_by']}). widened: {fields}"
            return "usage: /power on <key> | /power on <identity> <passphrase> | /power off | /power status"

        # ── search engine ────────────────────────────────────────────────────
        if kind == "search":
            return self._control_search(command.tail, mode="quick", chat_key=chat_key)
        if kind == "searchdeep":
            return self._control_search(command.tail, mode="deep", chat_key=chat_key)
        if kind == "searchleads":
            return self._control_search_leads()
        if kind == "searchhist":
            return self._control_search_hist(arg)
        if kind == "redteam":
            # Defensive self-attack suite: sandboxed, never touches externals.
            from ..redteam import control_redteam

            return control_redteam(command.tail or arg, context=self.context)
        if kind == "memories":
            # Trust view: what she remembers. Summaries only, never raw dumps.
            from ..proactive import control_memory

            return control_memory(command.tail or arg, context=self.context)
        if kind == "spend":
            # Naira-first expense log: /spend 5k on transport
            from ...finance.commands import control_spend

            return control_spend(command.tail or arg, context=self.context)
        if kind == "budget":
            # Monthly budgets: /budget set food 50k | /budget list
            from ...finance.commands import control_budget

            return control_budget(command.tail or arg, context=self.context)
        if kind == "spending":
            # Spending summary vs budgets: /spending [week|month]
            from ...finance.commands import control_spending

            return control_spending(command.tail or arg, context=self.context)
        if kind == "mandate":
            # Payment mandates: /mandate issue|list|revoke|revoke-all.
            # AA-51 (2026-11-05): this is the ONE dispatch branch.  A
            # second branch further down this chain (to the mixin's
            # _control_mandate) could never execute — this branch
            # returns first — so the dead branch and its duplicate
            # handler are gone.  The operator gate is repeated here
            # in the same idiom as the gated neighbours below:
            # caller_may_run already refuses non-owners for this kind
            # at the top of this function, and the branch keeps the
            # invariant locally rather than depending on the
            # capability table never changing.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...finance.commands import control_mandate

            return control_mandate(command.tail or arg, context=self.context)
        if kind == "balances":
            # Unified money view: /balances [mono,binance]
            from ...finance.commands import control_balances

            return control_balances(command.tail or arg, context=self.context)
        if kind == "fx":
            # Currency conversion: /fx 100 USD to NGN | /fx USD NGN | /fx list
            # (free keyless rates; /convert stays media/games-coins).
            from ...finance.commands import control_fx

            return control_fx(command.tail or arg, context=self.context)
        if kind == "alert":
            # Price & money alerts: /alert add|list|remove|check
            from ...finance.commands import control_alert

            return control_alert(command.tail or arg, context=self.context)
        if kind == "goal":
            # Savings goals: /goal add|list|done|remove
            from ...finance.commands import control_goal

            return control_goal(command.tail or arg, context=self.context)
        if kind == "insights":
            # Native money analytics: /insights [days]
            from ...finance.commands import control_insights

            return control_insights(command.tail or arg, context=self.context)
        if kind == "subscriptions":
            # Subscription auditor (MORE_TO_ADD gap 9): detected from the
            # real Ledger, unused flags from recorded usage; cancel
            # really cancels (owner order 2026-11-15) — it drives the
            # billing page and verifies the page shows cancelled, with
            # the draft text only as the fallback when a real cancel
            # cannot run.
            from ...finance.commands import control_subscriptions

            return control_subscriptions(command.tail or arg,
                                         context=self.context)
        if kind == "recurring":
            # Subscription intelligence (audit gap R1-1): detected
            # from the real Ledger — list, upcoming bills, bill-alert
            # sync. Owner-only: money data, never a public command.
            from ...finance.commands import control_recurring

            return control_recurring(command.tail or arg,
                                     context=self.context)
        if kind == "trade":
            # Paper-trading desk surface (audit gap R1-1): stats,
            # positions, heat, kelly, size, open, close — paper only,
            # the desk engine itself is live. Owner-only.
            from ...finance.commands import control_trade

            return control_trade(command.tail or arg,
                                 context=self.context)
        if kind == "import":
            # Bank-statement CSV import into the ledger
            # (audit gap R1-1). Owner-only.
            from ...finance.commands import control_import

            return control_import(command.tail or arg,
                                  context=self.context)
        if kind == "predict":
            # Prediction pit: unlocked by beating challenges (see
            # nomorals/games/unlocks.py). Gated above in _progression_gate.
            return self._control_predict(
                command.tail or arg, chat_key, message=message)
        if kind == "miniapp":
            # Group mini-apps: architecturally isolated from owner memory,
            # accounts and vaults (see nomorals/community/__init__.py).
            # Group chats only — control_miniapp refuses DMs itself.
            from ...community.miniapps import control_miniapp

            if message is not None:
                chat = message.chat
            return control_miniapp(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "panel":
            # Persistent live-data panels — owner's personal data, owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...community.miniapps import control_panel
            return control_panel(
                command.tail or arg,
                user_id="owner",
                user_name=getattr(message, "sender", "") if message else "",
            )
        if kind == "contract":
            # Contract risk review — owner's private documents, owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...legal.contracts import control_contract
            return control_contract(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "legal":
            # Legal hub — subcommands route to the matching legal control
            # (contract / portfolio / regulatory / aid / research); a bare
            # question keeps the existing aid behaviour (control_legal).
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...legal.chat import control_legal_full
            return control_legal_full(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                scheduler=getattr(self, "_scheduler", None),
            )
        if kind == "learn":
            # One front door over learn/ — owner-only, like /tutor.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...learn.chat import control_learn
            return control_learn(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                chat_key=chat_key,
            )
        if kind == "impossible":
            # Impossible Made Possible — owner-only, like /immune.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...impossible.chat import control_impossible
            tail = (command.tail or arg or "").strip()
            if tail.lower().startswith("diagram "):
                return self._impossible_diagram(
                    tail[len("diagram "):].strip(), message)
            # The Library graph: digested knowledge the reader shelved is
            # retrievable by the brain and the physics seat. Built here
            # (L5 may import the graph); never in the impossible package.
            graph = None
            try:
                from ..kg import KnowledgeGraph
                if getattr(self.context, "db", None) is not None:
                    graph = KnowledgeGraph(self.context.db)
            except Exception:  # noqa: BLE001 - verbs degrade honestly without a graph
                graph = None
            reply = control_impossible(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                chat_key=chat_key,
                graph=graph,
            )
            if tail.lower().startswith("solve "):
                # The module's job is making structure visible: a
                # solved problem ships its prior-art map as a diagram
                # image in the same chat. Fail-open — the report is
                # the answer; the diagram is additive.
                self._maybe_send_impossible_diagram(reply, message)
            return reply
        if kind == "scene":
            # Clicky interaction mechanisms (scout 17, A9) — the
            # visual surface's interaction half: tags, flight,
            # annotations, the live page, the idle trigger.
            # Owner-only, like /impossible.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_scene(command.tail or arg, message)
        if kind == "board":
            # Whiteboard organ (52-websites #18 + #44) — boards of
            # shapes the owner draws on as data. Owner-only, like
            # /scene.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_board(command.tail or arg, message)
        if kind == "photo":
            # Studio photo editor (PhotoCraft port, lane 76) — PSD
            # documents the owner opens and edits as data.
            # Owner-only, like /board.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_photo(command.tail or arg, message)
        if kind == "extensions":
            # Studio extensions (craft-extensions port, lane 80) —
            # the themes and plug-ins the Studio wears and serves.
            # Owner-only, like /photo.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_extensions(command.tail or arg, message)
        if kind == "filmcraft":
            # Video editor (FilmCraft port, lane 93) — the
            # multi-track timeline the owner cuts in chat.
            # Owner-only, like /photo. /film stays the VOD film study.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_filmcraft(command.tail or arg, message)
        if kind == "effect":
            # Motion compositor (EffectCraft port, lane 93) —
            # layers, keyframes, raster effects and the 3D plate
            # camera, in chat. Owner-only, like /filmcraft.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_effect(command.tail or arg, message)
        if kind == "artist":
            # Artist studio (ArtCraft port, lane 92) — scene-first
            # image/video generation, in chat. Owner-only, like
            # /effect.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_artist(command.tail or arg, message)
        if kind == "immune":
            # Defensive immune system — owner-only, like /learn.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...immune.chat import control_immune
            _revoke_fn, _kill_fn = self._immune_police_fns()
            return control_immune(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                chat_key=chat_key,
                event_sink=self._immune_event_sink(),
                revoke_fn=_revoke_fn,
                kill_fn=_kill_fn,
            )
        if kind == "research":
            # Web research — swarm -> digest -> brief. Owner-only.
            # (Legal research lives under /legal; /research is the web.)
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_web_research(
                command.tail or arg or "", chat_key=chat_key, chat=chat)
        if kind == "contracts":
            # Contract portfolio — owner's private documents, owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...legal.portfolio import control_contracts
            return control_contracts(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "regwatch":
            # Regulatory monitoring — business compliance, owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...legal.regulatory import control_regwatch
            return control_regwatch(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "uprofile":
            # Social profiles + element-level likes — anyone can drive it
            # (profiles belong to their owners; likes are public signals).
            from ...social.profiles import control_uprofile
            return control_uprofile(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "vnote":
            # Voice notes — not owner-gated (anyone in the chat sends them),
            # community (#12) and gig (#1) chats alike.
            from ...social.voice_notes import control_vnote
            return control_vnote(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "match":
            # Curated batches + stable matching — not owner-gated (shared
            # surfaces: gigs, communities, mentoring). Anyone drives it.
            from ...matching.chat import control_match
            return control_match(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "files":
            # The file class — moves, packs, and sends real files.
            # Owner-only (absent from PUBLIC_COMMANDS).
            from ...files.chat import control_files
            return control_files(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "cgroup":
            # Community groups + events + meetups (#84) — not owner-gated
            # (shared surfaces). Anyone drives it.
            # The default chat ref rebuilt from the chat key defaults to
            # DM kind, so the branch rebinds from the message (miniapp
            # does the same) — without it /cgroup schedule and /cgroup
            # posts in a group met the "Scheduled posts belong to a
            # group chat" refusal.
            from ...community.groups import control_cgroup
            if message is not None:
                chat = message.chat
            return control_cgroup(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                sender_is_admin=self._group_admin_ok(message)
                if message is not None else None,
            )
        if kind == "room":
            # Live audio rooms (#107) — not owner-gated (shared surfaces,
            # community-scoped). Anyone in the community drives it.
            from ...community.audio_rooms import control_room
            return control_room(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "party":
            # Group parties (AA-05) — not owner-gated (shared surfaces,
            # group-scoped). Anyone in the group drives it; trivia wins
            # credit the one group economy through the token facade.
            # The default chat ref rebuilt from the chat key defaults to
            # DM kind, so the branch rebinds from the message (miniapp
            # does the same) — without it every /party in a group met
            # control_party's "Parties live in group chats" refusal.
            # The party's audio delivery rides the gateway (same
            # send_file pattern as the registry play path): a resolved
            # track file is SENT to the group as audio, not just named.
            from ...community.parties import control_party
            if message is not None:
                chat = message.chat
            _party_chat = chat
            _party_deliver = None
            if _party_chat is not None:
                def _party_deliver(path: str, caption: str,
                                   _chat: Any = _party_chat) -> bool:
                    try:
                        res = self.gateway.send_file(
                            _chat.platform,
                            f"{_chat.platform}:{_chat.chat_id}",
                            path, caption=caption[:1024], kind="audio")
                        if res is not None and getattr(
                                res, "ok", True) is False:
                            return False
                        return True
                    except Exception:  # noqa: BLE001 — delivery is best-effort
                        return False
            return control_party(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                deliver_audio=_party_deliver,
            )
        if kind == "ajo":
            # Rotating savings circles (AA-22) — not owner-gated
            # (shared surfaces, group-scoped). Anyone in the group
            # drives it.
            # The default chat ref rebuilt from the chat key defaults to
            # DM kind, so the branch rebinds from the message (miniapp
            # does the same) — without it every /ajo in a group met
            # control_ajo's "Ajo circles live in group chats" refusal.
            from ...community.ajo import control_ajo
            if message is not None:
                chat = message.chat
            return control_ajo(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "challenge":
            # Photo-proof challenges + streaks + squads (#87) — not
            # owner-gated (owner + community). Anyone drives it.
            from ...health.challenges import control_challenge
            return control_challenge(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind == "scam":
            # General scam assessment — not owner-gated (owner +
            # community, like /scamcheck). Composition layer: the
            # scam organ (L2) gets property listing checks and the
            # group scam-link feed ladder injected; buttons
            # correspond to the screen shown.
            from ...property.scam import check_listing
            from ...scam.surface import control_scam, scam_buttons
            from ...social.chat.group_scamlink import check_link
            from ...social.chat.tgbot_buttons import actionable

            _tail = command.tail or arg
            return actionable(
                control_scam(
                    _tail,
                    context=self.context,
                    chat=chat,
                    check_listing_fn=check_listing,
                    link_checker=check_link,
                ),
                scam_buttons(_tail),
                session="scam", session_edit=True)
        if kind == "scamcheck":
            # Nigerian rental scam check (#93) — not owner-gated
            # (owner + community). Anyone drives it.
            from ...property.scam import control_scamcheck
            return control_scamcheck(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "passport":
            # Rental passport (#94) — owner's private identity data,
            # owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...property.passport import control_passport
            return control_passport(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "watch":
            # Persistent match alerts (#96) — owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...triggers.saved_search import control_watch
            return control_watch(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "trigger":
            # Devon's automations — owner-only, live engine.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...triggers.chat import control_trigger
            return control_trigger(
                command.tail or arg, context=self.context, chat=chat)
        if kind == "sync":
            # Multi-device replication — owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...sync.surface import control_sync
            return control_sync(
                command.tail or arg, context=self.context, chat=chat)
        if kind == "aeo":
            # AEO/GEO visibility tracking (#97) — share of answer, owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...marketing.aeo import control_aeo
            return control_aeo(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "send":
            # Self-hosted send layer (#98) — Devon owns the mailgun,
            # owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...marketing.send import control_send
            return control_send(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "leads":
            # Comment → DM → lead loop (#100) — ManyChat pattern, owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...social.leads import control_leads
            return control_leads(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "shop":
            # Shop profile + business authority — owner-editable shop
            # facts and what Devon may decide vs must ask (SAFE
            # default), owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...commerce.shop_profile import control_shop
            return control_shop(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "brief":
            # Brief-first content pipeline (#99) — SERP-derived briefs,
            # owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...marketing.briefs import control_brief
            return control_brief(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "content":
            # Brief-first content pipeline (#99) — score/predict/schedule,
            # owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...marketing.briefs import control_content
            return control_content(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "guardrails":
            # Rule-based ad guardrails (#101) — autonomous-spend safety,
            # owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...marketing.guardrails import control_guardrails
            return control_guardrails(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "competitor":
            # No-access competitor intel (#102) — public data only,
            # owner-only. gapfix144: the render carries the verb
            # buttons (competitor_buttons, from the same tail) on a
            # declared session, and the long verbs (report /
            # insights / top / gaps) post live progress first — the
            # progress message is recorded under the session, so
            # the final render edits it in place.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...marketing.competitor import (
                competitor_buttons,
                control_competitor,
            )
            from ...social.chat.tgbot_buttons import actionable

            _tail = command.tail or arg
            _words = (_tail or "").strip().split(None, 1)
            _verb = _words[0].lower() if _words else ""
            # The funnel owns progress for this turn (handle_control
            # armed it): the organ's milestones report through the
            # shared channel, and the final render replaces the
            # working message in the funnel. No reporter is built
            # here.
            try:
                _result = control_competitor(
                    _tail, context=self.context, chat=chat,
                    progress=lambda t: self._note_command_progress(
                        chat_key, t))
            except Exception as exc:  # noqa: BLE001 - the failure renders, never a silent swap
                return actionable(
                    f"competitor {_verb} failed: {exc}",
                    competitor_buttons(_tail),
                    session="competitor", session_edit=True)
            return actionable(
                _result, competitor_buttons(_tail),
                session="competitor", session_edit=True)
        if kind == "cost":
            # Transparent cost display (extension #7) — toggleable
            # per-answer spend footer, today's spend, research budgets.
            # Owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            _cost_tail = (command.tail or arg or "").strip()
            _cost_head = _cost_tail.split(None, 1)[0].lower() if _cost_tail else ""
            if _cost_head == "whatsapp":
                # WhatsApp transport comparison lives in social/chat (L4):
                # llm/cost_display (L3) may not import upward, so the
                # whatsapp subverb routes here, in the L5 composition
                # layer. Gapfix R3-51.
                from ...social.chat.whatsapp_transport_cost import (
                    whatsapp_cost_reply,
                )
                return whatsapp_cost_reply(_cost_tail)
            from ...llm.cost_display import control_cost
            return control_cost(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "truecost":
            # True-cost calculator (#94) — pairs with the passport,
            # owner-only.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...property.passport import control_truecost
            return control_truecost(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "value":
            # DIY AVM (#95) — not owner-gated (owner + community).
            # Estimates inform; humans commit.
            from ...property.value import control_value
            return control_value(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "valuepick":
            # Comp-picker (#95) — not owner-gated (owner + community).
            from ...property.value import control_valuepick
            return control_valuepick(
                command.tail or arg,
                context=self.context,
                chat=chat,
            )
        if kind == "gtrip":
            # Group-travel stack: NOT owner-gated (every member drives it),
            # group chats only — control_gtrip refuses DMs itself.
            from ...travel.groups import control_gtrip

            if message is not None:
                chat = message.chat
            return control_gtrip(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
            )
        if kind in {"email", "gmail", "mail", "inbox"}:
            # Full mailbox surface. /gmail and /mail are aliases of /email;
            # bare /inbox lists the inbox instead of running triage.
            # Drafts are never auto-sent; sending needs the owner's
            # explicit "send it" after /email send <id> arms one draft.
            from ..email_triage import control_email

            tail = command.tail or arg
            if kind == "inbox":
                tail = f"inbox {tail}" if tail else "inbox"
            return control_email(tail, context=self.context)
        if kind in {"book", "books"}:
            return self._control_book(tail=command.tail or arg, chat_key=chat_key,
                                      message=message)
        if kind == "novel":
            return self._control_novel(tail=command.tail or arg, chat_key=chat_key)
        if kind in {"wisdom", "wis"}:
            # WisdomKeeper: /wisdom and its /wis alias share one handler.
            return self._control_wisdom(command.tail or arg, chat_key=chat_key,
                                        message=message)
        if kind == "decode":
            return self._control_decode(command.tail or arg, chat_key=chat_key,
                                        message=message)
        if kind == "map":
            return self._control_map(command.tail or arg, chat_key=chat_key,
                                     message=message)
        if kind == "cookies":
            return self._control_cookies(command.tail or arg,
                                         message=message)
        if kind == "cookielab":
            return self._control_cookielab(command.tail or arg)
        if kind == "structure":
            return self._control_structure(command.tail or arg)
        if kind == "investigate":
            return self._control_investigate(command.tail or arg)
        if kind == "monitor":
            return self._control_monitor(command.tail or arg)
        if kind == "watcher":
            return self._control_watcher(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "cipher":
            return self._control_cipher(command.tail or arg)
        if kind == "music":
            return self._control_music(command.tail or arg, chat_key=chat_key)
        if kind == "distribute":
            return self._control_distribute(command.tail or arg,
                                           chat_key=chat_key)
        if kind == "mylist":
            # The personal list: per user, unlimited.  The message
            # rides along so reply-to commands (/mylist add, remove,
            # preview, similar) can resolve the song the user
            # replied to.
            return self._control_mylist(command.tail or arg,
                                        chat_key=chat_key,
                                        message=message)
        if kind == "save":
            # /save is /mylist add on the replied-to song message.
            return self._control_mylist(
                "add " + (command.tail or arg),
                chat_key=chat_key, message=message)
        if kind == "play":
            # The owner key binds any pick-list this play opens to
            # the requesting user (Living Chat P1 targeting). It
            # rides a ContextVar into _control_play rather than a
            # new call argument: that seam is doubled in tests and
            # downstream variants with the two-argument shape, and
            # they must keep working unchanged.
            _owner = _pick_owner_key(message) \
                if message is not None else ""
            _tok = play_owner_var.set(_owner)
            # The intake command-claim key rides down as a
            # ContextVar (dupfix4 D4), like the owner key above:
            # the async download job re-checks who holds it at
            # SEND time, so a sibling that failed over and
            # claimed meanwhile stands this job down instead of
            # landing the second pick list. A ContextVar — not a
            # new call argument — so the two-argument
            # _control_play shape keeps working unchanged (that
            # seam is doubled in tests with the two-argument
            # signature).
            _claim = (self._command_claim_key_for(message)
                      if message is not None else "")
            _ctok = play_claim_var.set(_claim)
            try:
                return self._control_play(
                    command.tail or arg, chat_key=chat_key)
            finally:
                play_claim_var.reset(_ctok)
                play_owner_var.reset(_tok)
        if kind in {"anime", "manga", "anichar", "charpic", "staff",
                    "studio", "episodes", "animechars", "trailer",
                    "streaming", "animereview", "genres", "genre",
                    "topanime", "topmanga", "popular", "trending",
                    "airing", "upcoming", "season", "topchars",
                    "anischedule", "nextep", "recommend", "randomanime",
                    "randommanga", "randomchar", "animequote", "favorite",
                    "whatanime", "waifu", "neko", "kitsune", "husbando"}:
            # The anime organ (wave B): lookup/schedules/pictures/
            # favorites, one mixin entry for the whole family.
            return self._control_anime(
                kind, command.tail or arg, chat_key=chat_key,
                message=message)
        if kind in {"download", "tiktok", "ttdl", "instagram",
                    "spotify"}:
            # The owner key rides the same ContextVar as /play:
            # these commands all download+send in the background,
            # and the harvest tags the requester from it when the
            # job's own report never lands.
            _owner = _pick_owner_key(message) \
                if message is not None else ""
            _tok = play_owner_var.set(_owner)
            try:
                if kind == "download":
                    return self._control_download(
                        command.tail or arg, chat_key=chat_key)
                if kind in {"tiktok", "ttdl"}:
                    return self._control_tiktok(
                        command.tail or arg, chat_key=chat_key)
                if kind == "instagram":
                    return self._control_instagram(
                        command.tail or arg, chat_key=chat_key)
                return self._control_spotify(
                    command.tail or arg, chat_key=chat_key)
            finally:
                play_owner_var.reset(_tok)
        if kind == "aio":
            return self._control_aio(command.tail or arg, chat_key=chat_key)
        if kind == "video":
            return self._control_video(command.tail or arg,
                                       chat_key=chat_key,
                                       message=message)
        if kind in {"map-route", "headline", "teardown", "movie"}:
            return self._control_code_format(kind, command.tail or arg,
                                             chat_key=chat_key)
        if kind == "videocall":
            return self._control_videocall(command.tail or arg,
                                           chat_key=chat_key,
                                           message=message)
        if kind == "alternatives":
            return self._control_alternatives(command.tail or arg)
        if kind == "compute":
            return self._control_compute(command.tail or arg)
        if kind == "breach":
            return self._control_breach(command.tail or arg)
        if kind == "soundtrack":
            return self._control_soundtrack(command.tail or arg)
        if kind == "evidence":
            return self._control_evidence(command.tail or arg)
        if kind == "consensus":
            return self._control_consensus(command.tail or arg)
        if kind == "papergraph":
            return self._control_papergraph(command.tail or arg, message)
        if kind == "scholar":
            return self._control_scholar(command.tail or arg)
        if kind == "readpaper":
            return self._control_readpaper(command.tail or arg)
        if kind == "devask":
            return self._control_devask(command.tail or arg)
        if kind == "explain":
            return self._control_explain(command.tail or arg)
        if kind == "regex":
            return self._control_regex(command.tail or arg)
        if kind == "fmt":
            return self._control_fmt(command.tail or arg)
        if kind == "director":
            return self._control_director(command.tail or arg)
        if kind == "caption":
            return self._control_caption(command.tail or arg,
                                         chat_key=chat_key,
                                         message=message)
        if kind == "vision":
            return self._control_vision(command.tail or arg,
                                        chat_key=chat_key,
                                        message=message)
        if kind == "exec":
            return self._control_exec(command.tail or arg)
        if kind == "zip":
            return self._control_zip(command.tail or arg)
        if kind == "apps":
            return self._control_apps(command.tail or arg)
        if kind == "build":
            return self._control_build(command.tail or arg)
        if kind == "hub":
            return self._control_hub(command.tail or arg, chat_key=chat_key)
        if kind == "podcast":
            return self._control_podcast(command.tail or arg, chat_key=chat_key)
        if kind == "dj":
            return self._control_dj(command.tail or arg, chat_key=chat_key)
        if kind == "mix":
            return self._control_mix(command.tail or arg, chat_key=chat_key)
        if kind == "produce":
            return self._control_produce(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "like":
            return self._control_like(command.tail or arg)
        if kind == "dislike":
            return self._control_dislike(command.tail or arg)
        if kind in {"sham", "songrecon"}:
            return self._control_sham(command.tail or arg, chat_key=chat_key,
                                      message=message)
        if kind == "musicnote":
            # The music voice-note ask's buttons (owner-only — the
            # grant check above already denied non-owners). The
            # pending clip was stashed when the ask went out; the tap
            # consumes it.
            return self._control_musicnote(command.tail or arg,
                                           chat_key=chat_key)
        if kind == "fix":
            return self._control_fix(command.tail or arg)

        # ── feature flags ────────────────────────────────────────────────────
        if kind == "features":
            return self._control_features(command.tail or arg)

        # ── self-improvement arena ───────────────────────────────────────────
        if kind == "arena":
            return self._control_arena(
                command.tail or arg, chat_key=chat_key,
                player=self._game_player_for_key(chat_key), kind="dm")

        # ── single-account trials ────────────────────────────────────────────
        if kind == "trial":
            return self._control_trial(command.tail or arg, chat_key=chat_key)

        # ── identity bank (profile for signups) ──────────────────────────────
        if kind == "identity":
            return self._control_identity(command.tail or arg)

        # ── reachability wave: temp mail/SMS, browser, paper, people,
        # commitments, focus — capabilities that existed with no chat
        # surface. Temp inboxes are per-user: the message (sender id)
        # scopes the read, so one user can never read another's inbox.
        if kind == "tempmail":
            return self._control_tempmail(
                command.tail or arg, chat_key=chat_key, message=message)
        if kind == "checkmail":
            return self._control_checkmail(
                command.tail or arg, chat_key=chat_key, message=message)
        if kind == "vnumber":
            return self._control_vnumber(
                command.tail or arg, chat_key=chat_key, message=message)
        if kind == "checksms":
            return self._control_checksms(
                command.tail or arg, chat_key=chat_key, message=message)
        if kind == "browser":
            return self._control_browser(command.tail or arg, chat_key=chat_key,
                                         message=message)
        if kind == "webnav":
            return self._control_webnav(command.tail or arg, chat_key=chat_key,
                                        message=message)
        if kind == "takeover":
            # Top-level alias of /browser takeover (2026-12-02: the
            # owner typed /takeover and it did not exist — parse
            # returned None and the message fell through to chat).
            # Same handler, same owner-only gate.
            return self._control_browser_takeover(
                command.tail or arg, chat_key=chat_key, message=message)
        if kind == "paper":
            return self._control_paper(command.tail or arg, chat_key=chat_key)
        if kind == "people":
            return self._control_people(command.tail or arg, chat_key=chat_key)
        if kind == "commitments":
            return self._control_commitments(command.tail or arg, chat_key=chat_key)
        if kind == "account":
            return self._control_account(command.tail or arg, chat_key=chat_key)
        if kind == "decisions":
            return self._control_decisions(command.tail or arg, chat_key=chat_key)
        if kind == "iddocs":
            # Identity document tracker (AA-31) — the owner's private
            # documents, owner-only like /contracts.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...identity.chat import control_iddocs
            return control_iddocs(
                command.tail or arg,
                context=self.context,
                chat=chat,
                sender_id=getattr(message, "sender_id", "") if message else "",
                sender=getattr(message, "sender", "") if message else "",
                platform=(getattr(getattr(message, "chat", None), "platform", "")
                          or (str(chat_key).split(":", 1)[0] if chat_key else "")),
            )
        if kind == "focus":
            return self._control_focus(command.tail or arg, chat_key=chat_key)
        if kind == "assets":
            return self._control_assets(command.tail or arg, chat_key=chat_key)
        if kind == "legacy":
            return self._control_legacy(command.tail or arg, chat_key=chat_key)
        if kind == "family":
            return self._control_family(command.tail or arg, chat_key=chat_key)
        if kind == "household":
            return self._control_household(command.tail or arg, chat_key=chat_key)
        if kind == "show":
            return self._control_show(command.tail or arg, chat_key=chat_key)
        if kind == "characters":
            return self._control_characters(command.tail or arg, chat_key=chat_key)
        if kind == "stream":
            return self._control_stream(command.tail or arg, chat_key=chat_key)
        if kind == "life":
            return self._control_life(command.tail or arg, chat_key=chat_key)
        if kind == "prefs":
            return self._control_prefs(command.tail or arg, chat_key=chat_key)
        if kind == "presence":
            return self._control_presence(command.tail or arg, chat_key=chat_key)
        if kind == "publicface":
            return self._control_publicface(command.tail or arg, chat_key=chat_key)
        if kind == "backup":
            return self._control_backup(command.tail or arg, chat_key=chat_key)

        # ── direct game-start commands (/hangman, /mafia, …) ─────────────────
        # The any-chat path in _on_message normally intercepts these
        # before handle_control, but handle_control stays total: direct
        # callers (stacks, console, tour/heal) get the real game, never
        # a lying "unknown command /<kind>". The tour skips these kinds
        # explicitly — starting a game is interactive state, not a
        # read-only probe.
        if kind in GAME_START_COMMANDS:
            return self._control_game(
                kind + (" " + (command.tail or arg)
                        if (command.tail or arg) else ""),
                chat_key=chat_key,
                player=self._game_player_for_command(message, chat_key),
                # The chat kind rides the inbound message when
                # there is one (a failover re-entry for a GROUP
                # game must meet the §33 gate — the old hardcoded
                # "dm" smuggled starts into blocked groups);
                # the console path has no message and stays dm.
                kind=getattr(getattr(message, "chat", None),
                             "kind", "dm"),
                is_owner=is_owner)

        # ── expansion wave ───────────────────────────────────────────────────
        if kind == "game":
            # console path: no inbound message, so the player is derived from
            # the chat key (stable per chat) and the kind defaults to dm.
            # A failover re-entry carries the inbound message, so the
            # kind is the chat's real kind (see above). A group
            # re-entry proves quiz admin status from that message —
            # the console path has no message and stays owner-gated.
            quiz_admin = None
            if message is not None \
                    and str(getattr(getattr(message, "chat", None),
                                    "kind", "")).lower() == "group" \
                    and (command.tail or arg or "").split()[:1] == ["quiz"]:
                quiz_admin = self._quiz_group_admin_ok(message)
            return self._control_game(
                command.tail or arg, chat_key=chat_key,
                player=self._game_player_for_command(message, chat_key),
                kind=getattr(getattr(message, "chat", None),
                             "kind", "dm"),
                is_owner=is_owner,
                is_group_admin=quiz_admin,
                # the live message rides along (None on the console
                # path): a hunt photo proof is the attachment on it.
                message=message)
        if kind == "math":
            # Math Class via its standalone handler (same as the
            # any-chat game dispatch). A None return means the
            # outsider-in-DM gate fired — an honest redirect, since
            # handle_control has no conversation fall-through.
            res = self._control_math(
                command.tail or arg, chat_key,
                player=self._game_player_for_command(message, chat_key),
                kind=getattr(getattr(message, "chat", None), "kind", "dm"),
                is_owner=is_owner)
            if res is None:
                return ("Math Class is a group game — play it in a group "
                        "with /math.")
            return res
        if kind == "npc":
            # the living cast — game-scoped via the live room in this chat
            return self._control_npc(command.tail or arg, chat_key=chat_key)
        if kind == "charagent":
            # character agents — persistent entities beyond any one game
            return self._control_charagent(command.tail or arg,
                                           chat_key=chat_key)
        if kind == "dm":
            # the narrator's persona for the current game
            return self._control_dm(command.tail or arg, chat_key=chat_key)
        # ── arena gear: persistent equipment ─────────────────────────────────
        if kind in ("inventory", "equip", "unequip", "repair"):
            return self._control_gear(
                kind, command.tail or arg,
                player=self._game_player_for_command(message, chat_key))
        # ── progression ──────────────────────────────────────────────────────
        if kind == "level":
            return self._control_level(
                player=self._game_player_for_command(message, chat_key))
        # ── battle skills ────────────────────────────────────────────────────
        if kind == "skill":
            return self._control_skills(
                command.tail or arg,
                chat_key=chat_key,
                player=self._game_player_for_command(message, chat_key))
        # ── titles ───────────────────────────────────────────────────────────
        if kind == "title":
            return self._control_titles(
                command.tail or arg,
                player=self._game_player_for_command(message, chat_key))
        # ── RPG attributes ───────────────────────────────────────────────────
        if kind == "stats":
            return self._control_stats(
                command.tail or arg,
                player=self._game_player_for_command(message, chat_key))
        # ── daily hunt ───────────────────────────────────────────────────────
        if kind == "daily":
            return self._control_daily(
                player=self._game_player_for_command(message, chat_key))
        # ── per-game mastery tiers ───────────────────────────────────────────
        if kind == "mastery":
            return self._control_mastery(
                command.tail or arg,
                player=self._game_player_for_command(message, chat_key))
        # ── player-to-player gifting ─────────────────────────────────────────
        if kind == "gift":
            return self._control_gift(
                command.tail or arg,
                player=self._game_player_for_command(message, chat_key))
        if kind == "news":
            return self._control_news(command.tail or arg)
        if kind == "briefing":
            return self._control_briefing(command.tail or arg,
                                          chat_key=chat_key)
        if kind in {"translate", "tl"}:
            return self._control_translate(command.tail or "", message)
        # ── media expression (§21 + §22) ─────────────────────────
        if kind == "steal":
            return self._control_steal(command.tail or "", message)
        if kind == "sticker":
            return self._control_sticker(command.tail or "", message)
        if kind == "convert":
            return self._control_convert(command.tail or "", message)
        if kind == "gif":
            return self._control_gif(command.tail or "", message)
        if kind == "emoji":
            return self._control_emoji(command.tail or "", message)
        if kind == "customemoji":
            return self._control_customemoji(command.tail or "", message)
        if kind == "emojiart":
            return self._control_emojiart(command.tail or "", message)
        if kind == "react":
            return self._control_react(command.tail or "", message)
        if kind == "create":
            return self._control_create(command.tail or "", message)
        if kind in {
                "awoo", "baka", "bite", "blush", "bonk", "bored",
                "bully", "cringe", "cry", "cuddle", "dance",
                "facepalm", "feed", "glomp", "handhold",
                "handshake", "happy", "highfive", "hug",
                "kiss", "laugh", "lick", "nom", "pat",
                "poke", "pout", "shrug", "slap", "sleep", "smile",
                "smug", "stare", "thumbsup", "tickle", "wave",
                "wink", "yeet"}:
            # The per-emotion reaction GIFs (wave C): the set
            # is spelled out so the catalog's handler-path scan
            # sees every kind; expression.REACTION_GIFS is the
            # same set with its sources + captions, and
            # tests/test_reaction_gifs.py pins the two equal.
            return self._control_reaction(
                kind, command.tail or "", message)
        if kind in {
                "joke", "dadjoke", "progjoke", "chuck", "fact", "fact2",
                "catfact", "numfact", "advice", "quote",
                "dog", "cat", "fox", "meme", "riddle", "8ball",
                "choose", "activity", "pokemon", "history", "nasa",
                "calc"}:
            # The fun one-shots (FEI gap wave D): the set is
            # spelled out so the catalog's handler-path scan
            # sees every kind; social/chat/fun.py's FUN_COMMANDS
            # is the same set with its sources + chains, and
            # tests/test_fun_oneshots.py pins the two equal.
            return self._control_fun(
                kind, command.tail or "", message)
        if kind == "imgedit":
            # Direct image edits in chat: /imgedit filter|crop|resize|
            # rotate|flip|text|watermark|meme|<free text> on a replied
            # or attached photo — the op library as a command, delivered
            # as a fresh media send (WhatsApp can't edit media in
            # place). Handler lives beside /removebg in runtime_makers.
            return self._control_imgedit(command.tail or "", message)
        if kind == "productshot":
            # One-shot product photo: bg-remove → clean studio
            # background → per-platform resize → watermark / price
            # overlay, filed under a SKU when one is given.
            return self._control_productshot(command.tail or "", message)
        if kind == "flyer":
            # Post-ready promo flyer for a shop product (owner-only):
            # price/stock come from the real shop catalog, never
            # invented. Handler lives beside /productshot in
            # runtime_makers.
            return self._control_flyer(command.tail or "", message)
        if kind in {
                "qcard", "canvasquote", "iqc", "wndwqute", "meme2",
                "fakemsg", "fakettc", "nokiamsg", "fakeff",
                "fakeffduo", "ffgirl",
                "removebg", "qr", "ocr", "shorturl", "unshorten", "bible",
                "couplepp", "pp"}:
            # The makers & tools (FEI gap wave E): the set is
            # spelled out so the catalog's handler-path scan
            # sees every kind; social/chat/makers.py's
            # MAKER_COMMANDS is the same set with its sources,
            # rungs and renderer, and tests/test_maker_tools.py
            # pins the two equal.
            return self._control_makers(
                kind, command.tail or "", message)
        if kind == "mock":
            # Mock screens (FakeDetail port phases 0+1): the
            # organ lives in social/chat/mock_screens/ and
            # the handler in runtime_mock_screens.py.  The
            # kind set is spelled out for the catalog's
            # handler-path scan; mock_screens.MOCK_COMMANDS
            # is the same set, pinned equal by
            # tests/test_mock_screens.py.
            return self._control_mock(
                kind, command.tail or "", message)
        if kind == "fonts":
            # FontLibrary (font census S3): the stocked
            # library's browse surface — the registry lives in
            # media/typography/fontlib.py and the handler in
            # runtime_fonts.py.  The kind is spelled out for
            # the catalog's handler-path scan.
            return self._control_fonts(
                kind, command.tail or "", message)
        if kind in {
                "archive", "unarchive", "mutechat", "unmutechat",
                "readchat", "unreadchat", "star", "unstar",
                "forward",
                "unsend", "edit", "editmsg", "antiedit",
                "block", "unblock", "anticall", "disappear",
                "statusreact", "poststatus", "gstatus", "sendonce",
                "sendnote", "chanstory",
                "statusaud", "statusviewers",
                "channeltexts", "convtexts",
                "banchecker", "gcstatus",
                "statusinfo", "pollres", "tagall", "hidetag",
                "antitag", "viewonce", "vv",
                "joinlink", "newgroup", "newchannel", "leave",
                "myprofile", "privacy", "makepoll", "vcf",
                "addcontact", "sendloc", "sendcontact",
                "find", "findall", "searchall", "sendlater",
                "deletechat", "clearhistory", "botprofile",
                "invoice", "labels", "catalog", "broadcast",
                "wpay"}:
            # The chat & privacy set (FEI gap wave F): the set
            # is spelled out so the catalog's handler-path scan
            # sees every kind; social/chat/chatops.py's
            # CHATOPS_COMMANDS is the same set, and
            # tests/test_chatops_wavef.py pins the two equal.
            # Owner-only account ops on his personal surfaces —
            # none of these kinds is in PUBLIC_COMMANDS.
            return self._control_chatops(
                kind, command.tail or "", message)
        if kind == "pulse":
            return self._control_pulse(command.tail or arg, chat_key=chat_key, message=message)
        if kind == "code":
            return self._control_code(command.tail, chat_key=chat_key)
        if kind == "checkpoint":
            return self._control_checkpoint(command.tail, chat_key=chat_key)
        if kind == "rewind":
            return self._control_rewind(command.tail, chat_key=chat_key)
        if kind == "checkpoints":
            return self._control_checkpoints(command.tail, chat_key=chat_key)
        if kind == "py":
            return self._control_py(command.tail, chat_key=chat_key)
        if kind == "remember":
            return self._control_remember(command.tail or arg, chat_key=chat_key)
        if kind == "recall":
            return self._control_recall(command.tail or arg)
        if kind == "forget":
            return self._control_forget(command.tail or arg)
        if kind == "review":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_review(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "representations":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_representations(command.tail or arg,
                                                 chat_key=chat_key)
        if kind == "tutor":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_tutor(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "ekiti":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_ekiti(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "course":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_course(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "health":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_health(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "train":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_train(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "form":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_form(command.tail or arg,
                                      chat_key=chat_key)
        if kind == "film":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_film(command.tail or arg,
                                      chat_key=chat_key)
        if kind == "audio":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_audio(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "overview":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_overview(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "character":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_character(command.tail or arg,
                                           chat_key=chat_key)
        if kind == "audiobook":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_audiobook(command.tail or arg,
                                           chat_key=chat_key)
        if kind == "graph":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_graph(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "route":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_route(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "eta":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_eta(command.tail or arg,
                                     chat_key=chat_key)
        if kind == "congestion":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_congestion(command.tail or arg,
                                            chat_key=chat_key)
        if kind == "planning":
            # Census #20: the unified planning surface — status,
            # alerts, graph/route/eta/congestion, what-if, logistics.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_planning(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "routine":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_routine(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "home":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_home(command.tail or arg,
                                      chat_key=chat_key)
        if kind == "store":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_store(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "track":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_track(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "untrack":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_untrack(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "trip":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_trip(command.tail or arg,
                                      chat_key=chat_key)
        if kind == "travelclient":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            from ...travel.whitelabel import _control_travelclient
            return _control_travelclient(self, command.tail or arg,
                                         chat_key=chat_key)
        if kind == "i18n":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_i18n(command.tail or arg,
                                      chat_key=chat_key)
        if kind == "location":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_location(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "travel":
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_travel(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "tts":
            return self._control_tts(command.tail or arg, chat_key=chat_key)
        if kind == "sing":
            return self._control_sing(command.tail or arg, chat_key=chat_key)
        # (no second `if kind == "say"` here: the single /say branch above
        # routes all three forms, including rich voice via _control_say —
        # a second branch would be unreachable dead code.)
        if kind == "stt":
            return self._control_stt(command.tail or arg)
        if kind == "look":
            return self._control_look(command.tail or arg, chat_key=chat_key)
        if kind == "schedule":
            return self._control_schedule(command.tail or arg)
        if kind == "motivation":
            return self._control_motivation(command.tail or arg)
        if kind == "db":
            return self._control_db(command.tail or arg)
        if kind == "storage":
            return self._control_storage(command.tail or arg)
        if kind == "artifact":
            return self._control_artifact(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "goals":
            return self._control_goals(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "careers":
            return self._control_careers(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "recruit":
            return self._control_recruit(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "ticket":
            self._ticket_reporter = (
                getattr(message, "sender", "") if message else "") or ""
            self._ticket_reporter_id = (
                getattr(message, "sender_id", "") if message else "") or ""
            return self._control_ticket(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "triage":
            return self._control_triage(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "wiki":
            return self._control_wiki(command.tail or arg,
                                      chat_key=chat_key)
        if kind == "datasci":
            return self._control_datasci(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "drafts":
            return self._control_drafts(command.tail or arg,
                                        chat_key=chat_key,
                                        message=message)
        if kind == "ideas":
            return self._control_ideas(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "day":
            return self._control_day(command.tail or arg,
                                     chat_key=chat_key)
        if kind == "media":
            return self._control_media(command.tail or arg,
                                       chat_key=chat_key)
        if kind == "explore":
            return self._control_explore(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "calendar":
            return self._control_calendar(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "repurpose":
            return self._control_repurpose(command.tail or arg,
                                           chat_key=chat_key)
        if kind == "engage":
            return self._control_engage(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "api":
            return self._control_api(command.tail or arg)
        if kind == "connectors":
            return self._control_connectors(command.tail or arg,
                                            chat_key=chat_key,
                                            message=message)
        if kind == "integrations":
            return self._control_integrations(command.tail or arg,
                                              chat_key=chat_key)
        if kind == "connect":
            tail = (command.tail or arg or "").strip()
            if not tail:
                return ("usage: /connect <name> — connect a service from "
                        "chat, e.g. /connect github.")
            return self._control_connectors("connect " + tail,
                                            chat_key=chat_key,
                                            message=message)
        if kind == "keys":
            return self._control_keys(command.tail or arg,
                                      chat_key=chat_key,
                                      message=message)
        if kind == "provision":
            return self._control_provision(command.tail or arg,
                                           chat_key=chat_key,
                                           message=message)
        if kind == "models":
            return self._control_models(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "mcp":
            return self._control_mcp(command.tail or arg,
                                     chat_key=chat_key)
        if kind == "control":
            return self._control_control(command.tail or arg,
                                         chat_key=chat_key)
        if kind == "a2a":
            return self._control_a2a(command.tail or arg,
                                     chat_key=chat_key)
        if kind == "llmguard":
            # LLM I/O guardrails — owner-only. The _is_control_command
            # gate already routes CONTROL_COMMANDS kinds for the
            # operator only; this inline check is belt-and-braces for
            # direct _handle_control_inner callers.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_llmguard(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "prompt":
            # Prompt compiler status — owner-only, list-only. Same
            # belt-and-braces operator check as /llmguard.
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_prompt(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "notion":
            return self._control_notion(command.tail or arg)
        if kind == "gcal":
            return self._control_gcal(command.tail or arg)
        if kind == "trello":
            return self._control_trello(command.tail or arg)
        if kind == "exness":
            return self._control_exness(command.tail or arg)
        if kind == "stripe":
            return self._control_stripe(command.tail or arg)
        if kind == "swarm":
            return self._control_swarm(command.tail or arg, chat_key=chat_key)
        if kind == "dns":
            return self._control_dns(command.tail or arg)
        if kind == "scan":
            _tail = command.tail or arg
            _first = (_tail or "").split()[0] if (_tail or "").split() \
                else ""
            if _first.lower().startswith(("http://", "https://")) \
                    and message is not None:
                # A URL target is the security-audit exposure
                # scan (owner, 2026-11-03), not a port scan.
                return self._control_audit_scan(_tail, message)
            return self._control_scan(_tail)
        if kind == "whois":
            return self._control_whois(command.tail or arg)
        if kind == "ports":
            return self._control_ports(command.tail or arg)
        if kind == "proxy":
            return self._control_proxy(command.tail or arg)
        if kind == "tor":
            return self._control_tor(command.tail or arg)
        if kind == "onion":
            return self._control_onion(command.tail or arg)
        if kind == "combo":
            return self._control_combo(command.tail or arg)
        if kind == "enum":
            return self._control_enum(command.tail or arg)
        if kind == "recon":
            return self._control_recon(command.tail or arg)
        if kind == "subbrute":
            return self._control_subbrute(command.tail or arg)
        if kind == "chain":
            return self._control_chain(command.tail or arg)
        if kind == "disclose":
            return self._control_disclose(command.tail or arg)
        if kind == "seed":
            return self._control_seed(command.tail or arg)
        if kind == "bin":
            return self._control_bin(command.tail or arg)
        if kind == "sec":
            return self._control_sec(command.tail or arg)
        if kind == "security":
            return self._control_security(command.tail or arg)
        if kind == "av":
            # antivirus console in chat (owner-only).
            if message is not None and not self._is_operator(message):
                return "that one's just for the owner."
            return self._control_av(command.tail or arg)
        if kind == "toolhub":
            return self._control_toolhub(command.tail or arg, chat_key)
        if kind == "workspace":
            return self._control_workspace(
                command.tail or arg, message=message, chat_key=chat_key)
        if kind == "gen":
            return self._control_gen(command.tail or arg)
        if kind == "osint":
            return self._control_osint(command.tail or arg, chat_key=chat_key)
        if kind == "record":
            return self._control_record(command.tail or arg)
        if kind == "macro":
            return self._control_macro(command.tail or arg, chat_key=chat_key)
        if kind == "file":
            return self._control_file(command.tail or arg, chat_key)
        if kind == "publish":
            return self._control_publish(command.tail or arg)
        if kind == "deliver":
            return self._control_deliver(command.tail or arg, chat_key)
        if kind == "data":
            return self._control_data(command.tail or arg, chat_key=chat_key)
        if kind == "evolve":
            return self._control_evolve(command.tail or arg, chat_key=chat_key)
        if kind == "upgrade":
            # the originating chat rides along so _control_upgrade can
            # re-check the owner gate itself (defense in depth — a direct
            # call with a non-owner chat is denied, fail-closed).
            if message is not None:
                chat = getattr(message, "chat", None) or chat
            return self._control_upgrade(command.tail or arg, _chat=chat)
        if kind == "speak":
            return self._control_speak(command.tail or arg,
                                       chat_key=chat_key,
                                       message=message)
        if kind == "voice":
            return self._control_voice(command.tail, chat_key,
                                       message=message)
        if kind == "mocap":
            return self._control_mocap(command.tail, chat_key,
                                       message=message)
        if kind == "cloudcam":
            return self._control_cloudcam(command.tail, chat_key,
                                          message=message)
        if kind == "facemcap":
            return self._control_facemcap(command.tail, chat_key,
                                          message=message)
        if kind == "facemesh":
            return self._control_facemesh(command.tail, chat_key,
                                          message=message)
        if kind == "g2p":
            return self._control_g2p(command.tail, chat_key,
                                     message=message)
        if kind == "sentence":
            return self._control_sentence(command.tail, chat_key,
                                         message=message)
        if kind == "smarthome":
            return self._control_smarthome(command.tail, chat_key,
                                           message=message)
        if kind == "camwall":
            return self._control_camwall(command.tail, chat_key,
                                         message=message)
        if kind == "env":
            return self._control_env(command.tail, chat_key,
                                     message=message)
        if kind == "robot":
            return self._control_robot(command.tail, chat_key,
                                       message=message)
        if kind == "kinect":
            return self._control_kinect(command.tail, chat_key,
                                        message=message)
        if kind == "hardware":
            return self._control_hardware(command.tail, chat_key,
                                          message=message)
        if kind == "mesh":
            return self._control_mesh(command.tail, chat_key,
                                      message=message)
        if kind == "hubserver":
            return self._control_hubserver(command.tail, chat_key,
                                           message=message)
        if kind == "native":
            return self._control_native(command.tail, chat_key,
                                        message=message)
        if kind == "offline":
            return self._control_offline(command.tail, chat_key,
                                         message=message)
        if kind == "devonos":
            return self._control_devonos(command.tail, chat_key,
                                         message=message)
        if kind == "host":
            return self._control_host(command.tail, chat_key,
                                      message=message)
        if kind == "powerplan":
            return self._control_powerplan(command.tail, chat_key,
                                           message=message)
        if kind == "sysprofile":
            return self._control_sysprofile(command.tail, chat_key,
                                            message=message)
        if kind == "vtuber":
            return self._control_vtuber(command.tail, chat_key,
                                        message=message)
        if kind == "live":
            return self._control_live(command.tail, chat_key,
                                      message=message)
        if kind == "project":
            return self._control_project(command.tail, chat_key,
                                         message=message)
        if kind == "voices":
            return self._control_voices(command.tail or arg,
                                        chat_key=chat_key)
        if kind == "clonevoice":
            return self._control_clonevoice(command.tail, chat_key,
                                            message=message)
        if kind == "bet":
            return self._control_bet(command.tail or arg, chat_key=chat_key)
        if kind == "desk":
            return self._control_desk(command.tail or arg, chat_key=chat_key)
        if kind == "markets":
            return self._control_markets(command.tail or arg, chat_key=chat_key)
        if kind == "pattern":
            return self._control_pattern(command.tail or arg, chat_key=chat_key)
        if kind == "apk":
            return self._control_apk(command.tail or arg, chat_key=chat_key)
        if kind == "re":
            return self._control_re(command.tail or arg, chat_key=chat_key)
        if kind == "pump":
            return self._control_pump(command.tail or arg, chat_key=chat_key)
        if kind == "money":
            from ..opportunities import handle_money_command
            return handle_money_command(command.tail or arg, self.context)
        if kind == "finance":
            return self._control_finance(command.tail or arg, chat_key=chat_key)
        if kind == "weather":
            return self._control_weather(command.tail or arg)
        if kind == "tz":
            return self._control_tz(command.tail or arg)
        if kind == "task":
            return self._control_task(command.tail or arg, chat_key=chat_key)
        if kind == "mind":
            return self._control_mind(command.tail or arg, chat_key=chat_key)
        if kind == "notify":
            return self._control_notify(command.tail or arg)
        if kind == "proactive":
            return self._control_proactive(arg)
        if kind == "cases":
            return self._control_cases(command.tail or arg)
        if kind == "runs":
            return self._control_runs(command.tail or arg)
        if kind == "worldmodel":
            return self._control_worldmodel(command.tail or arg)
        if kind == "craft":
            return self._control_craft(command.tail or arg)
        if kind == "webgame":
            return self._control_webgame(command.tail or arg)
        if kind == "glossary":
            return self._control_glossary(command.tail or arg)
        if kind == "read":
            return self._control_read(command.tail or arg, chat_key=chat_key,
                                      message=message)
        if kind == "mission":
            return self._control_mission(command.tail or arg, chat_key=chat_key)
        if kind == "image":
            return self._control_image(command.tail or arg,
                                       chat_key=chat_key, message=message)
        if kind == "imggen":
            return self._control_imggen(command.tail or arg)
        if kind == "outfit":
            return self._control_outfit(command.tail or arg,
                                        chat_key=chat_key,
                                        message=message)
        if kind == "poster":
            return self._control_poster(command.tail or arg)
        if kind == "trellis":
            return self._control_trellis(command.tail or arg,
                                         chat_key=chat_key,
                                         message=message)
        if kind == "unirig":
            return self._control_unirig(command.tail or arg,
                                        chat_key=chat_key,
                                        message=message)
        if kind == "blender":
            return self._control_blender(command.tail or arg,
                                         chat_key=chat_key,
                                         message=message)
        if kind == "shorts":
            return self._control_shorts(command.tail or arg)
        if kind == "animato":
            return self._control_animato(command.tail or arg)
        if kind == "clip":
            return self._control_clip(command.tail or arg)
        if kind == "trend":
            return self._control_trend(command.tail or arg)
        if kind == "trendops":
            return self._control_trendops(command.tail or arg,
                                          chat_key=chat_key)
        if kind == "lens":
            return self._control_lens(command.tail or arg)

        # ── devon: the autonomous dev agent ─────────────────────────────────
        if kind == "devon":
            return self._control_devon(command.tail, chat_key=chat_key)
        if kind == "general":
            return self._control_general(command.tail,
                                         chat_key=chat_key)

        # ── reasoning: explicit, auditable multi-step thought ───────────────
        if kind == "think":
            return self._control_think(command.tail or arg, chat_key=chat_key)
        if kind == "benchmark":
            return self._control_benchmark(command.tail or arg)

        # A dynamically registered plugin kind parses but has no
        # built-in branch — the bridge that contributed it answers.
        _plugin_reply = self._plugin_dispatch(
            kind, arg, command.tail or "", message,
            is_owner=is_owner)
        if _plugin_reply is not None:
            return _plugin_reply

        return f"unknown command /{kind}"

    # ── search control commands ──────────────────────────────────────────────
    def _base_rate_limit(self) -> int:
        try:
            return int(self.settings.chat.max_per_hour)
        except Exception as e:
            record_failure("runtime.PartnerRuntime._base_rate_limit", e)
            return 60

    @staticmethod
    def _ref_from_key(key: str):
        from ...social.chat.base import ChatRef

        plat, _, cid = key.partition(":")
        return ChatRef(platform=plat or "local", chat_id=cid or key)

    def _typing_enabled(self, chat: ChatRef) -> bool:
        """False where the owner ordered the typing simulation off.

        - Personal bot (``telegram-personal``) is owner-only: no typing
          delay / fake indicator on any of its chats.
        - Userbot (``telegram`` MTProto) in the owner's DM: no typing
          delay / fake indicator. Other userbot chats are unchanged.
        - Everything else — main gated bot (``telegram-bot``) included,
          in owner and non-owner chats — keeps the existing behavior.
        """
        if chat.platform == "telegram-personal":
            return False
        if chat.platform == "telegram" and is_owner_chat(
                chat, owner_chats=getattr(self, "_owner_chats", ())):
            return False
        return True

    def _owner_reply_ledger(self) -> Any:
        """The owner-replied suppression ledger (register #28).

        One per runtime, formed lazily so test doubles and partial
        constructions still get the real behavior. The brain reaches
        it through ``context.ledger``-style duck typing via
        ``PartnerBrain.owner_reply_ledger``.
        """
        ledger = getattr(self, "_owner_reply_ledger_obj", None)
        if ledger is None:
            from .owner_replies import OwnerReplyLedger
            ledger = OwnerReplyLedger()
            self._owner_reply_ledger_obj = ledger
        return ledger

    def _button_pick_store(self) -> Any:
        """The numbered button-fallback pick store (register #27)."""
        store = getattr(self, "_button_pick_store_obj", None)
        if store is None:
            from .button_picks import ButtonPickStore
            store = ButtonPickStore()
            self._button_pick_store_obj = store
        return store

    def _register_button_picks(self, chat_key: str,
                               commands: list, *,
                               owner_key: str = "") -> str:
        return self._button_pick_store().register(
            chat_key, list(commands), owner_key=owner_key)

    def _button_pick_hook(self, message: ChatMessage) -> str | None:
        """Bare number reply after a numbered button fallback.

        Mirrors the /play pick hook's contract: a bare number with
        a live pick list executes that pick's command through the
        control dispatch (grant re-checked there); anything else
        returns None and the turn flows on untouched. Never raises.

        Targeting (Living Chat P1): the pick resolves in the
        SENDER's (chat, owner) slot — another user's card in the
        same group is never consumed — and a pick against a card
        that was replaced or expired answers honestly instead of
        flowing on in silence.
        """
        text = (message.text or "").strip()
        if not text.isdigit():
            return None
        from ...core.operations import PickStatus
        from .button_picks import STALE_PICK_MESSAGE
        try:
            res = self._button_pick_store().take_result(
                message.chat.key, int(text),
                owner_key=_pick_owner_key(message))
        except Exception as exc:  # noqa: BLE001 - hook never eats chat
            record_failure(
                "runtime.PartnerRuntime._button_pick_hook", exc)
            return None
        if res.status is PickStatus.STALE:
            return STALE_PICK_MESSAGE
        if res.status is not PickStatus.OK or not res.command:
            return None
        return self.handle_control(
            "/" + res.command.lstrip("/"), message.chat.key,
            message=message)

    def _send_mind_reply(self, message: ChatMessage, reply: str) -> None:
        """Send a CoreMind reply through the narration scrub.

        Personal surfaces (the owner's own accounts — wa.me,
        Telegram MTProto, Discord personal) never see internal
        narration: the router's ``(route: …)`` parentheticals and
        "I'll report back" scaffold promises are stripped at this
        boundary whatever composer produced them (owner order
        2026-11-05, register #33 — the raw started notes used to be
        sent verbatim). A reply that is narration through and
        through sends nothing: the job's own artifact is the
        message. Bot surfaces keep their text byte-identical;
        degenerate-brain gating upstream is untouched.
        """
        # modnoreply: orchestrator status notes never go to a
        # GROUP. A planning/done note ("multi-part goal — the
        # orchestrator is planning it:", "orchestrator: done …")
        # is internal narration about Devon's own work, and a
        # /help must never trigger a planning-status post in a
        # group — the turn is still consumed and the job still
        # runs; the result goes to the journal. The prefixes are
        # defined once in coremind (ORCHESTRATOR_STATUS_PREFIXES)
        # and shared here so the two suppression points cannot
        # drift apart. Lazily imported: the module-level import
        # direction is runtime -> coremind already, but this
        # method is hot and the import stays local.
        if message.chat.kind == ChatKind.GROUP:
            try:
                from ..coremind import is_orchestrator_status_text

                if is_orchestrator_status_text(reply):
                    _log.info(
                        "mind reply suppressed in group %s: "
                        "orchestrator status note is journal-only",
                        message.chat.key)
                    return
            except Exception:  # noqa: BLE001 - suppression never eats a turn
                pass
        if is_personal_platform(message.chat.platform):
            reply = scrub_narration(reply)
            if not str(reply or "").strip():
                return
            # Deliberation hold (2026-11-06): the same third check
            # as _send_reply's gate — a mind reply composed with a
            # model can carry the model's deliberation about the
            # conversation, and on a personal surface that is held
            # to silence, never sent in the owner's voice. Journaled
            # hash-only, like every hold at this boundary.
            _delib_reason = deliberation_reason(reply)
            if _delib_reason:
                import hashlib

                record_failure(
                    "runtime.PartnerRuntime._send_mind_reply:"
                    "deliberation_guard",
                    ValueError(
                        f"mind reply deliberation held "
                        f"({_delib_reason}) on "
                        f"{message.chat.platform} in "
                        f"{message.chat.key}: sha256="
                        f"{hashlib.sha256(reply.encode('utf-8')).hexdigest()[:16]} "
                        f"len={len(reply)}"))
                self._bump("deliberation_held")
                return
        try:
            self._typing_for(message.chat, reply)
            self.gateway.send(message.chat.platform, message.chat, reply)
        except Exception as exc:  # noqa: BLE001
            _log.warning("mind reply send failed: %s", exc)

    def _typing_for(self, chat: ChatRef, text: str, *, cap: float = 10.0) -> None:
        """Length-scaled typing before a short outgoing reply (control
        answers, game moves). Skipped in groups when configured off; never
        raises — typing is cosmetic."""
        partner_cfg = self.settings.partner
        if not self._typing_enabled(chat):
            return
        if chat.kind == ChatKind.GROUP and not partner_cfg.typing_in_groups:
            return
        try:
            self.gateway.typing(
                chat.platform, chat,
                seconds=human_typing_seconds(
                    text, minimum=1.5, cap=cap, rng=self.brain.presence_rng,
                ),
            )
        except Exception as e:
            record_failure("runtime.PartnerRuntime._typing_for", e)
            _log.debug("typing indicator failed (cosmetic)", exc_info=True)

    # ── receipt acknowledgment (presentation Phase 1) ─────────────

    def _ack_will_answer(self, message) -> bool:  # type: ignore[no-untyped-def]
        """Will this surface answer ``message``? The receipt gate.

        Mirrors the dispatch disciplines in ``_process_inner``: a
        recognized command stands down when another surface owns
        it; an operator's recognized command is always handled;
        game / public-bot / group-claimed commands always earn a
        reply (a run or an honest refusal); an unrecognized or
        outsider slash falls through to conversation, where a
        group message is answered only when the brain would speak
        and a DM always gets its turn."""
        text = str(getattr(message, "text", "") or "").strip()
        if text.startswith("/"):
            try:
                from ...social.chat.control import GAME_COMMANDS, parse_control
                command = parse_control(text)
            except Exception as exc:  # noqa: BLE001 - a gate never breaks intake
                record_failure(
                    "runtime.PartnerRuntime._ack_will_answer", exc)
                command = None
            if command is not None:
                if self._command_stands_down(message, command):
                    return False
                if self._is_operator(message):
                    return True
                # /math in an outsider DM is conversation, not a
                # game claim — the conversational rule below decides
                # it (a DM answers).
                game_claim = (
                    (command.kind == "game"
                     or command.kind in GAME_COMMANDS)
                    and not (command.kind == "math"
                             and message.chat.kind == ChatKind.DM))
                if game_claim:
                    return True
                if message.chat.platform == "telegram-bot":
                    return True
                if message.chat.kind == ChatKind.GROUP:
                    return True
                # An outsider's slash in a DM falls through to her
                # as ordinary text — the conversational rule below.
        if message.chat.kind == ChatKind.GROUP:
            try:
                return bool(self.brain.should_speak_in_group(message))
            except Exception as exc:  # noqa: BLE001 - a gate never breaks intake
                record_failure(
                    "runtime.PartnerRuntime._ack_will_answer:group", exc)
                return False
        return True

    def _acknowledge_inbound(self, message) -> None:  # type: ignore[no-untyped-def]
        """Receipt acknowledgment: when she WILL answer an inbound
        message, the message first visibly lands — a light reaction
        in her moment vocabulary (``expression.pick_reaction``,
        context-aware, never a fixed emoji), or, where no reaction
        can land, the read-receipt rung (``gateway.mark_read``).

        The constitution, in order:

        - exactly once per message: the meta flag is set before
          any attempt, and redeliveries of one platform message id
          within the boot are deduped by id;
        - never when she won't answer (:meth:`_ack_will_answer`) —
          stood-down commands, group turns she stays silent on;
        - personal surfaces (the §15 live gate): a standing owner
          stop halts the act like every personal-surface act; a
          degraded / no-model brain is observe-only — no receipt
          while a degraded episode is open; every landed act is
          journaled in the personal vault (``note_message_acted``),
          the ``/react`` path's own discipline;
        - group rooms: the §33 system-output gate decides whether
          her bot systems may show output there at all (the
          ``_group_gate`` the ``/react`` command answers to; DMs
          pass by construction);
        - failures are recorded, never raised: a receipt must not
          break intake.
        """
        if not getattr(message, "incoming", False) or self.dry_run:
            return
        meta = getattr(message, "meta", None)
        if not isinstance(meta, dict) or meta.get("ack_done"):
            return
        partner_cfg = getattr(self.settings, "partner", None)
        reactions_on = bool(
            getattr(partner_cfg, "receipt_reactions", True))
        read_on = bool(getattr(partner_cfg, "receipt_read_rung", True))
        if not reactions_on and not read_on:
            return
        chat = message.chat
        platform = str(chat.platform or "")
        # Redelivery dedupe: one platform message identity gets one
        # acknowledgment per boot, however many times a bridge
        # replays it inside the stale window.
        seen = getattr(self, "_ack_seen_ids", None)
        if seen is None:
            seen = self._ack_seen_ids = set()
        dedupe_key = ""
        if getattr(message, "message_id", ""):
            dedupe_key = (
                f"{platform}:{chat.key}:{message.message_id}")
            if dedupe_key in seen:
                meta["ack_done"] = True
                return
        if not self._ack_will_answer(message):
            return
        # Group rooms: §33 decides whether her bot systems show
        # output there (DMs pass by construction).
        try:
            if not self._group_gate(message, "reaction"):
                return
        except Exception as exc:  # noqa: BLE001 - the gate is a guard
            record_failure(
                "runtime.PartnerRuntime._acknowledge_inbound:gate", exc)
            return
        # Personal surfaces: sticky owner stop + degraded-brain
        # observe-only, and the vault journal for what lands.
        personal = is_personal_platform(platform)
        svc: Any = None
        rec: Any = None
        if personal:
            try:
                if self._get_brain_gate().degraded_now:
                    return
            except Exception as exc:  # noqa: BLE001 - the gate is a guard
                record_failure(
                    "runtime.PartnerRuntime._acknowledge_inbound:gate",
                    exc)
                return
            try:
                svc, rec = self._chatops_personal_account(platform)
            except Exception:  # noqa: BLE001 - the gate is a guard
                svc, rec = None, None
            if rec is not None:
                try:
                    if svc["registry"].owner_stopped(platform):
                        return
                except Exception as exc:  # noqa: BLE001 - a guard
                    record_failure(
                        "runtime.PartnerRuntime._acknowledge_inbound:gate",
                        exc)
                    return
        # From here the act is committed: mark BEFORE attempting,
        # so no failure (and no second path) can double-fire.
        meta["ack_done"] = True
        if dedupe_key:
            if len(seen) > 4096:
                seen.clear()
            seen.add(dedupe_key)
        landed = ""
        emoji = ""
        if reactions_on and getattr(message, "message_id", ""):
            try:
                from ...social.chat.expression import pick_reaction
                # No fixed default: the receipt reacts only when
                # the moment calls for a face (a matching rule);
                # an unmatched message falls through to the read
                # rung below instead of landing a 👍 on every
                # message she answers (over-fire, 2026-11-14).
                emoji = pick_reaction(
                    str(getattr(message, "text", "") or ""),
                    platform=platform, default="")
            except Exception as exc:  # noqa: BLE001 - a receipt is cosmetic
                record_failure(
                    "runtime.PartnerRuntime._acknowledge_inbound:pick",
                    exc)
                emoji = ""
            if emoji:
                # The message's full original key (gapfix166),
                # when the adapter stamped it from the bridge's
                # inbound event: the reaction then rides the key
                # WhatsApp assigned instead of the bridge's
                # memory — a message the bridge has not seen in
                # this process lifetime still reacts.
                wa_key = (getattr(message, "meta", None) or {}).get(
                    "wa_key")
                result = self.gateway.react(
                    platform, chat, str(message.message_id), emoji,
                    key=wa_key if isinstance(wa_key, dict) else None)
                if getattr(result, "ok", False):
                    landed = "reaction"
                else:
                    _log.debug(
                        "receipt reaction refused on %s: %s",
                        platform, getattr(result, "error", ""))
        if not landed and read_on \
                and self.gateway.mark_read(platform, chat):
            landed = "read"
        if not landed:
            return
        self._bump("acks")
        if personal and rec is not None:
            try:
                svc["personal"].note_message_acted(
                    platform,
                    kind=("message_reacted" if landed == "reaction"
                          else "message_read"),
                    account_id=rec.id,
                    chat_id=str(chat.chat_id or ""),
                    source_id=str(
                        getattr(message, "message_id", "") or ""),
                    note=("receipt " + landed
                          + (f" {emoji}" if landed == "reaction"
                             else "")
                          + " — she is answering this one"))
            except Exception as exc:  # noqa: BLE001 - journal is a record
                record_failure(
                    "runtime.PartnerRuntime._acknowledge_inbound:journal",
                    exc)

    def _typing_keepalive(self, chat: ChatRef, stop: threading.Event) -> None:
        """Hold "typing…" up while the brain is working (own daemon thread).

        Platforms expire the indicator (Telegram ~5s, Discord ~10s), so it
        is refreshed on a short cadence until the reply starts or the
        patience budget runs out. Works with both blocking adapters
        (Telegram/Discord hold the call for the window) and fire-and-forget
        ones (the bridge), since the wait tops up the cycle to the tick.
        """
        try:
            self._typing_keepalive_loop(chat, stop)
        finally:
            # One-shot thread: don't leak its DB connection (gateway.send ->
            # touch opens one on the first successful send).
            self._release_db_thread()

    def _typing_keepalive_loop(self, chat: ChatRef, stop: threading.Event) -> None:
        """Body of :meth:`_typing_keepalive` (split out so the wrapper can
        own the thread-teardown ``finally``)."""
        partner_cfg = self.settings.partner
        if chat.kind == ChatKind.GROUP and not partner_cfg.typing_in_groups:
            return
        typing_on = self._typing_enabled(chat)
        tick = max(0.2, partner_cfg.typing_keepalive_seconds)
        deadline = time.time() + partner_cfg.typing_keepalive_budget
        # One "still thinking" line in a DM when the answer is taking a long
        # time — a cold model rung needs minutes, and silence reads as
        # death (which is exactly when owners reach for Ctrl+C).
        notice_at = partner_cfg.slow_reply_notice_seconds
        noticed = False
        started_all = time.time()
        while not stop.is_set() and time.time() < deadline:
            if (not noticed and notice_at > 0
                    and chat.kind != ChatKind.GROUP
                    and time.time() - started_all >= notice_at):
                noticed = True
                try:
                    self.gateway.send(chat.platform, chat,
                                      "one sec — still thinking, the model is slow right now")
                except Exception:  # noqa: BLE001 - the notice must never kill the reply
                    _log.warning("slow-reply notice failed for %s", chat.key)
            started = time.time()
            if typing_on and not self.gateway.typing(chat.platform, chat, seconds=tick):
                return  # no adapter / platform down — stop, don't retry blindly
            stop.wait(max(0.05, tick - (time.time() - started)))

    def _note_control_delivery(self) -> None:
        """Record one delivery made during this control dispatch.

        The no-empty law in :meth:`handle_control` (register #32)
        treats a parsed command's empty reply as silence UNLESS a
        delivery was recorded during the dispatch. Handlers that
        answer by sending through a seam that never touches
        :meth:`_send_long` — a tool call such as ``file_send`` — mark
        the delivery here, on success only, so a delivered answer is
        never followed by a false "bug on my end". Marking never
        breaks a send.
        """
        try:
            _control_deliveries.set(_control_deliveries.get() + 1)
        except Exception as exc:  # noqa: BLE001 - marking never breaks a send
            _log.debug("control delivery mark failed: %s", exc)

    def _send_long(self, platform: str, chat, text: str,
                   limit: int = 3800, *, parse_mode: str = "",
                   reply_to: str = "") -> int:
        """Send a long text in chunks (Telegram's hard cap is 4096 chars).

        Each chunk gets its own length-scaled typing run, so a report split
        into five pages reads as five real typing sessions, not a telegraph.

        Chunks split at paragraph → sentence → word boundaries via the
        shared lossless chunker (never mid-word when a boundary fits) —
        the old hard ``text[i:i+limit]`` slicing cut words and sentences
        in half. The join of the chunks is exactly ``text``.

        ``parse_mode`` renders the chunks formatted (the gateway
        repairs the HTML up front and re-chunks markup-balanced);
        ``reply_to`` quotes the command on the first chunk only —
        the proof a sibling resolves its deferral on. Both default
        off, so existing callers are unchanged.

        Returns the number of chunks actually delivered. A failed chunk is
        a warning log, never silent — callers must not treat the return as
        "delivered" without checking it (see :meth:`_send_long_checked`).
        """
        from ...social.chat.chunking import chunk_message

        partner_cfg = self.settings.partner
        typing_on = (
            self._typing_enabled(chat)
            and (getattr(chat, "kind", ChatKind.DM) != ChatKind.GROUP
                 or partner_cfg.typing_in_groups)
        )
        sent = 0
        pieces = chunk_message(text, max_text=limit)
        total = len(pieces)
        for i, chunk in enumerate(pieces):
            if typing_on:
                self.gateway.typing(
                    platform, chat,
                    seconds=human_typing_seconds(
                        chunk,
                        mood=self.brain.mood.current().values,
                        rng=self.brain.presence_rng,
                        minimum=partner_cfg.typing_seconds,
                        cap=partner_cfg.typing_cap_seconds,
                    ),
                )
            try:
                # Fail-open: the legacy chunk path must keep working
                # on a bare gateway whose send() takes no kwargs
                # (the pinned wave-F1 harness) — pass the quote and
                # the parse mode only when the caller set them.
                _kwargs: dict[str, str] = {}
                if parse_mode:
                    _kwargs["parse_mode"] = parse_mode
                if reply_to and i == 0:
                    _kwargs["reply_to"] = reply_to
                result = self.gateway.send(
                    platform, chat, chunk, **_kwargs)
                if result.ok:
                    sent += 1
                else:
                    _log.warning("send_long: chunk %d/%d to %s failed: %s",
                                 sent + 1, total, getattr(chat, "key", chat),
                                 result.error)
                    break
            except Exception as exc:  # noqa: BLE001
                _log.warning("send_long: chunk %d/%d to %s raised %s: %s",
                             sent + 1, total, getattr(chat, "key", chat),
                             type(exc).__name__, exc)
                break
        if sent:
            try:
                _control_deliveries.set(_control_deliveries.get() + sent)
            except Exception as exc:  # noqa: BLE001 - marking never breaks a send
                _log.debug("control delivery mark failed: %s", exc)
        return sent

    def _send_long_checked(self, platform: str, chat, text: str,
                           limit: int = 3800, *, intent: str = "",
                           kind: str = "", title: str = "",
                           buttons=None, parse_mode: str = "",
                           reply_to: str = "",
                           mentions=None,
                           origin_command: str = "",
                           frame_title: str = "") -> str:
        """Send a long text; ``""`` when delivered, an honest failure note
        when NOTHING got through.

        Callers that used to do ``self._send_long(...); return ""`` ("report
        already delivered in chunks") must use this: a total send failure
        used to vanish silently, leaving the owner with no reply at all.

        Doc 16 P4: before the chunk dump, the output goes through
        the shared live reader (social/chat/live_reader.py), which
        owns the output router's reader sessions — medium and long
        outputs arrive as a reader introduction with working
        controls (and, for the longest, HTML/raw file actions),
        and exact content lands as the raw original.
        Short outputs keep the exact legacy chunk path, and ANY
        router-side failure falls back to it: the routed path is an
        upgrade, never a new way to lose a reply.  ``intent="inline"``
        is the caller's explicit ask for inline text and skips the
        router entirely; ``kind`` declares exact content
        ("code"/"data"); ``title`` names the output for its reader
        introduction and file names.  ``buttons`` (authored rows),
        ``parse_mode``, ``reply_to``, ``mentions`` and
        ``origin_command`` ride the reader introduction when one
        is sent, so a routed control reply keeps its actions, its
        formatting, its command quote (the 192 proof) and the
        keyboard its origin command earns; the chunked fallback
        keeps the quote and the parse mode.

        Format sweep phase 3: ``frame_title`` is the command frame
        for the self-sending handlers that bypass
        :meth:`_send_control_reply` — the command kind, the same
        string the funnel frames with, so a handler's short path
        and long path wear the same head.  It is a separate opt-in
        from ``title`` on purpose: the funnel itself calls this
        helper with ``title="control reply"`` for over-long
        replies, and that is a delivery label, not a command name
        — game replies flow through it unframed by rule, and a
        title-based frame would frame them with a bogus head.
        Callers that pass nothing are byte-identical to before.
        """
        if frame_title:
            from ...social.chat.design import frame_command_reply as _frame_long_reply

            text = _frame_long_reply(text, frame_title)
        if (text or "").strip() and intent != "inline" and \
                self._send_long_routed(platform, chat, text,
                                       limit=limit, kind=kind,
                                       title=title, buttons=buttons,
                                       parse_mode=parse_mode,
                                       reply_to=reply_to,
                                       origin_command=origin_command,
                                       mentions=mentions):
            return ""
        sent = self._send_long(platform, chat, text, limit=limit,
                               parse_mode=parse_mode,
                               reply_to=reply_to)
        if sent == 0 and (text or "").strip():
            return ("⚠️ delivery failed — I couldn't send that message "
                    "(gateway down?). Nothing was delivered; check the logs.")
        return ""

    def _send_long_routed(self, platform: str, chat, text: str, *,
                          limit: int = 3800, kind: str = "",
                          title: str = "", buttons=None,
                          parse_mode: str = "", reply_to: str = "",
                          mentions=None,
                          origin_command: str = "") -> bool:
        """Try the Doc 16 output router for one long output.

        True means the output was DELIVERED by its route (reader
        introduction sent, or the raw document sent); False means
        the caller falls back to the legacy chunked send — for
        chunk-routed outputs, for transports that cannot hold the
        richer routes, and for ANY router failure (no context on a
        bare runtime, a store error, a failed send).  Never raises.

        ``buttons`` are authored rows the caller wants carried on
        the reader introduction, after the pager's own rows — a
        routed control reply keeps its actions instead of losing
        them to the reader.  ``parse_mode`` renders the
        introduction formatted (the gateway repairs the HTML up
        front and re-chunks markup-balanced); ``reply_to`` quotes
        the command the output answers (the 192 proof — a sibling
        resolves its deferral on the quoted post); ``mentions``
        rides the introduction as the ping list.
        """
        try:
            from ...social.chat.live_reader import LiveReader

            live = LiveReader.for_context(self.context)
            chat_key = str(getattr(chat, "key", "") or platform)
            plan = live.open_text(
                text, platform=platform, reader_key=f"chat:{chat_key}",
                limit=limit, kind=kind, title=title)
            _log.info(
                "output route %s (%s) — %d chars via _send_long_checked",
                plan.decision.kind, plan.decision.reason, len(text))
            if plan.decision.kind == "chunks":
                return False
            delivered = False
            if plan.decision.kind == "document":
                import os
                import tempfile
                from contextlib import suppress

                fd, path = tempfile.mkstemp(
                    prefix="devon-output-", suffix=".txt")
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(plan.file_bytes)
                    result = self.gateway.send_file(
                        platform, chat, path, caption=plan.caption,
                        name=plan.file_name)
                finally:
                    with suppress(OSError):
                        os.unlink(path)
                delivered = bool(getattr(result, "ok", False))
            else:
                intro_buttons = list(plan.buttons or [])
                if buttons:
                    intro_buttons.extend(
                        [list(row) for row in buttons if row])
                # Fail-open: pass the quote, the parse mode and the
                # ping list only when the caller set them, so a bare
                # gateway whose send() takes no kwargs still works.
                _intro_kwargs: dict[str, object] = {}
                if parse_mode:
                    _intro_kwargs["parse_mode"] = parse_mode
                if reply_to:
                    _intro_kwargs["reply_to"] = reply_to
                if mentions:
                    _intro_kwargs["mentions"] = mentions
                if origin_command:
                    _intro_kwargs["origin_command"] = origin_command
                result = self.gateway.send(
                    platform, chat, plan.intro_text,
                    buttons=intro_buttons or None,
                    **_intro_kwargs)
                delivered = bool(getattr(result, "ok", False))
            if delivered:
                # Same delivery accounting _send_long performs, so
                # handle_control's no-empty law sees the routed send
                # exactly like a chunked one.
                try:
                    _control_deliveries.set(_control_deliveries.get() + 1)
                except Exception as exc:  # noqa: BLE001 - marking only
                    _log.debug("control delivery mark failed: %s", exc)
            return delivered
        except Exception as exc:  # noqa: BLE001 — fall back, never lose
            record_failure("runtime._send_long_routed", exc)
            return False

    def _notify(self, chat: Any, text: str) -> None:
        """Best-effort chat notification (background book pipeline)."""
        try:
            self.gateway.send(chat.platform, chat, text)
        except Exception as e:
            record_failure("runtime.PartnerRuntime._notify", e)

    def start_platform(self, name: str) -> dict[str, Any]:
        name = name.strip().lower()
        # An owner start revokes any standing owner stop order for
        # the platform (durable intent, pairing registry) BEFORE
        # the gateway moves — a reconcile beat landing between the
        # two must already see the order lifted.
        self._set_platform_owner_stopped(name, False)
        if name == "whatsapp":
            # The WhatsApp surface starts through its reconcile:
            # the resolved account's bridge is ensured through
            # the supervisor and the adapter attaches to THAT
            # bridge — the generic gateway start would raise an
            # adapter against the static config endpoint with no
            # bridge behind it (the dead-port attach this fixes).
            # None = no account paired; the generic start owns
            # that case as before.
            routed = self._start_whatsapp_surface()
            if routed is not None:
                return routed
        if name == "telegram":
            # The Telegram surface starts through its reconcile:
            # the resolved account's session is verified through
            # the pairer and the adapter attaches to THAT session
            # file — the generic gateway start would raise an
            # adapter against the static config session with no
            # pool truth behind it (and preflight would block on
            # an interactive login for an unauthorized session).
            # None = no account paired; the generic start owns
            # that case as before.
            routed = self._start_telegram_surface()
            if routed is not None:
                return routed
        return self.gateway.start_one(name, self.on_message)

    def stop_platform(self, name: str) -> dict[str, Any]:
        name = name.strip().lower()
        # Record the owner's stop order FIRST, durably: the
        # WhatsApp live-attach reconcile (and its startup twin)
        # honor it, so this stop sticks across beats and restarts
        # instead of lasting only until the pool next looks live.
        self._set_platform_owner_stopped(name, True)
        return self.gateway.stop_one(name)

    # ── agent modes: one persistent engine for /agent, /proposals, ticks ──

    @property
    def agent_modes(self) -> Any:
        """The runtime's ONE persistent :class:`AgentModes`.

        Shared by ``/agent``, ``/proposals`` approve/deny, and the
        scheduled tick — a fresh engine per command would have no
        sources and no pending initiatives.  Its engine files
        approval-gated initiatives into ``proactive_log`` via
        :meth:`_file_initiative_proposal`, and its approval policy is
        the existing autonomy mode (:meth:`_initiative_requires_approval`).
        A half-built runtime (tests using ``__new__``) falls back to a
        bare ``AgentModes`` so mode commands never crash chat.
        """
        cached = self.__dict__.get("_agent_modes")
        if cached is not None:
            return cached
        try:
            from ..modes import AgentModes

            modes = AgentModes(
                proposal_sink=self._file_initiative_proposal,
                requires_approval=self._initiative_requires_approval)
        except Exception as e:
            record_failure("runtime.PartnerRuntime.agent_modes", e)
            from ..modes import AgentModes

            modes = AgentModes()
        self.__dict__["_agent_modes"] = modes
        try:
            self.context.extras["agent_modes"] = modes
        except Exception as e:
            record_failure("runtime.PartnerRuntime.agent_modes:4831", e)
        return modes

    def _initiative_requires_approval(self, spec: dict[str, Any],
                                      ctx: dict[str, Any]) -> bool:
        """Approval policy for modes initiatives: the existing autonomy mode.

        ``/mode suggest`` → initiatives wait for approval in
        ``/proposals``; ``/mode auto`` (default) → they run
        immediately.  A spec-level ``requires_approval`` bool is
        honoured by the engine before this callable is consulted.
        """
        try:
            settings = (getattr(self, "settings", None)
                        or getattr(self.context, "settings", None))
            mode = getattr(getattr(settings, "partner", None),
                           "autonomy_mode", "auto")
        except Exception as e:
            record_failure("runtime.PartnerRuntime._initiative_requires_approval", e)
            mode = "auto"
        return str(mode or "auto").strip().lower() == "suggest"

    def _file_initiative_proposal(self, initiative: Any,
                                  spec: dict[str, Any],
                                  ctx: dict[str, Any]) -> str:
        """File a held initiative into the proposals queue (``proactive_log``).

        ``kind="initiative"`` so ``/proposals`` lists it and
        :meth:`approve` / :meth:`deny` route it to the modes engine
        instead of the message-send path — approving an initiative
        RUNS its action; sending the proposal text as a chat message
        would be wrong for an action.  Returns the proposal id
        (= the initiative id, so routing is a direct lookup).
        Delegates to :func:`nomorals.agents.modes.file_initiative_proposal`
        — the one filing seam for the runtime, the CLI and the
        scheduler fallback, so a held initiative lands in the same
        queue whichever process held it.
        """
        from ..modes import file_initiative_proposal

        return file_initiative_proposal(
            self.context.db, initiative, spec, ctx,
            on_error=lambda e: record_failure(
                "runtime.PartnerRuntime._file_initiative_proposal", e))

    # ── proposal deny asks: the Deny tap's second step ────────

    #: How long a deny-reason ask stays armed for its answer —
    #: the draft asks' TTL (long enough to type a reason, short
    #: enough that an unrelated message much later is never
    #: captured as one).
    _PROPOSAL_ASK_TTL_S = 900.0

    def _proposal_ask_store(self) -> dict[str, dict[str, Any]]:
        store = getattr(self, "_proposal_asks", None)
        if store is None:
            store = self._proposal_asks = {}
        return store

    def _note_proposal_ask(self, chat_key: str,
                           proposal_id: str) -> None:
        """Arm one chat's deny-reason ask (single slot per chat —
        a new tap's ask replaces the old, the pending-ask
        idiom)."""
        self._proposal_ask_store()[chat_key] = {
            "action": "deny", "proposal_id": proposal_id,
            "at": time.time()}

    def _is_pending_upgrade(self, proposal_id: str) -> bool:
        """True when *proposal_id* is a research upgrade ticket
        still ``proposed`` — the one proposal kind whose denial
        REQUIRES a reason (UpgradeQueue.deny demands it; the
        proactive kinds deny reasonless). Fail-soft: a lookup
        failure reads as False and the plain deny result
        stands."""
        pid = (proposal_id or "").strip()
        if not pid:
            return False
        try:
            from ..upgrade_queue import UpgradeQueue

            row = UpgradeQueue(self.context).get(pid)
        except Exception as e:  # noqa: BLE001 - lookup garnish only
            record_failure(
                "runtime.PartnerRuntime._is_pending_upgrade", e)
            return False
        return row is not None and row.get("status") == "proposed"

    def _deny_ask_prompt(self, proposal_id: str,
                         chat_key: str) -> str:
        """Arm the reason ask for *chat_key* and return its
        prompt — the reply a Deny tap (or a typed bare deny) on
        an upgrade ticket produces, naming the ticket and what
        happens next. The proposal itself does not move."""
        self._note_proposal_ask(chat_key, proposal_id)
        return (f"⛔ denying upgrade proposal {proposal_id} "
                "needs a reason — reply with it and the denial "
                "lands with the reason recorded. ('cancel' drops "
                "the ask; the proposal stays pending.)")

    def _proposal_deny_ask_prompt(self, arg: str,
                                  chat_key: str) -> str | None:
        """The /proposals interception's deny arm: when the tail
        is ``deny <id>`` with NO reason and <id> is a pending
        upgrade ticket, arm the reason ask and return its
        prompt; otherwise None — the tail runs through
        :meth:`_proposals_command` exactly as before (a deny
        carrying its reason, any proactive deny, and every
        other verb)."""
        if not chat_key:
            return None
        parts = (arg or "").strip().split(None, 2)
        if len(parts) < 2 or parts[0].lower() != "deny":
            return None
        if len(parts) > 2 and parts[2].strip():
            return None
        if not self._is_pending_upgrade(parts[1]):
            return None
        return self._deny_ask_prompt(parts[1], chat_key)

    def _proposal_ask_answer(self, message: Any) -> str | None:
        """Complete an armed deny-reason ask from the owner's
        next message in the same chat.

        Called from ``_process_inner`` for incoming operator
        messages that are not commands (after the draft asks).
        Returns the reply to send, or None when no live ask is
        armed for this chat (the message is ordinary chat and
        flows on untouched). The answer text IS the reason: the
        ask is consumed by the attempt and the outcome reported
        either way — a ticket decided between the tap and the
        answer fails honestly here (UpgradeQueue.deny refuses
        a non-proposed ticket), never silently re-denied with
        the new reason. "cancel" disarms with the proposal
        untouched. Never raises.
        """
        chat_key = getattr(getattr(message, "chat", None), "key",
                           "") or ""
        store = self._proposal_ask_store()
        ask = store.get(chat_key)
        if not ask:
            return None
        if time.time() - float(ask.get("at") or 0) \
                > self._PROPOSAL_ASK_TTL_S:
            store.pop(chat_key, None)
            return None
        text = (getattr(message, "text", "") or "").strip()
        if not text:
            return None
        pid = str(ask.get("proposal_id") or "")
        if text.lower() in ("cancel", "never mind", "nevermind"):
            store.pop(chat_key, None)
            return f"okay — dropped that; {pid} stays pending."
        store.pop(chat_key, None)
        result = self.deny(pid, text)
        if result.get("ok"):
            return (f"⛔ denied {pid} — reason recorded: {text}")
        err = result.get("error") or "no reason given"
        return f"couldn't deny {pid}: {err}"

    def _proposals_command(self, arg: str) -> str | None:
        """The /proposals subcommands: ``show <id>`` (the
        inspection view — the FULL proposal, readable before any
        decision), ``approve <id>``, ``deny <id> [reason]`` (deny
        takes an optional reason; upgrade tickets require one —
        UpgradeQueue.deny demands it). Returns None when *arg* is
        not a subcommand form, so the caller falls through to the
        list. Approve/deny go through the shared engine
        (:meth:`approve` / :meth:`deny`) — no parallel path."""
        parts = (arg or "").strip().split(None, 2)
        if not parts:
            return None
        verb = parts[0].lower()
        if verb in ("show", "inspect", "view"):
            sub_id = parts[1] if len(parts) > 1 else ""
            if not sub_id:
                return "usage: /proposals show <proposal_id>"
            return self.proposal_detail(sub_id)
        if verb in ("approve", "deny"):
            sub_id = parts[1] if len(parts) > 1 else ""
            if not sub_id:
                return f"usage: /proposals {verb} <proposal_id>"
            if verb == "approve":
                result = self.approve(sub_id)
            else:
                result = self.deny(
                    sub_id, parts[2] if len(parts) > 2 else "")
            if result.get("ok"):
                return f"{verb}d {sub_id} → {result.get('status', 'done')}"
            err = result.get("error") or "no reason given"
            return f"{verb} failed: {err}"
        return None

    def proposals(self, status: str = "pending") -> list[dict[str, Any]]:
        """Everything awaiting owner approval, unified across both queues.

        Two proposal systems exist, and /proposals used to show only one:
        * proactive sends (``proactive_log``, status ``pending``) — the
          autonomy suggest-mode queue.
        * research upgrade tickets (``upgrade_proposals``, status
          ``proposed``) — filed by the research loop via UpgradePipeline.

        The research-loop notification says "N proposal(s)", so the owner
        checks /proposals — which read only proactive_log and always came
        back empty for research proposals. This returns both, each row
        tagged with ``queue`` ("proactive" | "upgrade"), upgrades first
        (they are the ones the notification points at).
        """
        rows: list[dict[str, Any]] = []
        try:
            from ..upgrade_queue import UpgradeQueue

            for row in UpgradeQueue(self.context).list(status="proposed"):
                r = dict(row)
                r["queue"] = "upgrade"
                rows.append(r)
        except Exception as e:
            record_failure("runtime.PartnerRuntime.proposals", e)
        for row in self.context.db.query(
            "SELECT * FROM proactive_log WHERE status = ? ORDER BY decided_at DESC LIMIT 50",
            (status,),
        ):
            r = dict(row)
            r["queue"] = "proactive"
            rows.append(r)
        return rows

    # ── proposal inspection (/proposals show <id>) ─────────────────

    @staticmethod
    def _proposal_ts(value: Any) -> str:
        """An epoch as a readable local stamp ("" when unusable)."""
        try:
            ts = float(value)
        except (TypeError, ValueError):
            return ""
        if ts <= 0:
            return ""
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))

    def _find_pending_proposal(self, proposal_id: str):
        """Resolve *proposal_id* among the PENDING proposals: exact
        id first, then a unique id prefix (the same resolution
        /upgrade show accepts). Returns ``(row, candidates)`` —
        row None with a non-empty candidate list means the prefix
        was ambiguous; the caller names the candidates rather
        than silently showing some other proposal."""
        pid = (proposal_id or "").strip()
        if not pid:
            return None, []
        rows = self.proposals()
        for row in rows:
            if str(row.get("id") or "") == pid:
                return row, []
        matches = [r for r in rows
                   if str(r.get("id") or "").startswith(pid)]
        if len(matches) == 1:
            return matches[0], []
        return None, matches

    def _decided_proposal_status(self, proposal_id: str) -> str:
        """The decided status of a non-pending proposal id (either
        queue), or "" when the id is unknown anywhere — so a show
        on an already-decided proposal says so instead of reading
        as unknown. Never raises."""
        pid = (proposal_id or "").strip()
        if not pid:
            return ""
        try:
            from ..upgrade_queue import UpgradeQueue

            row = UpgradeQueue(self.context).get(pid)
            if row is not None and row.get("status") != "proposed":
                return str(row.get("status") or "")
        except Exception as e:  # noqa: BLE001 - lookup garnish only
            record_failure("runtime.PartnerRuntime.proposal_detail.upgrade", e)
        try:
            row = self.context.db.query_one(
                "SELECT * FROM proactive_log WHERE id = ?", (pid,))
            if row is not None and row.get("status") != "pending":
                return str(row.get("status") or "")
        except Exception as e:  # noqa: BLE001 - lookup garnish only
            record_failure("runtime.PartnerRuntime.proposal_detail.proactive", e)
        return ""

    def proposal_detail(self, proposal_id: str) -> str:
        """The full inspection view for ONE proposal — everything
        the list truncates away: the complete body, which system
        filed it, its evidence/reasoning, when it was filed, and
        in plain words what approving and what denying concretely
        do. An id that isn't pending gets an honest line naming
        the id (already-decided when it was decided, ambiguous
        when a prefix matches several) — never a crash, never a
        different proposal shown in its place."""
        pid = (proposal_id or "").strip()
        if not pid:
            return "usage: /proposals show <proposal_id>"
        row, candidates = self._find_pending_proposal(pid)
        if row is None:
            if candidates:
                ids = ", ".join(
                    str(r.get("id") or "") for r in candidates[:6])
                return (f"{pid!r} matches more than one pending "
                        f"proposal ({ids}) — use the full id.")
            decided = self._decided_proposal_status(pid)
            if decided:
                return (f"proposal {pid} is not pending — it's "
                        f"already {decided}.")
            return (f"no pending proposal {pid!r} — /proposals "
                    f"lists what's waiting.")
        return self._render_proposal_detail(row)

    def _render_proposal_detail(self, row: dict[str, Any]) -> str:
        pid = str(row.get("id") or "")
        if row.get("queue") == "upgrade":
            from ..upgrade_chat import render_upgrade_show

            when = self._proposal_ts(row.get("created_at"))
            head = f"proposal {pid} — research upgrade ticket"
            if when:
                head += f" · filed {when}"
            lines = [head, "", render_upgrade_show(row)]
            claims = [str(c) for c in (row.get("claim_ids") or []) if c]
            if claims:
                lines += ["", f"evidence claims: {', '.join(claims)}"]
            lines += [
                "",
                "if you approve: the patch plan above is applied "
                "and its tests run (test-gated) — a failed apply is "
                "recorded as failed, nothing half-lands silently.",
                "if you deny: the ticket closes as denied and "
                "nothing is applied — a reason is required "
                "(/proposals deny <id> <reason>).",
            ]
            return "\n".join(lines)
        kind = str(row.get("kind") or "message")
        platform = str(row.get("platform") or "")
        chat_id = str(row.get("chat_id") or "")
        when = self._proposal_ts(
            row.get("decided_at") or row.get("created_at"))
        reason = str(row.get("reason") or "")
        content = str(row.get("content") or "")
        lines = [f"proposal {pid} — proactive queue · kind: {kind}"]
        meta = []
        if when:
            meta.append(f"filed {when}")
        if platform or chat_id:
            meta.append(f"target {platform}:{chat_id}")
        if meta:
            lines.append(" · ".join(meta))
        if reason:
            lines += ["", f"filed as: {reason}"]
        lines += ["", "full proposal:", content, ""]
        if kind == "initiative":
            lines.append(
                "if you approve: the initiative RUNS — its action "
                "executes now. The text above is its description; "
                "it is not sent anywhere as a message.")
            lines.append(
                "if you deny: the action is discarded and never runs.")
        else:
            lines.append(
                f"if you approve: the message above is sent to "
                f"{platform}:{chat_id} exactly as written.")
            lines.append(
                "if you deny: it's discarded — nothing is sent.")
        return "\n".join(lines)

    def approve(self, proposal_id: str) -> dict[str, Any]:
        # Upgrade tickets (upg_…) live in upgrade_proposals, not
        # proactive_log — route them to approve+implement (same as
        # /upgrade approve), not the autonomy path (which would fail
        # with "unknown proposal").
        try:
            from ..upgrade_queue import UpgradePipeline, UpgradeQueue

            if UpgradeQueue(self.context).get(proposal_id) is not None:
                try:
                    done = UpgradePipeline(self.context).approve_and_implement(
                        proposal_id, by="owner")
                except Exception as exc:  # noqa: BLE001 — already recorded failed
                    return {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"}
                return {"ok": True,
                        "status": done.get("status", "implemented"),
                        "proposal": done}
        except Exception as e:
            record_failure("runtime.PartnerRuntime.approve", e)
        # Initiatives (kind="initiative") live in proactive_log but are
        # ACTIONS, not messages — approving one RUNS the action via the
        # modes engine.  This routes BEFORE the autonomy/direct paths,
        # which would send the proposal text as a chat message.
        try:
            row = self.context.db.query_one(
                "SELECT * FROM proactive_log WHERE id = ?", (proposal_id,))
            if row is not None and row.get("kind") == "initiative":
                try:
                    init = self.agent_modes.approve_proposal(proposal_id)
                except KeyError:
                    # Orphaned by a restart: the in-memory action is gone.
                    # Leave the row pending and say so honestly — the
                    # owner can /deny it to clear it.
                    return {"ok": False,
                            "error": f"initiative {proposal_id!r} is no "
                                     "longer pending (restarted since it was "
                                     "proposed) — deny it to clear it"}
                status = "approved" if init.status == "done" else "failed"
                try:
                    self.context.db.execute(
                        "UPDATE proactive_log SET status = ?, acted_at = ? "
                        "WHERE id = ?",
                        (status, time.time(), proposal_id))
                except Exception as e:
                    record_failure("runtime.PartnerRuntime.approve:4961", e)
                return {"ok": init.status == "done", "status": status,
                        "error": init.error or None,
                        "initiative": init.to_dict()}
        except Exception as e:
            record_failure("runtime.PartnerRuntime.approve:4966", e)
        if self._autonomy is not None:
            return self._autonomy.approve(proposal_id)
        return _direct_approve(self.context, self.gateway, proposal_id)

    def deny(self, proposal_id: str, reason: str = "") -> dict[str, Any]:
        # Upgrade tickets need a denial reason (UpgradeQueue.deny
        # requires one) — ask for it instead of failing silently.
        try:
            from ..upgrade_queue import UpgradeQueue

            row = UpgradeQueue(self.context).get(proposal_id)
            if row is not None:
                if not (reason or "").strip():
                    return {"ok": False,
                            "error": "upgrade deny needs a reason: "
                                     "/deny <id> <reason>"}
                try:
                    denied = UpgradeQueue(self.context).deny(
                        proposal_id, reason.strip(), by="owner")
                except Exception as exc:  # noqa: BLE001 — status/validation
                    return {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"}
                return {"ok": True,
                        "status": denied.get("status", "denied"),
                        "proposal": denied}
        except Exception as e:
            record_failure("runtime.PartnerRuntime.deny", e)
        # Initiatives: denying one discards its action (never runs it)
        # and clears the row — including rows orphaned by a restart.
        try:
            row = self.context.db.query_one(
                "SELECT * FROM proactive_log WHERE id = ?", (proposal_id,))
            if row is not None and row.get("kind") == "initiative":
                try:
                    self.agent_modes.deny_proposal(proposal_id)
                except KeyError as e:
                    record_failure("runtime.PartnerRuntime.deny:5003", e) # orphaned by a restart: still clear the row
                try:
                    self.context.db.execute(
                        "UPDATE proactive_log SET status = 'denied', "
                        "acted_at = ? WHERE id = ?",
                        (time.time(), proposal_id))
                except Exception as e:
                    record_failure("runtime.PartnerRuntime.deny:5010", e)
                return {"ok": True, "status": "denied"}
        except Exception as e:
            record_failure("runtime.PartnerRuntime.deny:5013", e)
        if self._autonomy is not None:
            return self._autonomy.deny(proposal_id)
        return _direct_deny(self.context, proposal_id)

    # ── power layer: network / proxy / gen / osint / record / macro ──────────

    def _tool_reply(self, tool: str, chat_key: str, **kwargs: Any) -> str:
        """Run one tool and stream its styled output back to the chat.

        Human-readable (header + structured ``key: value`` lines), never
        a raw JSON dump.  Formatting F7: the rendering converged onto
        the presentation layer — the result becomes a
        :func:`~nomorals.agents.job_reports.tool_result_doc` (the
        F3-style generic Doc: summary first, noise suppressed, detail
        expandable) rendered in the canonical dialect, which the
        gateway's F1 presentation converts per platform at send.
        ``core.output_style.render_output`` was deleted in audit R3-62;
        this path renders through the presentation layer.
        """
        from ...core.idempotency_keys import scoped_idempotency_key

        # Control commands are re-runnable by redelivery of the same
        # inbound message: under that message's scope (set by
        # _process), an identical command replays its recorded result
        # instead of re-applying the effect (e.g. /proxy set landing
        # twice). Outside message processing there is no scope and the
        # call runs unkeyed, as before.
        call_kwargs = dict(kwargs)
        explicit = call_kwargs.pop("idempotency_key", None)
        key = explicit or scoped_idempotency_key(tool, call_kwargs)
        if key:
            call_kwargs["idempotency_key"] = key
        outcome = self.context.tools.call(tool, **call_kwargs)
        chat = self._ref_from_key(chat_key)
        if not outcome.ok:
            return f"{tool} failed: {getattr(outcome.error, 'message', outcome.error)}"
        from ...social.chat.present import canonical_text
        from ..job_reports import tool_result_doc

        text = canonical_text(tool_result_doc(tool, outcome.value))
        # Format sweep phase 3: a /proxy tool result is a command
        # report — it wears the frame here, where the funnel never
        # reaches it (the helper sends during dispatch).
        return self._send_long_checked(
            chat.platform, chat, text[:6000],
            title="proxy", frame_title="proxy")


# Module-level seam restored (wave 15 suite campaign): the helper became
# a PartnerRuntime staticmethod in a refactor, breaking importers that
# pinned the original module-level name; both names are the same function.
_control_output_kind = PartnerRuntime._control_output_kind
