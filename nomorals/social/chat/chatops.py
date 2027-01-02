"""Chat & privacy command set — pure helpers (FEI gap wave F).

The transport-free half of Devon's chat & privacy commands:
the kind set itself, the disappearing-timer vocabulary, the
tagall chunking law, the poll-results and group-status
formatters, and the mass-tag test.  Everything here is a pure
function of its inputs so the command layer
(``agents/partner/runtime_chatops.py``) and its tests exercise
the shapes without a bridge, a client, or a network.

The platform truth these helpers encode:

* disappearing timers speak WhatsApp's preset vocabulary
  (off / 24h / 7d / 90d) plus raw seconds — Telegram's TTL and
  the Go bridge accept any duration, so one parser serves
  every surface and each adapter refuses what it cannot do;
* a poll's results are whatever the message itself carries
  (Telegram's poll media, re-read by the personal adapter) —
  the formatter prints only counted votes, never estimates;
* a group's "status" is composed ONLY from data a surface
  enumerated (member/admin lists, counts, group info) and
  every line is labeled with where it came from, because no
  platform offers a group-stats endpoint to any of Devon's
  surfaces (the Bot API least of all);
* tagall is capped and chunked: a giant group gets the cap
  NAMED in the reply, never a silent partial tag and never
  an unbounded mention storm.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from ...core.limits import register_cap

__all__ = [
    "CHATOPS_COMMANDS",
    "TAG_CHUNK_SIZE",
    "TAG_CAP",
    "MASS_TAG_MIN_MENTIONS",
    "parse_disappear_duration",
    "parse_fade_args",
    "plain_fade_tail",
    "plain_door_tail", "status_mention_jids",
    "plain_getpp_tail",
    "FadeScheduler",
    "FADE_MAX_SECONDS",
    "parse_fakequote_args",
    "PEACEPORT_COMMANDS", "PEACEPORT_ALIASES",
    "NATIVEFORM_TEMPLATES", "parse_nativeform_args",
    "parse_webview_args", "parse_btnicon_args",
    "parse_bizpills_args", "parse_adminbadge_args",
    "parse_statusreactpost_args", "parse_voalbum_args",
    "plain_peaceport_tail",
    "chunk_mentions",
    "is_mass_tag",
    "format_poll_results",
    "PRIVACY_CATEGORIES",
    "PRIVACY_VALUE_WORDS",
    "privacy_pair_error",
    "format_privacy_settings",
    "TG_PRIVACY_CATEGORIES",
    "tg_privacy_pair_error",
    "format_tg_privacy_settings",
    "parse_makepoll_args",
    "parse_sendloc_args",
    "parse_sendcontact_args",
    "parse_schedule_args",
    "format_schedule_instant",
    "parse_invoice_args",
    "invoice_payload_for",
    "format_search_results",
    "parse_statusaud_args",
    "format_status_audience",
    "format_status_viewers",
    "visible_labels",
    "visible_products",
    "format_labels",
    "format_catalog",
    "compose_group_status",
    "kind_for_chat_key",
]

#: The wave's kinds — one set, spelled once here; the runtime
#: dispatch, the registry tables and the tests all read it.
CHATOPS_COMMANDS = frozenset({
    "archive", "unarchive", "mutechat", "unmutechat",
    "readchat", "unreadchat", "star", "unstar",
    "forward",
    "unsend", "edit", "editmsg", "antiedit", "poststatus",
    "gstatus",
    "sendonce", "sendnote",
    "chanstory", "channeltexts", "convtexts", "convtxt",
    "block", "unblock", "anticall", "disappear", "fade",
    "autoread", "autotyping", "alwaysonline",
    "autoviewstatus", "autodl", "autoreact",
    "pmblocker", "autobio", "autovv",
    "setprefix", "echo", "statusmention",
    "statusreact", "banchecker", "gcstatus", "statusinfo",
    "pollres", "tagall", "hidetag", "antitag",
    "viewonce", "vv",
    "joinlink", "newgroup", "newchannel", "leave",
    "myprofile", "privacy", "makepoll", "vcf", "addcontact",
    "sendloc", "sendcontact", "find", "findall", "searchall",
    "statusaud", "statusviewers",
    "sendlater", "deletechat", "clearhistory",
    "botprofile", "invoice",
    "labels", "catalog", "broadcast", "wpay", "fakequote",
    # Peaceport surface: the Peace-xmd bridge shapes get owner
    # doors (slash + plain words) instead of living as adapter
    # methods nobody can reach — buried capability is absent.
    "nativeform", "webview", "btnicon", "bizpills",
    "adminbadge", "statusreactpost", "voalbum",
})

#: The peaceport kinds, spelled once; the runtime handler,
#: the registry tables and the tests all read this tuple.
PEACEPORT_COMMANDS = (
    "nativeform", "webview", "btnicon", "bizpills",
    "adminbadge", "statusreactpost", "voalbum",
)

#: Peace-xmd muscle-memory spellings -> the Devon kind. Hidden
#: doors (control.LEGACY_COMMAND_ALIASES): no catalog entry, no
#: census count, the resolved kind's owner-only scope applies.
PEACEPORT_ALIASES = {
    "waform": "nativeform",
    "inapp": "webview",
    "buttonicon": "btnicon",
    "pills": "bizpills",
    "badge": "adminbadge",
    "reactpost": "statusreactpost",
    "album": "voalbum",
}

#: Tagall pacing law: one message carries at most this many
#: mentions, and one command tags at most this many members —
#: the reply names the cap when a group is bigger.
#: Registered cap (slice 23); 0 = unlimited (tag everyone).
TAG_CHUNK_SIZE = 50
TAG_CAP = register_cap(
    "NM_SOCIAL_CHATOPS_TAG_CAP", 100, area="social",
    what="most members one tagall command tags (0 = unlimited)",
)

#: A message mentioning at least this many people counts as a
#: mass tag for the antitag sensor.
MASS_TAG_MIN_MENTIONS = 5

#: WhatsApp's disappearing-message presets, in seconds (the
#: only durations WhatsApp itself offers; 0 = off).
_DISAPPEAR_PRESETS = {
    "off": 0,
    "0": 0,
    "24h": 24 * 3600,
    "1d": 24 * 3600,
    "7d": 7 * 24 * 3600,
    "90d": 90 * 24 * 3600,
}


def parse_disappear_duration(raw: str) -> int | None:
    """Seconds for one /disappear argument, or None when the
    argument is not a duration this command speaks.

    Accepts the preset vocabulary (off, 24h, 7d, 90d) and a
    bare number of seconds ("3600").  Anything else is None —
    the caller answers with the vocabulary, never a guess.
    """
    text = str(raw or "").strip().lower()
    if not text:
        return None
    if text in _DISAPPEAR_PRESETS:
        return _DISAPPEAR_PRESETS[text]
    if text.isdigit():
        return int(text)
    return None


#: Longest fade timer one command arms.  WhatsApp delete-for-
#: everyone dies around 60 hours after sending, so the default
#: sits inside that window on every route; 0 = unlimited (the
#: route's own refusal then answers honestly at fire time).
FADE_MAX_SECONDS = register_cap(
    "NM_SOCIAL_FADE_MAX_SECONDS", 48 * 3600, area="social",
    what="longest per-message fade timer in seconds "
         "(0 = unlimited)",
)


def parse_fade_args(tail: str) -> dict[str, Any]:
    """Parse one /fade tail: ``<seconds> [text]``.

    The seconds lead (the FEI grammar the owner fed in:
    ``fade 30 the words``); the rest is the message text, or
    the caption when media rides/replies.  Bare seconds only
    — a fade is a short fuse, not a calendar — and the cap
    refuses in words before anything is sent, never a silent
    clamp the owner did not ask for.
    """
    parts = str(tail or "").strip().split(None, 1)
    if not parts:
        return {"ok": False, "error": (
            "usage: fade <seconds> <text> — or reply to media "
            "with fade <seconds> [caption]. The message lands "
            "in this chat, then deletes itself.")}
    raw = parts[0].strip().lower().rstrip("s")
    if not raw.isdigit() or int(raw) <= 0:
        return {"ok": False, "error": (
            f"\u201c{parts[0]}\u201d isn't a fade fuse — lead "
            f"with whole seconds, like: fade 30 the words")}
    seconds = int(raw)
    if FADE_MAX_SECONDS > 0 and seconds > FADE_MAX_SECONDS:
        return {"ok": False, "error": (
            f"{seconds}s is past the fade ceiling "
            f"({FADE_MAX_SECONDS}s — inside WhatsApp's "
            f"delete-for-everyone window on every route). "
            f"Nothing was sent.")}
    return {"ok": True, "seconds": seconds,
            "text": parts[1].strip() if len(parts) > 1 else ""}


def plain_fade_tail(text: str) -> str | None:
    """The /fade tail a plain-words message claims, or None.

    Exact grammar only: ``fade <whole seconds> ...`` or the
    dot form ``.fade <seconds> ...`` — ordinary chat that
    merely starts with the word fade ("fade into the
    background") never claims.  Payload case is preserved;
    authority (owner-only) is the caller's gate.
    """
    raw = str(text or "").strip()
    low = raw.lower()
    if low.startswith(".fade "):
        raw = raw[1:]
    elif not low.startswith("fade "):
        return None
    parts = raw.split(None, 2)
    if len(parts) < 2 or not parts[1].rstrip("sS").isdigit():
        return None
    return raw.split(None, 1)[1]

def plain_getpp_tail(text: str) -> str | None:
    """The /getpp tail a plain-words message claims, or None.

    Exact grammar only: ``getpp`` / ``.getpp`` alone (reply,
    mention, or self) or with ONE target token — me/group, an
    @handle, a numeric id, a +number, or a WhatsApp JID.
    Ordinary chat that merely starts with the word ("getpp
    please send mine") never claims: its second word is not a
    target shape.  Payload case is preserved; authority
    (public, like /lookup) is the caller's gate.
    """
    raw = str(text or "").strip()
    low = raw.lower()
    if low.startswith(".getpp"):
        raw = raw[1:]
        low = low[1:]
    if low == "getpp":
        return ""
    if not low.startswith("getpp "):
        return None
    parts = raw.split()
    if len(parts) != 2:
        return None
    token = parts[1].strip()
    bare = token.lstrip("@+")
    if token.lower() in ("me", "myself", "self", "mine",
                         "group", "chat", "room"):
        return token
    if "@" in token and token.rsplit("@", 1)[-1] in (
            "s.whatsapp.net", "g.us", "lid"):
        return token
    if bare.replace("-", "").isdigit() and len(
            bare.replace("-", "")) >= 5:
        return token
    if token.startswith("@") and bare.replace(
            "_", "").isalnum() and len(bare) >= 3:
        return token
    return None


#: Plain-word peer doors claimed at intake (owner-only):
#: exact first word, plain or dot form, payload case kept.
PLAIN_DOOR_KINDS = ("setprefix", "echo", "statusmention")


def plain_door_tail(text: str) -> tuple[str, str] | None:
    """(kind, tail) a plain peer-door message claims, or None.

    Exact grammar only: ``setprefix`` [one char|reset],
    ``echo <words>``, ``statusmention @<digits> ...`` (dot
    forms too). setprefix/statusmention payloads have a
    shape to check, so chat merely starting with those
    words never claims; plain ``echo words`` is the peer
    muscle itself and the owner gate is the caller's.
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    body = raw[1:] if raw.startswith(".") else raw
    parts = body.split(None, 1)
    kind = parts[0].lower()
    if kind not in PLAIN_DOOR_KINDS:
        return None
    tail = parts[1].strip() if len(parts) > 1 else ""
    if kind == "setprefix":
        if tail and not (len(tail) == 1 or tail.lower()
                         in ("reset", "off", "none")):
            return None
    elif kind == "statusmention":
        if not status_mention_jids(tail):
            return None
    elif kind == "echo" and not tail:
        return None
    return kind, tail


def status_mention_jids(tail: str) -> list[str]:
    """WhatsApp JIDs for the @<digits> mentions in a tail.

    7-15 digits (E.164 shape), de-duplicated in order; a
    bare @name is not a number and never guesses a JID."""
    import re as _re
    out: list[str] = []
    for digits in _re.findall(r"@(\d{7,15})\b", str(tail or "")):
        jid = f"{digits}@s.whatsapp.net"
        if jid not in out:
            out.append(jid)
    return out


class FadeScheduler:
    """Exactly-once per-message fade timers (parity gap 1).

    One entry per sent message, keyed by the caller
    (platform:chat:message).  The fuse is armed at send with
    a fallback deadline (send + seconds); the first genuine
    read/open signal for that message re-anchors the deadline
    to read + seconds — later signals never move it again,
    and a signal after firing is a no-op.  Firing pops the
    entry BEFORE the delete verb runs, so a timer tick, a
    manual tick and a redelivered signal can never delete
    twice; a delete that raises is reported to the caller's
    ``on_error`` and never retried into a storm.

    ``timer_factory(delay, fn)`` returns a handle with
    ``start()``/``cancel()`` (threading.Timer by default);
    tests inject a fake clock and drive :meth:`tick`.
    """

    def __init__(self, timer_factory: Any = None) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {}
        self._timer_factory = timer_factory or (
            lambda delay, fn: threading.Timer(delay, fn))

    def arm(self, key: str, *, seconds: float, now: float,
            fire: Any, on_error: Any = None) -> bool:
        """Arm one fade.  False when the key is already armed
        (a redelivered command never double-schedules)."""
        key = str(key or "")
        if not key or seconds <= 0:
            return False
        with self._lock:
            if key in self._entries:
                return False
            entry = {"seconds": float(seconds),
                     "due": float(now) + float(seconds),
                     "read_anchored": False,
                     "fire": fire, "on_error": on_error,
                     "timer": None}
            self._entries[key] = entry
            self._start_locked(key, entry, float(now))
        return True

    def _start_locked(self, key: str, entry: dict,
                      now: float) -> None:
        old = entry.get("timer")
        if old is not None:
            try:
                old.cancel()
            except Exception:  # noqa: BLE001 - best effort
                pass
        delay = max(0.0, entry["due"] - float(now))
        timer = self._timer_factory(
            delay, lambda k=key: self.tick(time.time(),
                                           only=k))
        entry["timer"] = timer
        try:
            timer.daemon = True
        except Exception:  # noqa: BLE001 - fake handles
            pass
        timer.start()

    def note_read(self, key: str, *, now: float) -> bool:
        """First read/open signal re-anchors the fuse to
        now + seconds.  True only for that first signal."""
        with self._lock:
            entry = self._entries.get(str(key or ""))
            if entry is None or entry["read_anchored"]:
                return False
            entry["read_anchored"] = True
            entry["due"] = float(now) + entry["seconds"]
            self._start_locked(str(key), entry, float(now))
        return True

    def cancel(self, key: str) -> bool:
        with self._lock:
            entry = self._entries.pop(str(key or ""), None)
        if entry is None:
            return False
        timer = entry.get("timer")
        if timer is not None:
            try:
                timer.cancel()
            except Exception:  # noqa: BLE001
                pass
        return True

    def pending(self) -> list[str]:
        with self._lock:
            return sorted(self._entries)

    def tick(self, now: float, *, only: str = "") -> list[str]:
        """Fire every due entry (or one named key when its
        timer rang), each exactly once.  Returns fired keys."""
        fired: list[str] = []
        with self._lock:
            keys = [only] if only else list(self._entries)
            due = []
            for key in keys:
                entry = self._entries.get(key)
                if entry is not None \
                        and entry["due"] <= float(now):
                    due.append((key, self._entries.pop(key)))
        for key, entry in due:
            timer = entry.get("timer")
            if timer is not None:
                try:
                    timer.cancel()
                except Exception:  # noqa: BLE001
                    pass
            fired.append(key)
            try:
                entry["fire"]()
            except Exception as exc:  # noqa: BLE001
                if entry.get("on_error") is not None:
                    try:
                        entry["on_error"](exc)
                    except Exception:  # noqa: BLE001
                        pass
        return fired
#: A fabricated quote body / reply body cap — WhatsApp renders
#: far more, but a quote is a line someone "said", not an essay;
#: over-cap is refused in words, never truncated into a quote
#: the owner did not write.
FAKEQUOTE_MAX_CHARS = 1000


def parse_fakequote_args(raw: str) -> tuple[str, str] | None:
    """``<quoted words> | <reply words>`` -> (quoted, reply).

    The FIRST ``|`` separates: the quoted words are what the
    fabricated quote shows, the reply is the message body sent
    under it. Either side empty (or over the cap) is None —
    the caller answers with usage, never a half-quote.
    """
    text = str(raw or "").strip()
    if "|" not in text:
        return None
    quoted, _, reply = text.partition("|")
    quoted, reply = quoted.strip(), reply.strip()
    if not quoted or not reply:
        return None
    if len(quoted) > FAKEQUOTE_MAX_CHARS or \
            len(reply) > FAKEQUOTE_MAX_CHARS:
        return None
    return quoted, reply


# ── peaceport doors (Peace-xmd shapes, owner surface) ───────
# Pure parsers for the seven bridge verbs. Every parser returns
# a dict with ok/error so the handler answers usage in words —
# never a bare "Usage:" and never a guessed shape. Bounds mirror
# the adapter/bridge validators (form 1..5 fields, 2..6 options;
# icon buttons 1..3; album 2..10) so a bad shape refuses here
# before any traffic.

#: Ready-made native forms (Peace .nativeform templates).
NATIVEFORM_TEMPLATES: dict[str, dict[str, Any]] = {
    "feedback": {"title": "Feedback", "fields": [
        {"label": "Rating", "options": ["Great", "Good", "Bad"]},
        {"label": "What should improve?"}]},
    "order": {"title": "Order", "fields": [
        {"label": "Item"},
        {"label": "Quantity", "options": ["1", "2", "3", "4+"]},
        {"label": "Delivery note"}]},
    "apply": {"title": "Apply", "fields": [
        {"label": "Name"}, {"label": "Role"},
        {"label": "Why you?"}]},
}


def parse_nativeform_args(raw: str) -> dict[str, Any]:
    """``feedback|order|apply`` or ``Title | field | field: a/b``.

    A field with ``: opt/opt`` is a choice step (2..6 options);
    a bare field is a text step. 1..5 fields."""
    text = str(raw or "").strip()
    if text.lower() in NATIVEFORM_TEMPLATES:
        tpl = NATIVEFORM_TEMPLATES[text.lower()]
        return {"ok": True, "title": tpl["title"],
                "fields": [dict(f) for f in tpl["fields"]]}
    parts = [p.strip() for p in text.split("|")]
    if len(parts) < 2 or not parts[0]:
        return {"ok": False, "error": (
            "usage: /nativeform feedback (or order/apply) — or "
            "build one: /nativeform Title | Your name | "
            "Size: S/M/L. Answers come back here.")}
    title, raw_fields = parts[0][:60], parts[1:]
    if not 1 <= len(raw_fields) <= 5:
        return {"ok": False, "error": (
            "a native form takes 1..5 fields — "
            f"you named {len(raw_fields)}; nothing was sent.")}
    fields: list[dict[str, Any]] = []
    for raw_field in raw_fields:
        label, sep, opts = raw_field.partition(":")
        label = label.strip()[:60]
        if not label:
            return {"ok": False, "error": (
                "every form field needs a label — "
                "/nativeform Title | Name | Size: S/M/L")}
        if sep:
            options = [o.strip()[:40] for o in opts.split("/")
                       if o.strip()]
            if not 2 <= len(options) <= 6:
                return {"ok": False, "error": (
                    f"field “{label}” needs 2..6 options "
                    "separated by / — like Size: S/M/L")}
            fields.append({"label": label, "options": options})
        else:
            fields.append({"label": label})
    return {"ok": True, "title": title, "fields": fields}


def parse_webview_args(raw: str) -> dict[str, Any]:
    """``https://… [button label]`` — https only, like the wire."""
    parts = str(raw or "").strip().split(None, 1)
    if not parts or not parts[0].lower().startswith("https://"):
        return {"ok": False, "error": (
            "usage: /webview https://example.com [Open site] — "
            "the link opens inside WhatsApp; https only.")}
    return {"ok": True, "url": parts[0],
            "label": (parts[1].strip()[:40]
                      if len(parts) > 1 else "")}


def parse_btnicon_args(raw: str) -> dict[str, Any]:
    """``body | Label[:ICON] | …`` — 1..3 native-icon buttons.

    Icons: REVIEW/DEFAULT/PROMOTION/DOCUMENT (default DEFAULT).
    The tap id is the label slug — meaning-labelled, never a
    raw command name on the button."""
    parts = [p.strip() for p in str(raw or "").split("|")]
    if len(parts) < 2 or not parts[0]:
        return {"ok": False, "error": (
            "usage: /btnicon Pick one | Rate us:REVIEW | "
            "Offer:PROMOTION — 1..3 buttons, icons "
            "REVIEW/DEFAULT/PROMOTION/DOCUMENT.")}
    if len(parts) - 1 > 3:
        return {"ok": False, "error": (
            "icon buttons take at most 3 buttons — "
            "nothing was sent.")}
    buttons = []
    for raw_btn in parts[1:]:
        label, sep, icon = raw_btn.rpartition(":")
        if sep and icon.strip().upper() in (
                "REVIEW", "DEFAULT", "PROMOTION", "DOCUMENT"):
            label, icon = label.strip(), icon.strip().upper()
        else:
            label, icon = raw_btn, "DEFAULT"
        if not label:
            return {"ok": False, "error": (
                "every icon button needs a label — "
                "/btnicon Pick one | Rate us:REVIEW")}
        slug = "".join(c if c.isalnum() else "_"
                       for c in label.lower()).strip("_")
        buttons.append({"label": label[:40],
                        "id": slug or "tap", "icon": icon})
    return {"ok": True, "body": parts[0][:500],
            "buttons": buttons}


def parse_bizpills_args(raw: str) -> dict[str, Any]:
    """``[+number] [display name]`` — bare uses the DM partner.

    The number is never echoed back by the handler; here it is
    only shape-checked (7..15 digits, no trunk zero)."""
    parts = str(raw or "").strip().split(None, 1)
    number, name = "", ""
    if parts:
        digits = "".join(c for c in parts[0] if c.isdigit())
        if digits and len(digits) >= 7 and \
                all(c.isdigit() or c in "+()-" for c in parts[0]):
            if digits[0] == "0" or len(digits) > 15:
                return {"ok": False, "error": (
                    "that number isn't in international shape — "
                    "/bizpills +234… [Name], or bare /bizpills "
                    "in the DM to card this chat's person.")}
            number = digits
            name = parts[1].strip() if len(parts) > 1 else ""
        else:
            name = str(raw or "").strip()
    return {"ok": True, "number": number,
            "name": name[:64] or "Devon"}


def parse_adminbadge_args(raw: str) -> dict[str, Any]:
    """``on [label] | off | clear`` — group member label+badge."""
    parts = str(raw or "").strip().split(None, 1)
    head = parts[0].lower() if parts else ""
    if head == "clear":
        return {"ok": True, "on": False, "label": ""}
    if head not in ("on", "off"):
        return {"ok": False, "error": (
            "usage: /adminbadge on [label] · /adminbadge off · "
            "/adminbadge clear — your member label + admin "
            "badge in this group.")}
    label = parts[1].strip()[:30] if len(parts) > 1 else None
    return {"ok": True, "on": head == "on", "label": label}


def parse_statusreactpost_args(raw: str) -> dict[str, Any]:
    """``<emoji> @<number>… [caption]`` — explicit audience.

    The reaction sticker rides a photo/video (caption or reply);
    the audience is named with @numbers, never guessed — the
    status_send law. Returns audience JIDs + caption."""
    tokens = str(raw or "").strip().split()
    if not tokens:
        return {"ok": False, "error": (
            "usage: send a photo/video with caption "
            "/statusreactpost 🔥 @234… — viewers tap the "
            "sticker and the reaction comes back to you. "
            "Name the audience with @numbers.")}
    emoji, rest = tokens[0], tokens[1:]
    if any(c.isalnum() and ord(c) < 128 for c in emoji):
        return {"ok": False, "error": (
            "lead with the reaction emoji — "
            "/statusreactpost 🔥 @234… [caption]")}
    audience, caption_words = [], []
    for tok in rest:
        digits = tok[1:] if tok.startswith("@") else ""
        if digits.isdigit() and 7 <= len(digits) <= 15:
            audience.append(f"{digits}@s.whatsapp.net")
        else:
            caption_words.append(tok)
    if not audience:
        return {"ok": False, "error": (
            "name the audience — /statusreactpost 🔥 @234… "
            "— a status reaction post never guesses who "
            "sees it; nothing was posted.")}
    return {"ok": True, "emoji": emoji, "audience": audience,
            "caption": " ".join(caption_words)[:500]}


_ALBUM_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_ALBUM_VIDEO_EXTS = (".mp4", ".mov", ".gif")


def parse_voalbum_args(raw: str) -> dict[str, Any]:
    """``path path …`` local media paths, or bare (attached media).

    Kind is read from the extension; 2..10 items. Bare means
    the handler takes the command message's own media."""
    paths = str(raw or "").strip().split()
    if not paths:
        return {"ok": True, "items": []}
    if not 2 <= len(paths) <= 10:
        return {"ok": False, "error": (
            "a view-once album takes 2..10 items — attach "
            "2..10 photos/videos with /voalbum as caption, "
            "or name local paths: /voalbum a.jpg b.mp4")}
    items = []
    for path in paths:
        low = path.lower()
        if low.endswith(_ALBUM_IMAGE_EXTS):
            kind = "image"
        elif low.endswith(_ALBUM_VIDEO_EXTS):
            kind = "video"
        else:
            return {"ok": False, "error": (
                f"“{path}” isn't an image/video path — album "
                "items are jpg/png/webp/mp4/mov/gif.")}
        items.append({"path": path, "kind": kind})
    return {"ok": True, "items": items}


def plain_peaceport_tail(text: str) -> tuple[str, str] | None:
    """(kind, tail) a plain-words peaceport message claims.

    Exact grammar only (Peace muscle memory, dot forms too):
    the first word is a peaceport kind/alias AND the tail has
    that door's shape — ordinary chat starting with "album" or
    "badge" never claims. Authority is the caller's gate."""
    raw = str(text or "").strip()
    if not raw:
        return None
    body = raw[1:] if raw.startswith(".") else raw
    parts = body.split(None, 1)
    word = parts[0].lower()
    kind = PEACEPORT_ALIASES.get(word, word)
    if kind not in PEACEPORT_COMMANDS:
        return None
    tail = parts[1].strip() if len(parts) > 1 else ""
    if kind == "nativeform" and not (
            tail.lower() in NATIVEFORM_TEMPLATES or "|" in tail):
        return None
    if kind == "webview" and not tail.lower().startswith(
            "https://"):
        return None
    if kind == "btnicon" and "|" not in tail:
        return None
    if kind == "adminbadge" and (
            not tail or tail.split(None, 1)[0].lower()
            not in ("on", "off", "clear")):
        return None
    if kind == "statusreactpost" and not (
            tail and parse_statusreactpost_args(tail)["ok"]):
        return None
    if kind == "voalbum" and tail and not \
            parse_voalbum_args(tail)["ok"]:
        return None
    if kind == "bizpills" and tail and not (
            parse_bizpills_args(tail)["ok"]
            and parse_bizpills_args(tail)["number"]):
        # Plain form claims bare or with a number only — a
        # name tail is slash grammar, so chat like "pills are
        # bitter" never claims.
        return None
    return kind, tail


def chunk_mentions(members: list[Any], *,
                   size: int = TAG_CHUNK_SIZE,
                   cap: int = TAG_CAP
                   ) -> tuple[list[list[Any]], int, bool]:
    """Split a member list into sendable mention chunks.

    Returns (chunks, tagged_count, capped): at most ``cap``
    members are tagged, in chunks of at most ``size``; when
    the group is bigger than the cap, ``capped`` is True and
    the caller names the cap in its reply.
    """
    members = list(members or [])
    if cap <= 0:
        capped = False
        chosen = members
    else:
        capped = len(members) > cap
        chosen = members[:cap]
    chunks = [chosen[i:i + size]
              for i in range(0, len(chosen), size)]
    return chunks, len(chosen), capped


def is_mass_tag(mention_count: int, *,
                threshold: int = MASS_TAG_MIN_MENTIONS) -> bool:
    """True when a message's mention payload is a mass tag."""
    try:
        return int(mention_count) >= int(threshold)
    except (TypeError, ValueError):
        return False


def format_poll_results(verdict: dict[str, Any]) -> str:
    """Render one poll-results verdict (the personal Telegram
    adapter's channel_poll_results shape) as plain lines.

    Only counted votes print: an option whose voter count the
    platform did not expose shows "not exposed", never a
    fabricated zero; the total prints only when present.
    """
    options = list(verdict.get("options") or [])
    lines: list[str] = []
    question = str(verdict.get("question") or "").strip()
    if question:
        lines.append(f"Poll: {question}")
    total = verdict.get("total_voters")
    for row in options:
        text = str(row.get("text") or "option")
        voters = row.get("voters")
        if voters is None:
            lines.append(f"• {text} — votes not exposed")
            continue
        voters = int(voters)
        share = ""
        if total:
            share = f" ({round(100.0 * voters / float(total))}%)"
        mark = " ✓" if row.get("correct") else ""
        lines.append(f"• {text} — {voters} vote"
                     f"{'' if voters == 1 else 's'}{share}{mark}")
    if total is not None:
        lines.append(f"Total: {int(total)} voter"
                     f"{'' if int(total) == 1 else 's'}")
    if not options:
        lines.append("The poll carries no options to read.")
    return "\n".join(lines)


# -- own identity + polls (parity G3, census bundles #5/#6) --

#: The WhatsApp privacy vocabulary, shared by the adapter,
#: both bridges and the /privacy command so the category and
#: value a command accepts are exactly the ones the protocol
#: documents (whatsmeow types/user.go).  Keys are the
#: owner-facing category names; the lists are the values that
#: category takes.  A pair outside this table refuses in words
#: BEFORE any traffic — the server silently ignoring a bad
#: value would be a fake success.
PRIVACY_CATEGORIES: dict[str, tuple[str, ...]] = {
    "groupadd": ("all", "contacts", "contact_blacklist", "none"),
    "lastseen": ("all", "contacts", "contact_blacklist", "none"),
    "status": ("all", "contacts", "contact_blacklist", "none"),
    "profile": ("all", "contacts", "contact_blacklist", "none"),
    "readreceipts": ("all", "none"),
    "online": ("all", "match_last_seen"),
    "calladd": ("all", "known"),
    "messages": ("all", "contacts"),
    "defense": ("on_standard", "off"),
    "stickers": ("contacts", "contact_allowlist", "none"),
}

#: Plain-words labels for the privacy values, so a /privacy
#: read answers in language instead of protocol tokens.
PRIVACY_VALUE_WORDS: dict[str, str] = {
    "all": "everyone",
    "contacts": "my contacts",
    "contact_blacklist": "my contacts except…",
    "contact_allowlist": "only some contacts",
    "none": "nobody",
    "match_last_seen": "same as last seen",
    "known": "people I know",
    "on_standard": "on (standard)",
    "off": "off",
}


def privacy_pair_error(category: str, value: str) -> str:
    """'' when (category, value) is a settable privacy pair,
    else the refusal in words — naming the category's real
    values so the owner's next try is informed, not a guess."""
    category = str(category or "").strip().lower()
    value = str(value or "").strip().lower()
    if category not in PRIVACY_CATEGORIES:
        return ("privacy categories are: " +
                ", ".join(sorted(PRIVACY_CATEGORIES)))
    values = PRIVACY_CATEGORIES[category]
    if value not in values:
        return f"{category} can be: " + ", ".join(values)
    return ""


def format_privacy_settings(settings: Any,
                            *, header: str = "") -> str:
    """The /privacy read: one line per category the bridge
    could actually read, in plain words.  A category missing
    from the map was NOT read — it is listed as not readable
    rather than dressed up with a value nobody fetched."""
    settings = settings if isinstance(settings, dict) else {}
    lines = [header or "🔒 Your WhatsApp privacy:"]
    for category in sorted(PRIVACY_CATEGORIES):
        value = settings.get(category)
        if value in (None, ""):
            lines.append(f"• {category}: couldn't read")
        else:
            word = PRIVACY_VALUE_WORDS.get(str(value),
                                           str(value))
            lines.append(f"• {category}: {word} ({value})")
    lines.append("Change one: /privacy lastseen contacts")
    return "\n".join(lines)


# -- own identity on Telegram (parity G5, census bundle #8) --

#: The Telegram privacy vocabulary for /privacy on the
#: personal (userbot) surface: the same command grammar as
#: WhatsApp's table above, over Telegram's own privacy keys.
#: Category names overlap WhatsApp's wherever the MEANING is
#: the same (lastseen = status timestamp, profile = who sees
#: the profile photo, groupadd = who can add the account to
#: chats); the rest are Telegram's own keys in plain names.
#: Values are the shared plain-words set (all / contacts /
#: none — everyone / my contacts / nobody): those are the
#: three rule shapes a bare word can honestly name on
#: Telegram (InputPrivacyValueAllowAll / AllowContacts /
#: DisallowAll).  Finer Telegram rules (specific people,
#: close friends, premium, chat-member lists) READ BACK as
#: named labels — see the Telegram adapter's rule mapping —
#: never squeezed into a word they are not.
TG_PRIVACY_CATEGORIES: dict[str, tuple[str, ...]] = {
    "lastseen": ("all", "contacts", "none"),
    "profile": ("all", "contacts", "none"),
    "about": ("all", "contacts", "none"),
    "phone": ("all", "contacts", "none"),
    "groupadd": ("all", "contacts", "none"),
    "calls": ("all", "contacts", "none"),
    "p2p": ("all", "contacts", "none"),
    "forwards": ("all", "contacts", "none"),
    "voice": ("all", "contacts", "none"),
    "birthday": ("all", "contacts", "none"),
}


def tg_privacy_pair_error(category: str, value: str) -> str:
    """'' when (category, value) is a settable Telegram
    privacy pair, else the refusal in words — the Telegram
    twin of privacy_pair_error, over TG_PRIVACY_CATEGORIES."""
    category = str(category or "").strip().lower()
    value = str(value or "").strip().lower()
    if category not in TG_PRIVACY_CATEGORIES:
        return ("Telegram privacy categories are: " +
                ", ".join(sorted(TG_PRIVACY_CATEGORIES)))
    values = TG_PRIVACY_CATEGORIES[category]
    if value not in values:
        return f"{category} can be: " + ", ".join(values)
    return ""


def format_tg_privacy_settings(settings: Any,
                               *, header: str = "") -> str:
    """The /privacy read on Telegram: one line per category
    the surface could actually read.  A value in the shared
    vocabulary prints as plain words with the token beside
    it; a value that is a named label (a Telegram rule shape
    with no shared word — close friends, specific people…)
    prints as the label itself, so it is NAMED, never dressed
    as a vocabulary value it is not.  A category missing from
    the map was NOT read — listed as not readable, the
    WhatsApp read's same honesty."""
    settings = settings if isinstance(settings, dict) else {}
    lines = [header or "🔒 Your Telegram privacy:"]
    for category in sorted(TG_PRIVACY_CATEGORIES):
        value = settings.get(category)
        if value in (None, ""):
            lines.append(f"• {category}: couldn't read")
        elif str(value) in PRIVACY_VALUE_WORDS:
            word = PRIVACY_VALUE_WORDS[str(value)]
            lines.append(f"• {category}: {word} ({value})")
        else:
            lines.append(f"• {category}: {value}")
    lines.append("Change one: /privacy lastseen contacts")
    return "\n".join(lines)


def parse_makepoll_args(tail: str) -> dict[str, Any]:
    """Parse /makepoll's tail: ``[multi |] Question | Opt | Opt
    [| …]`` — pipe-separated.  A leading ``multi`` segment makes
    the poll multi-choice.  Shape problems (a missing question,
    fewer than two options) come back as ``error`` in words;
    the platform's own count/length caps are the adapter's
    refusal, so one grammar lives in each layer."""
    parts = [p.strip() for p in str(tail or "").split("|")]
    parts = [p for p in parts if p != ""]
    multiple = False
    if parts and parts[0].lower() == "multi":
        multiple = True
        parts = parts[1:]
    if not parts:
        return {"ok": False, "error": (
            "usage: /makepoll Question | Option | Option — "
            "start with 'multi |' to allow several choices")}
    question, options = parts[0], parts[1:]
    if len(options) < 2:
        return {"ok": False, "error": (
            "a poll needs a question and at least two options: "
            "/makepoll Question | Option | Option")}
    return {"ok": True, "question": question,
            "options": options, "multiple": multiple}


def parse_sendloc_args(tail: str) -> dict[str, Any]:
    """Parse /sendloc's tail: ``<lat>, <lng> [| Place name |
    Address]`` — the coordinates comma- or space-separated,
    then an optional place name and address as pipe segments
    (a named place rides the platform's venue form; bare
    coordinates drop a plain pin).  Shape problems come back
    as ``error`` in words; the coordinate range rule itself
    is base.location_shape_error's, shared with the adapters
    and mirrored in the bridges."""
    from .base import location_shape_error

    parts = [p.strip() for p in str(tail or "").split("|")]
    head = parts[0] if parts else ""
    words = head.replace(",", " ").split()
    if len(words) != 2:
        return {"ok": False, "error": (
            "usage: /sendloc latitude, longitude — e.g. "
            "/sendloc 6.5244, 3.3792 — add '| Place name | "
            "Address' to name the pin")}
    try:
        latitude = float(words[0])
        longitude = float(words[1])
    except ValueError:
        return {"ok": False, "error": (
            "usage: /sendloc latitude, longitude — e.g. "
            "/sendloc 6.5244, 3.3792 — add '| Place name | "
            "Address' to name the pin")}
    problem = location_shape_error(latitude, longitude)
    if problem:
        return {"ok": False, "error": problem}
    name = parts[1] if len(parts) > 1 else ""
    address = parts[2] if len(parts) > 2 else ""
    return {"ok": True, "latitude": latitude,
            "longitude": longitude, "name": name,
            "address": address}


def parse_sendcontact_args(tail: str) -> dict[str, Any]:
    """Parse /sendcontact's tail: ``Name | +number`` — the
    /addcontact grammar, for the card form: the name before
    the pipe, the number after it.  Shape problems come back
    as ``error`` in words (base.contact_shape_error is the
    shared rule)."""
    from .base import contact_shape_error

    name_part, sep, phone_part = str(tail or "").partition("|")
    name = name_part.strip()
    phone = phone_part.strip()
    if not sep or not name or not phone:
        return {"ok": False, "error": (
            "usage: /sendcontact Name | +number — e.g. "
            "/sendcontact Ada Lovelace | +2348000000000")}
    problem = contact_shape_error(phone, name)
    if problem:
        return {"ok": False, "error": problem}
    return {"ok": True, "name": name, "phone": phone}


# -- scheduled sends + chat deletion (parity bundle #14) --

_SCHEDULE_SCALES = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_schedule_args(tail: str, now: float) -> dict[str, Any]:
    """Parse /sendlater's tail: ``<when> <words…>`` — the
    pure half of the scheduled-send grammar.  (The kind is
    sendlater, not schedule: /schedule is the cron surface,
    the makepoll-vs-/poll precedent.)

    Two when-forms, one vocabulary: a RELATIVE offset
    (``+45s``, ``+30m``, ``+2h``, ``+1d`` — the codebase's
    duration token with a leading plus) or an ABSOLUTE UTC
    instant (``2026-11-10 14:30`` — every surface here
    speaks UTC, and the reply restates the parsed instant
    so nothing lands at a silent guess).  Returns
    ``{ok, at, text}`` with ``at`` an epoch float, or
    ``{ok: False, error}`` — a misshapen when and a past
    instant both refuse in words here, before any traffic.

    The words may come back EMPTY: /sendlater can ride
    attached or replied-to media, whose caption is
    optional — whether an empty text is a usage error is
    the handler's call, not the parser's."""
    import calendar
    import re

    usage = ("usage: /sendlater +2h the words to send — "
             "or an absolute UTC time: /sendlater "
             "2026-11-10 14:30 the words to send")
    text = str(tail or "").strip()
    if not text:
        return {"ok": False, "error": usage}
    head, _, rest = text.partition(" ")
    rest = rest.strip()
    match = re.fullmatch(r"\+(\d+)([smhd])", head.lower())
    if match:
        at = float(now) + int(match.group(1)) * \
            _SCHEDULE_SCALES[match.group(2)]
    else:
        # an absolute instant is TWO tokens: the date,
        # then the clock — everything after is the message
        clock, _, remainder = rest.partition(" ")
        stamp = f"{head} {clock}".strip()
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                parsed = time.strptime(stamp, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return {"ok": False, "error": (
                f"“{head}” isn't a when I speak — {usage}")}
        at = float(calendar.timegm(parsed))
        rest = remainder.strip()
    if at <= float(now):
        return {"ok": False, "error": (
            "that time is already past — a scheduled "
            "message needs a future when")}
    return {"ok": True, "at": at, "text": rest}


def format_schedule_instant(at: float) -> str:
    """One scheduled instant the way the surfaces speak
    instants: ``2026-11-10 14:30 UTC`` (gmtime — the
    codebase's one clock face for owner-visible times)."""
    return time.strftime("%Y-%m-%d %H:%M UTC",
                         time.gmtime(float(at)))
def parse_invoice_args(tail: str) -> dict[str, Any]:
    """Parse /invoice's tail: ``Title | Description |
    Stars`` — what is sold, what the buyer gets, and the
    price as a whole number of Telegram Stars (parity
    bundle #18).  Shape problems come back as ``error`` in
    words; the field bounds themselves are
    base.invoice_shape_error's, shared with the adapter so
    the command and the verb refuse identically."""
    from .base import invoice_shape_error

    usage = ("usage: /invoice Title | Description | Stars "
             "— e.g. /invoice Signal pack | One month of "
             "premium signals | 50 (add 'link' first for a "
             "shareable invoice link instead)")
    parts = [p.strip() for p in str(tail or "").split("|")]
    if len(parts) != 3 or not all(parts):
        return {"ok": False, "error": usage}
    title, description, amount_raw = parts
    try:
        amount = int(amount_raw)
    except ValueError:
        return {"ok": False, "error": (
            f"“{amount_raw}” isn't a whole number of Stars — "
            f"the price is a count of ⭐, e.g. 50")}
    problem = invoice_shape_error(title, description, amount)
    if problem:
        return {"ok": False, "error": problem}
    return {"ok": True, "title": title,
            "description": description, "amount": amount}


def invoice_payload_for(title: str) -> str:
    """The invoice payload slug for a title — the opaque
    string Telegram hands back in the pre-checkout query
    and the successful_payment receipt, tying the payment
    to what was sold.  Derived from the title only (never
    from buyer data): lowercased, non-alphanumerics folded
    to dashes, capped well under the Bot API's 128-byte
    payload ceiling."""
    slug = "".join(
        ch if ch.isalnum() else "-"
        for ch in str(title or "").lower())
    slug = "-".join(p for p in slug.split("-") if p)[:48]
    return f"devon:{slug}" if slug else "devon-invoice"


# -- message search (parity bundle #11, census "search depth") --

def _search_snippet(text: str, query: str,
                    width: int = 140) -> str:
    """One hit's text, flattened to a line and windowed
    around the match when it is long — a search list is a
    finding surface: the window shows WHY the message
    matched, and the conversation it names is where the
    full text lives."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= width:
        return flat
    idx = flat.lower().find(str(query or "").lower())
    if idx < 0:
        return flat[:width].rstrip() + "…"
    start = max(0, idx - 40)
    end = min(len(flat), start + width)
    start = max(0, end - width)
    out = flat[start:end].strip()
    if start > 0:
        out = "…" + out
    if end < len(flat):
        out += "…"
    return out


#: The platform label a search hit prints under
#: ``show_platform`` — the two personal surfaces only; a hit
#: from any other platform prints no label, never a raw key.
_SEARCH_PLATFORMS = {"whatsapp": "WhatsApp",
                     "telegram": "Telegram"}


def format_search_results(verdict: Any, *, scope: str = "",
                          show_chat: bool = False,
                          show_platform: bool = False) -> str:
    """Render one search verdict (the adapters' shared
    search shape) as plain lines for the owner.

    Only what the surface actually found prints: the
    header states the match count — the TOTAL when the
    page was capped, so "20 shown of 57" never reads as
    "20 exist" — and the closing line names the coverage,
    what was actually searched, because each surface's
    reach differs (a bridge's session memory is not an
    archive).  A hit prints its date, its sender ("you"
    for the owner's own messages) and a snippet around
    the match; with ``show_chat`` it also names its
    conversation; with ``show_platform`` it also names
    the platform the hit lives on (the /searchall shape —
    /find and /findall never pass it, so their rendering
    is unchanged).  Message ids and chat ids never print —
    this is a reading surface, not a debug dump."""
    verdict = verdict if isinstance(verdict, dict) else {}
    if not verdict.get("ok"):
        return ("the search didn't run — "
                + str(verdict.get("error")
                      or "the surface refused"))
    messages = list(verdict.get("messages") or [])
    total = verdict.get("total")
    if not isinstance(total, int) or total < len(messages):
        total = len(messages)
    query = str(verdict.get("query") or "")
    if not messages:
        head = f"no messages match “{query}”"
        if scope:
            head += f" in {scope}"
        lines = [head + "."]
    else:
        head = (f"{total} message"
                f"{'' if total == 1 else 's'} match "
                f"“{query}”")
        if scope:
            head += f" in {scope}"
        if total > len(messages):
            head += (f" — showing the {len(messages)} "
                     f"most recent")
        lines = [head + ":"]
        for msg in messages:
            lines.append(_search_hit_line(
                msg, query, show_chat=show_chat,
                show_platform=show_platform))
    coverage = str(verdict.get("coverage") or "")
    if coverage:
        lines.append(f"(searched {coverage})")
    return "\n".join(lines)


def _search_hit_line(msg: Any, query: str, *,
                     show_chat: bool = False,
                     show_platform: bool = False) -> str:
    when = ""
    ts = getattr(msg, "ts", None)
    if ts:
        try:
            when = time.strftime(
                "%Y-%m-%d %H:%M",
                time.localtime(float(ts)))
        except (TypeError, ValueError, OverflowError,
                OSError):
            when = ""
    who = ("you" if not getattr(msg, "incoming", True)
           else str(getattr(msg, "sender", "") or "")
           or "someone")
    parts = []
    if show_platform:
        chat = getattr(msg, "chat", None)
        platform = str(getattr(chat, "platform", "") or "")
        label = _SEARCH_PLATFORMS.get(platform, "")
        if label:
            parts.append(label)
    if show_chat:
        chat = getattr(msg, "chat", None)
        title = str(getattr(chat, "title", "") or "")
        if title:
            parts.append(title)
    if when:
        parts.append(when)
    parts.append(who)
    snippet = _search_snippet(
        str(getattr(msg, "text", "") or ""), query)
    return "• " + " · ".join(parts) + f" — {snippet}"


# -- status depth (parity bundle #13, census "WhatsApp
#    status depth") --

def parse_statusaud_args(tail: str) -> dict[str, Any]:
    """Parse /statusaud's tail: empty shows the current
    audience; ``contacts`` sets everyone; ``except`` /
    ``only`` set the list mode with the people after the
    mode word, comma-separated — names or phone numbers,
    resolved to person JIDs by the caller (a name is a
    directory lookup, not a parse).  Shape problems come
    back as ``error`` in words."""
    text = str(tail or "").strip()
    if not text:
        return {"ok": True, "action": "show"}
    head, _, rest = text.partition(" ")
    mode = head.strip().lower()
    if mode not in ("contacts", "except", "only"):
        return {"ok": False, "error": (
            "usage: /statusaud shows the audience · "
            "/statusaud contacts · /statusaud except "
            "Name, +234… · /statusaud only Name, +234…")}
    people = [p.strip() for p in rest.split(",")
              if p.strip()]
    if mode == "contacts" and people:
        return {"ok": False, "error": (
            "the contacts audience takes no list — "
            "it is everyone")}
    if mode != "contacts" and not people:
        return {"ok": False, "error": (
            "an " + mode + " audience needs at least "
            "one person — name them after the word, "
            "comma-separated")}
    return {"ok": True, "action": "set", "mode": mode,
            "people": people}


def _audience_person_label(jid: str,
                           names: dict[str, str]) -> str:
    """One audience/viewer JID as the owner should read
    it: the contact's name when known, else their phone
    number.  A raw LID never prints — an unresolvable LID
    is worded, not dumped."""
    name = str(names.get(jid) or "").strip()
    if name:
        return name
    if jid.endswith("@s.whatsapp.net"):
        return "+" + jid.split("@", 1)[0]
    return "a contact whose name isn't known"


def format_status_audience(verdict: Any, *,
                           names: dict[str, str] | None = None
                           ) -> str:
    """Render one status-audience verdict (the adapters'
    shared shape) as plain lines: the mode in words, then
    the people by name or number.  When the surface could
    not hand back the list itself (``list_known`` False),
    the reply says exactly that instead of printing an
    empty list as if nobody were on it."""
    verdict = verdict if isinstance(verdict, dict) else {}
    if not verdict.get("ok"):
        return ("the status audience didn't answer — "
                + str(verdict.get("error")
                      or "the surface refused"))
    names = names or {}
    mode = str(verdict.get("mode") or "")
    entries = [str(j) for j in (verdict.get("list") or [])]
    labels = [_audience_person_label(j, names)
              for j in entries]
    written = "set: " if verdict.get("written") else ""
    if mode == "contacts":
        return (written + "your WhatsApp status audience "
                "is all your contacts.")
    if not verdict.get("list_known", True):
        return (written + "your WhatsApp status audience "
                "is " + ("everyone except a list"
                         if mode == "except"
                         else "a chosen list only")
                + " — the list itself isn't readable on "
                "this surface, so I won't guess the names.")
    if mode == "except":
        head = ("your WhatsApp status goes to all your "
                "contacts except:")
    elif mode == "only":
        head = "your WhatsApp status is shared only with:"
    else:
        return ("the status audience came back in a form "
                "I don't know: " + (mode or "empty"))
    lines = [written + head]
    lines += ["• " + label for label in labels]
    return "\n".join(lines)


def format_status_viewers(verdict: Any, *,
                          names: dict[str, str] | None = None
                          ) -> str:
    """Render one status-viewers verdict as plain lines:
    the count, each viewer by name or number with the
    time they were first seen, and the coverage line —
    the count is views the bridge has SEEN, so zero seen
    reads "no views seen yet", never "nobody viewed".
    No message id prints."""
    verdict = verdict if isinstance(verdict, dict) else {}
    if not verdict.get("ok"):
        return ("the status viewers didn't answer — "
                + str(verdict.get("error")
                      or "the surface refused"))
    names = names or {}
    viewers = [v for v in (verdict.get("viewers") or [])
               if isinstance(v, dict)]
    coverage = str(verdict.get("coverage") or "")
    if not viewers:
        lines = ["no views seen on your status yet."]
    else:
        head = (f"{len(viewers)} "
                f"{'person has' if len(viewers) == 1 else 'people have'}"
                " viewed your status:")
        lines = [head]
        for row in viewers:
            label = _audience_person_label(
                str(row.get("jid") or ""), names)
            when = ""
            ts = row.get("ts")
            if ts:
                try:
                    when = time.strftime(
                        "%Y-%m-%d %H:%M",
                        time.localtime(float(ts) / 1000.0))
                except (TypeError, ValueError,
                        OverflowError, OSError):
                    when = ""
            lines.append("• " + label
                         + (f" · {when}" if when else ""))
    if coverage:
        lines.append(f"(counting {coverage})")
    return "\n".join(lines)


def visible_labels(verdict: Any) -> list[dict[str, Any]]:
    """The label definitions a /labels listing shows, in
    listing order (parity bundle #17): tombstones — the
    deleted definitions the sync still carries — drop out,
    and the rest sort by name (id as tiebreak), so the
    number the owner reads off the list resolves against
    this same order in the command handlers.  The ids
    themselves never print; the ordinal is the handle."""
    verdict = verdict if isinstance(verdict, dict) else {}
    rows = [r for r in (verdict.get("labels") or [])
            if isinstance(r, dict) and not r.get("deleted")]
    rows.sort(key=lambda r: (
        str(r.get("name") or "").lower(),
        str(r.get("id") or "")))
    return rows


def visible_products(verdict: Any) -> list[dict[str, Any]]:
    """The products a /catalog listing shows, in the
    order the catalog itself returned them (parity bundle
    #17) — the ordinal the owner reads off the list is
    the position here, and the product ids never print."""
    verdict = verdict if isinstance(verdict, dict) else {}
    return [r for r in (verdict.get("products") or [])
            if isinstance(r, dict)]


def format_labels(verdict: Any) -> str:
    """Render one labels verdict (the WhatsApp adapter's
    get_labels shape) as plain lines for the owner.

    Numbered, because the number is the handle every
    /labels write takes; a row carries its color and how
    many chats wear it.  An account with no labels says
    so, with the reason labels may be absent at all.  The
    closing line names the coverage — what the read
    actually reached — because the sync is the read and a
    result that hides its reach overstates itself."""
    verdict = verdict if isinstance(verdict, dict) else {}
    if not verdict.get("ok"):
        return ("the labels didn't load — "
                + str(verdict.get("error")
                      or "the surface refused"))
    rows = visible_labels(verdict)
    chat_labels = verdict.get("chat_labels") or {}
    msg_labels = verdict.get("message_labels") or []
    if not rows:
        lines = ["no labels on this account — labels are "
                 "a WhatsApp Business feature, so a "
                 "consumer account has none to show; on a "
                 "Business account they live here."]
    else:
        lines = ["🏷 Your WhatsApp labels:"]
        for i, row in enumerate(rows, 1):
            bits = [str(row.get("name") or "(unnamed)")]
            if row.get("color") is not None:
                bits.append(f"color {row.get('color')}")
            if row.get("predefined_id") is not None:
                bits.append("one of WhatsApp's own")
            lid = str(row.get("id") or "")
            worn = sum(1 for lst in chat_labels.values()
                       if isinstance(lst, list)
                       and lid in lst)
            if worn:
                bits.append(
                    f"{worn} chat"
                    f"{'' if worn == 1 else 's'} labeled")
            lines.append(f"{i}. " + " · ".join(bits))
        if msg_labels:
            lines.append(
                f"({len(msg_labels)} message"
                f"{'' if len(msg_labels) == 1 else 's'} "
                "carrying a label)")
    coverage = str(verdict.get("coverage") or "")
    if coverage:
        lines.append(f"(read {coverage})")
    return "\n".join(lines)


def _price_text(value: Any) -> str:
    """One catalog price as it should print: the number
    the catalog carries, whole numbers whole (a price of
    5000 is "5000", not "5000.0"), fractions untouched."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value or "")
    if num == int(num):
        return str(int(num))
    return str(num)


def format_catalog(verdict: Any, *, own: bool = True) -> str:
    """Render one catalog verdict (the WhatsApp adapter's
    get_catalog shape) as plain lines for the owner.

    Numbered like /labels — the number is the handle the
    writes take, and product ids never print.  A page
    that was cut by the catalog's own cursor says so
    rather than reading as the whole catalog; a
    collections read that failed is named, never papered
    over with an empty list."""
    verdict = verdict if isinstance(verdict, dict) else {}
    if not verdict.get("ok"):
        return ("the catalog didn't load — "
                + str(verdict.get("error")
                      or "the surface refused"))
    products = visible_products(verdict)
    whose = "Your catalog" if own else "Their catalog"
    if not products:
        lines = [f"{whose} is empty — no products on it. "
                 "A catalog is a WhatsApp Business surface; "
                 "products added land here."]
    else:
        lines = [f"🛍 {whose}:"]
        for i, p in enumerate(products, 1):
            bits = [str(p.get("name") or "(unnamed)")]
            price = _price_text(p.get("price"))
            currency = str(p.get("currency") or "")
            if price:
                bits.append(f"{currency} {price}".strip())
            if p.get("hidden"):
                bits.append("hidden")
            lines.append(f"{i}. " + " · ".join(bits))
            desc = str(p.get("description") or "").strip()
            if desc:
                lines.append(f"   {desc[:100]}")
        if verdict.get("next_cursor"):
            lines.append(
                f"(showing the first {len(products)} — "
                "the catalog has more beyond this page)")
    collections = verdict.get("collections") or []
    if collections:
        named = ", ".join(
            f"{c.get('name') or '(unnamed)'} "
            f"({len(c.get('product_ids') or [])})"
            for c in collections if isinstance(c, dict))
        if named:
            lines.append(f"Collections: {named}")
    if verdict.get("collections_error"):
        lines.append(
            "(the collections read failed: "
            f"{verdict.get('collections_error')})")
    return "\n".join(lines)


def compose_group_status(*, title: str, platform: str,
                         kind: str,
                         member_count: int | None,
                         admins: list[str],
                         extra: list[tuple[str, str]],
                         source: str) -> str:
    """Compose /gcstatus output from ENUMERATED data only.

    ``member_count`` is None when no surface counted the
    group — the line then says "not counted on this surface"
    rather than inventing a number.  ``source`` names the
    surface the data came from and always prints: these
    numbers are a composition from member/admin data, not a
    platform stats endpoint (none exists on any surface).
    """
    lines = [f"{title or 'This group'} — {platform} {kind}"]
    if member_count is None:
        lines.append("Members: not counted on this surface")
    else:
        lines.append(f"Members: {int(member_count)}")
    if admins:
        shown = ", ".join(admins[:10])
        more = (f" (+{len(admins) - 10} more)"
                if len(admins) > 10 else "")
        lines.append(f"Admins ({len(admins)}): {shown}{more}")
    else:
        lines.append("Admins: not enumerated on this surface")
    for label, value in extra:
        if value:
            lines.append(f"{label}: {value}")
    lines.append(f"(composed from {source} — no platform "
                 "offers a group-stats endpoint)")
    return "\n".join(lines)


def kind_for_chat_key(chat_key: str) -> str:
    """ChatRef kind for one resolved chat key's id part.

    WhatsApp: ``@g.us`` is a group, ``@newsletter`` a channel,
    anything else a DM.  Telegram: ``-100…`` ids are
    supergroups/channels (reported "group" — the chat ops
    treat them alike), other negatives are basic groups,
    positives are DMs.
    """
    key = str(chat_key or "")
    platform, _, chat_id = key.partition(":")
    if platform == "whatsapp":
        if chat_id.endswith("@g.us"):
            return "group"
        if chat_id.endswith("@newsletter"):
            return "channel"
        return "dm"
    if platform.startswith("telegram"):
        if chat_id.startswith("-"):
            return "group"
        return "dm"
    return "dm"
