"""The media expression organ (DESIGN §21 + §22): how Devon
EXPRESSES herself — emoji-led buttons everywhere, GIF/sticker
moments, her own library, reactions, and the full emoji space.

The owner's signal (2026-11-03 12:11, watching live moderation
in his own group): "Good, but the inline button emojis and gifs
still missing."  The mechanics all worked; the expression layer
was the visible gap.  This organ is that layer, in one place:

- **Buttons** (§27's map, completed): one per-action emoji
  vocabulary (:data:`BUTTON_EMOJI`) that every surface's buttons
  are labelled through — notices, console, games, economy — with
  per-group overrides riding the presentation settings, in the
  same spirit as the theme system.  No surface hand-rolls its
  own button emoji after this.
- **Moments**: welcome / quest completion / jackpot / season
  podium / duel wins / estate milestones / a ban landing get a
  GIF or sticker from her library — and since the owner's
  2026-11-11 correction, the typed moderation commands ride
  the same theatre: mute, kick and warn carry moments too
  (the old "warnings stay dry" line was expression-pass text,
  never an owner order — §21 orders her expressive on every
  surface, and §31's only dry note is commiseration on bans).
  Selection is by mood/tag with no immediate repeats per room
  and a per-room cooldown, so she reads as a member of the
  room, not a printer attached to it.
- **The library**: stolen + made + provider-fetched media,
  indexed by tag/mood with provenance, persisted beside the
  group store with the S3 atomic + quarantine pattern.  On
  Telegram the first upload's file_id is cached per item and
  re-sent by id afterwards — no re-uploads.
- **Providers**: GIF search APIs (Tenor / Giphy, key-configured)
  are SEED sources behind a health breaker mirroring
  ``agency/sourcehealth`` semantics (stand down after 3 straight
  failures, disable after 6) — the open-sources law: the list
  grows via settings, dead sources shed, the local library is
  the always-available floor.  No key and an empty library means
  the moment ships text-only: expression NEVER blocks and never
  fakes the underlying action.
- **Reactions** (§22): a per-platform capability truth table +
  the moment vocabulary for placing them; the adapters carry
  the actual verbs.
- **The full emoji space**: a table built from the Unicode
  standard itself (every named codepoint in the emoji blocks,
  skin-tone variants, flags, keycaps, composed ZWJ sequences) —
  coverage defined by Unicode, never by a phone's font — with
  name/keyword search behind /emoji.
- **Her own custom emoji set**: a named registry (unicode
  fallback + per-platform refs + sticker art), managed through
  /customemoji.

Everything here is transport-free: the runtime injects the
send callable, exactly like the group surface.  A moment that
cannot send is a journaled non-event at the call site, never a
claimed send.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from ...core.limits import register_cap
from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger("nomorals.social.expression")

__all__ = [
    "BUTTON_EMOJI", "button_label", "buttons_from_spec",
    "EXPRESSION_COMMANDS",
    "EXPRESSION_DEFAULTS",
    "EmojiEntry", "emoji_table", "search_emoji", "emoji_info",
    "confident_emoji_match", "describe_sequence", "lone_emoji_char",
    "emoji_prompt_for", "EmojiCreateUnavailable",
    "create_emoji_sticker",
    "CustomEmojiRegistry",
    "ExpressionLibrary",
    "CaptureError", "capture_library_sticker",
    "AUTO_COLLECT_ROOM_CAP", "auto_collected_from",
    "ProviderHealth", "TenorProvider", "GiphyProvider",
    "CataasSearchProvider", "RegisteredSearchProvider",
    "default_providers", "download_to_library",
    "WaifuPicsProvider", "NekosBestProvider",
    "REACTION_GIFS", "REACTION_GIF_COMMANDS",
    "MEDIA_DELIVERED_KINDS", "reaction_caption",
    "MOMENT_TAGS", "ADMIN_MOMENTS", "DRY_MOMENTS",
    "ExpressionService",
    "REACTION_SETS", "reaction_allowed", "pick_reaction",
    "classify_notice_moment",
]


#: The expression organ's own command family — the control
#: kinds whose handlers live in the expression runtime mixin
#: (/steal /sticker /convert /gif /emoji /customemoji
#: /emojiart /react). The per-emotion reaction commands are the
#: separate live registry REACTION_GIF_COMMANDS below, and the
#: moment vocabulary is MOMENT_TAGS. The surface manifest's
#: expression surface declares exactly this union as its
#: members; the Living Chat P3 drift test pins the two equal,
#: so a new expression command that is not registered in the
#: manifest fails by name.
EXPRESSION_COMMANDS: tuple[str, ...] = (
    "steal", "sticker", "convert", "gif", "emoji",
    "customemoji", "emojiart", "react")


# ── the button vocabulary (§27 completed) ────────────────────────

#: One emoji per button ACTION — the single map every surface
#: inherits.  Handlers name the action; the map owns the glyph,
#: so a member learns the map once (the §27 law for titles,
#: extended to buttons).
BUTTON_EMOJI: dict[str, str] = {
    "undo": "↩️", "warn": "⚠️", "mute": "🔇", "unmute": "🔊",
    "ban": "🔨", "unban": "🕊️", "kick": "🥾", "restrict": "🔒",
    "approve": "✅", "decline": "🚫", "check": "✅",
    "settings": "⚙️", "back": "⬅️", "home": "🏠",
    "rules": "📜", "games": "🎮", "game": "🎮",
    "balance": "🪙", "sparks": "🪙", "quests": "🗺️",
    "economy": "🪙", "estate": "🏘️", "defense": "🛡️",
    "acceptance": "🚪", "presentation": "🎨",
    "welcome": "👋", "goodbye": "🚪", "cleanup": "🧹",
    "theme": "🎨", "stamp": "🔖", "leaderboard": "🏆",
    "queue": "📋", "next": "⏭️", "rematch": "🔁",
    "recall": "🧠", "memories": "📋", "jobs": "📋",
    "rerun": "🔁", "status": "📊", "search": "🔍",
    "music": "🎵", "autonomy": "🤖", "anticrash": "💥",
    "antichannel": "📣", "antitag": "🏷️",
    "claim": "🎁", "drop": "🎁", "steal": "🕵️",
    "gif": "🎞️", "sticker": "🌟", "convert": "🔄",
    "react": "😀", "customemoji": "💠", "library": "🗂️",
    "treasury": "🏦", "glog": "📋", "expression": "🎭",
    "dismiss": "🔕", "flag": "🚩", "rep": "🗂️",
    "spin": "🎰", "flip": "🪙", "quit": "🚪", "pvp": "⚔️",
    "events": "🎉", "save": "💾", "research": "🔬",
    "gang": "🏴", "heist": "💰", "war": "⚔️", "bounty": "🎯",
    "gear": "🧰", "police": "🚔", "conflict": "⚔️",
    "rhythm": "🌙", "poll": "🗳️", "milestones": "📖",
}


def _already_led(text: str) -> bool:
    """True when a label already opens with a symbol/emoji —
    labelling is idempotent, so migrating a hand-rolled site
    never double-stamps it."""
    if not text:
        return False
    ch = text[0]
    if unicodedata.category(ch) in ("So", "Sk"):
        return True
    code = ord(ch)
    return 0x2190 <= code <= 0x2BFF or code >= 0x1F000


def button_label(action: str, text: str, *,
                 settings: dict[str, Any] | None = None) -> str:
    """The emoji-led label for one button: the vocabulary's
    glyph for ``action`` in front of ``text`` — unless the
    group's presentation settings turn emoji buttons off or
    override this action's glyph, or the text already leads
    with a symbol of its own."""
    text = str(text or "")
    if not text:
        return text
    block = (settings or {}).get("presentation") or {}
    if block.get("emoji_buttons") is False:
        return text
    overrides = block.get("button_emoji") or {}
    emoji = str(overrides.get(str(action or "")) or "") \
        or BUTTON_EMOJI.get(str(action or "").strip().lower(), "")
    if not emoji or _already_led(text):
        return text
    return f"{emoji} {text}"


def buttons_from_spec(spec: Any, *,
                      settings: dict[str, Any] | None = None
                      ) -> list[list[tuple[str, str]]]:
    """Author a keyboard from a spec of rows; each entry is
    either an ``(action, text, callback)`` triple (labelled
    through the vocabulary) or a ready ``(label, callback)``
    pair (passed through untouched)."""
    rows: list[list[tuple[str, str]]] = []
    for row in spec or ():
        out: list[tuple[str, str]] = []
        for entry in row or ():
            if len(entry) == 3:
                action, text, callback = entry
                out.append((button_label(str(action), str(text),
                                         settings=settings),
                            str(callback)))
            else:
                label, callback = entry
                out.append((str(label), str(callback)))
        if out:
            rows.append(out)
    return rows


# ── per-group expression settings ────────────────────────────────

#: The group store's ``expression`` block: whether she expresses
#: at all, how much GIF (off | low | normal — low keeps welcome
#: + celebrations, normal adds ban theatre), and the two moment
#: switches.  Warnings are dry at every setting (tone law, §31).
EXPRESSION_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "gifs": "normal",
    "welcome_media": True,
    "ban_theatre": True,
    # §21 sticker stealer, second capture mode: stickers
    # landing in the room join her library passively.  The
    # design names it "an auto-collect mode a group admin
    # enables" — so it is OFF until an admin turns it on
    # (/gsettings expression collect on|off), and the §33
    # claimed-room gate applies on top, always.
    "auto_collect": False,
}


# ── the full emoji space (§22) ───────────────────────────────────

_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),   # emoticons, transport, supplemental…
    (0x2300, 0x23FF),     # misc technical (⌚ ⏰ ⏳…)
    (0x2600, 0x27BF),     # misc symbols + dingbats
    (0x2B00, 0x2BFF),     # stars, arrows-as-symbols
    (0x1F1E6, 0x1F1FF),   # regional indicators (flags compose)
)
_EMOJI_SINGLES = (0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122,
                  0x2139, 0x3030, 0x303D, 0x3297, 0x3299)

#: Extra search words for the emoji people actually ask for —
#: the Unicode name alone ("HEAVY BLACK HEART") misses "love".
_KEYWORD_OVERRIDES: dict[str, tuple[str, ...]] = {
    "😀": ("happy", "smile", "grin"), "😂": ("laugh", "funny", "lol", "tears", "joy"),
    "🤣": ("rofl", "laugh", "funny", "lol"), "😍": ("love", "crush", "hearts"),
    "😘": ("kiss", "love"), "😎": ("cool", "sunglasses", "shades"),
    "🤔": ("thinking", "hmm", "ponder"), "🤨": ("skeptical", "doubt", "sus"),
    "🫠": ("melting", "embarrassed", "sinking"), "🥴": ("woozy", "drunk", "tipsy"),
    "😴": ("sleep", "tired", "zzz"), "🤯": ("mindblown", "explode", "shocked"),
    "🥳": ("party", "celebrate", "birthday"), "😭": ("cry", "sob", "sad", "tears"),
    "😡": ("angry", "mad", "rage"), "🥺": ("pleading", "puppy", "begging"),
    "🙏": ("pray", "please", "thanks", "namaste"), "👍": ("yes", "ok", "good", "like", "approve"),
    "👎": ("no", "bad", "dislike", "down"), "👏": ("clap", "applause", "bravo"),
    "🔥": ("fire", "hot", "lit", "trending"), "💯": ("hundred", "perfect", "score"),
    "❤️": ("love", "heart", "like"), "💔": ("heartbreak", "broken", "sad"),
    "💰": ("money", "rich", "bag", "cash"), "🪙": ("coin", "money", "sparks"),
    "📈": ("chart", "stocks", "up", "gains", "bullish"), "📉": ("chart", "down", "loss", "bearish"),
    "🚀": ("rocket", "moon", "launch", "blast"), "💎": ("diamond", "gem", "precious"),
    "🏆": ("trophy", "win", "champion", "gold"), "🎉": ("party", "celebrate", "confetti"),
    "🎁": ("gift", "present", "drop", "surprise"), "👀": ("eyes", "looking", "watching", "seen"),
    "🚨": ("alarm", "alert", "emergency", "siren"), "⚠️": ("warning", "caution", "alert"),
    "🔨": ("hammer", "ban", "judge"), "🛡️": ("shield", "defense", "guard", "protect"),
    "👋": ("wave", "hello", "hi", "bye", "welcome"), "🤝": ("handshake", "deal", "agree"),
    "🧠": ("brain", "smart", "think", "mind"), "💡": ("idea", "bulb", "bright"),
    "⏰": ("alarm", "clock", "time", "wake"), "🌙": ("moon", "night", "sleep"),
    "☀️": ("sun", "day", "morning", "weather"), "🌧️": ("rain", "weather", "sad"),
    "🍕": ("pizza", "food", "hungry"), "🍔": ("burger", "food", "hungry"),
    "⚽": ("football", "soccer", "sport"), "🏀": ("basketball", "sport"),
    "🎮": ("game", "gaming", "play", "controller"), "🎲": ("dice", "gamble", "random"),
    "🎵": ("music", "song", "note"), "🎧": ("music", "headphones", "listen"),
    "📚": ("books", "read", "study", "library"), "✈️": ("plane", "travel", "flight"),
    "🏠": ("home", "house"), "🏘️": ("houses", "estate", "property", "neighbourhood"),
    "🔑": ("key", "keys", "access", "estate"), "🗺️": ("map", "quest", "adventure", "world"),
    "↩️": ("undo", "back", "return", "reverse"), "✅": ("check", "yes", "done", "approve"),
    "🚫": ("no", "blocked", "decline", "forbidden"), "🥾": ("boot", "kick"),
    "🔇": ("mute", "silent", "quiet"), "🔊": ("loud", "sound", "unmute", "volume"),
    "🕊️": ("dove", "peace", "unban", "free"), "🔒": ("lock", "restricted", "private"),
}

_TONE_NAMES = ("light", "medium-light", "medium", "medium-dark", "dark")
_TONE_WORDS = ("🏻", "🏼", "🏽", "🏾", "🏿")
#: Bases that take a skin-tone modifier (people + hands + body).
_TONE_BASES = (
    "👍👎👏🙏👋🤲🖐️✋🖖👌🤌🤏✌️🤞🫰🤟🤘🤙👈👉👆🖕👇☝️✍️💅🤳💪🦾🦿🦵🦶👂🦻👃"
    "👶🧒👦👧🧑👱👨👩🧓👴👵🙍🙎🙅🙆💁🙋🧏🙇🤦🤷🧑‍🤝‍🧑👮🕵️💂🥷👷🫅🤴👸👳👲🧕🤵👰"
    "🤰🤱👼🎅🤶🧑‍🎄🦸🦹🧙🧚🧛🧜🧝🧞🧟🧖🧗🤺🏇🏂🏄🚣🚵🏊🧘🏋️🤸🤼🤾🏌️🧎🧍🧑‍🦯"
    "🧑‍🦱🧑‍🦰🧑‍🦳🧑‍🦲👱‍♀️👱‍♂️"
)

#: Well-known ZWJ sequences, named as people name them.  Any
#: other sequence is still READABLE here — describe_sequence()
#: composes a name from its parts, so nothing a member sends
#: is invisible to her.
_ZWJ_NAMED: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("👨‍👩‍👧", "family: man, woman and girl", ("family",)),
    ("👨‍👩‍👦", "family: man, woman and boy", ("family",)),
    ("👨‍👩‍👧‍👦", "family: man, woman, girl and boy", ("family",)),
    ("👩‍👩‍👧‍👦", "family: two women, girl and boy", ("family",)),
    ("👨‍👨‍👧‍👦", "family: two men, girl and boy", ("family",)),
    ("👨‍👧‍👦", "family: man, girl and boy", ("family",)),
    ("👩‍👧‍👦", "family: woman, girl and boy", ("family",)),
    ("👨‍💻", "man technologist", ("coder", "developer", "programmer", "computer")),
    ("👩‍💻", "woman technologist", ("coder", "developer", "programmer", "computer")),
    ("👨‍🎤", "man singer", ("singer", "music", "rockstar")),
    ("👩‍🎤", "woman singer", ("singer", "music", "rockstar")),
    ("👨‍🚀", "man astronaut", ("astronaut", "space")),
    ("👩‍🚀", "woman astronaut", ("astronaut", "space")),
    ("👨‍🍳", "man cook", ("chef", "cook", "kitchen")),
    ("👩‍🍳", "woman cook", ("chef", "cook", "kitchen")),
    ("👨‍⚕️", "man health worker", ("doctor", "nurse", "medical")),
    ("👩‍⚕️", "woman health worker", ("doctor", "nurse", "medical")),
    ("👨‍🎓", "man student", ("student", "graduate")),
    ("👩‍🎓", "woman student", ("student", "graduate")),
    ("👨‍🏫", "man teacher", ("teacher", "school")),
    ("👩‍🏫", "woman teacher", ("teacher", "school")),
    ("👨‍🔧", "man mechanic", ("mechanic", "fix", "repair")),
    ("👩‍🔧", "woman mechanic", ("mechanic", "fix", "repair")),
    ("👨‍⚖️", "man judge", ("judge", "law", "court")),
    ("👩‍⚖️", "woman judge", ("judge", "law", "court")),
    ("👨‍🌾", "man farmer", ("farmer", "farm")),
    ("👩‍🌾", "woman farmer", ("farmer", "farm")),
    ("👨‍🎨", "man artist", ("artist", "paint")),
    ("👩‍🎨", "woman artist", ("artist", "paint")),
    ("🧑‍🤝‍🧑", "people holding hands", ("couple", "hands", "together")),
    ("👩‍❤️‍👨", "couple with heart: woman and man", ("couple", "love")),
    ("👨‍❤️‍👨", "couple with heart: two men", ("couple", "love")),
    ("👩‍❤️‍👩", "couple with heart: two women", ("couple", "love")),
    ("👩‍❤️‍💋‍👨", "kiss: woman and man", ("kiss", "couple", "love")),
    ("🏳️‍🌈", "rainbow flag", ("pride", "rainbow", "flag")),
    ("🏴‍☠️", "pirate flag", ("pirate", "flag", "skull")),
    ("🧑‍🧑‍🧒", "family: adult, adult and child", ("family",)),
    ("🧑‍🧒‍🧒", "family: adult and two children", ("family",)),
    ("🫱🏻‍🫲🏼", "handshake: light and medium-light", ("handshake", "deal")),
    ("🐈‍⬛", "black cat", ("cat", "black", "pet")),
    ("🐻‍❄️", "polar bear", ("bear", "polar", "arctic")),
    ("🦁‍🦒", "lion and giraffe (face combo)", ("combo",)),
)

_FLAG_CODES = (
    "ng gh ke za eg ma dz tn ly sd et so tz ug rw bi mz zm zw bw na "
    "ao cm ci sn ml bf ne td gm gw lr sl gn mr mu mg mg sc cv st "
    "us gb ca mx br ar cl co pe ve ec bo py uy py cr pa do cu jm ht "
    "fr de it es pt nl be ch at pl cz sk hu gr se no dk fi ie is "
    "ru ua by ro bg hr rs ba al mk me xk lv lt ee cy mt "
    "tr sa ae qa kw om ye iq sy lb jo il ps eg kw bh "
    "in pk bd lk np bt mm th vn kh la my sg id ph jp kr cn hk tw "
    "au nz fj pg sb vu nc pf ws to ki tv "
    "ir af kz uz tm kg tj az ge am md"
).split()


class EmojiEntry:
    """One row of the emoji table: the grapheme itself, its
    Unicode name, and the words that find it."""

    __slots__ = ("char", "name", "keywords")

    def __init__(self, char: str, name: str,
                 keywords: tuple[str, ...] = ()) -> None:
        self.char = char
        self.name = name
        self.keywords = keywords

    def __repr__(self) -> str:  # pragma: no cover - debugging
        return f"EmojiEntry({self.char!r}, {self.name!r})"

    def to_dict(self) -> dict[str, Any]:
        return {"char": self.char, "name": self.name,
                "keywords": list(self.keywords)}


def _overrides(ch: str) -> tuple[str, ...]:
    """Curated keywords for one codepoint — the overrides are
    keyed by the presentation form (❤️ with its selector), the
    table by the bare codepoint; bridge the two."""
    return _KEYWORD_OVERRIDES.get(ch) \
        or _KEYWORD_OVERRIDES.get(ch + "️", ())


_TABLE: list[EmojiEntry] | None = None


def _name_tokens(name: str) -> tuple[str, ...]:
    words = re.split(r"[^a-z0-9]+", name.lower())
    return tuple(w for w in words if len(w) >= 2)


def emoji_table() -> list[EmojiEntry]:
    """The full table, built once from the Unicode standard:
    every named codepoint in the emoji blocks (the newest
    blocks included — coverage follows Unicode, not a phone),
    skin-tone variants of the people/hand bases, ISO flags,
    keycaps, and the named ZWJ sequences."""
    global _TABLE
    if _TABLE is not None:
        return _TABLE
    entries: list[EmojiEntry] = []
    seen: set[str] = set()

    def add(char: str, name: str,
            extra: tuple[str, ...] = ()) -> None:
        if not char or char in seen:
            return
        seen.add(char)
        kws = set(_name_tokens(name)) | set(extra)
        entries.append(EmojiEntry(
            char, name, tuple(sorted(kws))))

    for lo, hi in _EMOJI_RANGES:
        for cp in range(lo, hi + 1):
            ch = chr(cp)
            name = unicodedata.name(ch, "")
            if not name:
                continue
            if 0x1F1E6 <= cp <= 0x1F1FF:
                continue  # lone regional indicators are not emoji
            add(ch, name.lower(), _overrides(ch))
    for cp in _EMOJI_SINGLES:
        ch = chr(cp)
        name = unicodedata.name(ch, "")
        if name:
            add(ch, name.lower(), _overrides(ch))
    # skin-tone variants: base + modifier, named as Unicode does
    for base in _TONE_BASES:
        base = base.replace("️", "")
        if len(base) != 1:
            continue
        bname = unicodedata.name(base, "")
        if not bname:
            continue
        for tone, word in zip(_TONE_WORDS, _TONE_NAMES):
            add(base + tone,
                f"{bname.lower()}: {word} skin tone",
                (word.split("-")[0], "skin", "tone"))
    # flags: regional-indicator pairs over the ISO list
    for code in _FLAG_CODES:
        pair = "".join(
            chr(0x1F1E6 + ord(c) - ord("a")) for c in code)
        add(pair, f"flag: {code.upper()}",
            ("flag", code, "country"))
    # keycaps
    for digit in "0123456789#*":
        add(digit + "️⃣", f"keycap: {digit}",
            ("keycap", "digit" if digit.isdigit() else "symbol"))
    # named ZWJ sequences
    for seq, name, extra in _ZWJ_NAMED:
        add(seq, name, extra)
    _TABLE = entries
    return entries


def _grapheme_clusters(text: str) -> list[str]:
    """Split into user-perceived emoji-ish clusters: a base
    plus its variation selectors, tone modifiers and ZWJ
    chains stays one cluster."""
    clusters: list[str] = []
    cur = ""
    join_next = False
    for ch in str(text or ""):
        code = ord(ch)
        attach = join_next or ch in ("️", "⃣") \
            or 0x1F3FB <= code <= 0x1F3FF or code == 0x200D
        if cur and not attach:
            clusters.append(cur)
            cur = ch
        else:
            cur += ch
        join_next = code == 0x200D
    if cur:
        clusters.append(cur)
    return clusters


def _find_entry(char: str) -> EmojiEntry | None:
    """Table lookup tolerant of the U+FE0F presentation
    selector: ❤️ (as typed) and ❤ (as tabled) are one emoji."""
    for entry in emoji_table():
        if entry.char == char:
            return entry
    bare = char.replace("️", "")
    for entry in emoji_table():
        if entry.char.replace("️", "") == bare:
            return entry
    return None


def describe_sequence(char: str) -> str:
    """Name ANY emoji grapheme, listed or not: a ZWJ chain is
    described from its parts, so an unlisted sequence a member
    invents is still legible to her."""
    char = str(char or "")
    if not char:
        return ""
    entry = _find_entry(char)
    if entry is not None:
        return entry.name
    parts = [p for p in char.replace("️", "").split("‍") if p]
    if len(parts) > 1:
        names = []
        for part in parts:
            base = part.rstrip("".join(_TONE_WORDS))
            names.append(unicodedata.name(base, "symbol").lower()
                         if len(base) == 1 else "symbol")
        return " + ".join(names) + " (sequence)"
    if len(char) == 1:
        return unicodedata.name(char, "unknown symbol").lower()
    return "emoji sequence"


def emoji_info(char: str) -> dict[str, Any] | None:
    """What one grapheme IS: table name, codepoints, keywords."""
    char = str(char or "").strip()
    if not char:
        return None
    clusters = _grapheme_clusters(char)
    target = clusters[0] if clusters else char
    name = describe_sequence(target)
    if not name:
        return None
    found = _find_entry(target)
    return {
        "char": target, "name": name,
        "codepoints": " ".join(
            f"U+{ord(c):04X}" for c in target),
        "keywords": list(found.keywords) if found else [],
    }


def lone_emoji_char(text: str) -> str:
    """The one emoji a text consists of: when ``text`` is
    EXACTLY one emoji grapheme (a ZWJ chain or a toned emoji
    counts as one) and nothing else, return it — else "".

    This is the shape Telegram clients animate: a message
    holding a single emoji and nothing more renders as the
    big animated emoji, while the same emoji inside a
    sentence stays small and still forever.  A standalone
    emoji moment therefore travels as its OWN message; a
    sentence is never split to chase the effect."""
    text = str(text or "").strip()
    if not text:
        return ""
    clusters = _grapheme_clusters(text)
    if len(clusters) != 1:
        return ""
    return clusters[0] if _find_entry(clusters[0]) is not None \
        else ""


#: Conservative stand-in for Telegram's appConfig
#: ``message_animated_emoji_max``: a woven message never
#: carries more custom-emoji entities than this, however
#: many registered glyphs the text holds — the FIRST matches
#: win, in reading order. Registered cap (slice 28); 0 = weave
#: every registered glyph (opts out of the local stand-in;
#: Telegram itself may still cap rendering).
WEAVE_MAX_CUSTOM_EMOJI = register_cap(
    "NM_SOCIAL_CHAT_EXPRESSION_WEAVE_MAX_CUSTOM_EMOJI",
    25,
    area="social",
    what="most custom-emoji entities woven into one message (0 = unlimited)",
)


def _utf16_len(text: str) -> int:
    """Length in UTF-16 code units — the Bot API's entity
    offset unit.  An astral glyph (most emoji) is TWO units;
    counting code points instead is the classic broken
    offset."""
    return len(str(text).encode("utf-16-le")) // 2


def weave_custom_emoji_entities(
        text: str,
        existing_entities: Any = (),
        glyph_map: dict[str, dict[str, Any]] | None = None,
        *, cap: int = WEAVE_MAX_CUSTOM_EMOJI,
) -> tuple[list[dict[str, Any]], int]:
    """Weave custom-emoji entities through ``text``: every
    grapheme her registry knows (``glyph_map`` — see
    :meth:`CustomEmojiRegistry.glyph_map`) is wrapped by a
    ``custom_emoji`` entity spanning EXACTLY that grapheme,
    so Telegram renders her animated piece in place of the
    plain glyph, mid-sentence, the way the reference bots
    do.  Unregistered glyphs stay plain Unicode.

    ``existing_entities`` (Bot API dicts) are preserved
    untouched and merged: a formatting entity that CONTAINS
    a glyph (bold over a whole phrase, say) survives whole,
    and the custom entity nests inside it over the glyph
    alone.  Offsets/lengths are UTF-16 code units.  Pure:
    same input, same output, no I/O — the adapter decides
    whether the result rides a send.

    Returns ``(entities, woven_count)``."""
    text = str(text or "")
    existing = [dict(e) for e in (existing_entities or ())]
    if not text or not glyph_map:
        return existing, 0
    covered = {
        (int(e.get("offset", -1)), int(e.get("length", 0)))
        for e in existing if e.get("type") == "custom_emoji"}
    woven: list[dict[str, Any]] = []
    offset = 0
    for cluster in _grapheme_clusters(text):
        span = _utf16_len(cluster)
        record = glyph_map.get(cluster)
        if record is not None and (cap <= 0 or len(woven) < cap) \
                and (offset, span) not in covered:
            woven.append({
                "type": "custom_emoji", "offset": offset,
                "length": span,
                "custom_emoji_id": str(record["id"])})
        offset += span
    if not woven:
        return existing, 0
    merged = existing + woven
    merged.sort(key=lambda e: (int(e.get("offset", 0)),
                               int(e.get("length", 0)),
                               str(e.get("type", ""))))
    return merged, len(woven)


def _word_scores(entry: EmojiEntry,
                 words: list[str]) -> list[int]:
    """Per-word scores of one entry against a query: exact name
    token 4 > keyword 3 > name prefix 2 > name substring 1."""
    name_words = set(_name_tokens(entry.name))
    scores: list[int] = []
    for word in words:
        if word in name_words:
            scores.append(4)
        elif word in entry.keywords:
            scores.append(3)
        elif any(nw.startswith(word) for nw in name_words):
            scores.append(2)
        elif word in entry.name:
            scores.append(1)
        else:
            scores.append(0)
    return scores


def _query_words(query: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+",
                                str(query or "").lower()) if w]


def search_emoji(query: str, *, limit: int = 8) -> list[EmojiEntry]:
    """Find emoji by meaning: query words score against names
    and keywords (exact token > keyword > prefix > substring),
    so 'melting' finds 🫠 and 'family' finds the ZWJ chains."""
    words = _query_words(query)
    if not words:
        return []
    scored: list[tuple[int, EmojiEntry]] = []
    for entry in emoji_table():
        score = sum(_word_scores(entry, words))
        if score:
            scored.append((score, entry))
    # Ties break toward the SHORTER name: "thumbs up: medium
    # skin tone" is a tighter match for 'thumbs up medium'
    # than the medium-light variant that merely contains it.
    scored.sort(key=lambda pair: (-pair[0], len(pair[1].name)))
    return [entry for _score, entry in scored[:max(1, limit)]]


def confident_emoji_match(query: str) -> EmojiEntry | None:
    """The one entry that covers EVERY query word with a real
    hit (name token or keyword, score ≥ 3 per word) — the
    lookup is sure it means this.  'melting face' → 🫠;
    'thumbs up medium' → the tone entry.  'family rocket'
    covers nothing: the table holds the parts, never the
    whole — that is a creation request, not a lookup."""
    words = _query_words(query)
    if not words:
        return None
    best: tuple[int, EmojiEntry] | None = None
    for entry in emoji_table():
        scores = _word_scores(entry, words)
        if scores and all(s >= 3 for s in scores):
            total = sum(scores)
            if best is None or total > best[0] or (
                    total == best[0]
                    and len(entry.name) < len(best[1].name)):
                best = (total, entry)
    return best[1] if best is not None else None


# ── creating what the table doesn't have ─────────────────────

#: The emoji-art direction every creation prompt carries:
#: one glyph-like subject a phone keyboard would ship —
#: bold silhouette, thick outline, flat color, nothing else.
_EMOJI_STYLE = (
    "a single emoji icon of {subject}: one bold glyph-like "
    "subject, thick dark outline, flat vibrant colors, simple "
    "shapes, centered, plain transparent background, no text, "
    "no letters, no watermark, no shadow, digital emoji art "
    "style like a phone keyboard emoji")


def emoji_prompt_for(description: str) -> str:
    """The generation prompt for one created emoji: the ask
    wrapped in the house emoji-art direction."""
    subject = " ".join(str(description or "").split()).strip()
    return _EMOJI_STYLE.format(subject=subject)


class EmojiCreateUnavailable(Exception):
    """Emoji creation cannot run on this install — the message
    says, in plain words, exactly what is missing.  Never a
    fabricated emoji, never a near-match passed off as made."""


def create_emoji_sticker(description: str, out_dir: Any, *,
                         backend: Any = None) -> Path:
    """Create a NEW STICKER (the maker — named for what it
    makes; it was mislabeled "emoji creation" until the
    owner's 2026-11-07 correction: emoji are not stickers).

    The ladder: the image pipeline's best configured rung
    first; when no backend is configured — or the rung fails —
    HER OWN studio draws the design locally (deterministic,
    zero-config: the rung that works on every install).  The
    art is post-processed through the house sticker seam
    (512×512 transparent canvas, WebP).

    Raises :class:`EmojiCreateUnavailable` only when every
    rung fails — the caller answers with that plain reason,
    journaled."""
    subject = " ".join(str(description or "").split()).strip()
    if not subject:
        raise EmojiCreateUnavailable(
            "a sticker creation needs a description")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    raw: Path | None = None
    backend_error = ""
    if backend is None:
        from ...media_edit.generate import (
            GenerativeEditError,
            get_backend,
        )

        try:
            backend = get_backend()
        except GenerativeEditError as exc:
            backend_error = str(exc)
            backend = None
    if backend is not None:
        try:
            images = backend.generate(emoji_prompt_for(subject))
        except Exception as exc:  # noqa: BLE001 - fall to her own hand
            backend_error = f"the image rung failed: {exc}"
            images = []
        if images:
            image = images[0]
            raw = out / f"sticker_{time.time_ns()}.png"
            try:
                if hasattr(image, "save"):
                    image.save(str(raw))
                else:
                    from PIL import Image

                    Image.fromarray(image).save(str(raw))
            except Exception as exc:  # noqa: BLE001 - fall to her hand
                backend_error = f"the generated art could not " \
                                f"be saved: {exc}"
                raw = None
    if raw is None:
        # Her own hand: the studio's local renderer.  This is
        # the rung that makes creation real on installs with
        # no image backend configured at all.
        try:
            from . import emoji_studio

            spec = emoji_studio.parse_design(subject)
            raw = emoji_studio.sticker_master_png(
                spec, out, name=f"sticker_{time.time_ns()}")
        except Exception as exc:  # noqa: BLE001 - every rung failed
            raise EmojiCreateUnavailable(
                f"{backend_error + '; ' if backend_error else ''}"
                f"her local renderer failed too: {exc}") from exc
    from .media_convert import ConversionError, image_to_sticker

    try:
        return image_to_sticker(raw, out_dir=out)
    except ConversionError as exc:
        raise EmojiCreateUnavailable(str(exc)) from exc


# ── her own custom emoji set (§22) ───────────────────────────────

#: How alive a registered format is, for every "which piece
#: represents this glyph" decision: an animated piece moves,
#: a video piece moves, a still is a still, and an entry with
#: no recorded format claims nothing.
_FORMAT_RANK = {"": 0, "static": 1, "video": 2, "animated": 3}


def _glyph_keys(glyph: str) -> tuple[str, ...]:
    """The text forms one registered glyph answers to: the
    glyph itself, its U+FE0F-stripped form, and the stripped
    form with U+FE0F re-applied — chat text types the same
    emoji all three ways."""
    glyph = str(glyph or "")
    bare = glyph.replace("️", "")
    keys = [glyph]
    if bare and bare != glyph:
        keys.append(bare)
    if bare:
        keys.append(bare + "️")
    return tuple(dict.fromkeys(keys))


def _same_glyph(a: str, b: str) -> bool:
    """One emoji, however the variation selector was typed."""
    a, b = str(a or ""), str(b or "")
    return a == b or a.replace("️", "") == b.replace("️", "")


class CustomEmojiRegistry:
    """Devon's signature set: named entries with a unicode
    fallback (always renderable), per-platform custom refs
    where the platform carries them, and optional sticker art.

    Platform truth, in code: emoji SHE creates are registered
    in her own Telegram custom-emoji packs (Bot API, packs the
    bot owns) and the pack hands back a real ``custom_emoji_id``
    — stored here as the telegram ref; the bot adapter's
    ``send_custom_emoji`` carries it inline through message
    entities, so on Telegram her art renders AS an emoji in
    text.  The unicode face is the everywhere fallback.
    Discord custom emoji need an uploaded guild emoji id
    (``<:name:id>``) — stored as a ref when the owner supplies
    one.  WhatsApp has no custom emoji concept at all (a real
    platform wall); the set ships there as stickers.  Nothing
    here invents a mechanic a platform doesn't have."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._data: dict[str, dict[str, Any]] = dict(data or {})

    def names(self) -> list[str]:
        return sorted(self._data)

    def get(self, name: str) -> dict[str, Any] | None:
        entry = self._data.get(str(name or "").strip().lower())
        return dict(entry) if entry else None

    def add(self, name: str, *, unicode: str = "",
            platform: str = "", ref: str = "",
            image_path: str = "",
            format: str = "", owner: str = "",
            group: str = "") -> dict[str, Any]:
        key = str(name or "").strip().lower()
        if not key:
            raise ValueError("a custom emoji needs a name")
        entry = dict(self._data.get(key) or {})
        if unicode:
            entry["unicode"] = str(unicode)
        if platform and ref:
            refs = dict(entry.get("refs") or {})
            refs[str(platform)] = str(ref)
            entry["refs"] = refs
        if image_path:
            entry["image_path"] = str(image_path)
        if format:
            # The format the piece is REGISTERED under on its
            # pack — "animated" moves, "static" does not, and
            # the record says which is true.  Entries written
            # before the animated rung existed carry no format
            # key at all: they were static-era, and nobody
            # backfills them into a claim they never earned.
            entry["format"] = str(format)
        if owner:
            # Who bought / made this one, and in which group —
            # the shop's custom emoji is the buyer's own, not
            # just another entry in her set.
            entry["owner"] = str(owner)
        if group:
            entry["group"] = str(group)
        entry.setdefault("unicode", "")
        self._data[key] = entry
        return dict(entry)

    def remove(self, name: str) -> bool:
        return self._data.pop(
            str(name or "").strip().lower(), None) is not None

    def render(self, name: str, platform: str) -> dict[str, Any]:
        """How this entry goes out on ``platform``: a custom
        ref when the platform carries one, else the sticker
        art, else the unicode fallback — in that order, and
        always SOMETHING honest."""
        entry = self.get(name)
        if entry is None:
            return {"kind": "missing", "value": ""}
        refs = entry.get("refs") or {}
        platform = str(platform or "")
        if platform in refs:
            # A telegram ref IS a custom_emoji_id (her packs);
            # other platforms' refs are their own custom ids.
            return {"kind": "custom_ref",
                    "value": str(refs[platform]),
                    "name": str(name)}
        if entry.get("image_path"):
            return {"kind": "sticker_file",
                    "value": str(entry["image_path"]),
                    "name": str(name)}
        return {"kind": "unicode",
                "value": str(entry.get("unicode") or ""),
                "name": str(name)}

    def glyph_map(self, platform: str = "telegram"
                  ) -> dict[str, dict[str, Any]]:
        """Glyph → ``{"id", "format", "name"}`` for every
        entry carrying a custom ref on ``platform`` — the
        lookup the in-text weaver consumes.  Keys are the
        glyph itself plus its U+FE0F variants (the tolerance
        :func:`_find_entry` already speaks: ❤️ as typed and
        ❤ as tabled are one emoji).  When several entries
        share a glyph, the most-alive format wins (animated
        > video > static > unrecorded): her own created
        animated piece is never shadowed by a still import
        of the same face."""
        best: dict[str, dict[str, Any]] = {}
        for name in self.names():
            entry = self._data[name]
            glyph = str(entry.get("unicode") or "")
            ref = str((entry.get("refs") or {}).get(
                str(platform)) or "")
            if not glyph or not ref:
                continue
            record = {"id": ref,
                      "format": str(entry.get("format") or ""),
                      "name": name}
            rank = _FORMAT_RANK.get(record["format"], 0)
            for key in _glyph_keys(glyph):
                current = best.get(key)
                if current is None or rank > _FORMAT_RANK.get(
                        current["format"], 0):
                    best[key] = record
        return best

    def import_stickers(self, stickers: list[dict[str, Any]],
                        *, pack: str = "") -> dict[str, Any]:
        """Register custom-emoji stickers read from a pack
        (the adapter's ``get_custom_emoji_pack`` rows:
        ``{"glyph", "custom_emoji_id", "format"}``).

        Dedupe/conflict rule, stated once and applied
        uniformly: an existing entry for the same glyph is
        KEPT whenever it already carries a telegram ref of
        equal-or-more-alive format (hers — created, and
        animated above all — is never displaced by an
        import); it is UPGRADED in place when it has no
        telegram ref yet or only a stiller one; a glyph she
        has never held becomes a new entry named for the
        glyph, uniquified, with its pack provenance
        recorded.  Returns the counts + the new names."""
        added: list[str] = []
        upgraded = 0
        kept = 0
        for row in stickers or ():
            glyph = str((row or {}).get("glyph") or "")
            ref = str((row or {}).get("custom_emoji_id") or "")
            fmt = str((row or {}).get("format") or "")
            if not glyph or not ref:
                continue
            holder = None
            for name in self.names():
                if _same_glyph(
                        str(self._data[name].get("unicode") or ""),
                        glyph):
                    holder = name
                    break
            if holder is not None:
                entry = self._data[holder]
                have_ref = str((entry.get("refs") or {}).get(
                    "telegram") or "")
                have_rank = _FORMAT_RANK.get(
                    str(entry.get("format") or ""), 0)
                if have_ref and have_rank >= _FORMAT_RANK.get(
                        fmt, 0):
                    kept += 1
                    continue
                self.add(holder, platform="telegram", ref=ref,
                         format=fmt)
                upgraded += 1
                continue
            base = re.sub(r"[^a-z0-9]+", "_",
                          describe_sequence(glyph).lower()
                          ).strip("_")[:24].strip("_") or "emoji"
            name, n = base, 2
            while self.get(name) is not None:
                name = f"{base}_{n}"
                n += 1
            self.add(name, unicode=glyph, platform="telegram",
                     ref=ref, format=fmt)
            if pack:
                self._data[name]["imported_from"] = str(pack)
            added.append(name)
        return {"added": len(added), "upgraded": upgraded,
                "kept": kept, "names": added}

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)


# ── the library ──────────────────────────────────────────────────

def _item_id() -> str:
    return "mx_" + hashlib.sha256(
        f"{time.time()}-{random.random()}".encode()
    ).hexdigest()[:12]


class ExpressionLibrary:
    """Her persistent GIF/sticker library: items indexed by
    tag/mood with provenance, per-room recent-use memory (the
    no-repeat rule), and the custom-emoji registry — one JSON
    document beside the group store, saved atomically
    (tmp + replace).  A corrupt file is quarantined and the
    library starts empty: collected media is re-earnable,
    unlike a ledger — but the quarantine keeps the evidence."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.recovered = False
        self.data: dict[str, Any] = {"items": [], "custom_emoji": {},
                                     "meta": {}}
        self.load()

    # -- persistence -----------------------------------------
    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) \
                    or not isinstance(raw.get("items"), list):
                raise ValueError("library root is not an object")
            self.data = raw
        except (OSError, ValueError) as exc:
            quarantine = self.path.with_suffix(
                f".corrupt-{int(time.time())}")
            try:
                self.path.replace(quarantine)
            except OSError as _exc:
                record_failure("expression.load", _exc)
            _log.warning(
                "expression library at %s unreadable (%s); "
                "quarantined to %s — starting empty",
                self.path, exc, quarantine)
            self.recovered = True
            self.data = {"items": [], "custom_emoji": {}, "meta": {}}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1),
                       encoding="utf-8")
        tmp.replace(self.path)

    # -- items -------------------------------------------------
    @property
    def items(self) -> list[dict[str, Any]]:
        return list(self.data.get("items") or [])

    def __len__(self) -> int:
        return len(self.data.get("items") or [])

    def add_item(self, *, kind: str, path: str = "",
                 file_ids: dict[str, str] | None = None,
                 tags: Any = (), moods: Any = (),
                 source: str = "", origin: str = "",
                 sha: str = "", note: str = "",
                 by_reference: bool = False
                 ) -> dict[str, Any]:
        """Add one item (or return the existing twin: same path,
        a shared platform file_id, or the same content hash —
        her library never holds the same media twice).  ``sha``
        / ``note`` / ``by_reference`` are additive: captures
        that hold bytes record the hash (the dedupe key for
        media whose path changes between downloads), and
        captures that could only hold a platform handle say
        so, with the reason in ``note``."""
        file_ids = {str(k): str(v) for k, v in
                    (file_ids or {}).items() if v}
        for item in self.data["items"]:
            if path and item.get("path") == path:
                return item
            if sha and item.get("sha") == sha:
                return item
            held = item.get("file_ids") or {}
            if any(held.get(k) == v for k, v in file_ids.items()):
                return item
        item = {
            "id": _item_id(), "kind": str(kind or "gif"),
            "path": str(path or ""), "file_ids": file_ids,
            "tags": [str(t).lower() for t in tags or () if str(t).strip()],
            "moods": [str(m).lower() for m in moods or () if str(m).strip()],
            "source": str(source or ""), "origin": str(origin or ""),
            "sha": str(sha or ""), "note": str(note or ""),
            "by_reference": bool(by_reference),
            "uses": 0, "created": time.time(),
        }
        self.data["items"].append(item)
        self.save()
        return item

    def get(self, item_id: str) -> dict[str, Any] | None:
        for item in self.data["items"]:
            if item.get("id") == item_id:
                return item
        return None

    def note_file_id(self, item_id: str, platform: str,
                     file_id: str) -> None:
        """Cache a platform file_id after a successful send —
        the next send of this item on that platform goes by id,
        no re-upload (the Telegram rule; harmless elsewhere)."""
        item = self.get(item_id)
        if item is None or not file_id:
            return
        ids = dict(item.get("file_ids") or {})
        if ids.get(platform) != file_id:
            ids[platform] = str(file_id)
            item["file_ids"] = ids
            self.save()

    def search(self, query: str) -> list[dict[str, Any]]:
        words = [w for w in re.split(r"[^a-z0-9]+",
                                     str(query or "").lower()) if w]
        if not words:
            return self.items
        out = []
        for item in self.data["items"]:
            hay = set(item.get("tags") or []) | set(item.get("moods") or [])
            if any(w in hay or any(w in h for h in hay) for w in words):
                out.append(item)
        return out

    def pick(self, tags: Any = (), moods: Any = (), *,
             room: str = "", kinds: Any = None,
             rng: random.Random | None = None
             ) -> dict[str, Any] | None:
        """Choose media for a moment: tag/mood overlap scores,
        the room's last two picks are excluded (no immediate
        repeats), and the choice among the best is random —
        she has a rotation, not a loop of one GIF."""
        rng = rng or random
        wanted_tags = {str(t).lower() for t in tags or ()}
        wanted_moods = {str(m).lower() for m in moods or ()}
        kind_set = {str(k) for k in kinds} if kinds else None
        recent = self._recent(room)
        scored: list[tuple[int, dict[str, Any]]] = []
        for item in self.data["items"]:
            if kind_set and item.get("kind") not in kind_set:
                continue
            if item.get("id") in recent:
                continue
            score = 2 * len(wanted_tags & set(item.get("tags") or [])) \
                + len(wanted_moods & set(item.get("moods") or []))
            if score or not (wanted_tags or wanted_moods):
                scored.append((score, item))
        if not scored:
            # No usable candidate.  Two shapes, one rule: when
            # some item MATCHES the wanted tags/moods but every
            # match is in the room's recent window, the no-repeat
            # rule yields to the best MATCH — never to an
            # unrelated item; when NOTHING matches at all, this
            # is a miss, and the caller falls through to its
            # providers / studio floor.  Returning any item here
            # is how a mute in an anime-fed library wore a hug
            # GIF (audit N2).
            matches: list[tuple[int, dict[str, Any]]] = []
            for item in self.data["items"]:
                if kind_set and item.get("kind") not in kind_set:
                    continue
                score = 2 * len(wanted_tags
                                & set(item.get("tags") or [])) \
                    + len(wanted_moods
                          & set(item.get("moods") or []))
                if score:
                    matches.append((score, item))
            if not matches:
                return None
            scored = matches
        if not scored:
            return None
        best = max(score for score, _ in scored)
        top = [item for score, item in scored if score == best]
        return rng.choice(top)  # type: ignore[arg-type]

    # -- per-room memory ---------------------------------------
    def _recent(self, room: str) -> list[str]:
        meta = self.data.setdefault("meta", {})
        return list((meta.get("room_recent") or {}).get(room) or [])

    def note_use(self, item_id: str, *, room: str = "") -> None:
        item = self.get(item_id)
        if item is None:
            return
        item["uses"] = int(item.get("uses") or 0) + 1
        if room:
            meta = self.data.setdefault("meta", {})
            recent = meta.setdefault("room_recent", {})
            ring = [item_id] + [i for i in recent.get(room) or []
                                if i != item_id]
            recent[room] = ring[:2]
            sent = meta.setdefault("room_last_sent", {})
            sent[room] = time.time()
        self.save()

    def last_sent(self, room: str) -> float:
        meta = self.data.get("meta") or {}
        return float((meta.get("room_last_sent") or {}).get(room) or 0.0)

    # -- custom emoji ------------------------------------------
    @property
    def custom_emoji(self) -> CustomEmojiRegistry:
        return CustomEmojiRegistry(self.data.get("custom_emoji") or {})

    def save_custom_emoji(self, registry: CustomEmojiRegistry) -> None:
        self.data["custom_emoji"] = registry.to_dict()
        self.save()


# ── auto-collect (§21: the stealer's passive mode) ─────────────

#: Per-room bound on PASSIVE collection: one room may grow
#: the library by at most this many stickers on its own.
#: /steal is a human's deliberate claim and is not bounded
#: by this; the bound exists so an ordinary busy (or sticker-
#: happy) room cannot grow the shared library without limit
#: just by existing.  At the bound, further captures from
#: that room are plain no-ops. Registered cap (slice 25);
#: 0 = no passive bound (rooms grow the library without limit).
AUTO_COLLECT_ROOM_CAP = register_cap(
    "NM_SOCIAL_EXPRESSION_AUTO_COLLECT_ROOM_CAP", 300, area="social",
    what="most stickers one room may passively auto-collect (0 = unlimited)",
)


class CaptureError(RuntimeError):
    """A passive capture that could not honestly land."""


def auto_collected_from(library: ExpressionLibrary,
                        origin: str) -> int:
    """How many items one room has passively contributed."""
    return sum(1 for item in library.items
               if item.get("source") == "auto-collect"
               and item.get("origin") == origin)


def capture_library_sticker(library: ExpressionLibrary, *,
                            path: str = "",
                            file_ids: dict[str, str] | None = None,
                            media_dir: Path | str = "",
                            origin: str = "", name: str = ""
                            ) -> dict[str, Any]:
    """Land one passively-seen sticker in her library, under
    the same capture discipline as the packs (§21 media2):
    format is read from magic bytes, never the filename —
    WebP stays WebP, WebM stays WebM (copied into the
    library's own media dir, content-named, so the same
    sticker always lands at the same path), another raster
    shape is normalized to a real WebP through the
    conversion organ, a .tgs (Lottie) is held BY REFERENCE
    with the reason named, and media whose bytes never
    reached us is held by reference too.  Dedupe is by
    content hash first (the library's path/file_id twin
    rules ride along inside add_item): a sticker already
    held is a no-op returning the held item.  Provenance is
    the library's own shape — source "auto-collect", origin
    the room key.  Raises CaptureError when there is
    honestly nothing to hold, and when the room has reached
    AUTO_COLLECT_ROOM_CAP passive contributions."""
    from .sticker_packs import _sniff

    file_ids = {str(k): str(v) for k, v in
                (file_ids or {}).items() if v}

    def _twin() -> dict[str, Any] | None:
        """The held item for these platform handles, if any
        (the add_item twin rule, readable before the cap:
        a duplicate is a no-op, never a cap casualty)."""
        for item in library.items:
            held = item.get("file_ids") or {}
            if any(held.get(k) == v for k, v in file_ids.items()):
                return item
        return None

    def _cap_gate() -> None:
        if (AUTO_COLLECT_ROOM_CAP
                and auto_collected_from(library, origin) >= AUTO_COLLECT_ROOM_CAP):
            raise CaptureError(
                "this room has already auto-collected "
                f"{AUTO_COLLECT_ROOM_CAP} stickers — the "
                "passive bound; /steal still claims "
                "deliberately")

    src = Path(path) if path else None
    if src is not None and not src.exists():
        src = None
    if src is None:
        if file_ids:
            twin = _twin()
            if twin is not None:
                return twin
            _cap_gate()
            return library.add_item(
                kind="sticker", path="", file_ids=file_ids,
                tags=["sticker"], source="auto-collect",
                origin=origin, by_reference=True,
                note=("held by platform reference — this "
                      "surface couldn't hand me the bytes, so "
                      "re-sends go by the platform's own handle"))
        raise CaptureError(
            "nothing to collect — no bytes and no platform "
            "handle reached me for that sticker")

    raw = src.read_bytes()
    if not raw:
        raise CaptureError("that sticker download came back "
                           "empty — nothing to collect")
    sha = hashlib.sha256(raw).hexdigest()
    for item in library.items:
        if item.get("sha") == sha:
            return item
    fmt = _sniff(raw[:16]) or src.suffix.lower().lstrip(".")
    if fmt == "tgs":
        if not file_ids:
            raise CaptureError(
                "a .tgs (Lottie) sticker with no platform "
                "handle — nothing honest to hold")
        twin = _twin()
        if twin is not None:
            return twin
        _cap_gate()
        return library.add_item(
            kind="sticker", path="", file_ids=file_ids,
            tags=["sticker"], source="auto-collect",
            origin=origin, sha=sha, by_reference=True,
            note=("a .tgs (Lottie) sticker — held by platform "
                  "reference; I don't render Lottie, so the "
                  "handle is the honest copy"))
    _cap_gate()

    dest_dir = Path(media_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    note = ""
    if fmt in ("webp", "webm"):
        dest = dest_dir / f"stk_{sha[:16]}.{fmt}"
        if not dest.exists():
            import shutil

            shutil.copyfile(src, dest)
    else:
        # Another raster shape (png/jpg photo-sticker): the
        # conversion organ normalizes it to a real WebP.
        from . import media_convert

        try:
            made = media_convert.image_to_sticker(
                src, out_dir=dest_dir)
        except media_convert.ConversionError as exc:
            raise CaptureError(
                "that media isn't a sticker I can keep: "
                f"{exc}") from exc
        dest = dest_dir / f"stk_{sha[:16]}.webp"
        made = Path(made)
        if made != dest:
            import shutil

            shutil.move(str(made), str(dest))
        fmt = "webp"
        note = "normalized to WebP from the original image"
    return library.add_item(
        kind="sticker", path=str(dest), file_ids=file_ids,
        tags=["sticker"], source="auto-collect", origin=origin,
        sha=sha, note=note)


# ── GIF providers (seed sources, health-checked) ─────────────────

_STAND_DOWN_AFTER = 3     # agency/sourcehealth semantics
_DISABLE_AFTER = 6
_STAND_DOWN_S = 300.0


class ProviderHealth:
    """The sourcehealth breaker, in miniature: consecutive
    failures stand a source down for a spell, a longer streak
    disables it, any success restores it.  A source that
    doesn't work is worse than no source."""

    def __init__(self) -> None:
        self._state: dict[str, dict[str, Any]] = {}

    def available(self, name: str, *,
                  now: float | None = None) -> bool:
        st = self._state.get(name) or {}
        if st.get("disabled"):
            return False
        until = float(st.get("stood_down_until") or 0.0)
        return (now if now is not None else time.time()) >= until

    def note(self, name: str, ok: bool, *,
             now: float | None = None) -> None:
        now = now if now is not None else time.time()
        st = self._state.setdefault(
            name, {"fails": 0, "stood_down_until": 0.0,
                   "disabled": False})
        if ok:
            st.update(fails=0, stood_down_until=0.0, disabled=False)
            return
        st["fails"] = int(st.get("fails") or 0) + 1
        if st["fails"] >= _DISABLE_AFTER:
            st["disabled"] = True
        elif st["fails"] >= _STAND_DOWN_AFTER:
            st["stood_down_until"] = now + _STAND_DOWN_S

    def status(self, name: str) -> dict[str, Any]:
        return dict(self._state.get(name) or {"fails": 0})


def _http_json(url: str, *, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url, headers={"User-Agent": "nomorals-expression/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _http_bytes(url: str, *, timeout: float = 30.0,
                cap: int = 20 * 1024 * 1024) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": "nomorals-expression/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(cap + 1)
    if len(data) > cap:
        raise ValueError("media exceeds the 20MB library cap")
    return data


class TenorProvider:
    """Tenor GIF search (a configured API key is required —
    Tenor has no keyless tier; without one this source simply
    never enters the chain)."""

    name = "tenor"

    def __init__(self, api_key: str, *,
                 fetcher: Callable[[str], dict[str, Any]] | None = None
                 ) -> None:
        self.api_key = str(api_key or "")
        self._fetch = fetcher or _http_json

    def search(self, query: str, *, limit: int = 4
               ) -> list[dict[str, Any]]:
        if not self.api_key:
            return []
        url = ("https://tenor.googleapis.com/v2/search?"
               + urllib.parse.urlencode({
                   "q": query, "key": self.api_key,
                   "limit": max(1, limit), "media_filter": "mp4,gif",
                   "contentfilter": "medium"}))
        data = self._fetch(url)
        out: list[dict[str, Any]] = []
        for row in data.get("results") or []:
            formats = row.get("media_formats") or {}
            pick = formats.get("tinymp4") or formats.get("mp4") \
                or formats.get("gif") or {}
            if pick.get("url"):
                out.append({"url": str(pick["url"]),
                            "title": str(row.get("title") or query),
                            "kind": "gif"})
        return out


class GiphyProvider:
    """Giphy GIF search (configured API key, like Tenor)."""

    name = "giphy"

    def __init__(self, api_key: str, *,
                 fetcher: Callable[[str], dict[str, Any]] | None = None
                 ) -> None:
        self.api_key = str(api_key or "")
        self._fetch = fetcher or _http_json

    def search(self, query: str, *, limit: int = 4
               ) -> list[dict[str, Any]]:
        if not self.api_key:
            return []
        url = ("https://api.giphy.com/v1/gifs/search?"
               + urllib.parse.urlencode({
                   "api_key": self.api_key, "q": query,
                   "limit": max(1, limit), "rating": "pg-13"}))
        data = self._fetch(url)
        out: list[dict[str, Any]] = []
        for row in data.get("data") or []:
            images = row.get("images") or {}
            pick = images.get("fixed_height") or images.get("original") or {}
            mp4 = pick.get("mp4") or ""
            url_out = mp4 or pick.get("url") or ""
            if url_out:
                out.append({"url": str(url_out),
                            "title": str(row.get("title") or query),
                            "kind": "gif"})
        return out


class CataasSearchProvider:
    """cataas.com tag search — the keyless general seed
    (verified live 2026-11-11: ``/api/cats?tags=<word>``
    answers JSON rows, the GIF rows carry
    ``mimetype: image/gif``, and ``/cat/<id>`` serves the
    real GIF bytes).  Real-life content, no key, no account:
    the query's words are cataas tags, and only rows the
    catalogue itself marks as GIFs are offered — a still
    never rides this chain.  Sparse by nature (most cat
    photos don't move), so it sits last in the chain: the
    honest general rung before her own studio floor."""

    name = "cataas"

    def __init__(self, *,
                 fetcher: Callable[[str], Any] | None = None
                 ) -> None:
        self._fetch = fetcher or _http_json

    def search(self, query: str, *, limit: int = 4
               ) -> list[dict[str, Any]]:
        words = [w for w in re.split(
            r"[^a-z0-9]+", str(query or "").lower()) if w]
        candidates: list[str] = []
        if len(words) > 1:
            candidates.append(" ".join(words))
        candidates.extend(words)
        seen: set[str] = set()
        for tag in candidates:
            if tag in seen:
                continue
            seen.add(tag)
            url = ("https://cataas.com/api/cats?"
                   + urllib.parse.urlencode(
                       {"tags": tag, "limit": 50}))
            data = self._fetch(url)
            rows = data if isinstance(data, list) else []
            out: list[dict[str, Any]] = []
            for row in rows:
                if not isinstance(row, dict) or not row.get("id"):
                    continue
                if row.get("mimetype") != "image/gif":
                    continue
                title = " ".join(
                    str(t) for t in row.get("tags") or []) or query
                out.append({
                    "url": f"https://cataas.com/cat/{row['id']}",
                    "title": title, "kind": "gif"})
            if out:
                return out[:max(1, int(limit))]
        return []

    def fetch(self, category: str) -> dict[str, Any]:
        hits = self.search(str(category), limit=1)
        if hits:
            return hits[0]
        return {"url": "", "title": str(category), "kind": "gif"}


class RegisteredSearchProvider:
    """One runtime-registered source (her source registry,
    ``anime/registered_sources``) wearing the provider shape:
    the spec's URL template + declared response shape, read
    live.  Outcomes are reported back through ``note`` (the
    registry's journal) when the chain builder wired one —
    a registered source that keeps failing is stood down
    and disabled THERE, not just in this process."""

    def __init__(self, spec: dict[str, Any], *,
                 keys: dict[str, str] | None = None,
                 fetcher: Callable[[str], Any] | None = None,
                 note: Callable[..., None] | None = None) -> None:
        self.spec = dict(spec or {})
        self.name = str(self.spec.get("name") or "registered")
        self._keys = {str(k): str(v)
                      for k, v in (keys or {}).items()}
        self._fetch = fetcher or _http_json
        self._note = note

    @property
    def registry_name(self) -> str:
        return self.name

    def _url_for(self, query: str, limit: int) -> str:
        url = str(self.spec.get("url") or "")
        if "{query}" in url:
            return url.replace(
                "{query}", urllib.parse.quote(str(query or "")))
        shape = str(self.spec.get("shape") or "")
        key = str(self.spec.get("key") or "")
        keyval = self._keys.get(key, "")
        params: dict[str, Any] = {}
        if shape == "tenor":
            params = {"q": query, "key": keyval,
                      "limit": max(1, limit),
                      "media_filter": "mp4,gif",
                      "contentfilter": "medium"}
        elif shape == "giphy":
            params = {"api_key": keyval, "q": query,
                      "limit": max(1, limit), "rating": "pg-13"}
        elif shape == "cataas":
            words = [w for w in re.split(
                r"[^a-z0-9]+", str(query or "").lower()) if w]
            params = {"tags": words[0] if words else str(query),
                      "limit": 50}
        else:
            params = {"q": query}
            if key and keyval:
                params[str(self.spec.get("key_param") or "key")] \
                    = keyval
        sep = "&" if "?" in url else "?"
        return url + sep + urllib.parse.urlencode(params)

    def _extract(self, data: Any, query: str
                 ) -> list[dict[str, Any]]:
        shape = str(self.spec.get("shape") or "")
        out: list[dict[str, Any]] = []

        def add(url: Any, title: Any = "") -> None:
            if isinstance(url, str) and url:
                out.append({"url": url,
                            "title": str(title or query),
                            "kind": "gif"})

        if shape == "tenor":
            for row in (data or {}).get("results") or [] \
                    if isinstance(data, dict) else []:
                formats = row.get("media_formats") or {}
                pick = formats.get("tinymp4") or formats.get("mp4") \
                    or formats.get("gif") or {}
                add(pick.get("url"), row.get("title"))
        elif shape == "giphy":
            for row in (data or {}).get("data") or [] \
                    if isinstance(data, dict) else []:
                images = row.get("images") or {}
                pick = images.get("fixed_height") \
                    or images.get("original") or {}
                add(pick.get("mp4") or pick.get("url"),
                    row.get("title"))
        elif shape == "cataas":
            for row in data if isinstance(data, list) else []:
                if isinstance(row, dict) and row.get("id") \
                        and row.get("mimetype") == "image/gif":
                    add(f"https://cataas.com/cat/{row['id']}",
                        " ".join(str(t)
                                 for t in row.get("tags") or []))
        elif shape == "nekosapi":
            for row in data if isinstance(data, list) else []:
                if isinstance(row, dict) \
                        and str(row.get("rating") or "") == "safe":
                    add(row.get("url"))
        elif shape in ("nekos.best", "results-url"):
            for row in (data or {}).get("results") or [] \
                    if isinstance(data, dict) else []:
                if isinstance(row, dict):
                    add(row.get("url"),
                        row.get("anime_name") or row.get("title"))
        elif shape == "randomfox":
            if isinstance(data, dict):
                add(data.get("image"))
        elif shape == "url-list":
            for row in data if isinstance(data, list) else []:
                if isinstance(row, str):
                    add(row)
                elif isinstance(row, dict):
                    add(row.get("url"), row.get("title"))
        else:  # waifu.pics and any single-{"url"} answer
            if isinstance(data, dict):
                add(data.get("url"), data.get("title"))
        return out

    def search(self, query: str, *, limit: int = 4
               ) -> list[dict[str, Any]]:
        key = str(self.spec.get("key") or "")
        if key and not self._keys.get(key):
            return []
        try:
            data = self._fetch(self._url_for(query, limit))
        except Exception as exc:  # noqa: BLE001 - noted, re-raised
            if self._note is not None:
                self._note(self.name, False, error=str(exc))
            raise
        out = self._extract(data, query)
        if out and self._note is not None:
            self._note(self.name, True)
        return out[:max(1, int(limit))]

    def fetch(self, category: str) -> dict[str, Any]:
        hits = self.search(str(category), limit=1)
        if hits:
            return hits[0]
        return {"url": "", "title": str(category), "kind": "gif"}


def default_providers(*, tenor_key: str = "", giphy_key: str = "",
                      extra: Any = (),
                      registry: Any = None,
                      registry_keys: dict[str, str] | None = None
                      ) -> list[Any]:
    """The seed chain, ONE list for every search-shaped GIF
    surface (/gif, the moments, the reactions' general rung):
    keyed providers that are configured, caller-supplied
    sources (the settings hook), the runtime source
    registry's gif-chain specs, and the keyless general seed
    (cataas).  The registry is read at build time — a source
    registered at runtime joins the next chain built, beside
    the settings entries, never as a second list."""
    out: list[Any] = []
    if tenor_key:
        out.append(TenorProvider(tenor_key))
    if giphy_key:
        out.append(GiphyProvider(giphy_key))
    out.extend(extra or ())
    if registry is not None:
        keys = {"tenor": str(tenor_key or ""),
                "giphy": str(giphy_key or "")}
        keys.update({str(k): str(v)
                     for k, v in (registry_keys or {}).items()})
        note = getattr(registry, "note_result", None)
        for spec in registry.specs("gif"):
            out.append(RegisteredSearchProvider(
                spec, keys=keys, note=note))
    out.append(CataasSearchProvider())
    return out


def download_to_library(url: str, dest_dir: Path | str, *,
                        fetcher: Callable[[str], bytes] | None = None
                        ) -> Path:
    """Fetch one provider result into the library's media dir,
    content-named.  Raises on failure — the caller records the
    provider's health from the outcome."""
    data = (fetcher or _http_bytes)(url)
    ext = ".mp4" if ".mp4" in url.split("?")[0] else ".gif"
    digest = hashlib.sha256(data).hexdigest()[:16]
    dest = Path(dest_dir) / f"gif_{digest}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(data)
    return dest


# ── reaction GIF providers (keyless category seeds) ──────────────

class WaifuPicsProvider:
    """waifu.pics reaction GIFs — a keyless category API: one
    GET per category answers ``{"url": …}``.  Its SFW category
    list is the per-emotion command set's primary seed (the
    FEI XMD reaction menu is this shape).  Category APIs are
    not search APIs — ``search`` honestly returns nothing, so
    the moment chain walks past this source untouched."""

    name = "waifu.pics"

    def __init__(self, *,
                 fetcher: Callable[[str], dict[str, Any]] | None = None
                 ) -> None:
        self._fetch = fetcher or _http_json

    def fetch(self, category: str) -> dict[str, Any]:
        data = self._fetch(
            "https://api.waifu.pics/sfw/" + str(category))
        url = str((data or {}).get("url") or "")
        return {"url": url, "title": str(category), "kind": "gif"}

    def search(self, query: str, *, limit: int = 4
               ) -> list[dict[str, Any]]:
        return []


class NekosBestProvider:
    """nekos.best reaction GIFs — the second seed: one GET per
    category answers ``{"results": [{"url": …,
    "anime_name": …}]}``.  Its action categories cover the
    emotions waifu.pics doesn't carry (baka, pout, stare…)."""

    name = "nekos.best"

    def __init__(self, *,
                 fetcher: Callable[[str], dict[str, Any]] | None = None
                 ) -> None:
        self._fetch = fetcher or _http_json

    def fetch(self, category: str) -> dict[str, Any]:
        data = self._fetch(
            "https://nekos.best/api/v2/" + str(category))
        rows = (data or {}).get("results") or []
        first = rows[0] if rows else {}
        return {"url": str(first.get("url") or ""),
                "title": str(first.get("anime_name") or category),
                "kind": "gif"}

    def search(self, query: str, *, limit: int = 4
               ) -> list[dict[str, Any]]:
        return []


def default_reaction_providers() -> list[Any]:
    """The keyless reaction chain, in seed order.  The two
    seeds are ANIME by table — the per-emotion categories
    only exist there — and they are not the whole chain:
    ``reaction_gif`` walks this chain first, then the
    service's general provider chain (``default_providers``:
    keyed Tenor/Giphy, registered sources, the keyless
    cataas seed), then the library, then her studio floor.
    The health breaker sheds a dead seed and the floors
    stay."""
    return [WaifuPicsProvider(), NekosBestProvider()]


# ── the per-emotion reaction commands (FEI gap wave C) ───────────

_WP = "waifu.pics"
_NB = "nekos.best"

#: command → its seed chain ((provider, category), … in the
#: order tried), the caption's verb phrases, and its glyph.
#: ``obj`` is the targeted phrase ("Ada " + obj + " 💞");
#: a transitive command's solo form borrows ``obj`` with
#: Devon as actor, an intransitive one uses ``plain``.
#: Every category named here is a REAL category of its
#: source (the canonical waifu.pics SFW / nekos.best v2
#: lists) — a command whose emotion neither source carries
#: is not shipped at all (see the wave report: think, love),
#: and a name Devon already owns for another job is never
#: hijacked (kick = member moderation, kill = the conflict
#: system; the FEI reactions of those names stay unshipped).
REACTION_GIFS: dict[str, dict[str, Any]] = {
    "awoo": {"sources": ((_WP, "awoo"),),
             "obj": "awoos at {obj}", "plain": "awoos",
             "transitive": False, "emoji": "🐺"},
    "baka": {"sources": ((_NB, "baka"),),
             "obj": "calls {obj} a baka", "plain": "",
             "transitive": True, "emoji": "💢"},
    "bite": {"sources": ((_WP, "bite"), (_NB, "bite")),
             "obj": "bites {obj}", "plain": "",
             "transitive": True, "emoji": "😬"},
    "blush": {"sources": ((_WP, "blush"), (_NB, "blush")),
              "obj": "blushes at {obj}", "plain": "blushes",
              "transitive": False, "emoji": "😊"},
    "bonk": {"sources": ((_WP, "bonk"),),
             "obj": "bonks {obj}", "plain": "",
             "transitive": True, "emoji": "🔨"},
    "bored": {"sources": ((_NB, "bored"),),
              "obj": "yawns at {obj}", "plain": "is bored",
              "transitive": False, "emoji": "🥱"},
    "bully": {"sources": ((_WP, "bully"),),
              "obj": "bullies {obj}", "plain": "",
              "transitive": True, "emoji": "😈"},
    "cringe": {"sources": ((_WP, "cringe"),),
               "obj": "cringes at {obj}", "plain": "cringes",
               "transitive": False, "emoji": "😖"},
    "cry": {"sources": ((_WP, "cry"), (_NB, "cry")),
            "obj": "cries beside {obj}", "plain": "cries",
            "transitive": False, "emoji": "😭"},
    "cuddle": {"sources": ((_WP, "cuddle"), (_NB, "cuddle")),
               "obj": "cuddles {obj}", "plain": "",
               "transitive": True, "emoji": "🥰"},
    "dance": {"sources": ((_WP, "dance"), (_NB, "dance")),
              "obj": "dances with {obj}", "plain": "dances",
              "transitive": False, "emoji": "💃"},
    "facepalm": {"sources": ((_NB, "facepalm"),),
                 "obj": "facepalms at {obj}", "plain": "facepalms",
                 "transitive": False, "emoji": "🤦"},
    "feed": {"sources": ((_NB, "feed"),),
             "obj": "feeds {obj}", "plain": "",
             "transitive": True, "emoji": "🍜"},
    "glomp": {"sources": ((_WP, "glomp"),),
              "obj": "glomps {obj}", "plain": "",
              "transitive": True, "emoji": "🤗"},
    "handhold": {"sources": ((_WP, "handhold"), (_NB, "handhold")),
                 "obj": "holds hands with {obj}",
                 "plain": "holds out a hand",
                 "transitive": False, "emoji": "🫶"},
    "handshake": {"sources": ((_NB, "handshake"),),
                  "obj": "shakes hands with {obj}",
                  "plain": "offers a handshake",
                  "transitive": False, "emoji": "🤝"},
    "happy": {"sources": ((_WP, "happy"), (_NB, "happy")),
              "obj": "smiles at {obj}", "plain": "is happy",
              "transitive": False, "emoji": "☺️"},
    "highfive": {"sources": ((_WP, "highfive"), (_NB, "highfive")),
                 "obj": "high-fives {obj}", "plain": "",
                 "transitive": True, "emoji": "✋"},
    "hug": {"sources": ((_WP, "hug"), (_NB, "hug")),
            "obj": "hugs {obj}", "plain": "",
            "transitive": True, "emoji": "💞"},
    "kiss": {"sources": ((_WP, "kiss"), (_NB, "kiss")),
             "obj": "kisses {obj}", "plain": "",
             "transitive": True, "emoji": "💋"},
    "laugh": {"sources": ((_NB, "laugh"),),
              "obj": "laughs at {obj}", "plain": "laughs",
              "transitive": False, "emoji": "😂"},
    "lick": {"sources": ((_WP, "lick"),),
             "obj": "licks {obj}", "plain": "",
             "transitive": True, "emoji": "😛"},
    "nom": {"sources": ((_WP, "nom"), (_NB, "nom")),
            "obj": "noms {obj}", "plain": "",
            "transitive": True, "emoji": "😋"},
    "pat": {"sources": ((_WP, "pat"), (_NB, "pat")),
            "obj": "pats {obj}", "plain": "",
            "transitive": True, "emoji": "🫳"},
    "poke": {"sources": ((_WP, "poke"), (_NB, "poke")),
             "obj": "pokes {obj}", "plain": "",
             "transitive": True, "emoji": "👉"},
    "pout": {"sources": ((_NB, "pout"),),
             "obj": "pouts at {obj}", "plain": "pouts",
             "transitive": False, "emoji": "😤"},
    "shrug": {"sources": ((_NB, "shrug"),),
              "obj": "shrugs at {obj}", "plain": "shrugs",
              "transitive": False, "emoji": "🤷"},
    "slap": {"sources": ((_WP, "slap"), (_NB, "slap")),
             "obj": "slaps {obj}", "plain": "",
             "transitive": True, "emoji": "🖐️"},
    "sleep": {"sources": ((_NB, "sleep"),),
              "obj": "sleeps beside {obj}", "plain": "sleeps",
              "transitive": False, "emoji": "😴"},
    "smile": {"sources": ((_WP, "smile"), (_NB, "smile")),
              "obj": "smiles at {obj}", "plain": "smiles",
              "transitive": False, "emoji": "😄"},
    "smug": {"sources": ((_WP, "smug"), (_NB, "smug")),
             "obj": "looks smug at {obj}", "plain": "looks smug",
             "transitive": False, "emoji": "😏"},
    "stare": {"sources": ((_NB, "stare"),),
              "obj": "stares at {obj}", "plain": "stares",
              "transitive": False, "emoji": "👀"},
    "thumbsup": {"sources": ((_NB, "thumbsup"),),
                 "obj": "gives {obj} a thumbs up", "plain": "",
                 "transitive": True, "emoji": "👍"},
    "tickle": {"sources": ((_NB, "tickle"),),
               "obj": "tickles {obj}", "plain": "",
               "transitive": True, "emoji": "🤣"},
    "wave": {"sources": ((_WP, "wave"), (_NB, "wave")),
             "obj": "waves at {obj}", "plain": "waves",
             "transitive": False, "emoji": "👋"},
    "wink": {"sources": ((_WP, "wink"), (_NB, "wink")),
             "obj": "winks at {obj}", "plain": "winks",
             "transitive": False, "emoji": "😉"},
    "yeet": {"sources": ((_WP, "yeet"), (_NB, "yeet")),
             "obj": "yeets {obj}", "plain": "",
             "transitive": True, "emoji": "🙌"},
}

#: Every per-emotion reaction command name.
REACTION_GIF_COMMANDS: frozenset[str] = frozenset(REACTION_GIFS)

#: Commands whose handlers answer by SENDING media through
#: the expression path (the moments' send, a steal, a made
#: sticker…): for these, an empty text result from the
#: handler means "the media WAS the reply" — the only shape
#: their success takes.  The control path's never-empty law
#: (register #32) reads this set: a media kind's silence is a
#: delivery, never the /sudo defect.
MEDIA_DELIVERED_KINDS: frozenset[str] = frozenset(
    {"steal", "sticker", "convert", "gif", "react",
     # /emoji answers in text when the table has the emoji;
     # when it CREATES one, the made sticker is the reply and
     # the handler's "" is a delivery, same contract.
     "emoji",
     # the wave-D image one-shots: /dog /cat /fox /meme /nasa
     # /pokemon answer by attaching the picture, caption riding
     # it — the same delivery contract as the kinds above.
     "dog", "cat", "fox", "meme", "nasa", "pokemon",
     # /quote answers by attaching its rendered PNG card
     # (2026-11-10) — the same delivery contract again.
     "quote",
     # the wave-E makers: the quote cards, /removebg, /qr and
     # /couplepp (+ /pp) answer by attaching their render or
     # cutout — the same delivery contract again.
     "qcard", "canvasquote", "iqc", "wndwqute", "meme2",
     "fakemsg", "fakettc", "nokiamsg", "fakeff", "fakeffduo",
     "ffgirl", "removebg", "qr", "couplepp", "pp",
     # the later media makers answer the same way — the edited
     # photo / product shot / flyer IS the reply, "" on success;
     # without these rows a successful send drew a false
     # "produced no reply" bug line after the picture.
     "imgedit", "productshot", "flyer",
     # the download family (presentation law, 2026-11-05): /play,
     # /download, /tiktok, /instagram, /spotify and /aio answer by
     # sending their own ONE ack message and editing it as the job
     # runs — the handler's empty text means the ack already
     # posted, the same delivery contract as the kinds above.
     "play", "download", "tiktok", "ttdl", "instagram",
     "spotify", "aio",
     # /mock answers by attaching its rendered phone-screen
     # PNG — the same delivery contract again.
     "mock"})


def reaction_caption(command: str, *, actor: str, target: str = "",
                     owner: bool = False) -> str:
    """The caption riding a reaction GIF.  Targeted: "Ada
    hugs Bola 💞".  Solo, Devon is the actor: "Devon hugs
    you 💞" when the owner summons it on himself, "Devon
    hugs Ada 💞" for a member's transitive solo, "Devon
    dances 💃" for a one-person reaction."""
    entry = REACTION_GIFS.get(str(command or "").strip().lower())
    if entry is None:
        return ""
    emoji = str(entry["emoji"])
    actor = str(actor or "").strip() or "Someone"
    target = str(target or "").strip()
    if target:
        return f"{actor} {entry['obj'].format(obj=target)} {emoji}"
    if entry["transitive"]:
        obj = "you" if owner else actor
        return f"Devon {entry['obj'].format(obj=obj)} {emoji}"
    return f"Devon {entry['plain']} {emoji}"


def _sniff_animation(data: bytes) -> tuple[str, str] | None:
    """(extension, library kind) for REAL animation bytes —
    the magic decides, never the URL's claim: GIF, MP4 (an
    animation on the chat platforms), WebM, animated-capable
    WebP.  A still image (PNG/JPEG) is not an animation and
    never rides a reaction command."""
    head = bytes(data or b"")[:16]
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return (".gif", "gif")
    if head[4:8] == b"ftyp":
        return (".mp4", "gif")
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return (".webm", "video")
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return (".webp", "sticker")
    return None


def _store_media_bytes(data: bytes, ext: str,
                       dest_dir: Path | str) -> Path:
    """Hold fetched bytes in the media dir, content-named —
    the twin of download_to_library for bytes already in
    hand (the reaction path sniffs before it stores)."""
    digest = hashlib.sha256(data).hexdigest()[:16]
    dest = Path(dest_dir) / f"gif_{digest}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(data)
    return dest


# ── moments ──────────────────────────────────────────────────────

#: Moment → (library tags, moods).  The moment vocabulary is
#: the hook layer's whole vocabulary: hosts name a moment,
#: never a file.
MOMENT_TAGS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "welcome": (("welcome", "wave", "hello", "hi"),
                ("welcoming", "happy")),
    "quest_complete": (("celebration", "party", "win", "quest"),
                       ("celebrate",)),
    "jackpot": (("jackpot", "money", "celebration", "rich"),
                ("celebrate", "rich")),
    "season_podium": (("trophy", "champion", "celebration", "win"),
                      ("celebrate",)),
    "duel_win": (("win", "victory", "celebration", "duel"),
                 ("celebrate",)),
    "estate_milestone": (("house", "keys", "celebration", "estate"),
                         ("celebrate",)),
    "ban": (("ban", "hammer", "justice"),
            ("ban",)),
    "mute": (("mute", "quiet", "silence", "shush"),
             ("mute",)),
    "kick": (("kick", "boot", "out"),
             ("kick",)),
    "warn": (("warn", "warning", "careful", "watch out"),
             ("warn",)),
    # The rest of the admin family (audit N2): every enforcement
    # act has its own moment, so its own visual.  Each moment's
    # mood IS its name — the old shared ("strict",) mood made
    # mute/kick/warn/ban render one identical happy face.  The
    # tag sets are DISJOINT across admin moments on purpose:
    # pick() scores tag overlap, so a shared word ("goodbye"
    # on ban+kick, "free" on unmute+unban, "clean" on
    # reactwipe+purge) would let one act wear its sibling's
    # visual.  The moment's own name is always its first tag,
    # so /gif <moment> still finds its visuals.
    "unmute": (("unmute", "speak", "voice"),
               ("unmute",)),
    "unban": (("unban", "return", "welcome back"),
              ("unban",)),
    "restrict": (("restrict", "locked", "limited"),
                 ("restrict",)),
    "reactwipe": (("reactwipe", "wipe", "reactions", "clean"),
                  ("reactwipe",)),
    "rmdeleted": (("rmdeleted", "deleted"),
                  ("rmdeleted",)),
    "rminactive": (("rminactive", "inactive"),
                   ("rminactive",)),
    "purge": (("purge", "delete", "gone"),
              ("purge",)),
    "slowmode": (("slowmode", "slow", "calm"),
                 ("slowmode",)),
    "pin": (("pin", "pinned", "bookmark"),
            ("pin",)),
    "unpin": (("unpin", "unpinned"),
              ("unpin",)),
    "celebration": (("celebration", "party", "win"),
                    ("celebrate",)),
}

#: Enforcement moments (audit N2, owner 2026-11-11): an admin
#: act's own visual.  Two rules ride this set in ``_fire``:
#: they bypass the shared celebration cooldown (enforcement is
#: not ambience — a mute must not queue behind a /gif), and
#: they pick caption-capable kinds only (animation/gif/image/
#: video — never a sticker, whose caption the Telegram Bot API
#: drops, which would lose the reply's words).
ADMIN_MOMENTS: frozenset[str] = frozenset({
    "mute", "unmute", "ban", "unban", "kick", "warn", "restrict",
    "reactwipe", "rmdeleted", "rminactive", "purge", "slowmode",
    "pin", "unpin"})
ADMIN_MEDIA_KINDS: frozenset[str] = frozenset(
    {"animation", "gif", "image", "video"})

#: Provider search phrases per moment — verified against
#: Tenor's live index 2026-11-25. Each phrase is a tag/phrase
#: Tenor actually indexes GIFs under: "shush" → the "Shush Be
#: Quiet" GIFs (tags shush / be quiet / shh / silence), "kick
#: out" → the "Get Out Kick" GIFs (tags Kick Out / booted /
#: Kicked Out), "ban hammer" → the Pudgy Penguins ban-hammer
#: GIFs (tags ban / banned / banhammer), "speak up" → the
#: "Speak On It Speak Up" GIFs, "welcome back" → the Welcome
#: Back GIFs, "watch out" → the "Be Careful Watch Out" GIFs
#: (tags Watch Out / Be Careful / warning / beware), "slow
#: sloth" → the "Sloth Slow" GIFs. GIPHY shares the keyword
#: model, so the same phrases apply there. Moments without an
#: entry keep the bare tag join ("restrict locked", "purge
#: delete") — no phrase is claimed without a live index
#: behind it, and the table holds phrases, never URLs: the
#: provider still chooses the GIF.
MOMENT_PROVIDER_QUERIES: dict[str, str] = {
    "mute": "shush",
    "kick": "kick out",
    "ban": "ban hammer",
    "unmute": "speak up",
    "unban": "welcome back",
    "warn": "watch out",
    "slowmode": "slow sloth",
}

#: Distinct provider GIFs a moment's shelf grows to before
#: the fetch discipline stops asking (rotation floor): with
#: fewer than this many shelved, a fire consults the provider
#: again for a fresh one; at the floor the shelf rotates on
#: its own (pick() excludes the room's last two) and no more
#: searches are spent.
ROTATION_FLOOR = 3


def provider_query_for(moment: str, tags: tuple[str, ...]) -> str:
    """The provider search phrase for a moment: the proven
    phrase where one exists, else the tag join."""
    hit = MOMENT_PROVIDER_QUERIES.get(str(moment or ""))
    if hit:
        return hit
    return " ".join(tags[:2]) or "celebration"


def studio_variant_palettes(palette: str) -> list[str]:
    """Three palettes for the studio floor's variants: the
    moment's own first, then the next two in the studio's
    palette order (wrapping) — same face, visibly different
    GIF, so the no-key floor rotates instead of pinning one
    file per moment."""
    from . import emoji_studio

    order = list(emoji_studio.PALETTES)
    own = str(palette or "gold")
    if own not in order:
        return ["gold", "blue", "teal"]
    start = order.index(own)
    return [order[(start + k) % len(order)] for k in range(3)]


#: Moments whose studio floor is an animation (the reply's
#: words ride as its caption): the admin moments plus the
#: celebration list. Everything else renders a sticker.
ANIMATION_MOMENTS: frozenset[str] = ADMIN_MOMENTS | frozenset({
    "celebration", "quest_complete", "jackpot", "season_podium",
    "win", "welcome", "party"})

#: Moments that NEVER carry media, at any setting.  EMPTY —
#: and the emptiness is a recorded decision, not an omission.
#: The expression pass put warn here ("a warning is a
#: record, not a show", citing §31 tone discipline), but
#: that line was pass-era text: §31 quotes the owner only
#: that COMMISERATION ON BANS stays text, and §21 — his own
#: order — has her expressive on every surface.  On
#: 2026-11-11 he named the dry moderation commands himself
#: ("mute ban and the rest got no stickers nor gifs not even
#: images"), and the latest explicit word wins: warn fires
#: like the rest.  The mechanism stays for any moment a
#: future owner order names dry.
DRY_MOMENTS = frozenset()

_CELEBRATION_MOMENTS = frozenset({
    "quest_complete", "jackpot", "season_podium", "duel_win",
    "estate_milestone", "celebration"})

DEFAULT_COOLDOWN_S = 25.0


def classify_notice_moment(text: str) -> str:
    """Which moment (if any) a surface notice line belongs to:
    the surface's own icon vocabulary names it — 🎉 + 'quest
    complete' is a quest, 🏆 + 'champions' is a podium.  Any
    other notice is just a notice (no media)."""
    text = str(text or "")
    low = text.lower()
    if "quest complete" in low:
        return "quest_complete"
    if "champions" in low and "season" in low:
        return "season_podium"
    if "jackpot" in low and ("🎉" in text or "won" in low
                             or "takes" in low):
        return "jackpot"
    return ""


class ExpressionService:
    """Fires moments: settings + cooldown + library/providers
    → one media send through the caller's callable.  Every
    outcome is a plain dict — ``sent`` says what ACTUALLY
    happened and ``reason`` says why when it didn't."""

    def __init__(self, library: ExpressionLibrary, *,
                 providers: Any = (),
                 media_dir: Path | str = "",
                 health: ProviderHealth | None = None,
                 rng: random.Random | None = None,
                 clock: Callable[[], float] = time.time,
                 cooldown_s: float = DEFAULT_COOLDOWN_S,
                 reaction_providers: Any = None,
                 bytes_fetcher: Callable[[str], bytes] | None = None,
                 pool_client: Any = None
                 ) -> None:
        self.library = library
        self.providers = list(providers or ())
        self.media_dir = Path(media_dir) if media_dir else None
        # The unified picture pool (anime/sources), when the
        # runtime wires one: /gif walks its "gif" kind as a
        # rung — the same seeds + registry the picture
        # commands draw from, instead of a GIF-only island.
        self.pool_client = pool_client
        self.health = health or ProviderHealth()
        self.rng = rng or random.Random()
        self.clock = clock
        self.cooldown_s = float(cooldown_s)
        # The reaction commands' own seed chain + the byte
        # fetcher behind it (injectable, like every provider
        # fetcher here — tests never touch the network).
        self.reaction_providers = list(
            default_reaction_providers() if reaction_providers is None
            else reaction_providers)
        self.bytes_fetcher = bytes_fetcher or _http_bytes
        #: Moments whose provider shelf is exhausted for this
        #: process: the provider had nothing new left for the
        #: moment (same results, all shelved, or a twin) — the
        #: thin-shelf fetch stops asking until a restart, and
        #: the shelf rotates as it stands.
        self._provider_exhausted: set[str] = set()

    # -- gating, in the group's own terms ----------------------
    def _allowed(self, moment: str,
                 settings: dict[str, Any] | None) -> str:
        """'' when the moment may fire under the group's
        expression settings, else the reason it may not."""
        block = settings or {}
        if moment in DRY_MOMENTS:
            return "dry by design"
        if block.get("enabled", True) is False:
            return "expression off in this group"
        level = str(block.get("gifs") or "normal").lower()
        if level == "off":
            return "gifs off in this group"
        if moment == "welcome" \
                and block.get("welcome_media", True) is False:
            return "welcome media off in this group"
        if moment == "ban":
            if block.get("ban_theatre", True) is False:
                return "ban theatre off in this group"
            if level == "low":
                return "gifs set to low — celebrations only"
        return ""

    # -- media choice -------------------------------------------
    def _send_kind(self, item: dict[str, Any],
                   platform: str) -> str:
        kind = str(item.get("kind") or "gif")
        if platform.startswith("telegram") and kind == "gif":
            return "animation"
        return kind

    def _fetch_from_providers(self, tags: tuple[str, ...],
                              moment: str = ""
                              ) -> dict[str, Any] | None:
        """Walk the healthy seed chain for the moment's first
        good tag; a fetched GIF JOINS the library (the library
        grows from use, not just from steals). With a moment,
        the search uses the moment's proven phrase (see
        MOMENT_PROVIDER_QUERIES) and prefers a result the
        library does not already hold — the same search
        returns the same results every time, so an
        unfiltered rng.choice re-shelves the same GIF and
        the rotation never starts."""
        if not self.providers or self.media_dir is None:
            return None
        query = provider_query_for(moment, tags) if moment \
            else " ".join(tags[:2]) or "celebration"
        shelved = {str(item.get("origin") or "")
                   for item in self.library.items} - {""}
        for provider in self.providers:
            name = str(getattr(provider, "name", "?"))
            if not self.health.available(name, now=self.clock()):
                continue
            try:
                results = provider.search(query, limit=4)
            except Exception as exc:  # noqa: BLE001 - a dead source sheds
                _log.debug("expression provider %s failed: %s",
                           name, exc)
                self.health.note(name, False, now=self.clock())
                continue
            if not results:
                continue
            self.health.note(name, True, now=self.clock())
            fresh = [r for r in results
                     if str(r.get("url") or "") not in shelved]
            hit = self.rng.choice(fresh or list(results))
            try:
                path = download_to_library(
                    str(hit["url"]), self.media_dir)
            except Exception as exc:  # noqa: BLE001
                _log.debug("expression download failed: %s", exc)
                self.health.note(name, False, now=self.clock())
                continue
            return self.library.add_item(
                kind=str(hit.get("kind") or "gif"), path=str(path),
                tags=tags, source=f"provider:{name}",
                origin=str(hit.get("url") or ""))
        return None

    # ── her own hand: self-created media (2026-11-07) ───────
    def _self_create(self, moment: str, tags: tuple[str, ...],
                     moods: tuple[str, ...]
                     ) -> dict[str, Any] | None:
        """Render the moment's media HERSELF: celebration-class
        moments get a studio animation, the rest a studio
        sticker — deterministic, zero-config, journaled with
        provenance ``self:render``.  The piece joins the
        library under the moment's tags, so later fires pick
        it from the shelf instead of re-rendering."""
        if self.media_dir is None:
            return None
        try:
            from . import emoji_studio
            from .media_convert import image_to_sticker

            # The moment's OWN design when the studio has one
            # (every admin moment does) — the mood tag is the
            # fallback, never the first pick: the old order took
            # the shared "strict" mood for mute/kick/warn/ban and
            # rendered one happy face for all four (audit N2).
            default = emoji_studio.mood_design("")
            if emoji_studio.mood_design(moment) != default:
                mood = moment
            else:
                mood = (moods[0] if moods else "") or moment
            spec = emoji_studio.mood_design(mood)
            if moment in ANIMATION_MOMENTS:
                # An admin moment renders an ANIMATION, not a
                # sticker: the reply's words ride as its caption,
                # and the Bot API drops a sticker's caption —
                # a sticker here would lose the verdict.
                # The floor renders THREE palette variants, not
                # one file: mood_animation is deterministic per
                # mood, so a single render is the same GIF on
                # every mute/kick/ban forever. Three distinct
                # files shelved under the moment's tags let
                # pick() rotate the no-key floor the same way
                # it rotates provider GIFs.
                made = []
                for i, pal in enumerate(
                        studio_variant_palettes(
                            str(spec.get("palette") or "gold"))):
                    path = emoji_studio.mood_animation(
                        mood, self.media_dir,
                        name=f"moment_{moment}_v{i + 1}",
                        palette_name=pal)
                    made.append(self.library.add_item(
                        kind="animation", path=str(path),
                        tags=tags, moods=moods,
                        source="self:render"))
                return made[0] if made else None
            else:
                master = emoji_studio.sticker_master_png(
                    spec, self.media_dir, name=f"moment_{moment}")
                path = image_to_sticker(master,
                                        out_dir=self.media_dir)
                kind = "sticker"
            return self.library.add_item(
                kind=kind, path=str(path), tags=tags,
                moods=moods, source="self:render")
        except Exception as exc:  # noqa: BLE001 - degrade to text
            _log.debug("expression self-create failed: %s", exc)
            return None

    def _self_create_reaction(self, command: str,
                              entry: dict[str, Any] | None
                              ) -> dict[str, Any] | None:
        """The reaction floor when every outside source is
        down: she renders the command's OWN face — an animated
        studio GIF of the entry's emoji/design — tagged with
        the command, so /hug and friends still land as media
        instead of an apology line."""
        if self.media_dir is None:
            return None
        try:
            from . import emoji_studio

            mood = str((entry or {}).get("emoji") or command)
            path = emoji_studio.mood_animation(
                command, self.media_dir, name=f"reaction_{command}")
            return self.library.add_item(
                kind="animation", path=str(path),
                tags=(command,), moods=(mood,),
                source="self:render")
        except Exception as exc:  # noqa: BLE001 - degrade to text
            _log.debug("reaction self-create failed: %s", exc)
            return None

    def menu_banner_item(self) -> dict[str, Any] | None:
        """The menu's picture head: her library's menu piece
        when one exists, else her studio banner, rendered once
        and shelved (source ``self:render``)."""
        item = self.library.pick(tags=("menu",), room="",
                                 rng=self.rng)
        if item is not None:
            return item
        if self.media_dir is None:
            return None
        try:
            from . import emoji_studio

            path = emoji_studio.menu_banner(self.media_dir)
            return self.library.add_item(
                kind="image", path=str(path),
                tags=("menu", "banner"), source="self:render")
        except Exception as exc:  # noqa: BLE001 - menu stays text
            _log.debug("menu banner render failed: %s", exc)
            return None

    def fire(self, moment: str, *, room: str = "",
             platform: str = "",
             settings: dict[str, Any] | None = None,
             send: Callable[[Any], Any]) -> dict[str, Any]:
        """Fire one moment.  ``send`` takes a MediaRef and
        returns a SendResult-shaped object.  Never raises."""
        moment = str(moment or "")
        try:
            return self._fire(moment, room=room, platform=platform,
                              settings=settings, send=send)
        except Exception as exc:  # noqa: BLE001 - expression never breaks its host
            _log.debug("expression fire(%s) failed: %s", moment, exc)
            return {"sent": False, "moment": moment,
                    "reason": f"expression error: {exc}"[:120]}

    def _shelf_count(self, tags: tuple[str, ...],
                     kinds: Any) -> int:
        """How many library items could serve this moment
        (tag overlap + the moment's kind filter) — the shelf
        depth the rotation floor is measured against."""
        wanted = {str(t).lower() for t in tags or ()}
        kind_set = {str(k) for k in kinds} if kinds else None
        n = 0
        for item in self.library.items:
            if kind_set and item.get("kind") not in kind_set:
                continue
            if wanted & set(item.get("tags") or []):
                n += 1
        return n

    def _shelf_is_studio_only(self, tags: tuple[str, ...],
                              kinds: Any) -> bool:
        """True when every item that could serve this moment
        is the studio floor's own output (source
        ``self:render``) — a shelf holding a real GIF (stocked,
        stolen, provider-fetched) is never diluted with
        renders: the floor grows only its own output."""
        wanted = {str(t).lower() for t in tags or ()}
        kind_set = {str(k) for k in kinds} if kinds else None
        found = False
        for item in self.library.items:
            if kind_set and item.get("kind") not in kind_set:
                continue
            if wanted & set(item.get("tags") or []):
                found = True
                if str(item.get("source") or "") != "self:render":
                    return False
        return found

    def _fire(self, moment: str, *, room: str, platform: str,
              settings: dict[str, Any] | None,
              send: Callable[[Any], Any]) -> dict[str, Any]:
        reason = self._allowed(moment, settings)
        if reason:
            return {"sent": False, "moment": moment, "reason": reason}
        tags, moods = MOMENT_TAGS.get(
            moment, MOMENT_TAGS["celebration"])
        is_admin = moment in ADMIN_MOMENTS
        if (not is_admin and room
                and self.clock() - self.library.last_sent(room)
                < self.cooldown_s):
            return {"sent": False, "moment": moment,
                    "reason": "cooldown — she just expressed here"}
        kinds = ADMIN_MEDIA_KINDS if is_admin else None
        item = self.library.pick(
            tags, moods, room=room, rng=self.rng, kinds=kinds)
        provider_grew = False
        if item is None or (
                self._shelf_count(tags, kinds) < ROTATION_FLOOR
                and moment not in self._provider_exhausted):
            # A thin shelf pins one GIF forever: pick() hands
            # back its only match through its recent-window
            # fallback, so the provider is consulted exactly
            # once per moment and the first fetch becomes the
            # permanent visual. Grow the shelf to the
            # rotation floor instead — one fresh GIF per fire
            # — then let pick() rotate among them.
            before = self._shelf_count(tags, kinds)
            fresh = self._fetch_from_providers(tags, moment=moment)
            if fresh is not None and \
                    self._shelf_count(tags, kinds) <= before:
                # The provider had nothing new for this
                # moment (the same results, all shelved, or a
                # twin of one) — stop asking until a restart;
                # the shelf rotates as it stands.
                self._provider_exhausted.add(moment)
            provider_grew = self._shelf_count(tags, kinds) > before
            if item is None:
                item = fresh
            elif fresh is not None:
                item = self.library.pick(
                    tags, moods, room=room, rng=self.rng,
                    kinds=kinds) or item
        if item is not None and not provider_grew \
                and self._shelf_count(tags, kinds) < ROTATION_FLOOR \
                and moment in ANIMATION_MOMENTS \
                and self._shelf_is_studio_only(tags, kinds):
            # No provider GIF joined the shelf (no key, the
            # provider had nothing new, or its shelf is
            # exhausted) and the shelf holds only the floor's
            # own output: grow the studio floor instead. The
            # variants render under fixed names and dedupe on
            # later fires, so an old single file stops being
            # the whole shelf — and the floor never dilutes a
            # shelf that holds a real GIF, nor a provider
            # shelf that IS growing.
            grown = self._self_create(moment, tags, moods)
            if grown is not None:
                item = self.library.pick(
                    tags, moods, room=room, rng=self.rng,
                    kinds=kinds) or item
        if item is None:
            # Her own hand (owner, 2026-11-07: "She can do
            # this stuffs herself"): when no library piece and
            # no provider answers, she CREATES the moment's
            # media — a studio render with provenance — instead
            # of going silently text-only.  This is the rung
            # that keeps greetings/celebrations/theatre alive
            # on installs with no GIF keys at all.
            item = self._self_create(moment, tags, moods)
        if item is None:
            return {"sent": False, "moment": moment,
                    "reason": "no media available — text only"}
        from .base import MediaRef

        file_id = str((item.get("file_ids") or {}).get(platform) or "")
        ref = MediaRef(path=str(item.get("path") or ""),
                       kind=self._send_kind(item, platform),
                       file_id=file_id,
                       name=f"expression {moment}")
        result = send(ref)
        if not getattr(result, "ok", False):
            return {"sent": False, "moment": moment,
                    "reason": f"send failed: "
                              f"{getattr(result, 'error', '')}"[:160],
                    "item_id": item.get("id")}
        self.library.note_use(str(item.get("id")), room=room)
        captured = str(getattr(result, "media_file_id", "") or "")
        if captured:
            self.library.note_file_id(
                str(item.get("id")), platform, captured)
        return {"sent": True, "moment": moment,
                "item_id": item.get("id"),
                "kind": str(getattr(ref, "kind", "") or ""),
                "via": "file_id" if file_id else "upload"}

    def _fetch_from_pool(self, words: tuple[str, ...]
                         ) -> dict[str, Any] | None:
        """The unified pool's "gif" kind as a /gif rung: the
        same walk the picture commands use — keyed search,
        verified keyless sources, runtime-registered sources,
        the pool's own studio.  A URL hit is downloaded into
        the library under the ask's words (the floor grows);
        a local hit is her render, shelved the same way."""
        if self.pool_client is None or self.media_dir is None:
            return None
        try:
            hit = self.pool_client.fetch_media(
                "gif", rng=self.rng)
        except Exception as exc:  # noqa: BLE001 - a rung sheds
            _log.debug("gif pool walk failed: %s", exc)
            return None
        tags = words or ("gif",)
        local = str(getattr(hit, "local_path", "") or "")
        if local:
            return self.library.add_item(
                kind="animation", path=local, tags=tags,
                source="self:render")
        url = str(getattr(hit, "url", "") or "")
        if not url:
            return None
        try:
            path = download_to_library(url, self.media_dir)
        except Exception as exc:  # noqa: BLE001
            _log.debug("gif pool download failed: %s", exc)
            return None
        return self.library.add_item(
            kind="gif", path=str(path), tags=tags,
            source=f"provider:{getattr(hit, 'source', 'pool')}")

    def _self_create_gif(self, query: str,
                         words: tuple[str, ...]
                         ) -> dict[str, Any] | None:
        """The /gif floor (owner, 2026-11-11: /gif served
        ONLY what an anime-fed library happened to hold —
        with no keys its chain was empty and it had no hand
        of its own): she renders the ask herself, the same
        studio generator the moments use
        (``emoji_studio.mood_animation``).  The piece is a
        REAL animated GIF, joins the library under the ask's
        words with ``self:render`` provenance, and is
        delivered as an animation — never a still wearing a
        GIF's name."""
        if self.media_dir is None:
            return None
        try:
            from . import emoji_studio

            default = emoji_studio.mood_design("")
            mood = ""
            for word in words:
                if emoji_studio.mood_design(word) != default:
                    mood = word
                    break
            if not mood:
                mood = words[0] if words else "celebration"
            slug = "_".join(words[:3]) or "gif"
            path = emoji_studio.mood_animation(
                mood, self.media_dir, name=f"gif_{slug}")
            return self.library.add_item(
                kind="animation", path=str(path),
                tags=words or ("gif",), moods=(mood,),
                source="self:render")
        except Exception as exc:  # noqa: BLE001 - degrade to text
            _log.debug("gif self-create failed: %s", exc)
            return None

    def gif_for(self, query: str, *, room: str = "",
                platform: str = "",
                send: Callable[[Any], Any]) -> dict[str, Any]:
        """/gif: an explicit ask — library first (the words
        are tags), then the provider chain on the raw query,
        then the unified pool's gif kind, then her own hand:
        the same floor the moments have, so an empty chain
        and an empty library no longer mean silence."""
        words = tuple(w for w in re.split(
            r"[^a-z0-9]+", str(query or "").lower()) if w)
        item = None
        hits = self.library.search(str(query or ""))
        if hits:
            item = self.rng.choice(hits)
        if item is None and words:
            item = self._fetch_from_providers(words)
        if item is None:
            item = self._fetch_from_pool(words)
        if item is None:
            item = self._self_create_gif(str(query or ""), words)
        if item is None:
            return {"sent": False,
                    "reason": "nothing in my library for that yet"}
        from .base import MediaRef

        file_id = str((item.get("file_ids") or {}).get(platform) or "")
        ref = MediaRef(path=str(item.get("path") or ""),
                       kind=self._send_kind(item, platform),
                       file_id=file_id, name="expression gif")
        result = send(ref)
        if not getattr(result, "ok", False):
            return {"sent": False,
                    "reason": f"send failed: "
                              f"{getattr(result, 'error', '')}"[:160]}
        self.library.note_use(str(item.get("id")), room=room)
        captured = str(getattr(result, "media_file_id", "") or "")
        if captured:
            self.library.note_file_id(
                str(item.get("id")), platform, captured)
        return {"sent": True, "item_id": item.get("id")}

    # -- per-emotion reaction commands (wave C) -----------------
    def _reaction_provider(self, name: str) -> Any:
        for provider in self.reaction_providers:
            if str(getattr(provider, "name", "")) == name:
                return provider
        return None

    def _fetch_reaction_item(self, command: str,
                             entry: dict[str, Any]
                             ) -> dict[str, Any] | None:
        """Walk the command's seed chain in order: a source
        is health-checked, its answer's bytes are fetched and
        SNIFFED as a real animation before they can ride —
        a still, a dead source or an empty answer falls
        through to the next seed, and every outcome is noted
        in the source's health.  A good fetch joins the
        library tagged with the command (the floor grows)."""
        for provider_name, category in entry["sources"]:
            provider = self._reaction_provider(str(provider_name))
            if provider is None:
                continue
            if not self.health.available(str(provider_name),
                                         now=self.clock()):
                continue
            try:
                hit = provider.fetch(str(category))
            except Exception as exc:  # noqa: BLE001 - a dead source sheds
                _log.debug("reaction provider %s failed: %s",
                           provider_name, exc)
                self.health.note(str(provider_name), False,
                                 now=self.clock())
                continue
            url = str((hit or {}).get("url") or "")
            if not url:
                self.health.note(str(provider_name), False,
                                 now=self.clock())
                continue
            try:
                data = self.bytes_fetcher(url)
            except Exception as exc:  # noqa: BLE001
                _log.debug("reaction download failed: %s", exc)
                self.health.note(str(provider_name), False,
                                 now=self.clock())
                continue
            sniffed = _sniff_animation(data)
            if sniffed is None:
                # The source answered with something that is
                # not an animation — a wrong asset; it is noted
                # against the source and NEVER sent.
                _log.debug(
                    "reaction provider %s served a non-animation "
                    "for %s", provider_name, command)
                self.health.note(str(provider_name), False,
                                 now=self.clock())
                continue
            self.health.note(str(provider_name), True,
                             now=self.clock())
            if self.media_dir is None:
                continue
            ext, kind = sniffed
            path = _store_media_bytes(data, ext, self.media_dir)
            return self.library.add_item(
                kind=kind, path=str(path), tags=[command],
                source=f"provider:{provider_name}")
        return None

    def reaction_gif(self, command: str, *, room: str = "",
                     platform: str = "",
                     send: Callable[[Any], Any]) -> dict[str, Any]:
        """One per-emotion reaction command (/hug, /pat, …):
        the command's seed chain first (a fresh fetch), then
        her library floor — items earlier fetches tagged with
        this command — then one honest line.  Never a bare
        URL, never a still, never an unrelated GIF.  Like
        every expression path: never raises."""
        command = str(command or "").strip().lower()
        entry = REACTION_GIFS.get(command)
        if entry is None:
            return {"sent": False,
                    "reason": f"no reaction called /{command}"}
        try:
            item = self._fetch_reaction_item(command, entry)
            if item is None:
                # Beyond-anime rung (owner, 2026-11-07): the
                # general GIF providers (Tenor/Giphy) answer
                # the command word too — the reaction set is
                # not locked to anime sources.
                item = self._fetch_from_providers((command,))
            if item is None:
                item = self.library.pick(tags=(command,),
                                         room=room, rng=self.rng)
            if item is None:
                # Her own hand: she renders the reaction
                # herself rather than apologizing in text.
                item = self._self_create_reaction(command, entry)
            if item is None:
                return {"sent": False, "reason": (
                    f"no /{command} GIF reached me — every "
                    "source is down and my library has none yet")}
            from .base import MediaRef

            file_id = str((item.get("file_ids") or {}).get(platform)
                          or "")
            ref = MediaRef(path=str(item.get("path") or ""),
                           kind=self._send_kind(item, platform),
                           file_id=file_id,
                           name=f"reaction {command}")
            result = send(ref)
            if not getattr(result, "ok", False):
                return {"sent": False,
                        "reason": f"send failed: "
                                  f"{getattr(result, 'error', '')}"[:160],
                        "item_id": item.get("id")}
            self.library.note_use(str(item.get("id")), room=room)
            captured = str(getattr(result, "media_file_id", "")
                           or "")
            if captured:
                self.library.note_file_id(
                    str(item.get("id")), platform, captured)
            return {"sent": True, "item_id": item.get("id")}
        except Exception as exc:  # noqa: BLE001 - expression never breaks its host
            _log.debug("reaction gif %s failed: %s", command, exc)
            return {"sent": False,
                    "reason": f"expression error: {exc}"[:120]}


# ── reactions (§22) ──────────────────────────────────────────────

#: The Bot API's standard reaction set — a Telegram BOT may
#: only react with these (custom-emoji reactions need a
#: premium/owned set the bot doesn't hold).  WhatsApp and
#: Discord accept any emoji.  This table is the capability
#: TRUTH the surfaces report from, not a wish.
REACTION_SETS: dict[str, frozenset[str] | None] = {
    "telegram-bot": frozenset(
        "👍 👎 ❤️ 🔥 🥰 👏 😁 🤔 🤯 😱 🤬 😢 🎉 🤩 🤮 💩 🙏 👌 🕊️ "
        "🤡 🌚 🌝 😐 🦄 😘 💯 🤣 ⚡ 🍌 🏆 💔 🤨 🍾 🍩 🥱 🖕 😴 "
        "💋 😈 👻 🎃 👀".split()),
    "telegram": None,        # MTProto userbot: any emoji
    "telegram-personal": None,
    "whatsapp": None,        # any emoji — both bridges carry the
                             # react verb (parity G1)
    "discord": None,         # any unicode emoji + guild customs
}


def reaction_allowed(platform: str, emoji: str) -> bool:
    """May a bot on ``platform`` place this reaction?  (The
    adapter may still lack the verb — that's reported by the
    adapter's own result, separately.)"""
    allowed = REACTION_SETS.get(str(platform or ""))
    if allowed is None:
        return True
    clusters = _grapheme_clusters(str(emoji or ""))
    return bool(clusters) and clusters[0] in allowed


#: The moment vocabulary for reactions: context word → her
#: reaction.  The brain may choose freely through the same
#: function shape later; the rules cover the standing moments.
_REACTION_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("win", "won", "jackpot", "champion", "podium", "complete"), "🏆"),
    (("welcome", "join", "hello", "new member"), "👋"),
    (("funny", "lol", "haha", "joke", "😂"), "😂"),
    (("thanks", "thank", "love", "sweet"), "❤️"),
    (("question", "?", "who", "what", "help"), "👀"),
    (("sad", "sorry", "lost", "rip"), "😢"),
    (("wow", "amazing", "incredible", "🤯"), "🤯"),
    (("fire", "hot", "streak", "🔥"), "🔥"),
)


def pick_reaction(context: str, *, platform: str = "",
                  default: str = "👍") -> str:
    """Her reaction for a moment of text/context — the first
    matching rule, adjusted to what the platform allows (a
    disallowed pick degrades to 👍, which every set holds).
    No rule matching returns ``default`` — a caller that must
    only react when the moment calls for one passes
    ``default=\"\"`` and gets no reaction instead of a fixed
    face on every message (the receipt ack's over-fire,
    2026-11-14: the 👍 default made it react to every message
    she answered)."""
    low = str(context or "").lower()
    for words, emoji in _REACTION_RULES:
        if any(w in low for w in words):
            return emoji if reaction_allowed(platform, emoji) else "👍"
    if not default:
        return ""
    return default if reaction_allowed(platform, default) else ""
