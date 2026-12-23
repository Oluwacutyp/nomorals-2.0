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

from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable, Mapping

from . import control as _control
from .platform_limits import for_platform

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
    if scope == "personal" and surface.audience == "public":
        return cell(
            Verdict.DEGRADED,
            "owner identity runs it here, but the reply is routed "
            "private (ephemeral/DM) and the menu hides it; a "
            "stranger gets an honest denial",
            "keep the private-reply route + pointer line healthy; "
            "never answer personal data in the room, never silence")
    if scope == "personal" and sid == "whatsapp-dm":
        return cell(
            Verdict.DEGRADED,
            "owner commands typed in a contact DM dispatch via the "
            "owner-command carve-out, but the answer must not land "
            "in front of the contact",
            "route the reply to the self-chat/private lane with a "
            "pointer; strangers' personal commands get an honest "
            "denial in place")
    if scope == "personal" and surface.chat_kind == "mixed":
        return cell(
            Verdict.DEGRADED,
            "works in the owner DM; from a group on this surface "
            "the personal reply is routed private and identity "
            "proof is the host account's, not the room's",
            "private-lane delivery with pointer fallback; owner "
            "identity mapping on this surface must stay proven, "
            "strangers get an honest denial")
    if scope == "personal" and surface.chat_kind == "group":
        return cell(
            Verdict.DEGRADED,
            "personal reply leaves the room (private lane); the "
            "room sees at most a pointer",
            "private-lane delivery with pointer fallback; if the "
            "private route is down, say so in the room")

    # Interactive shapes on button-less / chunked surfaces.
    interactive = bool(tags & {"catalog", "game", "confirmable"})
    if interactive and not surface.has("buttons"):
        return cell(
            Verdict.DEGRADED,
            "no native buttons on this surface; actions ride as "
            "numbered/action lines",
            "numbered picks must execute the same commands a tap "
            "would (button_picks discipline)")
    if "catalog" in tags and surface.max_text <= 2000:
        return cell(
            Verdict.DEGRADED,
            f"catalog reply chunks at this surface's "
            f"{surface.max_text}-char cap",
            "lossless chunking or reader route; never truncation")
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
    return str(getattr(reply, "text", "") or "").strip()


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
