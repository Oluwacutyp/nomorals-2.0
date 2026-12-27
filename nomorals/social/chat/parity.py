"""Surface parity: every command x every surface, no silent no-reply.

Stephanie's parity release gate (wave 18): a command that works on one
surface and silently does nothing on another is a release blocker, not
a quirk. The live case that named the law: ``/help`` typed in the
WhatsApp self-chat got no reply at all while Telegram answered fine.

This module is the gate's machinery, deliberately pure (no adapter, no
runtime, no network imports beyond the command registry and the
platform-limits table):

* :data:`SURFACES` — the surface capability model: Telegram personal /
  public / userbot, WhatsApp self-chat / DM / group / status, Discord,
  web, CLI, voice. Each surface declares its platform, chat kind,
  audience, routes (see :mod:`.route_router`) and capabilities.
* :func:`command_catalog` — the command list generated live from the
  control registry (``control.CONTROL_COMMANDS`` + scope truth), so a
  command added to the catalog enters the matrix in the same change;
  the matrix can never drift behind the registry.
* :func:`build_matrix` — one verdict per (command, surface) cell:
  ``works`` / ``degraded`` / ``platform-limited`` / ``missing``, each
  non-``works`` cell carrying a named remedy. ``platform-limited`` is
  an honest platform shape with a working redirect (WhatsApp has no
  per-person mute; the dispatch says so in words). ``missing`` is a
  gap Devon owns: no handler, or a probe that came back silent.
* :func:`assess_reply` — the silent-no-reply detector. A handler that
  returns empty/None/no-ack and delivered nothing on the side is a
  FAILURE, whatever it intended. Send-during-dispatch and
  media-as-the-reply are legitimate only when the caller attests the
  delivery (the runtime's #32 no-empty discipline, made checkable).
* :func:`parity_gate` — the wave gate: complete matrix, zero
  ``missing``, every gap remedied, no silent probes, and the named
  regression cell (``/help`` in the WhatsApp self-chat) at ``works``.

Verdict semantics: a cell judges the outcome for an AUTHORIZED caller
plus an honest, non-silent refusal for everyone else. Personal-scope
commands therefore "work" on public surfaces for the owner (identity
authorizes, audience only routes the reply — ``control.command_audience``)
but read ``degraded`` there: the reply leaves the room, the menu hides
the command, and a stranger's honest denial is the whole surface.

Live proof is injected, never assumed: callers pass ``handler_kinds``
(the dispatch chain's kind set) and ``probes`` (real per-cell results)
and the matrix downgrades on that evidence. Without probes the matrix
is the declared model — docs/SURFACE_PARITY.md names what live proof
is still owed per surface.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from dataclasses import replace as _dc_replace
from enum import Enum
from typing import Any, Callable, Iterable, Mapping

from . import control as _control
from .platform_limits import for_platform
from .route_router import InMemoryDedupeLedger, RouteResult
from .sms import SMS_BLOCKED_REPLY, SMS_COMMANDS

__all__ = [
    "Verdict",
    "Surface",
    "SURFACES",
    "surface_by_id",
    "CommandSpec",
    "command_catalog",
    "Cell",
    "ParityMatrix",
    "build_matrix",
    "ProbeResult",
    "SilenceVerdict",
    "SilentNoReplyError",
    "assess_reply",
    "guard_reply",
    "probe_handler",
    "GateResult",
    "parity_gate",
    "REQUIRED_CELLS",
    # wave 19 dispatch machinery
    "DispatchContext",
    "ArmedPending",
    "PendingInspection",
    "PendingCaptureStore",
    "DispatchOutcome",
    "ParityDispatcher",
    "CANCEL_WORDS",
    "render_numbered_picks",
    "resolve_numbered_pick",
    "chunk_reply",
    "spoken_short_form",
    "private_lane_pointer",
    "GapGroup",
    "remedy_kind",
    "remedy_status",
    "gap_report",
    # wave 20: remedies wired into dispatch/send
    "ARENA_KINDS", "ARENA_MENU_KINDS",
    "ARENA_DEPARTMENT_KINDS", "ARENA_ALL_KINDS",
    "ARENA_LIFE_KINDS", "ARENA_EMPIRE_KINDS",
    "ARENA_TOURNAMENT_KINDS", "ARENA_CARD_KINDS",
    "ARENA_DICE_KINDS", "ARENA_CANARY_KINDS",
    "DESIGN_KINDS", "DESIGN_MENU_KINDS",
    "FLEET_KINDS",
    "cell_for",
    "status_redirect_message",
    "REMEDY_KINDS",
]


class Verdict(str, Enum):
    WORKS = "works"
    DEGRADED = "degraded"
    PLATFORM_LIMITED = "platform-limited"
    MISSING = "missing"


# ── surface capability model ─────────────────────────────────────────
#
# Capability vocabulary (shared with route_router where it overlaps):
#   text_in / text_out   typed commands in, text replies out
#   buttons              native tappable keyboards/callbacks
#   edit                 in-place edit of own messages (live cards)
#   media_in/media_out   photos/video/documents both ways
#   voice_in/voice_out   voice notes (transcribed in, spoken out)
#   private_reply        can route an answer away from the room
#   group_admin          moderation verbs exist on this surface
#   status_post          can post to a status/story tray
#   long_text            one message can hold a catalog-sized reply


@dataclass(frozen=True)
class Surface:
    id: str
    label: str
    platform: str          # platform_limits / adapter platform name
    chat_kind: str         # dm | group | mixed | status | voice
    audience: str          # owner | public | mixed | host
    routes: tuple[str, ...]  # route_router route ids, best first
    capabilities: frozenset[str]
    evidence: str          # where this model is grounded in code

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    @property
    def max_text(self) -> int:
        return for_platform(self.platform).max_text


def _caps(*caps: str) -> frozenset[str]:
    return frozenset(caps)


SURFACES: tuple[Surface, ...] = (
    Surface(
        id="telegram-personal", label="Telegram personal bot (owner DM)",
        platform="telegram-personal", chat_kind="dm", audience="owner",
        routes=("tg-bot-api-personal", "tg-mtproto-bot"),
        capabilities=_caps("text_in", "text_out", "buttons", "edit",
                           "media_in", "media_out", "voice_in",
                           "voice_out", "private_reply"),
        evidence="TelegramBotAdapter owner-only bot; platform_limits "
                 "telegram-personal (buttons+edit real)",
    ),
    Surface(
        id="telegram-public", label="Telegram public bot (DM + groups)",
        platform="telegram-bot", chat_kind="mixed", audience="public",
        routes=("tg-bot-api-public", "tg-mtproto-bot", "tg-mtproto-userbot"),
        capabilities=_caps("text_in", "text_out", "buttons", "edit",
                           "media_in", "media_out", "voice_in",
                           "voice_out", "private_reply", "group_admin"),
        evidence="TelegramBotAdapter gated public bot; PUBLIC_COMMANDS "
                 "scope truth in control.py",
    ),
    Surface(
        id="telegram-userbot", label="Telegram userbot (own account)",
        platform="telegram", chat_kind="mixed", audience="mixed",
        routes=("tg-mtproto-userbot", "tg-mtproto-bot", "tg-bot-api-public"),
        # No native buttons: a user account's keyboards render as
        # nothing in official clients (platform_limits telegram row);
        # authored buttons degrade to tappable action lines.
        capabilities=_caps("text_in", "text_out", "edit", "media_in",
                           "media_out", "voice_in", "voice_out",
                           "private_reply", "group_admin", "status_post"),
        evidence="TelegramAdapter (Telethon/MTProto); iter_participants "
                 "member reads the Bot API cannot do",
    ),
    Surface(
        id="whatsapp-self", label="WhatsApp self-chat (Message yourself)",
        platform="whatsapp", chat_kind="dm", audience="owner",
        routes=("wa-whatsmeow", "wa-baileys"),
        capabilities=_caps("text_in", "text_out", "buttons", "edit",
                           "media_in", "media_out", "voice_in",
                           "voice_out", "private_reply", "status_post",
                           "long_text"),
        evidence="WhatsAppAdapter own_message self-chat carve-out "
                 "(whatsapp.py): delivered as owner DM turn, "
                 "from_owner+self_chat stamped",
    ),
    Surface(
        id="whatsapp-dm", label="WhatsApp DM (contacts / strangers)",
        platform="whatsapp", chat_kind="dm", audience="mixed",
        routes=("wa-whatsmeow", "wa-baileys", "wa-cloud"),
        capabilities=_caps("text_in", "text_out", "buttons", "edit",
                           "media_in", "media_out", "voice_in",
                           "voice_out", "private_reply", "long_text"),
        evidence="WhatsAppAdapter message branch + owner-command "
                 "carve-out for commands typed as the owner in a "
                 "contact DM (2026-11-08 truth fix)",
    ),
    Surface(
        id="whatsapp-group", label="WhatsApp group",
        platform="whatsapp", chat_kind="group", audience="mixed",
        routes=("wa-whatsmeow", "wa-baileys"),
        capabilities=_caps("text_in", "text_out", "buttons", "edit",
                           "media_in", "media_out", "voice_in",
                           "voice_out", "private_reply", "group_admin",
                           "long_text"),
        evidence="WhatsAppAdapter group branch; bridges render "
                 "interactive/list buttons (first 3 + text overflow)",
    ),
    Surface(
        id="whatsapp-status", label="WhatsApp status (tray + replies)",
        platform="whatsapp", chat_kind="status", audience="mixed",
        routes=("wa-whatsmeow", "wa-baileys"),
        # The status tray is a publish surface, not a conversation:
        # there is no command intake inside it. A reply to a status
        # lands as a DM — that redirect is the honest remedy.
        capabilities=_caps("media_out", "status_post", "long_text"),
        evidence="status@broadcast sends in whatsapp.py; status "
                 "replies arrive as ordinary DMs, never in-tray",
    ),
    Surface(
        id="discord", label="Discord (DM + guild)",
        platform="discord", chat_kind="mixed", audience="mixed",
        routes=("discord-gateway",),
        capabilities=_caps("text_in", "text_out", "buttons", "edit",
                           "media_in", "media_out", "voice_out",
                           "private_reply", "group_admin"),
        evidence="DiscordAdapter: ui.View buttons, on_interaction "
                 "taps re-enter as commands, edit_message verb; "
                 "2000-char cap (platform_limits discord row)",
    ),
    Surface(
        id="web", label="Web console",
        platform="web", chat_kind="dm", audience="owner",
        routes=("web-console",),
        capabilities=_caps("text_in", "text_out", "media_out",
                           "private_reply", "long_text"),
        evidence="WebAdapter authorized console (DM-shaped); no "
                 "native buttons/edit in platform_limits web row",
    ),
    Surface(
        id="cli", label="CLI / local console",
        platform="local", chat_kind="dm", audience="owner",
        routes=("cli-local",),
        capabilities=_caps("text_in", "text_out", "media_out",
                           "private_reply", "long_text"),
        evidence="LocalAdapter stdin/stdout; buttons ride as action "
                 "lines, media as a printed path line",
    ),
    Surface(
        id="sms", label="SMS (Twilio, 1:1 text)",
        platform="sms", chat_kind="dm", audience="owner",
        routes=("sms-twilio",),
        # Wave 22: SMSAdapter existed outside the matrix — every
        # command typed by text was outside the parity gate. The
        # surface is real but restricted by design (SMS_COMMANDS in
        # sms.py: lightweight/read-only kinds only, 160-char
        # segments, no media/buttons/edit); _verdict_for names the
        # restriction per cell instead of pretending full parity.
        capabilities=_caps("text_in", "text_out", "private_reply"),
        evidence="SMSAdapter (sms.py): DM-only, SMS_COMMANDS "
                 "restricted set with honest needs-the-app reply, "
                 "numbered <=160-char segments, off by default "
                 "(NM_CHAT_SMS_ENABLED + from-number)",
    ),
    Surface(
        id="webhook", label="Webhook (inbound JSON POST)",
        platform="webhook", chat_kind="mixed", audience="mixed",
        routes=("webhook-http",),
        # Wave 22: WebhookAdapter likewise sat outside the gate.
        # Sender identity rides in the payload behind a shared
        # secret, so it is a mixed-audience surface: personal
        # replies leave via the private lane, never trust the
        # payload's sender claim as owner proof.
        capabilities=_caps("text_in", "text_out", "private_reply",
                           "long_text"),
        evidence="WebhookAdapter (webhook.py): POST /hook/<key> "
                 "JSON in, reply_url or take_parts polling out; "
                 "no buttons/edit/media seam in code",
    ),
    Surface(
        id="voice", label="Voice (voice-note in, spoken reply out)",
        platform="voice", chat_kind="voice", audience="host",
        routes=("tg-bot-api-personal", "tg-mtproto-userbot",
                "wa-whatsmeow", "wa-baileys"),
        # Voice inherits the host chat's identity/audience; the
        # modality itself has no buttons, no visual board, no
        # skimmable catalog. Transcribed commands dispatch through
        # the same control path (runtime voice-note seam).
        capabilities=_caps("voice_in", "voice_out", "private_reply"),
        evidence="runtime voice-note transcription-to-command seam; "
                 "voice_transport per-adapter voice-note delivery "
                 "with text fallback, never silent",
    ),
)

_SURFACE_BY_ID = {s.id: s for s in SURFACES}


def surface_by_id(surface_id: str) -> Surface:
    try:
        return _SURFACE_BY_ID[surface_id]
    except KeyError:
        raise KeyError(
            f"unknown surface {surface_id!r} "
            f"(known: {', '.join(_SURFACE_BY_ID)})") from None


# ── command catalog, generated from the control registry ─────────────

#: Kinds that only exist on WhatsApp shapes (status tray, Business
#: catalog/labels, broadcast lists, WhatsApp Pay). Their handlers
#: already answer the platform truth elsewhere; the matrix names it.
WHATSAPP_ONLY_KINDS: frozenset[str] = frozenset({
    "gstatus", "statusaud", "statusviewers", "catalog", "labels",
    "broadcast", "wpay",
})

#: Kinds bound to Telegram/MTProto machinery beyond the WhatsApp
#: unsupported set (poll voting is MTProto-only by protocol).
TELEGRAM_ONLY_KINDS: frozenset[str] = frozenset({"pollvote", "massreact"})

#: Status/story publishing + management kinds — the only commands
#: whose home is the status surface itself.
STATUS_KINDS: frozenset[str] = frozenset({
    "poststatus", "gstatus", "statusaud", "statusviewers",
    "statusreact", "chanstory",
})

#: Moderation kinds that need a group context (or a named target
#: group) to mean anything; in a DM they cannot act on the room.
GROUP_CONTEXT_KINDS: frozenset[str] = frozenset({
    "mute", "unmute", "ban", "unban", "kick", "warn", "unwarn",
    "pin", "unpin", "purge", "lock", "unlock", "locks", "slowmode",
    "tban", "resetwarns", "perms",
})

#: Kinds whose answer is inherently visual/media; on voice they can
#: only be summarized aloud with the real artifact sent to the host
#: chat as text/media.
VISUAL_KINDS: frozenset[str] = frozenset({
    "image", "gif", "sticker", "look", "lens", "ocr", "qr",
    "webshot", "emojiart", "meme", "canvasquote", "qcard",
})

#: Catalog/navigation kinds: long, skimmable, button-driven. Chunked
#: or numbered-pick renderings are degraded, spoken ones more so.
CATALOG_KINDS: frozenset[str] = frozenset(
    {"help", "list", "menu", "commands"})

#: Living-world arena primaries (wave 28), from the control
#: registry — one source of truth, pinned against the arena
#: catalog by tests.  Menu-opening kinds render buttons/list
#: where the surface has them and numbered text everywhere;
#: the numbered reply dispatches the same leaf a tap would
#: (arena.binding.handle_arena_menu_text), so no surface is
#: silent and none is faked as button-native.
ARENA_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_COMMANDS", ()))
#: Wave-30 department primaries + the full arena surface.
ARENA_DEPARTMENT_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_DEPARTMENT_COMMANDS", ()))
#: Wave-33 Life Sim primaries + Design/UX primaries.
ARENA_LIFE_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_LIFE_COMMANDS", ()))
#: Wave-49 Empire primaries (every reply menu-opening).
ARENA_EMPIRE_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_EMPIRE_COMMANDS", ()))
#: Wave-51 Championship primaries (every reply menu-opening).
ARENA_TOURNAMENT_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_TOURNAMENT_COMMANDS", ()))
#: Wave-51 Card Atelier primaries (every reply menu-opening;
#: wave-52 PNG photo send lane wired code-side, live
#: photo/tap not probed — cells stay degraded).
ARENA_CARD_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_CARD_COMMANDS", ()))
#: Dice table primary (every reply menu-opening; live tap
#: not yet probed, numbered text works).
ARENA_DICE_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_DICE_COMMANDS", ()))
#: Hack-mas canary primary (every reply menu-opening; live
#: tap not yet probed, numbered text works).
ARENA_CANARY_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_CANARY_COMMANDS", ()))
ARENA_CARNIVAL_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_CARNIVAL_COMMANDS", ()))
ARENA_GUILD_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_GUILD_COMMANDS", ()))
ARENA_MOTION_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_MOTION_COMMANDS", ()))
ARENA_SAGA_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_SAGA_COMMANDS", ()))
#: Wave-56/57 Living Seasonal primaries, 16 (every reply menu-
#: opening; dynamic join/equip taps, live tap not yet
#: probed — WA cells stay degraded, numbered works).
ARENA_SEASONAL_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_SEASONAL_COMMANDS", ()))
ARENA_FLOOR_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_FLOOR_COMMANDS", ()))
DESIGN_KINDS: frozenset[str] = frozenset(
    getattr(_control, "DESIGN_COMMANDS", ()))
DESIGN_MENU_KINDS: frozenset[str] = frozenset(
    getattr(_control, "DESIGN_MENU_COMMANDS", ()))
#: Wave-57 Browser Fleet primary (owner-only/personal scope:
#: works for the owner on owner surfaces, degraded where the
#: reply must route private, honest platform-limited on
#: status/SMS — never silent, never public).
FLEET_KINDS: frozenset[str] = frozenset(
    getattr(_control, "FLEET_COMMANDS", ()))
ARENA_ALL_KINDS: frozenset[str] = \
    ARENA_KINDS | ARENA_DEPARTMENT_KINDS | ARENA_LIFE_KINDS \
    | ARENA_EMPIRE_KINDS | ARENA_TOURNAMENT_KINDS \
    | ARENA_CARD_KINDS | ARENA_DICE_KINDS | ARENA_CANARY_KINDS \
    | ARENA_CARNIVAL_KINDS | ARENA_GUILD_KINDS \
    | ARENA_MOTION_KINDS | ARENA_SAGA_KINDS \
    | ARENA_SEASONAL_KINDS | ARENA_FLOOR_KINDS
ARENA_MENU_KINDS: frozenset[str] = frozenset(
    getattr(_control, "ARENA_MENU_COMMANDS", ()) or {
        "arena_home", "arena_night", "arena_heist",
        "arena_gov"})


@dataclass(frozen=True)
class CommandSpec:
    kind: str
    scope: str                    # control.command_scope truth
    arity: tuple[int, int | None]
    usage: str = ""
    tags: frozenset[str] = frozenset()


def _tags_for(kind: str) -> frozenset[str]:
    tags: set[str] = set()
    if kind in _control.WHATSAPP_UNSUPPORTED_KINDS:
        tags.add("whatsapp_unsupported")
    if kind in WHATSAPP_ONLY_KINDS:
        tags.add("whatsapp_only")
    if kind in TELEGRAM_ONLY_KINDS:
        tags.add("telegram_only")
    if kind in STATUS_KINDS:
        tags.add("status")
    if kind in GROUP_CONTEXT_KINDS:
        tags.add("group_context")
    if kind in VISUAL_KINDS:
        tags.add("visual")
    if kind in CATALOG_KINDS:
        tags.add("catalog")
    if kind in ARENA_ALL_KINDS:
        tags.add("arena")
    if kind in ARENA_MENU_KINDS:
        tags.add("arena_menu")
    if kind in ARENA_CARD_KINDS:
        tags.add("arena_card")
        tags.add("visual")
    if kind in ARENA_DICE_KINDS:
        tags.add("arena_dice")
    if kind in ARENA_CANARY_KINDS:
        tags.add("arena_canary")
    if kind in ARENA_CARNIVAL_KINDS:
        tags.add("arena_carnival")
    if kind in ARENA_GUILD_KINDS:
        tags.add("arena_guild")
    if kind in ARENA_SAGA_KINDS:
        tags.add("arena_saga")
    if kind in ARENA_SEASONAL_KINDS:
        tags.add("arena_seasonal")
    if kind in ARENA_MOTION_KINDS:
        tags.add("arena_motion"); tags.add("visual")
    if kind in DESIGN_KINDS:
        tags.add("design")
        tags.add("visual")
    if kind in DESIGN_MENU_KINDS:
        tags.add("design_menu")
    if kind in FLEET_KINDS:
        tags.add("browser_fleet")
    if kind in _control.GAME_COMMANDS:
        tags.add("game")
    if kind in getattr(_control, "CONFIRMABLE_COMMANDS", ()):  # quit/forget
        tags.add("confirmable")
    return frozenset(tags)


def command_catalog() -> tuple[CommandSpec, ...]:
    """Every registered command, from the live control registry.

    Includes dynamically registered commands (the registry is read at
    call time), so the parity matrix covers a new command the moment
    it is registered — adding a command without a parity verdict is
    structurally impossible.
    """
    details = _control.COMMAND_DETAILS
    return tuple(
        CommandSpec(
            kind=kind,
            scope=_control.command_scope(kind),
            arity=tuple(arity),  # type: ignore[arg-type]
            usage=str((details.get(kind) or {}).get("usage") or ""),
            tags=_tags_for(kind),
        )
        for kind, arity in _control.CONTROL_COMMANDS.items()
    )


# ── cells + matrix ───────────────────────────────────────────────────


@dataclass(frozen=True)
class ProbeResult:
    """One live (or harness) execution of a cell.

    ``reply`` is whatever the handler returned; ``delivered`` counts
    side sends that actually landed during dispatch; ``media_delivered``
    attests the media-as-reply shape. The silent detector judges it.
    """

    reply: Any = None
    delivered: int = 0
    media_delivered: bool = False
    ack_sent: bool = False
    detail: str = ""


@dataclass(frozen=True)
class Cell:
    command: str
    surface: str
    verdict: Verdict
    reason: str
    remedy: str = ""       # required for every non-works cell
    probed: bool = False   # verdict backed by a ProbeResult


@dataclass
class ParityMatrix:
    commands: tuple[str, ...]
    surfaces: tuple[str, ...]
    cells: tuple[Cell, ...]
    _index: dict[tuple[str, str], Cell] = field(
        default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._index = {(c.command, c.surface): c for c in self.cells}

    def cell(self, command: str, surface: str) -> Cell:
        try:
            return self._index[(command, surface)]
        except KeyError:
            raise KeyError(
                f"no parity cell for /{command} on {surface}") from None

    def counts(self) -> dict[str, int]:
        tally = Counter(c.verdict.value for c in self.cells)
        return {v.value: tally.get(v.value, 0) for v in Verdict}

    def gaps(self, *, verdicts: Iterable[Verdict] = (
            Verdict.MISSING, Verdict.PLATFORM_LIMITED,
            Verdict.DEGRADED)) -> tuple[Cell, ...]:
        wanted = set(verdicts)
        order = {Verdict.MISSING: 0, Verdict.PLATFORM_LIMITED: 1,
                 Verdict.DEGRADED: 2, Verdict.WORKS: 3}
        return tuple(sorted(
            (c for c in self.cells if c.verdict in wanted),
            key=lambda c: (order[c.verdict], c.surface, c.command)))

    def completeness_errors(self) -> tuple[str, ...]:
        """Structural holes: missing/duplicate/unremedied cells."""
        errors: list[str] = []
        seen: Counter[tuple[str, str]] = Counter(
            (c.command, c.surface) for c in self.cells)
        for command in self.commands:
            for surface in self.surfaces:
                n = seen.get((command, surface), 0)
                if n == 0:
                    errors.append(f"missing cell /{command} x {surface}")
                elif n > 1:
                    errors.append(
                        f"duplicate cell /{command} x {surface} ({n})")
        for cell in self.cells:
            if cell.verdict is not Verdict.WORKS and not cell.remedy.strip():
                errors.append(
                    f"unremedied {cell.verdict.value} cell "
                    f"/{cell.command} x {cell.surface}")
            if not cell.reason.strip():
                errors.append(
                    f"unexplained cell /{cell.command} x {cell.surface}")
        return tuple(errors)

    def summary(self) -> str:
        counts = self.counts()
        return (
            f"{len(self.commands)} commands x {len(self.surfaces)} "
            f"surfaces = {len(self.cells)} cells: "
            + ", ".join(f"{k} {v}" for k, v in counts.items()))


def _verdict_for(spec: CommandSpec, surface: Surface) -> Cell:
    kind, scope, tags = spec.kind, spec.scope, spec.tags
    sid = surface.id

    def cell(verdict: Verdict, reason: str, remedy: str = "") -> Cell:
        return Cell(command=kind, surface=sid, verdict=verdict,
                    reason=reason, remedy=remedy)

    # The status tray has no command intake at all. Status kinds are
    # its home; everything else gets the honest redirect.
    if sid == "whatsapp-status":
        if kind in ("poststatus", "gstatus", "chanstory"):
            return cell(Verdict.WORKS,
                        "status publishing is this surface's purpose")
        if "status" in tags:
            return cell(
                Verdict.DEGRADED,
                "status audience/viewers/reactions are managed from a "
                "chat, not inside the status viewer",
                f"run /{kind} in the WhatsApp self-chat; the answer "
                "lands there, never silently")
        return cell(
            Verdict.PLATFORM_LIMITED,
            "the status tray accepts no typed commands; a reply to a "
            "status arrives as a DM",
            f"send /{kind} as a DM or in the self-chat — it runs "
            "there with the status quoted as context")

    # SMS: a restricted surface by design (cost + 160-char
    # segments). Kinds outside SMS_COMMANDS get the adapter's
    # honest needs-the-app reply — platform-limited, never silent,
    # never faked. Allowed catalog kinds chunk into segments.
    if sid == "sms":
        if kind not in SMS_COMMANDS:
            return cell(
                Verdict.PLATFORM_LIMITED,
                "SMS runs a restricted lightweight command set "
                "(sms.SMS_COMMANDS); this kind needs the app",
                "dispatch answers the needs-the-app truth in "
                "words; run it on a full surface (self-chat / "
                "personal bot / web)")
        if "catalog" in tags:
            return cell(
                Verdict.DEGRADED,
                "catalog reply segments at the 160-char SMS cap, "
                "billed per segment",
                "numbered lossless segments (split_sms / "
                "chunk_reply); every entry reachable, never "
                "truncation")
        return cell(Verdict.WORKS,
                    "in the SMS restricted set; dispatches with a "
                    "non-empty segmented reply")

    # Platform-bound kinds: honest platform truth at dispatch, named
    # here so no wave re-discovers it from a user report.
    if surface.platform == "whatsapp" and "whatsapp_unsupported" in tags:
        return cell(
            Verdict.PLATFORM_LIMITED,
            "WhatsApp has no equivalent verb (no per-person mute / "
            "member-cleanup / member tags); dispatch answers the "
            "platform truth in words",
            "route the act through a Telegram surface "
            "(telegram-public/userbot), or ship a WhatsApp-native "
            "equivalent — never fake the verb")
    if surface.platform != "whatsapp" and "whatsapp_only" in tags:
        return cell(
            Verdict.PLATFORM_LIMITED,
            "this kind acts on WhatsApp account shapes (status "
            "audience, Business catalog/labels, broadcast lists) "
            "that do not exist on this platform",
            "run it from a WhatsApp surface (self-chat for owner "
            "kinds); the handler says so in words here")
    if surface.platform not in ("telegram", "telegram-bot",
                                "telegram-personal") \
            and "telegram_only" in tags:
        return cell(
            Verdict.PLATFORM_LIMITED,
            "MTProto-only machinery (Bot API and other platforms "
            "cannot cast poll votes / mass-react)",
            "route through telegram-userbot (MTProto sessions)")

    # Voice modality: everything dispatches (transcription seam), but
    # visual/catalog/game-board answers cannot be heard whole.
    if sid == "voice":
        if "visual" in tags:
            return cell(
                Verdict.DEGRADED,
                "the answer is an image/media artifact; voice can "
                "only summarize it aloud",
                "speak a summary and send the artifact to the host "
                "chat as media — never describe-and-drop")
        if "arena" in tags:
            return cell(
                Verdict.DEGRADED,
                "arena menus/boards are skimmable button "
                "surfaces; a spoken turn loses the board state",
                "speak the short form (clock, wallet, top "
                "actions) and send the numbered menu card to "
                "the host chat — replying with a number there "
                "dispatches the same leaf")
        if "catalog" in tags or "game" in tags:
            return cell(
                Verdict.DEGRADED,
                "catalogs and game boards are skimmable/button "
                "surfaces; spoken turns lose the board state",
                "speak the short form (top entries / whose turn) and "
                "send the full card to the host chat")
        if scope == "personal":
            return cell(
                Verdict.DEGRADED,
                "personal control by voice inherits the host chat's "
                "identity proof; a stranger's voice note must not "
                "run it",
                "owner identity from the host chat gates it; "
                "otherwise honest spoken refusal")
        return cell(Verdict.WORKS,
                    "transcribed command dispatches; spoken reply "
                    "with text fallback on TTS failure")

    # Group-context kinds in a DM-shaped surface.
    if "group_context" in tags and surface.chat_kind == "dm":
        return cell(
            Verdict.DEGRADED,
            "moderation verb with no group in scope in this DM",
            "run it in the group, or name the target group — the "
            "reply must say which, never act on a guessed room")
    if scope in ("group_admin", "group_decision") \
            and surface.chat_kind == "dm":
        return cell(
            Verdict.DEGRADED,
            "the group's own command; in a DM it is owner-only and "
            "the group context must be named",
            "run it in the group where its admins hold the grant, "
            "or as owner naming the group")

    # Audience routing: personal scope off the owner's own surfaces.
    if scope == "personal" and kind not in _control.ROOM_REPLY_COMMANDS and surface.audience == "public":
        return cell(
            Verdict.DEGRADED,
            "owner identity runs it here, but the reply is routed "
            "private (ephemeral/DM) and the menu hides it; a "
            "stranger gets an honest denial",
            "keep the private-reply route + pointer line healthy; "
            "never answer personal data in the room, never silence")
    if scope == "personal" and kind not in _control.ROOM_REPLY_COMMANDS and sid == "whatsapp-dm":
        return cell(
            Verdict.DEGRADED,
            "owner commands typed in a contact DM dispatch via the "
            "owner-command carve-out, but the answer must not land "
            "in front of the contact",
            "route the reply to the self-chat/private lane with a "
            "pointer; strangers' personal commands get an honest "
            "denial in place")
    if scope == "personal" and kind not in _control.ROOM_REPLY_COMMANDS and surface.chat_kind == "mixed":
        return cell(
            Verdict.DEGRADED,
            "works in the owner DM; from a group on this surface "
            "the personal reply is routed private and identity "
            "proof is the host account's, not the room's",
            "private-lane delivery with pointer fallback; owner "
            "identity mapping on this surface must stay proven, "
            "strangers get an honest denial")
    if scope == "personal" and kind not in _control.ROOM_REPLY_COMMANDS and surface.chat_kind == "group":
        return cell(
            Verdict.DEGRADED,
            "personal reply leaves the room (private lane); the "
            "room sees at most a pointer",
            "private-lane delivery with pointer fallback; if the "
            "private route is down, say so in the room")

    # Arena menus: buttons/list where native, numbered text
    # everywhere else — the pick reply is running code
    # (handle_arena_menu_text), not a promise.
    if "arena_menu" in tags and not surface.has("buttons"):
        return cell(
            Verdict.DEGRADED,
            "no native buttons on this surface; the arena menu "
            "rides as numbered text",
            "reply with the number (or the action label); it "
            "dispatches the same leaf command a tap would, "
            "exactly once per message id")
    if "design_menu" in tags and not surface.has("buttons"):
        return cell(
            Verdict.DEGRADED,
            "no native buttons on this surface; the design menu "
            "rides as numbered text, card as text + alt text",
            "reply with the number (or the action label); it "
            "dispatches the same design leaf a tap would, "
            "exactly once per message id")
    if "design_menu" in tags and sid in ("whatsapp-group",
                                         "whatsapp-dm"):
        return cell(
            Verdict.DEGRADED,
            "WhatsApp interactive rendering is partial on "
            "personal-account routes; design menus render "
            "list/buttons with tenant/member-bound taps, "
            "compose rides a fake sender until live proof",
            "numbered text body always — every action "
            "reachable by tap or number; live send owed")
    if "arena_card" in tags and sid in (
            "whatsapp-group", "whatsapp-dm",
            "telegram-public", "telegram-personal"):
        return cell(
            Verdict.DEGRADED,
            "Card Atelier PNG photo send lane is wired "
            "code-side (wave 52: packet PNG -> media head -> "
            "adapter send_media, exactly-once claim per "
            "message id, caption + bound buttons, SVG/text "
            "fallback when raster/route fails); the live "
            "photo send/tap on this surface is not yet probed "
            "with Stephanie",
            "caption + numbered picks always ride and dispatch "
            "the same leaf; live photo proof owed, never faked "
            "as sent")
    if "arena_menu" in tags and sid in ("whatsapp-group",
                                        "whatsapp-dm"):
        return cell(
            Verdict.DEGRADED,
            "WhatsApp interactive rendering is partial on "
            "personal-account routes (first-3 buttons + list/"
            "text overflow; wa_routes lists_buttons matrix); "
            "wave 28 arena menus render native quick-reply/"
            "single-select specs with tenant/member-bound, "
            "exactly-once taps (social/chat/interactive.py)",
            "list-message form where the route supports it, "
            "numbered text body always — every action "
            "reachable by tap or number")

    # Interactive shapes on button-less / chunked surfaces.
    interactive = bool(tags & {"catalog", "game", "confirmable"})
    if interactive and not surface.has("buttons"):
        return cell(
            Verdict.DEGRADED,
            "no native buttons on this surface; actions ride as "
            "numbered/action lines",
            "numbered picks execute the same commands a tap would "
            "(ParityDispatcher pick capture / button_picks); "
            "reply with the number, stale picks answer honestly)")
    if "catalog" in tags and surface.max_text <= 2000:
        return cell(
            Verdict.DEGRADED,
            f"catalog reply chunks at this surface's "
            f"{surface.max_text}-char cap",
            "lossless chunking (parity.chunk_reply, numbered parts) "
            "or reader route; never truncation")
    if "catalog" in tags and sid in ("whatsapp-group", "whatsapp-dm"):
        return cell(
            Verdict.DEGRADED,
            "WhatsApp buttons render first-3 + list/text overflow; "
            "the full catalog is a long text card",
            "list-message form where the account supports it, "
            "numbered picks otherwise — every entry reachable")

    return cell(Verdict.WORKS,
                "dispatches through handle_control; non-empty reply "
                "or attested side delivery (no-empty law)")


def build_matrix(
    *,
    commands: Iterable[CommandSpec] | None = None,
    surfaces: Iterable[Surface] | None = None,
    handler_kinds: Iterable[str] | None = None,
    probes: Mapping[tuple[str, str], ProbeResult] | None = None,
) -> ParityMatrix:
    """Generate the full command x surface matrix.

    ``handler_kinds`` (the dispatch chain's kind set, injected by the
    runtime layer) turns a catalog kind with no handler into
    ``missing`` on every surface. ``probes`` downgrade cells on real
    evidence: a silent probe is ``missing`` however good the declared
    model looked — that is the whole point of the gate.
    """
    specs = tuple(commands) if commands is not None else command_catalog()
    surfs = tuple(surfaces) if surfaces is not None else SURFACES
    handlers = set(handler_kinds) if handler_kinds is not None else None
    probe_map = dict(probes or {})
    cells: list[Cell] = []
    for spec in specs:
        for surface in surfs:
            if handlers is not None and spec.kind not in handlers:
                cells.append(Cell(
                    command=spec.kind, surface=surface.id,
                    verdict=Verdict.MISSING,
                    reason="catalog kind has no dispatch handler",
                    remedy="wire a handler branch (or remove the kind "
                           "from the catalog) — a listed command that "
                           "cannot run is a silent no-reply waiting "
                           "for its first user"))
                continue
            cell = _verdict_for(spec, surface)
            probe = probe_map.get((spec.kind, surface.id))
            if probe is not None:
                silence = assess_reply(
                    spec.kind, surface.id, probe.reply,
                    delivered=probe.delivered,
                    media_delivered=probe.media_delivered,
                    ack_sent=probe.ack_sent)
                if silence.is_silent:
                    cell = Cell(
                        command=spec.kind, surface=surface.id,
                        verdict=Verdict.MISSING,
                        reason=f"probe came back silent: "
                               f"{silence.reason}"
                               + (f" ({probe.detail})"
                                  if probe.detail else ""),
                        remedy=silence.remedy, probed=True)
                else:
                    cell = Cell(
                        command=cell.command, surface=cell.surface,
                        verdict=cell.verdict, reason=cell.reason,
                        remedy=cell.remedy, probed=True)
            cells.append(cell)
    return ParityMatrix(
        commands=tuple(s.kind for s in specs),
        surfaces=tuple(s.id for s in surfs),
        cells=tuple(cells))


# ── silent-no-reply detector ─────────────────────────────────────────


@dataclass(frozen=True)
class SilenceVerdict:
    is_silent: bool
    reason: str
    remedy: str = ""


class SilentNoReplyError(RuntimeError):
    """A handler produced no ack of any kind. Always a bug."""


def _reply_text(reply: Any) -> str:
    if reply is None or reply is False:
        return ""
    if isinstance(reply, str):
        return reply.strip()
    if isinstance(reply, (list, tuple)):
        return " ".join(_reply_text(part) for part in reply).strip()
    if isinstance(reply, Mapping):
        return str(reply.get("text") or "").strip()
    if isinstance(reply, _control.UsageError):
        return reply.render().strip()
    return str(getattr(reply, "text", "") or "").strip()


_SILENT_SUCCESS_KINDS: frozenset[str] | None = None


def _silent_success_kinds() -> frozenset[str]:
    """Kinds whose success is silent by contract (wave 34 root fix).

    ``expression.MEDIA_DELIVERED_KINDS`` + ``REACTION_GIF_COMMANDS``
    handlers answer by SENDING the media/reaction itself; ``""`` is
    the only shape their success takes and every failure returns
    text. The runtime #32 guard already exempts them, but this
    funnel did not — so a landed /react was converted into a false
    "ran but produced no reply — that's a bug" posted in the room.
    One registry, read lazily (this module stays pure at import;
    expression is heavy and must not load for matrix-only callers).
    """
    global _SILENT_SUCCESS_KINDS
    if _SILENT_SUCCESS_KINDS is None:
        try:
            from .expression import (
                MEDIA_DELIVERED_KINDS,
                REACTION_GIF_COMMANDS,
            )
            _SILENT_SUCCESS_KINDS = frozenset(
                MEDIA_DELIVERED_KINDS | REACTION_GIF_COMMANDS)
        except Exception:  # noqa: BLE001 - detector must never die
            _SILENT_SUCCESS_KINDS = frozenset({"react"})
    return _SILENT_SUCCESS_KINDS


def assess_reply(
    command: str,
    surface: str,
    reply: Any,
    *,
    delivered: int = 0,
    media_delivered: bool = False,
    ack_sent: bool = False,
) -> SilenceVerdict:
    """Judge one handler outcome: acked, or silent failure?

    An ack is any of: non-empty reply text, ``delivered`` side sends
    that landed during dispatch (send-during-dispatch discipline),
    attested media-as-the-reply, or an explicit ack/progress message
    already sent. Everything else — ``None``, ``""``, whitespace,
    ``False``, empty parts, a text-less result object — is silence,
    and silence is failure even when the handler "succeeded".
    """
    if _reply_text(reply):
        return SilenceVerdict(False, "non-empty reply")
    if delivered > 0:
        return SilenceVerdict(
            False, f"answered by sending ({delivered} delivered)")
    if media_delivered:
        return SilenceVerdict(False, "media was the reply (attested)")
    if ack_sent:
        return SilenceVerdict(False, "explicit ack already sent")
    if command in _silent_success_kinds():
        return SilenceVerdict(
            False,
            "silent-by-contract kind: the sent media/reaction "
            "was the reply (expression.MEDIA_DELIVERED_KINDS)")
    return SilenceVerdict(
        True,
        f"/{command} on {surface} returned "
        f"{type(reply).__name__} with no text and no attested "
        "delivery — the user sees nothing",
        "return a non-empty reply (result, honest refusal, or "
        "platform truth), or attest the side delivery; the "
        "no-empty fallback must fire if neither happens")


def guard_reply(
    command: str,
    surface: str,
    reply: Any,
    *,
    delivered: int = 0,
    media_delivered: bool = False,
    ack_sent: bool = False,
) -> Any:
    """Return ``reply`` if acked; else the honest fallback text.

    Mirrors the runtime #32 wrapper so any dispatch seam (adapter,
    voice, web) can enforce the same law without re-deriving it.
    """
    verdict = assess_reply(
        command, surface, reply, delivered=delivered,
        media_delivered=media_delivered, ack_sent=ack_sent)
    if not verdict.is_silent:
        return reply
    return (f"/{command} ran but produced no reply — that's a bug "
            f"on my end, not something you did. "
            f"/help {command} shows what it should do.")


def probe_handler(
    command: str,
    surface: str,
    handler: Callable[[], Any],
    *,
    delivered_counter: Callable[[], int] | None = None,
) -> ProbeResult:
    """Run one handler as a parity probe; never raises.

    An exception with no ack is a silent failure in the making (the
    user sees nothing unless a wrapper above answers), so it is
    recorded as an empty reply with the error as detail — the matrix
    downgrades the cell to ``missing`` and names it.
    """
    before = delivered_counter() if delivered_counter else 0
    try:
        reply = handler()
    except Exception as exc:  # noqa: BLE001 - probe records, gate judges
        return ProbeResult(
            reply=None,
            delivered=(delivered_counter() - before
                       if delivered_counter else 0),
            detail=f"handler raised {type(exc).__name__}: {exc}")
    return ProbeResult(
        reply=reply,
        delivered=(delivered_counter() - before
                   if delivered_counter else 0))


# ── the wave gate ────────────────────────────────────────────────────

#: Regression cells that must hold at ``works``: the named live bug
#: (``/help`` silent in the WhatsApp self-chat) plus its Telegram
#: counterparts, so parity is pinned at both ends.
REQUIRED_CELLS: tuple[tuple[str, str, Verdict], ...] = (
    ("help", "whatsapp-self", Verdict.WORKS),
    ("help", "telegram-personal", Verdict.WORKS),
    ("help", "telegram-public", Verdict.WORKS),
    ("help", "whatsapp-group", Verdict.DEGRADED),  # at least degraded
    # wave 28: living-world arena reaches the public surfaces
    ("arena_checkin", "telegram-public", Verdict.WORKS),
    ("arena_home", "whatsapp-self", Verdict.WORKS),
    ("arena_home", "whatsapp-group", Verdict.DEGRADED),
    ("arena_wallet", "whatsapp-group", Verdict.WORKS),
    # wave 30: department primaries reach the public surfaces
    ("arena_quest", "telegram-public", Verdict.WORKS),
    ("arena_land", "whatsapp-group", Verdict.DEGRADED),
    ("arena_combat", "whatsapp-group", Verdict.DEGRADED),
    ("arena_ticket", "whatsapp-self", Verdict.WORKS),
    ("arena_casino", "telegram-public", Verdict.WORKS),
    ("arena_world", "whatsapp-group", Verdict.DEGRADED),
    # wave 51: Card Atelier reaches the public surfaces
    # (degraded floor: live photo/tap not yet probed)
    ("arena_land_card", "whatsapp-group", Verdict.DEGRADED),
    ("arena_rich_list_card", "telegram-public",
     Verdict.DEGRADED),
    ("arena_tournament_card", "whatsapp-self", Verdict.WORKS),
    # dice table reaches the public surfaces (degraded floor
    # on WA group: live tap not yet probed)
    ("arena_dice", "telegram-public", Verdict.WORKS),
    ("arena_dice", "whatsapp-group", Verdict.DEGRADED),
    ("arena_dice", "whatsapp-self", Verdict.WORKS),
    # canary judge demo reaches the public surfaces
    # (degraded floor on WA group: live tap not yet probed)
    ("arena_canary", "telegram-public", Verdict.WORKS),
    ("arena_canary", "whatsapp-group", Verdict.DEGRADED),
    ("arena_canary", "whatsapp-self", Verdict.WORKS),
    ("arena_carnival", "telegram-public", Verdict.WORKS),
    ("arena_carnival", "whatsapp-group", Verdict.DEGRADED),
    ("arena_guild", "telegram-public", Verdict.WORKS),
    ("arena_guild", "whatsapp-group", Verdict.DEGRADED),
    ("festival_card", "telegram-public", Verdict.DEGRADED),
    ("festival_card", "whatsapp-group", Verdict.DEGRADED),
    ("arena_moment_card", "whatsapp-self", Verdict.DEGRADED),
    # wave 55: saga integrated TG + WA; board menu-opening
    ("arena_saga", "telegram-public", Verdict.WORKS),
    ("arena_saga", "whatsapp-group", Verdict.DEGRADED),
    # wave 56: living seasonal integrated TG + WA
    # (degraded floor on WA: live tap not yet probed)
    ("arena_seasonal", "telegram-public", Verdict.WORKS),
    ("arena_seasonal", "whatsapp-group", Verdict.DEGRADED),
    ("arena_christmas_eve", "telegram-public",
     Verdict.WORKS),
    ("arena_christmas_eve", "whatsapp-group",
     Verdict.DEGRADED),
    # wave 57: deep seasonal primaries, same floor
    ("arena_seasonal_arc", "telegram-public", Verdict.WORKS),
    ("arena_seasonal_arc", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_seasonal_combo", "telegram-public",
     Verdict.WORKS),
    ("arena_seasonal_combo", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_seasonal_personal", "telegram-public",
     Verdict.WORKS),
    ("arena_seasonal_personal", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_seasonal_economy", "telegram-public",
     Verdict.WORKS),
    ("arena_seasonal_economy", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_seasonal_countdown", "telegram-public",
     Verdict.WORKS),
    ("arena_seasonal_countdown", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_seasonal_chain", "telegram-public", Verdict.WORKS),
    ("arena_seasonal_chain", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_seasonal_traditions", "telegram-public",
     Verdict.WORKS),
    ("arena_seasonal_traditions", "whatsapp-group",
     Verdict.DEGRADED),
    ("arena_board", "telegram-public", Verdict.WORKS),
    ("arena_board", "whatsapp-group", Verdict.DEGRADED),
    ("arena_home", "telegram-public", Verdict.WORKS),
    # wave 57: browser fleet, owner-only on every surface
    # (personal scope: private-routed reply off owner surfaces)
    ("fleet", "telegram-personal", Verdict.WORKS),
    ("fleet", "whatsapp-self", Verdict.WORKS),
    ("fleet", "web", Verdict.WORKS),
    ("fleet", "cli", Verdict.WORKS),
    ("fleet", "telegram-public", Verdict.DEGRADED),
    ("fleet", "whatsapp-group", Verdict.DEGRADED),
    ("fleet", "whatsapp-status", Verdict.PLATFORM_LIMITED),
    ("fleet", "sms", Verdict.PLATFORM_LIMITED),
)


@dataclass(frozen=True)
class GateResult:
    passed: bool
    failures: tuple[str, ...]
    summary: str
    top_gaps: tuple[Cell, ...]


def parity_gate(
    matrix: ParityMatrix | None = None,
    *,
    max_missing: int = 0,
    required_cells: Iterable[tuple[str, str, Verdict]] = REQUIRED_CELLS,
    top_gap_limit: int = 25,
) -> GateResult:
    """The surface-parity release gate for a wave.

    Fails on: an incomplete matrix (any command x surface cell
    absent/duplicated), any ``missing`` cell beyond ``max_missing``
    (default zero — a missing cell is a silent no-reply or a dead
    catalog entry), any non-works cell without a remedy, and any
    required regression cell below its floor verdict. ``degraded``
    and ``platform-limited`` pass only because they are named,
    remedied, and non-silent — the gate report lists them as the
    top gaps so they stay visible work, not forgotten fine print.
    """
    matrix = matrix if matrix is not None else build_matrix()
    failures: list[str] = list(matrix.completeness_errors())
    rank = {Verdict.WORKS: 3, Verdict.DEGRADED: 2,
            Verdict.PLATFORM_LIMITED: 1, Verdict.MISSING: 0}
    missing = [c for c in matrix.cells if c.verdict is Verdict.MISSING]
    if len(missing) > max_missing:
        named = ", ".join(
            f"/{c.command} x {c.surface}" for c in missing[:10])
        failures.append(
            f"{len(missing)} missing cell(s) over the "
            f"{max_missing} budget: {named}"
            + (" …" if len(missing) > 10 else ""))
    for command, surface, floor in required_cells:
        try:
            cell = matrix.cell(command, surface)
        except KeyError:
            failures.append(
                f"required cell /{command} x {surface} absent")
            continue
        if rank[cell.verdict] < rank[floor]:
            failures.append(
                f"required cell /{command} x {surface} is "
                f"{cell.verdict.value}, floor is {floor.value}: "
                f"{cell.reason}")
    return GateResult(
        passed=not failures,
        failures=tuple(failures),
        summary=matrix.summary(),
        top_gaps=matrix.gaps()[:top_gap_limit])


# ── wave 19: dispatch guard + pending-input runtime ──────────────────
#
# Wave 18 shipped the detector (assess_reply/guard_reply) and the
# matrix; the runtime still owned its own no-empty wrapper and the
# control layer's PendingInput seam (wave 17) had no dispatcher
# wiring it. This section is that machinery, surface-agnostic and
# injectable so every adapter/runtime seam enforces ONE law:
#
# * a parsed command NEVER returns silence — empty reply, handler
#   exception, and unknown-slash all become an honest, named answer
#   (attested side delivery / media / ack still counts as answered,
#   and an addressee mismatch stands down on purpose: another
#   surface owns that command, and answering would double-handle);
# * a command missing its argument arms a pending-input capture:
#   the prompt is the reply, the SAME person's next plain message
#   in the SAME chat on the SAME surface for the SAME tenant
#   completes it, and expiry / cancel / a fresh slash command all
#   answer in words instead of eating the message;
# * declared actions on a button-less surface ride as numbered
#   picks whose bare-number reply executes exactly what a tap
#   would (the degraded-cell remedy, as running code).
#
# Tenant isolation is structural: the capture key is
# (surface, tenant, chat, user) and a capture refuses to arm when
# any part is unknown — an unkeyed prompt could be answered by the
# wrong person in the wrong tenant, which is worse than retyping.

#: Plain words that cancel an armed prompt (case-insensitive).
CANCEL_WORDS: frozenset[str] = frozenset({
    "cancel", "/cancel", "stop", "never mind", "nevermind", "nvm",
    "forget it", "abort",
})


@dataclass(frozen=True)
class DispatchContext:
    """Who is speaking, where, for which tenant.

    ``tenant_id`` is the isolation namespace (group owner / account
    / workspace — public multi-tenant: the owner is NOT assumed).
    ``addressee`` is this surface's own bot name for the
    cross-surface claim: a command addressed to a different bot
    stands down here instead of double-handling.
    """

    surface: str
    tenant_id: str = ""
    chat_id: str = ""
    user_id: str = ""
    is_owner: bool = False
    is_group_admin: bool = False
    addressee: str = ""
    #: Platform message id of the inbound message. Exactly-once
    #: remedy delivery (private lane / host card / room parts) is
    #: deduped on it; without it each dispatch is a fresh send —
    #: never a false dedupe of a legitimately repeated command.
    message_id: str = ""
    #: Groups this user administers, ``(group_key, label)`` — the
    #: name-the-group candidates when a group command arrives in a
    #: DM. Tenant-scoped by construction: only the caller's own
    #: groups may be offered, and completion re-checks membership.
    known_groups: tuple[tuple[str, str], ...] = ()
    #: Host chat kind (dm | group | channel | "" unknown). Voice
    #: inherits its host chat: the full-card remedy may only land
    #: a personal card in a DM host, never a group room.
    chat_kind: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "chat_kind",
            str(self.chat_kind or "").strip().lower())
        surface_by_id(self.surface)  # unknown surface = wiring bug
        for name in ("tenant_id", "chat_id", "user_id", "addressee",
                     "message_id"):
            object.__setattr__(
                self, name, str(getattr(self, name) or "").strip())
        object.__setattr__(self, "addressee",
                           self.addressee.lower().lstrip("@"))
        groups: list[tuple[str, str]] = []
        for entry in self.known_groups or ():
            if isinstance(entry, (tuple, list)) and len(entry) >= 2:
                key, label = str(entry[0]).strip(), str(entry[1]).strip()
            else:
                key = label = str(entry).strip()
            if key and (key, label or key) not in groups:
                groups.append((key, label or key))
        object.__setattr__(self, "known_groups", tuple(groups))

    @property
    def pending_key(self) -> tuple[str, str, str, str] | None:
        """The capture key, or None when identity is incomplete."""
        if not (self.tenant_id and self.chat_id and self.user_id):
            return None
        return (self.surface, self.tenant_id, self.chat_id,
                self.user_id)


@dataclass
class ArmedPending:
    """One armed capture: free-text input, a choice, or a pick list."""

    key: tuple[str, str, str, str]
    command: str
    kind: str = "input"            # input | pick | group
    pending: Any = None            # control.PendingInput for input
    choices: tuple[str, ...] = ()  # declared choices for input
    actions: tuple[tuple[str, str], ...] = ()  # (label, command)
    #: name-the-group capture: the original invocation, re-dispatched
    #: whole once the group is named, with the target group as the
    #: tenant/chat — the handler acts on the named room, never a
    #: guessed one. ``group_choices`` are (group_key, label).
    original: str = ""
    group_choices: tuple[tuple[str, str], ...] = ()
    prompt: str = ""
    armed_at: float = 0.0
    expires_at: float = 0.0        # 0 = never expires
    attempts: int = 0

    @property
    def surface(self) -> str:
        return self.key[0]


@dataclass(frozen=True)
class PendingInspection:
    status: str                    # none | armed | expired
    entry: ArmedPending | None = None


class PendingCaptureStore:
    """Thread-safe armed-capture store, tenant-fair and expiring.

    Eviction is per-tenant first (one tenant flooding prompts evicts
    only its own oldest), then global oldest. ``clock`` is
    injectable; TTL 0 means prompts never expire (control-layer
    convention). Expired entries are reported once as ``expired``
    so the dispatcher can answer honestly instead of treating a
    late answer as ordinary chat.
    """

    def __init__(self, *, ttl_s: float = 300.0,
                 max_entries: int = 1024, max_per_tenant: int = 128,
                 max_attempts: int = 3,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = float(ttl_s)
        self._max = int(max_entries)
        self._max_per_tenant = int(max_per_tenant)
        self.max_attempts = max(1, int(max_attempts))
        self._clock = clock
        self._lock = threading.Lock()
        self._armed: dict[tuple, ArmedPending] = {}

    def arm(self, ctx: DispatchContext, *, command: str,
            pending: Any = None, choices: Iterable[str] = (),
            actions: Iterable[tuple[str, str]] = (),
            prompt: str = "", entry_kind: str = "",
            original: str = "",
            group_choices: Iterable[tuple[str, str]] = ()) -> bool:
        """Arm a capture for *ctx*; False when identity is incomplete
        (the prompt text still went out — the user retypes whole)."""
        key = ctx.pending_key
        if key is None:
            return False
        now = self._clock()
        entry = ArmedPending(
            key=key, command=str(command or "").lstrip("/").lower(),
            kind=entry_kind or (
                "pick" if actions and pending is None else "input"),
            pending=pending,
            choices=tuple(str(c) for c in choices if str(c).strip()),
            actions=tuple((str(label), str(cmd))
                          for label, cmd in actions if str(cmd).strip()),
            original=str(original or ""),
            group_choices=tuple(
                (str(k), str(label)) for k, label in group_choices
                if str(k).strip()),
            prompt=str(prompt or ""), armed_at=now,
            expires_at=(now + self._ttl) if self._ttl else 0.0)
        with self._lock:
            self._prune_locked(now, keep=key)
            self._armed.pop(key, None)
            self._armed[key] = entry
            if self._max_per_tenant:
                mine = [k for k in self._armed
                        if k[1] == key[1]]
                for stale in mine[:-self._max_per_tenant] \
                        if len(mine) > self._max_per_tenant else []:
                    self._armed.pop(stale, None)
            if self._max:
                while len(self._armed) > self._max:
                    self._armed.pop(next(iter(self._armed)))
        return True

    def inspect(self, ctx: DispatchContext) -> PendingInspection:
        key = ctx.pending_key
        if key is None:
            return PendingInspection("none")
        now = self._clock()
        with self._lock:
            entry = self._armed.get(key)
            if entry is None:
                return PendingInspection("none")
            if entry.expires_at and now > entry.expires_at:
                del self._armed[key]
                return PendingInspection("expired", entry)
            return PendingInspection("armed", entry)

    def discard(self, ctx: DispatchContext) -> bool:
        key = ctx.pending_key
        if key is None:
            return False
        with self._lock:
            return self._armed.pop(key, None) is not None

    def record_attempt(self, ctx: DispatchContext) -> int:
        key = ctx.pending_key
        if key is None:
            return 0
        with self._lock:
            entry = self._armed.get(key)
            if entry is None:
                return 0
            entry.attempts += 1
            return entry.attempts

    def _prune_locked(self, now: float, *, keep: tuple) -> None:
        stale = [k for k, e in self._armed.items()
                 if k != keep and e.expires_at and now > e.expires_at]
        for k in stale:
            del self._armed[k]

    def __len__(self) -> int:
        with self._lock:
            return len(self._armed)

    def snapshot(self) -> dict[str, int]:
        """Armed counts by surface (no tenant/user ids leave here)."""
        with self._lock:
            return dict(Counter(e.surface
                                for e in self._armed.values()))


# ── degraded-cell remedies as running code ───────────────────────────


def _action_pairs(actions: Iterable[Any]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for action in actions or ():
        if isinstance(action, (tuple, list)) and len(action) >= 2:
            label, command = str(action[0]), str(action[1])
        elif isinstance(action, str):
            label = command = action
        else:  # DeclaredAction-shaped
            label = str(getattr(action, "label", "") or "")
            command = str(getattr(action, "command", "") or "")
        if command.strip():
            pairs.append((label.strip() or command.strip(),
                          command.strip()))
    return pairs


def render_numbered_picks(actions: Iterable[Any], *,
                          header: str = "") -> str:
    """Declared actions as a numbered list a bare number answers.

    The button-less remedy (userbot/web/cli, WhatsApp overflow):
    same commands a tap would run, reachable by replying ``2``.
    """
    pairs = _action_pairs(actions)
    if not pairs:
        return ""
    lines = [header] if header else []
    lines += [f"{i}. {label}" for i, (label, _cmd)
              in enumerate(pairs, 1)]
    lines.append("Reply with the number to run it.")
    return "\n".join(lines)


_PICK_RE = re.compile(r"^(?:pick\s+|#)?(\d{1,3})[.)]?$", re.I)


def resolve_numbered_pick(text: str,
                          actions: Iterable[Any]) -> str | None:
    """The command a bare-number reply picks, or None."""
    match = _PICK_RE.match(str(text or "").strip())
    if not match:
        return None
    pairs = _action_pairs(actions)
    index = int(match.group(1)) - 1
    if 0 <= index < len(pairs):
        return pairs[index][1]
    return None


def chunk_reply(text: str, surface: str | Surface, *,
                max_chars: int | None = None) -> tuple[str, ...]:
    """Lossless numbered chunks under the surface's text cap.

    Splits on line boundaries first, hard-splits only a single
    over-long line, and accounts for the ``(i/n)`` part markers in
    the budget. Concatenating the parts (markers stripped) returns
    the original text — chunking, never truncation (the discord /
    catalog degraded remedy).
    """
    surf = surface if isinstance(surface, Surface) \
        else surface_by_id(surface)
    cap = int(max_chars or surf.max_text)
    body = str(text or "")
    if len(body) <= cap:
        return (body,) if body else ()
    def _split(budget: int) -> list[str]:
        # Pack whole lines (newline kept with its line); hard-
        # split only a single over-long line. Concatenating the
        # stripped parts returns the original EXACTLY, blank
        # lines and hard splits included (wave 22: the previous
        # join-with-newline shape collapsed blank lines and
        # inserted newlines inside hard-split lines).
        parts: list[str] = []
        current = ""
        for segment in body.splitlines(keepends=True) or [""]:
            pieces = [segment[i:i + budget]
                      for i in range(0, len(segment), budget)] \
                or [""]
            for piece in pieces:
                if len(current) + len(piece) <= budget:
                    current += piece
                else:
                    parts.append(current)
                    current = piece
        if current or not parts:
            parts.append(current)
        return parts

    # Reserve room for the marker; widen the reserve and re-split
    # when the part count outgrows the first estimate, so no part
    # ever exceeds the cap however many parts there are.
    budget = max(20, cap - 12)
    parts = _split(budget)
    while True:
        total = len(parts)
        marker = len(f"({total}/{total}) ")
        if budget + marker <= cap or budget <= 20:
            break
        budget = max(20, cap - marker)
        parts = _split(budget)
    total = len(parts)
    return tuple(f"({i}/{total}) {part}"
                 for i, part in enumerate(parts, 1))


def spoken_short_form(text: str, *, max_chars: int = 280,
                      card_sent: bool = False) -> str:
    """The voice remedy: speak the head, never describe-and-drop.

    First whole sentences up to ``max_chars``; when the full card
    was sent to the host chat (``card_sent`` attested by the
    caller) the spoken form says so, so nothing is silently lost.
    """
    body = " ".join(str(text or "").split())
    if len(body) <= max_chars:
        short = body
    else:
        sentences = re.split(r"(?<=[.!?])\s+", body)
        short = ""
        for sentence in sentences:
            candidate = f"{short} {sentence}".strip()
            if len(candidate) > max_chars:
                break
            short = candidate
        if not short:
            short = body[:max_chars].rsplit(" ", 1)[0].rstrip(",;:") \
                + "…"
    if card_sent and short:
        short = f"{short} The full card is in the chat."
    return short


def private_lane_pointer(command: str) -> str:
    """The in-room pointer for a personal reply routed private."""
    kind = str(command or "").lstrip("/").lower()
    return (f"/{kind} answered in your private lane — "
            "check your DM / self-chat.")


#: Every degraded/platform remedy mechanism the dispatcher knows.
REMEDY_KINDS: frozenset[str] = frozenset({
    "private_lane_pointer", "numbered_picks", "lossless_chunking",
    "spoken_summary_plus_card", "name_the_group", "status_redirect",
    "platform_redirect", "wire_handler", "named_remedy",
})

#: Status kinds managed from a chat, not inside the status viewer
#: (the 3 degraded whatsapp-status cells).
_STATUS_MANAGED_KINDS: frozenset[str] = frozenset({
    "statusaud", "statusreact", "statusviewers"})

#: Status kinds whose home IS the status surface (works there).
_STATUS_HOME_KINDS: frozenset[str] = frozenset({
    "poststatus", "gstatus", "chanstory"})


def status_redirect_message(command: str) -> str:
    """The honest status-tray redirect, as the actual reply.

    The tray accepts no typed commands and a status reply arrives
    as a DM, so the dispatcher answers with where the command DOES
    run — and does not run it here or pretend it ran.
    """
    kind = str(command or "").lstrip("/").lower() or "help"
    if kind in _STATUS_MANAGED_KINDS:
        return (f"/{kind} is managed from a chat, not inside the "
                f"status viewer — run /{kind} in your WhatsApp "
                "self-chat and the answer lands there.")
    return (f"the status tray can't take typed commands, so "
            f"/{kind} didn't run here. Send /{kind} as a DM or in "
            "your self-chat — it runs there, with the status "
            "quoted as context if you reply to one.")


_SPEC_CACHE: dict[str, Any] = {"kinds": None, "specs": {}}


def cell_for(command: str, surface: str) -> Cell | None:
    """The declared parity cell for one command x surface, or None
    for a kind outside the catalog (unknown slash)."""
    kinds = tuple(_control.CONTROL_COMMANDS)
    if _SPEC_CACHE["kinds"] != kinds:
        _SPEC_CACHE["kinds"] = kinds
        _SPEC_CACHE["specs"] = {s.kind: s for s in command_catalog()}
    spec = _SPEC_CACHE["specs"].get(
        str(command or "").lstrip("/").lower())
    if spec is None:
        return None
    return _verdict_for(spec, surface_by_id(surface))


@dataclass(frozen=True)
class GapGroup:
    remedy_kind: str
    verdict: str
    count: int
    surfaces: tuple[str, ...]
    examples: tuple[str, ...]
    remedy: str
    status: str


def remedy_kind(cell: Cell) -> str:
    """Classify a non-works cell's remedy into a named mechanism."""
    text = f"{cell.reason} {cell.remedy}".lower()
    if cell.surface == "whatsapp-status":
        return "status_redirect"
    if "personal control by voice" in text:
        # Wave 22: a personal reply by voice is a private-lane
        # shape, NOT spoken-summary-plus-card — classifying it as
        # the card remedy sent the full personal text to the host
        # chat, which may be a group room.
        return "private_lane_pointer"
    if "chunk" in text or "reader route" in text:
        return "lossless_chunking"
    if "numbered" in text or "list-message" in text:
        return "numbered_picks"
    if "speak" in text or "spoken" in text:
        return "spoken_summary_plus_card"
    if "private" in text or "leaves the room" in text \
            or "pointer" in text:
        return "private_lane_pointer"
    if "name the target group" in text or "naming the group" in text \
            or "run it in the group" in text:
        return "name_the_group"
    if cell.verdict is Verdict.PLATFORM_LIMITED:
        return "platform_redirect"
    if cell.verdict is Verdict.MISSING:
        return "wire_handler"
    return "named_remedy"


def remedy_status(cell: Cell) -> str:
    """Honest state of the remedy.

    Wave 20 wired every degraded remedy into the dispatcher/send
    path itself (private-lane delivery, numbered picks, lossless
    chunking, spoken summary + host card, name-the-group prompt,
    status redirect — proven end-to-end on synthetic surfaces in
    tests/test_wave20_parity_remedies.py), so degraded cells move
    from ``machinery-shipped-wiring-owed`` to
    ``machinery-wired-live-owed``: the remaining debt is the
    runtime seam (injecting the real senders) plus live per-surface
    probes, NOT the mechanism. Verdicts stay ``degraded`` — the
    shape is still degraded (the reply leaves the room, numbers
    stand in for buttons, the catalog arrives in parts) even when
    the remedy works perfectly; reclassifying to ``works`` would
    lie about the shape. Platform-limited cells keep
    ``platform-truth-redirect`` (the dispatcher now enforces the
    redirect in words, but the platform limit itself is truth).
    """
    if cell.verdict is Verdict.PLATFORM_LIMITED:
        return "platform-truth-redirect"
    if cell.verdict is Verdict.MISSING:
        return "gap-owned"
    return "machinery-wired-live-owed"


def gap_report(matrix: ParityMatrix | None = None) -> tuple[GapGroup, ...]:
    """Degraded/platform gaps grouped by remedy mechanism.

    Thousands of degraded cells are a handful of honest shapes
    repeated; this names each shape once with its count, surfaces,
    example commands, and whether the remedy is platform truth or
    shipped machinery the runtime wiring still owes.
    """
    matrix = matrix if matrix is not None else build_matrix()
    groups: dict[tuple[str, str], list[Cell]] = {}
    for cell in matrix.gaps():
        groups.setdefault(
            (remedy_kind(cell), cell.verdict.value), []).append(cell)
    report = [
        GapGroup(
            remedy_kind=kind, verdict=verdict, count=len(cells),
            surfaces=tuple(sorted({c.surface for c in cells})),
            examples=tuple(sorted({c.command for c in cells})[:5]),
            remedy=cells[0].remedy, status=remedy_status(cells[0]))
        for (kind, verdict), cells in groups.items()
    ]
    return tuple(sorted(report, key=lambda g: (-g.count, g.remedy_kind)))


@dataclass(frozen=True)
class DispatchOutcome:
    """One guarded dispatch. ``reply`` is non-silent for every
    command outcome; ordinary chat passes through untouched (the
    runtime ``""`` contract), and an addressee stand-down is the
    one deliberate silence (``stood_down``)."""

    reply: Any
    command: str = ""
    surface: str = ""
    acked: bool = True
    was_silent: bool = False       # guard had to synthesize the reply
    stood_down: bool = False       # addressed to another surface
    pending_armed: bool = False
    pending_completed: str = ""    # the completed invocation, if any
    pending_cancelled: bool = False
    pending_expired: bool = False
    detail: str = ""
    # wave 20 remedy wiring (defaults keep wave-19 outcomes intact)
    remedy_kind: str = ""          # remedy mechanism for this cell
    remedy_applied: bool = False   # remedy actually delivered here
    private_delivered: bool = False  # full reply landed privately
    card_delivered: bool = False   # full card landed in host chat
    deduped: bool = False          # exactly-once: already delivered
    parts: tuple[str, ...] = ()    # room text, lossless-chunked
    spoken_text: str = ""          # voice short form (reply speaks)
    card_text: str = ""            # full text behind a spoken form
    target_group: str = ""         # named group a command ran for
    delivered_room: bool = False   # room_sender landed the reply

    @property
    def text(self) -> str:
        return _reply_text(self.reply)


class ParityDispatcher:
    """Wrap a dispatch callable with the parity laws.

    ``handler(text, ctx) -> reply`` is the runtime's
    ``handle_control``-shaped seam (reply may be text or an
    actionable object with ``.text``). Optional probes attest side
    delivery: ``delivered_probe(ctx) -> int`` (delta counts),
    ``media_probe`` / ``ack_probe(ctx) -> bool`` (read after).
    ``can_run(command, ctx)`` gates arming a capture (default:
    personal scope needs the owner, group scopes need group admin
    or owner; the handler still owns the actual denial reply).
    ``on_silence(ctx, command, reason)`` journals guard firings;
    its failures never eat a reply.

    Wave 20 remedy senders (all optional, injected — the runtime
    seam): ``private_sender(ctx, text, dedupe_key)`` delivers a
    personal reply to the caller's private lane;
    ``card_sender(ctx, text, dedupe_key)`` delivers the full card
    to a voice host chat; ``room_sender(ctx, text, dedupe_key)``
    delivers the final room text (lossless-chunked) itself, in
    which case ``outcome.reply`` comes back empty and
    ``delivered_room`` attests it — the caller must not re-send.
    Wire it ONLY when the dispatcher owns room delivery. A caller
    that sends the returned reply itself (the runtime funnel:
    ``_run_control_command`` -> ``_send_control_reply``, which owns
    buttons/actionable rendering, progress replacement, the answer
    claim, and gateway chunking) must NOT wire it — self-delivery
    there double-sends, strips buttons to plain text, and turns
    ``handle_control``'s return-the-reply contract into ``""``.
    Even wired, the room lane never eats a reply: a definitive
    failure before anything landed returns the full original reply
    for the caller to deliver, and an actionable reply (buttons /
    session / media / mentions — payload plain room text cannot
    carry) is returned intact instead of being flattened. Only a
    partial or uncertain delivery replaces the reply with the
    held-parts notice, because re-returning the full text then
    would double-send the parts that may have landed.
    A sender returns True / a message-id string / a
    SendOutcome-or-RouteResult-shaped object; False is a
    definitive failure, an exception or ``delivery_unknown`` is
    ambiguity (parked uncertain, never resent blind).
    ``RouteRouter.sender(request_factory)`` builds one from the
    multi-route router. Without a sender the remedy is still
    computed (parts / spoken form / pointer shape named in
    ``detail``) but ``remedy_applied`` stays False — truthful,
    never describe-and-drop. ``dedupe_ledger`` is the
    exactly-once store for remedy deliveries (durable option:
    ``route_router.SqliteDedupeLedger``).
    """

    def __init__(
        self,
        handler: Callable[[str, DispatchContext], Any],
        *,
        pending_store: PendingCaptureStore | None = None,
        can_run: Callable[[str, DispatchContext], bool] | None = None,
        delivered_probe: Callable[[DispatchContext], int] | None = None,
        media_probe: Callable[[DispatchContext], bool] | None = None,
        ack_probe: Callable[[DispatchContext], bool] | None = None,
        on_silence: Callable[[DispatchContext, str, str], None]
        | None = None,
        unknown_slash_fallback: bool = True,
        private_sender: Callable[[DispatchContext, str, str], Any]
        | None = None,
        card_sender: Callable[[DispatchContext, str, str], Any]
        | None = None,
        room_sender: Callable[[DispatchContext, str, str], Any]
        | None = None,
        dedupe_ledger: Any = None,
    ) -> None:
        self._handler = handler
        # NB: an empty store is falsy via __len__; test identity.
        self.pending = pending_store if pending_store is not None \
            else PendingCaptureStore()
        self._can_run = can_run
        self._delivered_probe = delivered_probe
        self._media_probe = media_probe
        self._ack_probe = ack_probe
        self._on_silence = on_silence
        self._unknown_slash_fallback = unknown_slash_fallback
        self._private_sender = private_sender
        self._card_sender = card_sender
        self._room_sender = room_sender
        self._dedupe = dedupe_ledger if dedupe_ledger is not None \
            else InMemoryDedupeLedger()

    def handle(self, text: str, ctx: DispatchContext) -> DispatchOutcome:
        body = str(text or "")
        stripped = body.strip()
        inspection = self.pending.inspect(ctx)
        if inspection.status == "expired" and inspection.entry:
            outcome = self._handle_expired(body, stripped, ctx,
                                           inspection.entry)
        elif inspection.status == "armed" and inspection.entry:
            outcome = self._handle_armed(body, stripped, ctx,
                                         inspection.entry)
            if outcome is None:
                # Armed entry was cleared and the message is a
                # fresh command / ordinary chat: dispatch it.
                outcome = self._dispatch(body, ctx)
        else:
            outcome = self._dispatch(body, ctx)
        return self._deliver_room(outcome, body, ctx)

    # -- armed captures ------------------------------------------------

    def _handle_expired(self, body: str, stripped: str,
                        ctx: DispatchContext,
                        entry: ArmedPending) -> DispatchOutcome:
        # A fresh slash command after expiry is just a command.
        if stripped.startswith("/") \
                and stripped.lower() not in CANCEL_WORDS:
            outcome = self._dispatch(body, ctx)
            return self._with(outcome, pending_expired=True)
        if entry.kind == "pick":
            if _PICK_RE.match(stripped):
                return DispatchOutcome(
                    reply=("that card has been replaced or has "
                           "expired — send the command again and "
                           "I'll re-offer it."),
                    command=entry.command, surface=ctx.surface,
                    pending_expired=True,
                    detail="stale numbered pick")
            outcome = self._dispatch(body, ctx)
            return self._with(outcome, pending_expired=True)
        # A late plain answer must not run the stale command, and
        # must not vanish into chat either: name what expired.
        return DispatchOutcome(
            reply=(f"that /{entry.command} prompt expired, so I "
                   f"didn't run it. Send /{entry.command} again "
                   "and I'll ask fresh."),
            command=entry.command, surface=ctx.surface,
            pending_expired=True, detail="pending prompt expired")

    def _handle_armed(self, body: str, stripped: str,
                      ctx: DispatchContext,
                      entry: ArmedPending) -> DispatchOutcome | None:
        if stripped.lower() in CANCEL_WORDS:
            self.pending.discard(ctx)
            return DispatchOutcome(
                reply=f"Cancelled /{entry.command} — nothing ran.",
                command=entry.command, surface=ctx.surface,
                pending_cancelled=True, detail="cancel word")
        if stripped.startswith("/"):
            # A new command cancels the capture and runs itself.
            self.pending.discard(ctx)
            outcome = self._dispatch(body, ctx)
            return self._with(outcome, pending_cancelled=True)
        if not stripped:
            # Blank is not an answer; keep the prompt armed.
            return DispatchOutcome(
                reply=entry.prompt or
                f"Still waiting on /{entry.command} — send the "
                "missing part, or 'cancel'.",
                command=entry.command, surface=ctx.surface,
                pending_armed=True, detail="blank answer re-prompted")
        if entry.kind == "group":
            return self._complete_group(entry, stripped, ctx)
        if entry.kind == "pick":
            command = resolve_numbered_pick(stripped, entry.actions)
            if command is None:
                if _PICK_RE.match(stripped):
                    return DispatchOutcome(
                        reply=("that number isn't on the card.\n"
                               + render_numbered_picks(entry.actions)),
                        command=entry.command, surface=ctx.surface,
                        pending_armed=True,
                        detail="pick out of range, card kept")
                # Ordinary chat cancels a pick card, never hijacked.
                self.pending.discard(ctx)
                outcome = self._dispatch(body, ctx)
                return self._with(outcome, pending_cancelled=True)
            self.pending.discard(ctx)
            picked_kind = self._slash_word(command.strip()) \
                if command.strip().startswith("/") else entry.command
            if not self._may_run(picked_kind, ctx):
                return DispatchOutcome(
                    reply=(f"/{picked_kind} isn't available to you "
                           "here — nothing ran."),
                    command=picked_kind, surface=ctx.surface,
                    pending_cancelled=True,
                    detail="pick grant no longer held at completion")
            outcome = self._dispatch(command, ctx)
            return self._with(outcome, pending_completed=command)
        # Free-text / choice input.
        answer = stripped
        if entry.choices:
            picked = resolve_numbered_pick(
                stripped,
                [(choice, choice) for choice in entry.choices])
            if picked is not None:
                answer = picked
            elif stripped.lower() in {c.lower()
                                      for c in entry.choices}:
                answer = next(c for c in entry.choices
                              if c.lower() == stripped.lower())
            else:
                attempts = self.pending.record_attempt(ctx)
                if attempts >= self.pending.max_attempts:
                    self.pending.discard(ctx)
                    return DispatchOutcome(
                        reply=(f"I still don't have a valid choice "
                               f"for /{entry.command}, so I "
                               "cancelled it — nothing ran. Send "
                               f"/{entry.command} to try again."),
                        command=entry.command, surface=ctx.surface,
                        pending_cancelled=True,
                        detail="choice attempts exhausted")
                return DispatchOutcome(
                    reply=(f"'{stripped}' isn't one of the choices "
                           f"for /{entry.command}.\n"
                           + render_numbered_picks(
                               [(c, c) for c in entry.choices])),
                    command=entry.command, surface=ctx.surface,
                    pending_armed=True, detail="invalid choice")
        if not self._may_run(entry.command, ctx):
            self.pending.discard(ctx)
            return DispatchOutcome(
                reply=(f"/{entry.command} isn't available to you "
                       "here — nothing ran."),
                command=entry.command, surface=ctx.surface,
                pending_cancelled=True,
                detail="grant no longer held at completion")
        completed = entry.pending.complete(answer) \
            if entry.pending is not None else None
        self.pending.discard(ctx)
        if completed is None:  # defensive: prefix shape changed
            completed = f"/{entry.command} {answer}"
        outcome = self._dispatch(completed, ctx)
        return self._with(outcome, pending_completed=completed)

    # -- core dispatch ---------------------------------------------------

    def _dispatch(self, body: str, ctx: DispatchContext,
                  *, group_resolved: str = "") -> DispatchOutcome:
        stripped = body.strip()
        parsed = _control.parse_control(body) if stripped else None
        if parsed is not None and parsed.addressee and ctx.addressee \
                and parsed.addressee != ctx.addressee:
            # Cross-surface claim: the addressed surface owns it.
            # Silence here is the law, not a parity failure.
            return DispatchOutcome(
                reply="", command=parsed.kind, surface=ctx.surface,
                stood_down=True,
                detail=f"addressed to @{parsed.addressee}")
        # Status tray: no typed-command intake. Status-home kinds
        # run; everything else gets the honest redirect in words
        # and does NOT run here (never fake an in-tray execution).
        if ctx.surface == "whatsapp-status" and stripped.startswith("/"):
            kind = parsed.kind if parsed is not None \
                and parsed.kind != "error" else self._slash_word(stripped)
            if kind not in _STATUS_HOME_KINDS:
                return DispatchOutcome(
                    reply=status_redirect_message(kind),
                    command=kind, surface=ctx.surface,
                    remedy_kind="status_redirect",
                    remedy_applied=True,
                    detail="status tray has no command intake; "
                           "redirected, not run")
        # SMS restricted set: a kind outside SMS_COMMANDS gets the
        # honest needs-the-app answer and does NOT run here —
        # the matrix cell and the dispatch must agree (wave 22).
        if ctx.surface == "sms" and stripped.startswith("/"):
            kind = parsed.kind if parsed is not None \
                and parsed.kind != "error" else self._slash_word(stripped)
            if kind not in SMS_COMMANDS:
                return DispatchOutcome(
                    reply=SMS_BLOCKED_REPLY,
                    command=kind, surface=ctx.surface,
                    remedy_kind="platform_redirect",
                    remedy_applied=True,
                    detail="outside the SMS restricted command "
                           "set; redirected, not run")
        if parsed is None:
            return self._dispatch_unparsed(body, stripped, ctx)
        if parsed.kind == "error" and parsed.usage_error is not None:
            # A group verb naming its group in the body can parse
            # as a usage error (zero-arity /locks Alpha Crew): the
            # named group is the remedy, not a usage failure.
            named = self._named_group_in_body(
                body, ctx, parsed.usage_error.command)
            if named is not None:
                group_key, cleaned = named
                target = _dc_replace(ctx, tenant_id=group_key,
                                     chat_id=group_key)
                return self._dispatch(cleaned, target,
                                      group_resolved=group_key)
            # A group verb in a DM that parses as a usage error
            # still must name its group first: running the
            # handler here to fetch a usage reply executed it
            # against the DM tenant (wave 22).
            named_outcome = self._name_the_group(
                body, ctx, parsed.usage_error.command)
            if named_outcome is not None:
                return named_outcome
            return self._dispatch_usage_error(body, ctx, parsed)
        # Name-the-group: a group verb in a DM must name its room.
        if not group_resolved:
            named = self._name_the_group(body, ctx, parsed.kind)
            if named is not None:
                return named
        outcome = self._dispatch_command(body, ctx, parsed.kind)
        if group_resolved:
            outcome = self._with(outcome,
                                 target_group=group_resolved)
        return self._apply_remedies(outcome, body, ctx)

    def _dispatch_unparsed(self, body: str, stripped: str,
                           ctx: DispatchContext) -> DispatchOutcome:
        # Wave 22: the side-delivery baseline is the counter
        # BEFORE this dispatch. Reading it against 0 let a
        # cumulative counter from an earlier message mask a
        # silent unknown-slash / handler exception forever.
        probes_before = self._probe_state(ctx)
        reply, error = self._call_handler(body, ctx)
        if _reply_text(reply) or self._side_acked(
                ctx, probes_before):
            return DispatchOutcome(reply=reply, surface=ctx.surface)
        if error is not None and stripped.startswith("/"):
            return self._silent_fallback(ctx, self._slash_word(stripped),
                                         f"handler raised {error}")
        if stripped.startswith("/") and len(stripped) > 1 \
                and self._unknown_slash_fallback:
            name = self._slash_word(stripped)
            unknown = _control.unknown_command_error(
                name, public_only=not ctx.is_owner)
            self._journal(ctx, name, "unknown slash, no handler reply")
            return DispatchOutcome(
                reply=unknown.render(
                    public_only=not ctx.is_owner),
                command=name, surface=ctx.surface, was_silent=True,
                detail="unknown slash answered with suggestions")
        # Ordinary chat: the "" contract is preserved untouched.
        return DispatchOutcome(reply=reply, surface=ctx.surface,
                               acked=bool(_reply_text(reply)))

    def _dispatch_usage_error(self, body: str, ctx: DispatchContext,
                              parsed: Any) -> DispatchOutcome:
        error = parsed.usage_error
        may_run = self._may_run(error.command, ctx)
        probes_before = self._probe_state(ctx)
        reply, handler_error = self._call_handler(body, ctx)
        acked = not assess_reply(
            error.command, ctx.surface, reply,
            delivered=max(
                0, self._delivered(ctx) - probes_before[0]),
            media_delivered=self._probe(self._media_probe, ctx),
            ack_sent=self._probe(self._ack_probe, ctx)).is_silent
        was_silent = not acked
        if was_silent:
            reply = error.render(public_only=not may_run)
            self._journal(ctx, error.command,
                          "usage error produced no reply"
                          + (f"; handler raised {handler_error}"
                             if handler_error else ""))
        armed = False
        if may_run and "\n" not in body.strip():
            if error.pending is not None:
                armed = self.pending.arm(
                    ctx, command=error.command, pending=error.pending,
                    choices=error.choices, prompt=error.prompt)
                if armed and error.choices \
                        and isinstance(reply, str):
                    reply = (f"{reply}\n" + render_numbered_picks(
                        [(c, c) for c in error.choices]))
            elif error.actions and not surface_by_id(
                    ctx.surface).has("buttons"):
                # No capture prompt, but declared actions on a
                # button-less surface still get working numbers.
                pairs = _action_pairs(error.actions)
                armed = self.pending.arm(
                    ctx, command=error.command, actions=pairs,
                    prompt=error.prompt)
                if armed and isinstance(reply, str):
                    reply = (f"{reply}\n"
                             + render_numbered_picks(pairs))
        return DispatchOutcome(
            reply=reply, command=error.command, surface=ctx.surface,
            acked=True, was_silent=was_silent, pending_armed=armed,
            detail=error.reason)

    def _dispatch_command(self, body: str, ctx: DispatchContext,
                          kind: str) -> DispatchOutcome:
        probes_before = self._probe_state(ctx)
        reply, handler_error = self._call_handler(body, ctx)
        verdict = assess_reply(
            kind, ctx.surface, reply,
            delivered=max(
                0, self._delivered(ctx) - probes_before[0]),
            media_delivered=self._probe(self._media_probe, ctx),
            ack_sent=self._probe(self._ack_probe, ctx))
        if verdict.is_silent:
            return self._silent_fallback(
                ctx, kind,
                f"handler raised {handler_error}" if handler_error
                else verdict.reason)
        # Handler-level usage error (invalid choice etc.): arm its
        # capture so the next message can complete it here too.
        armed = False
        # A handler may return the structured UsageError (or an
        # object carrying one): choices survive, so numbered picks
        # work. A plain-text usage reply is recognised and still
        # arms a capture — the choice list is not in the prose, so
        # that path captures free text and the handler re-validates.
        usage = reply if isinstance(reply, _control.UsageError) \
            else getattr(reply, "usage_error", None)
        if usage is not None and usage.command == kind \
                and self._may_run(kind, ctx):
            if isinstance(reply, _control.UsageError):
                reply = usage.render()
            if usage.pending is not None:
                armed = self.pending.arm(
                    ctx, command=kind, pending=usage.pending,
                    choices=usage.choices, prompt=usage.prompt)
                if armed and usage.choices \
                        and isinstance(reply, str):
                    reply = (f"{reply}\n" + render_numbered_picks(
                        [(c, c) for c in usage.choices]))
            return DispatchOutcome(
                reply=reply, command=kind, surface=ctx.surface,
                pending_armed=armed, detail=usage.reason)
        text = _reply_text(reply)
        if text and self._may_run(kind, ctx):
            try:
                usage = _control.usage_error_from_text(text)
            except Exception:  # noqa: BLE001 - recogniser is a bonus
                usage = None
            if usage is not None and usage.command == kind:
                pending = usage.pending
                if pending is None and usage.reason in (
                        "invalid_choice", "missing_args"):
                    pending = _control.PendingInput(
                        command=kind, prefix=f"/{kind} ",
                        prompt=usage.prompt, scope=usage.scope)
                if pending is not None:
                    armed = self.pending.arm(
                        ctx, command=kind, pending=pending,
                        choices=usage.choices, prompt=usage.prompt)
        return DispatchOutcome(
            reply=reply, command=kind, surface=ctx.surface,
            pending_armed=armed)

    # -- wave 20: degraded remedies wired into dispatch/send ---------

    def _named_group_in_body(
            self, body: str, ctx: DispatchContext,
            kind: str) -> tuple[str, str] | None:
        """``(group_key, body-without-the-name)`` when *body* names
        one of the caller's own groups for a name-the-group cell."""
        cell = cell_for(kind, ctx.surface)
        if cell is None or remedy_kind(cell) != "name_the_group":
            return None
        # Wave 22: substring matching retargeted dispatch at the
        # wrong tenant — "crew" inside "crewmember" matched the
        # Crew group and mangled the command, and "Alpha" beat
        # "Alpha Crew" by list order. Match whole phrases only
        # (non-word boundaries), longest needle first, so the
        # named group is the group actually named.
        needles = sorted(
            {(group_key, needle)
             for group_key, label in ctx.known_groups
             for needle in (group_key, label) if needle},
            key=lambda pair: -len(pair[1]))
        for group_key, needle in needles:
            match = re.search(
                r"(?<!\w)" + re.escape(needle) + r"(?!\w)",
                body, re.IGNORECASE)
            if match:
                cleaned = (body[:match.start()]
                           + body[match.end():])
                cleaned = " ".join(cleaned.split()) or f"/{kind}"
                return group_key, cleaned
        return None

    def _name_the_group(self, body: str, ctx: DispatchContext,
                        kind: str) -> DispatchOutcome | None:
        """Intercept a group verb in a DM until its group is named.

        Returns None to dispatch normally (not a name-the-group
        cell, or a caller with no grant — the handler's honest
        denial owns that). A body that already names one of the
        caller's groups dispatches retargeted at that tenant; a
        body that names none prompts (numbered picks over the
        caller's own groups, or free-text naming) and arms the
        capture — the handler never runs against a guessed room.
        """
        cell = cell_for(kind, ctx.surface)
        if cell is None or remedy_kind(cell) != "name_the_group":
            return None
        if not (ctx.known_groups or ctx.is_owner
                or ctx.is_group_admin):
            return None  # no grant: handler denial, no prompt leak
        named = self._named_group_in_body(body, ctx, kind)
        if named is not None:
            group_key, cleaned = named
            target = _dc_replace(ctx, tenant_id=group_key,
                                 chat_id=group_key)
            # Dispatch the cleaned body (name removed), matching
            # the usage-error path — the handler acts on the
            # command, not on command-plus-group-name text.
            return self._dispatch(cleaned, target,
                                  group_resolved=group_key)
        if ctx.known_groups:
            prompt = (
                f"/{kind} acts on a group, and this is a DM — "
                "which group?\n"
                + render_numbered_picks(
                    [(label, group_key)
                     for group_key, label in ctx.known_groups]))
        else:
            prompt = (
                f"/{kind} acts on a group, and this is a DM — "
                "reply with the group's name or id and I'll run "
                f"/{kind} for that group, or run it in the group "
                "itself. I won't guess a room.")
        armed = self.pending.arm(
            ctx, command=kind, entry_kind="group", original=body,
            group_choices=ctx.known_groups, prompt=prompt)
        if not armed:
            prompt += ("\n(I can't hold that prompt here without "
                       f"your full identity — send /{kind} in the "
                       "group, or name the group in the command.)")
        return DispatchOutcome(
            reply=prompt, command=kind, surface=ctx.surface,
            pending_armed=armed, remedy_kind="name_the_group",
            remedy_applied=armed,
            detail="group verb in a DM; awaiting the named group")

    def _complete_group(self, entry: ArmedPending, answer: str,
                        ctx: DispatchContext) -> DispatchOutcome:
        """Complete a name-the-group capture and run the original
        invocation against the named tenant — grant re-checked
        against the caller's CURRENT known groups, so a revoked
        adminship (or another tenant's group) never runs."""
        group_key = ""
        label = ""
        picked = resolve_numbered_pick(
            answer, [(lbl, key) for key, lbl in entry.group_choices])
        if picked is not None:
            group_key = picked
            label = next((lbl for key, lbl in entry.group_choices
                          if key == picked), picked)
        else:
            for key, lbl in entry.group_choices:
                if answer.lower() in (key.lower(), lbl.lower()):
                    group_key, label = key, lbl
                    break
        if not group_key and not entry.group_choices:
            # Free-text naming (owner/admin with no candidate list):
            # the named text is the group identity; the handler
            # still validates the grant for that room. The grant
            # is re-checked HERE first (wave 22): a revoked
            # owner/admin must not retarget dispatch at an
            # arbitrary tenant by typing its name.
            if not (ctx.is_owner or ctx.is_group_admin):
                self.pending.discard(ctx)
                return DispatchOutcome(
                    reply=(f"you're not an admin for that group "
                           f"anymore, so /{entry.command} didn't "
                           "run there."),
                    command=entry.command, surface=ctx.surface,
                    pending_cancelled=True,
                    remedy_kind="name_the_group",
                    detail="group grant no longer held at "
                           "free-text completion")
            group_key = label = answer
        if not group_key:
            attempts = self.pending.record_attempt(ctx)
            if attempts >= self.pending.max_attempts:
                self.pending.discard(ctx)
                return DispatchOutcome(
                    reply=(f"I still don't have a group for "
                           f"/{entry.command}, so I cancelled it — "
                           "nothing ran in any group."),
                    command=entry.command, surface=ctx.surface,
                    pending_cancelled=True,
                    remedy_kind="name_the_group",
                    detail="group naming attempts exhausted")
            return DispatchOutcome(
                reply=(f"'{answer}' isn't one of your groups for "
                       f"/{entry.command}.\n"
                       + render_numbered_picks(
                           [(lbl, key) for key, lbl
                            in entry.group_choices])),
                command=entry.command, surface=ctx.surface,
                pending_armed=True, remedy_kind="name_the_group",
                detail="named group not among caller's groups")
        if entry.group_choices and group_key not in {
                key for key, _lbl in ctx.known_groups} \
                and not ctx.is_owner:
            self.pending.discard(ctx)
            return DispatchOutcome(
                reply=(f"you're not an admin of {label} anymore, "
                       f"so /{entry.command} didn't run there."),
                command=entry.command, surface=ctx.surface,
                pending_cancelled=True, remedy_kind="name_the_group",
                detail="group grant no longer held at completion")
        self.pending.discard(ctx)
        target = _dc_replace(ctx, tenant_id=group_key,
                             chat_id=group_key)
        outcome = self._dispatch(entry.original, target,
                                 group_resolved=group_key)
        return self._with(
            outcome, pending_completed=entry.original,
            remedy_kind=outcome.remedy_kind or "name_the_group",
            remedy_applied=True)

    def _dedupe_key(self, lane: str, ctx: DispatchContext,
                    command: str, text: str) -> str | None:
        """Tenant-scoped exactly-once key, or None when the inbound
        message has no id (each dispatch is then a fresh send)."""
        if not ctx.message_id:
            return None
        digest = hashlib.sha256(
            "\x1f".join((ctx.tenant_id, ctx.surface, ctx.chat_id,
                         ctx.user_id, ctx.message_id, command,
                         hashlib.sha256(
                             text.encode()).hexdigest())
                        ).encode()).hexdigest()[:32]
        return f"parity:{lane}:{digest}"

    def _send_deduped(self, sender: Callable, lane: str,
                      ctx: DispatchContext, command: str,
                      text: str) -> tuple[str, str]:
        """One exactly-once remedy delivery.

        Returns ``(state, detail)``: ``delivered`` / ``deduped`` /
        ``uncertain`` / ``failed``. A done key never resends; an
        in-flight/uncertain key never resends either (ambiguity
        parks, reconciliation is owed); a definitive failure
        releases the key so a corrected retry may proceed.
        """
        key = self._dedupe_key(lane, ctx, command, text)
        if key is not None:
            claim = self._dedupe.claim(key)
            if claim == "done":
                return "deduped", "already delivered (dedupe key)"
            if claim in ("in_flight", "uncertain"):
                return "uncertain", (
                    f"a previous {lane} delivery is {claim}; "
                    "not resending blind")
        try:
            verdict = sender(ctx, text, key or "")
        except Exception as exc:  # noqa: BLE001 - classified below
            if getattr(exc, "delivery_unknown", True):
                if key is not None:
                    self._dedupe.park_uncertain(
                        key, RouteResult(ok=False, uncertain=True,
                                         error=type(exc).__name__))
                return "uncertain", (
                    f"{lane} sender raised {type(exc).__name__}; "
                    "delivery unknown, parked uncertain")
            if key is not None:
                self._dedupe.release(key)
            return "failed", f"{lane} sender refused definitively"
        ok, unknown, message_id = self._sender_verdict(verdict)
        if ok:
            if key is not None:
                self._dedupe.complete(
                    key, RouteResult(ok=True, message_id=message_id))
            return "delivered", f"{lane} delivery landed"
        if unknown:
            if key is not None:
                self._dedupe.park_uncertain(
                    key, RouteResult(ok=False, uncertain=True,
                                     message_id=message_id))
            return "uncertain", (
                f"{lane} delivery unknown; parked uncertain, "
                "not resent")
        if key is not None:
            self._dedupe.release(key)
        return "failed", f"{lane} delivery failed definitively"

    @staticmethod
    def _sender_verdict(verdict: Any) -> tuple[bool, bool, str]:
        """Normalize a sender return: (ok, delivery_unknown, id)."""
        if verdict is True:
            return True, False, ""
        if verdict is False or verdict is None:
            return False, False, ""
        if isinstance(verdict, str):
            return bool(verdict), False, verdict
        ok = bool(getattr(verdict, "ok", False))
        unknown = bool(getattr(verdict, "delivery_unknown", False)
                       or getattr(verdict, "uncertain", False))
        return ok, unknown and not ok, str(
            getattr(verdict, "message_id", "") or "")

    def _apply_remedies(self, outcome: DispatchOutcome, body: str,
                        ctx: DispatchContext) -> DispatchOutcome:
        """Apply the cell's degraded remedy to a command outcome.

        Order: numbered picks (declared actions on a button-less /
        overflow surface) -> private lane (personal reply leaves
        the room, pointer stays) -> spoken summary + host card
        (voice). Chunking of the final room text happens in
        :meth:`_deliver_room`. A remedy with no sender wired is
        named in ``detail`` with ``remedy_applied=False`` and the
        full reply is preserved — never describe-and-drop.
        """
        kind = outcome.command
        text = outcome.text
        if not kind or not text or outcome.stood_down:
            return outcome
        cell = cell_for(kind, ctx.surface)
        remedy = remedy_kind(cell) if cell is not None \
            and cell.verdict is not Verdict.WORKS else ""
        changes: dict[str, Any] = {}
        if remedy:
            changes["remedy_kind"] = remedy
        reply: Any = outcome.reply

        # Numbered picks: declared actions where buttons cannot
        # (or cannot all) render. WhatsApp renders first-3 +
        # overflow, so >3 actions get numbers for every entry.
        actions = _action_pairs(
            getattr(reply, "actions", None)
            or (reply.get("actions") if isinstance(reply, Mapping)
                else None) or ())
        surface = surface_by_id(ctx.surface)
        overflow = ctx.surface in ("whatsapp-group", "whatsapp-dm") \
            and len(actions) > 3
        # Only actions this caller may actually run get numbers:
        # a pick card must never become a grant bypass (wave 22 —
        # a stranger's numbered pick executed a personal command
        # because arming and completion both skipped the check).
        actions = [(label, cmd) for label, cmd in actions
                   if self._may_run(
                       self._slash_word(cmd.strip())
                       if cmd.strip().startswith("/") else kind,
                       ctx)]
        if actions and (not surface.has("buttons") or overflow) \
                and not outcome.pending_armed:
            armed = self.pending.arm(
                ctx, command=kind, actions=actions, prompt=text)
            if armed:
                text = f"{text}\n{render_numbered_picks(actions)}"
                reply = text
                changes.update(
                    remedy_kind="numbered_picks",
                    remedy_applied=True, pending_armed=True)
                remedy = "numbered_picks"

        # Private lane: an authorized personal reply must not land
        # in the room. Deliver it privately (deduped, tenant-
        # scoped); the room sees only the pointer — or an honest
        # failure line, never the personal text, never silence.
        if remedy == "private_lane_pointer" \
                and _control.command_scope(kind) == "personal" \
                and kind not in _control.ROOM_REPLY_COMMANDS \
                and self._may_run(kind, ctx):
            if self._private_sender is None:
                changes["detail"] = (
                    (outcome.detail + "; ") if outcome.detail else ""
                ) + ("private sender not wired: caller must route "
                     "this reply private, not into the room")
                if ctx.surface == "voice":
                    # Speak only the pointer; the full personal
                    # text stays in reply for the caller to route
                    # private — never card it to the host chat,
                    # which may be a group room (wave 22).
                    changes["spoken_text"] = \
                        private_lane_pointer(kind)
                    changes["card_text"] = text
                return self._with(outcome, reply=reply, **changes)
            state, detail = self._send_deduped(
                self._private_sender, "private", ctx, kind, text)
            if state in ("delivered", "deduped"):
                changes.update(
                    remedy_applied=True, private_delivered=True,
                    deduped=state == "deduped", detail=detail)
                if ctx.surface == "voice":
                    changes["spoken_text"] = \
                        private_lane_pointer(kind)
                    changes["card_text"] = text
                return self._with(
                    outcome, reply=private_lane_pointer(kind),
                    **changes)
            if state == "uncertain":
                changes.update(remedy_applied=True, detail=detail)
                return self._with(outcome, reply=(
                    f"/{kind} answered, but I couldn't confirm "
                    "the private delivery — check your DM / "
                    "self-chat; I didn't resend it or post it "
                    "here."), **changes)
            changes.update(detail=detail)
            return self._with(outcome, reply=(
                f"/{kind} answered, but the private lane refused "
                "the delivery, so nothing was posted here. "
                f"Run /{kind} in your DM / self-chat to see it."),
                **changes)

        # Spoken summary + host card: speak the head, land the
        # full card in the host chat first. Without a landed card
        # the full reply stays the reply (text fallback) — the
        # short form never silently drops the rest.
        if ctx.surface == "voice":
            short = spoken_short_form(text)
            changes["spoken_text"] = short
            changes["card_text"] = text
            if remedy == "spoken_summary_plus_card" \
                    and short != text:
                if self._card_sender is None:
                    changes["detail"] = (
                        (outcome.detail + "; ")
                        if outcome.detail else ""
                    ) + ("card sender not wired: full reply kept "
                         "as text fallback")
                    return self._with(outcome, reply=reply, **changes)
                state, detail = self._send_deduped(
                    self._card_sender, "card", ctx, kind, text)
                if state in ("delivered", "deduped"):
                    spoken = spoken_short_form(text, card_sent=True)
                    changes.update(
                        remedy_applied=True, card_delivered=True,
                        deduped=state == "deduped",
                        spoken_text=spoken, detail=detail)
                    return self._with(outcome, reply=spoken,
                                      **changes)
                changes["detail"] = detail
                changes["spoken_text"] = (
                    f"{short} I couldn't send the full card to "
                    "the chat, so the full text follows here.")
                return self._with(outcome, reply=reply, **changes)
            changes["spoken_text"] = text
            return self._with(outcome, reply=reply, **changes)

        if changes:
            return self._with(outcome, reply=reply, **changes)
        return outcome

    @staticmethod
    def _carries_room_payload(reply: Any) -> bool:
        """True when the reply carries more than text — buttons /
        declared actions / a live session / media / mentions.
        Plain room text cannot carry any of it, so flattening such
        a reply into a room send silently strips the surface the
        handler authored (wave 23: WhatsApp /menu lost its session
        frame and buttons this way)."""
        for name in ("buttons", "actions", "session", "media",
                     "mentions"):
            value = reply.get(name) if isinstance(reply, Mapping) \
                else getattr(reply, name, None)
            if value:
                return True
        return False

    def _deliver_room(self, outcome: DispatchOutcome, body: str,
                      ctx: DispatchContext) -> DispatchOutcome:
        """Chunk the final room text; send it if a room sender is
        wired (exactly-once per part, in order, stop at a hole).

        Without a room sender the caller sends ``outcome.reply``
        (or ``outcome.parts`` on a capped surface) — the runtime
        funnel's shape, where the caller owns buttons, progress
        replacement, the answer claim, and gateway chunking.
        With one, a fully landed reply comes back empty +
        ``delivered_room``. The reply text is never lost: a
        definitive failure before anything landed, and any
        actionable reply, return the full original reply for the
        caller to deliver; only a partial/uncertain delivery
        (where re-returning the text would double-send) swaps in
        the held-parts notice, parts retained for a dedupe-safe
        retry.
        """
        text = outcome.text
        if not outcome.command or not text or outcome.stood_down:
            return outcome
        parts = chunk_reply(text, ctx.surface)
        changes: dict[str, Any] = {"parts": parts}
        if len(parts) > 1 and not outcome.remedy_kind:
            changes["remedy_kind"] = "lossless_chunking"
        if self._room_sender is None:
            if len(parts) > 1:
                changes["detail"] = (
                    (outcome.detail + "; ") if outcome.detail else ""
                ) + (f"reply chunked losslessly into {len(parts)} "
                     "parts under the surface cap; caller sends "
                     "outcome.parts in order")
            return self._with(outcome, **changes)
        if ctx.surface == "voice" and outcome.card_delivered:
            # The spoken reply + landed host card are the delivery;
            # re-sending the short form as room text would duplicate.
            return self._with(outcome, **changes)
        if self._carries_room_payload(outcome.reply):
            changes["detail"] = (
                (outcome.detail + "; ") if outcome.detail else ""
            ) + ("actionable reply preserved for caller delivery: "
                 "buttons/session/media cannot ride plain room "
                 "text, so the room sender was not used")
            return self._with(outcome, **changes)
        total = len(parts)
        landed = 0
        for index, part in enumerate(parts, 1):
            state, detail = self._send_deduped(
                self._room_sender, f"room{index}/{total}", ctx,
                outcome.command, part)
            if state in ("delivered", "deduped"):
                landed += 1
                if state == "deduped":
                    changes["deduped"] = True
                continue
            if state == "failed" and landed == 0:
                # Nothing landed and the refusal is definitive:
                # hand the full original reply back. Replacing it
                # with a failure notice loses the answer on every
                # non-delivering gateway (wave 22: 28 replies).
                changes.update(
                    detail=detail + "; nothing landed, full reply "
                    "returned to the caller for delivery",
                    remedy_applied=outcome.remedy_applied)
                return self._with(outcome, **changes)
            changes.update(
                parts=parts[index - 1:], detail=detail,
                remedy_applied=outcome.remedy_applied)
            return self._with(outcome, reply=(
                f"part {index}/{total} of the /{outcome.command} "
                "reply couldn't be delivered"
                + (" — it may have landed, so I stopped rather "
                   "than duplicate it" if state == "uncertain"
                   else "")
                + "; the rest is held, not dropped. Retrying "
                "this delivery resumes after the landed parts."),
                **changes)
        changes.update(delivered_room=True, acked=True)
        if len(parts) > 1:
            changes["remedy_applied"] = True
            changes.setdefault("remedy_kind", "lossless_chunking")
        return self._with(outcome, reply="", **changes)

    # -- helpers ---------------------------------------------------------

    def _call_handler(self, body: str, ctx: DispatchContext
                      ) -> tuple[Any, str | None]:
        try:
            return self._handler(body, ctx), None
        except Exception as exc:  # noqa: BLE001 - guard converts it
            return None, type(exc).__name__

    def _silent_fallback(self, ctx: DispatchContext, kind: str,
                         reason: str) -> DispatchOutcome:
        self._journal(ctx, kind, reason)
        return DispatchOutcome(
            reply=guard_reply(kind, ctx.surface, ""),
            command=kind, surface=ctx.surface, was_silent=True,
            detail=reason)

    def _may_run(self, command: str, ctx: DispatchContext) -> bool:
        if self._can_run is not None:
            try:
                return bool(self._can_run(command, ctx))
            except Exception:  # noqa: BLE001 - fail closed on arming
                return False
        scope = _control.command_scope(command)
        if scope == "personal":
            return ctx.is_owner
        if scope in ("group_admin", "group_decision"):
            return ctx.is_owner or ctx.is_group_admin
        return True

    def _delivered(self, ctx: DispatchContext) -> int:
        if self._delivered_probe is None:
            return 0
        try:
            return int(self._delivered_probe(ctx) or 0)
        except Exception:  # noqa: BLE001 - probe never eats a reply
            return 0

    def _probe_state(
            self, ctx: DispatchContext) -> tuple[int, bool, bool]:
        """Side-delivery probe snapshot BEFORE a dispatch."""
        return (self._delivered(ctx),
                self._probe(self._media_probe, ctx),
                self._probe(self._ack_probe, ctx))

    def _side_acked(self, ctx: DispatchContext,
                    before: tuple[int, bool, bool]) -> bool:
        """True when this dispatch was acked on the side: the
        delivered counter ADVANCED during it (a stale cumulative
        count is not this command's ack, wave 22), or the
        caller attests media/ack for this dispatch (a level
        attestation closing over the parsed reply kind)."""
        delivered, media, ack = self._probe_state(ctx)
        return delivered > before[0] or media or ack

    @staticmethod
    def _probe(probe: Callable[[DispatchContext], bool] | None,
               ctx: DispatchContext) -> bool:
        if probe is None:
            return False
        try:
            return bool(probe(ctx))
        except Exception:  # noqa: BLE001
            return False

    def _journal(self, ctx: DispatchContext, command: str,
                 reason: str) -> None:
        if self._on_silence is None:
            return
        try:
            self._on_silence(ctx, command, reason)
        except Exception:  # noqa: BLE001 - journaling never eats reply
            pass

    @staticmethod
    def _slash_word(stripped: str) -> str:
        word = stripped[1:].split(None, 1)[0] if len(stripped) > 1 \
            else ""
        return word.partition("@")[0].lower() or "help"

    @staticmethod
    def _with(outcome: DispatchOutcome, **changes: Any
              ) -> DispatchOutcome:
        values = {name: getattr(outcome, name)
                  for name in outcome.__dataclass_fields__}
        values.update(changes)
        return DispatchOutcome(**values)


ParityDispatcher.__call__ = ParityDispatcher.handle  # type: ignore[method-assign]
