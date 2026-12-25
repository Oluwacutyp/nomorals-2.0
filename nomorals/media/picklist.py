"""Old-school WhatsApp-bot track picking for /play.

When a query is vague (``/play lifestyle``), auto-downloading the top
guess is worse than asking: the wrong song wastes the user's data and
patience.  So vague queries get a numbered pick-list — tappable buttons
on Telegram and WhatsApp (a ListMessage row list on WhatsApp) — and
the chosen track is the one that downloads.  Replying with the number
still works as the fallback rung.

When a query is specific (``/play lifestyle ya man``), the top result
is downloaded directly, no list.

The :class:`PickCache` is short-lived (30-minute TTL) and in-memory:
stale picks simply vanish instead of downloading the wrong track later.
A short-lived tombstone remembers a slot that HAD a pick for 30 minutes
past expiry/consumption, so a late bare-number reply gets an honest
"that pick-list expired" instead of silence — a bare number in a chat
that never had a pick still flows on untouched.
Never raises.
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from ..core.limits import register_cap
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "PICK_TTL",
    "PICK_TOMBSTONE_TTL",
    "PICK_LIMIT",
    "MATCH_RECALL_FLOOR",
    "MATCH_SCORE_FLOOR",
    "PickCache",
    "PickEntry",
    "is_specific",
    "match_confidence",
    "is_confident_match",
    "artists_contradict",
    "is_junk_track_title",
    "title_names_artist",
    "title_claims_cover",
    "pick_list_eligible",
    "parse_title_artist",
    "search_query_for",
    "format_picklist",
    "format_duration",
]

#: How long a pick-list stays valid. 30 minutes: a human reads a list
#: slower than 5 minutes, and the list is single-use and consumed on
#: success, so a longer TTL cannot download the wrong track — it is
#: the same list the user was shown.
PICK_TTL = 1800.0
#: How long the "this slot HAD a pick" memory lasts past expiry or
#: consumption. A late bare-number reply inside this window gets the
#: honest expired answer; past it, the number is a stray number again.
PICK_TOMBSTONE_TTL = 1800.0
#: Max candidates shown. Registered cap (slice 28); 0 = show every
#: candidate (the resolver funnel takes a 10**18 sentinel at 0 —
#: see runtime_media — because its ``limit or 8`` fallback would
#: otherwise cap an unlimited list at 8).
PICK_LIMIT = register_cap(
    "NM_MEDIA_PICKLIST_LIMIT",
    8,
    area="media",
    what="most candidates shown in a pick list (0 = unlimited)",
)

#: Words that carry no identifying weight for the specificity heuristic.
_STOPWORDS = frozenset({
    "the", "a", "an", "of", "and", "or", "in", "on", "to", "for",
    "with", "by", "ft", "feat", "featuring", "vs", "x",
})

#: Leading words that name a SPEED, not a song: "fast Ava" is the
#: sped-up Ava, "slow Ava" the slowed one (owner report 2026-12-06:
#: "fast Ava by Amy" never matched anything because the head-word
#: gate demanded the word "fast" in the candidate). They are stripped
#: from the QUERY title for matching only — the display keeps the
#: user's words, and no version is requested here: mapping a bare
#: "fast" to the "sped up" version would mis-render a genuine
#: "Fast Car" as sped-up, while the version buttons on the delivered
#: card offer "sped up" one tap away.
_LEADING_SPEED_MODIFIERS = frozenset({"fast", "slow"})


def _match_query_tokens(query_title: str) -> list[str]:
    """Significant tokens of a REQUESTED title, in order — as
    :func:`_match_tokens`, minus a leading speed modifier ("fast",
    "slow") when more title remains. Never raises."""
    try:
        toks = _match_tokens(query_title)
        if len(toks) > 1 and toks[0] in _LEADING_SPEED_MODIFIERS:
            return toks[1:]
        return toks
    except Exception:  # noqa: BLE001
        return []


#: A word of a name, with its span in the raw string: words are
#: alnum runs joined by dots/apostrophes ("T.I.", "McDonald's").
#: Dots inside a word are separators UNLESS the word is dot-separated
#: single letters (initials), which merge into one token.
_NAME_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[.'\u2019][A-Za-z0-9]+)*")
_INITIALS_RE = re.compile(r"^[A-Za-z](?:\.[A-Za-z])+\.?$")


def _name_token_stream(name: str) -> list[tuple[str, int, int]]:
    """(token, start, end) for every word of a NAME, in order.

    "T.I. Blaze" -> [("ti", …), ("blaze", …)] — dotted initials are
    one token, so "TI" is "T.I."; "A.Ti" -> [("a", …), ("ti", …)] —
    the second part is two letters, so it stays two tokens;
    "Blaze_Music" -> [("blaze", …), ("music", …)] — the underscore
    is a word separator. Sub-tokens of one word share the word's
    span. Spaced initials merge the same way as dotted ones:
    "T. I. Blaze" -> [("ti", …), ("blaze", …)] — "T.I" and "T. I"
    are the same initials written two ways, so the matcher must
    never call them different artists (the "Lose My Mind" defect:
    "T.I BLAZE" vs "T. I BLAZE" contradicted). Never raises.
    """
    try:
        out: list[tuple[str, int, int, bool]] = []
        for m in _NAME_WORD_RE.finditer(name or ""):
            word = m.group(0)
            if _INITIALS_RE.match(word):
                out.append((re.sub(r"[^A-Za-z0-9]", "", word).lower(),
                            m.start(), m.end(), True))
            else:
                for w in re.findall(r"[A-Za-z0-9]+", word):
                    out.append((w.lower(), m.start(), m.end(),
                                len(w) == 1 and w.isalpha()))
        # Merge runs of single-letter tokens: spaced initials.
        # A merged entry remembers whether it is all initials, so
        # "T. I" merges to "ti" while a lone "a" before "ti"
        # ("A.Ti") does not join it.  A dotted-initials token
        # ("ti" from "T.I") counts as initials too, so dotted and
        # spaced forms merge identically past the first pair.
        merged: list[tuple[str, int, int, bool]] = []
        for tok, start, end, is_initials in out:
            if (len(tok) == 1 and tok.isalpha() and merged
                    and merged[-1][3]):
                prev_tok, prev_start, _, _ = merged[-1]
                merged[-1] = (prev_tok + tok, prev_start, end, True)
            else:
                merged.append((tok, start, end, is_initials))
        return [(tok, start, end) for tok, start, end, _ in merged]
    except Exception:  # noqa: BLE001
        return []


def _name_tokens(name: str) -> list[str]:
    """Words of a name, in order (see :func:`_name_token_stream`).
    Never raises."""
    return [t for t, _, _ in _name_token_stream(name)]


#: Words that mark a name's tail as channel/label chrome, not the
#: artist: "T.I Blaze_Music" is still T.I. Blaze, "REFLEKTOR
#: RECORDS" is a label. Stripped from either end before agreement
#: is judged — never from the middle ("Amy Root" keeps "root").
_CHANNEL_AFFIXES = frozenset({
    "music", "official", "channel", "tv", "records", "record",
    "vevo", "audio", "lyrics", "lyric", "hd", "hq",
    "productions", "production", "entertainment",
})


def _names_agree(artist_a: str, artist_b: str) -> bool:
    """Do two artist names name the SAME artist?

    Word-boundary identity, not substring: "Famy" is not "Amy"
    ("amy" merely sits inside "famy"), "Amy Root" is not "Amy"
    (the name continues past "Amy"). Agreement is equality after
    channel-affix stripping, or one name being a SUFFIX of the
    other — "lil khaid" is still Khaid, "Khaid" is still lil khaid.
    Never raises.
    """
    try:
        ta = _name_tokens(artist_a)
        tb = _name_tokens(artist_b)
        while ta and ta[0] in _CHANNEL_AFFIXES:
            ta.pop(0)
        while ta and ta[-1] in _CHANNEL_AFFIXES:
            ta.pop()
        while tb and tb[0] in _CHANNEL_AFFIXES:
            tb.pop(0)
        while tb and tb[-1] in _CHANNEL_AFFIXES:
            tb.pop()
        if not ta or not tb:
            return False
        if ta == tb:
            return True
        if len(ta) < len(tb):
            return ta == tb[-len(ta):]
        return tb == ta[-len(tb):]
    except Exception:  # noqa: BLE001
        return False

#: Marker embedded in the pick-list message so the adapters can
#: derive tappable buttons from the reply text (see
#: ``tgbot_buttons.buttons_for_text``).  It also marks a final text as
#: a LIVE pick-list offer (see ``runtime_media._body``): an ack-edit
#: carrying it derives the keyboard instead of clearing it.
PICK_MARKER_RE = re.compile(r"pick:([0-9a-f]{8})")


@dataclass
class PickEntry:
    """One stored pick-list: candidates + expiry + owning chat."""

    candidates: list[Any] = field(default_factory=list)
    chat_key: str = ""
    expires_at: float = 0.0
    #: The user the list was offered to ("" = chat-scoped, the
    #: legacy binding). With an owner set, the bare-number lookup
    #: for a DIFFERENT user in the same chat does not resolve —
    #: one person's card never serves another person's number
    #: (Living Chat P1 operation targeting, 2026-11-08).
    owner_key: str = ""

    def expired(self) -> bool:
        return time.time() >= self.expires_at


def _slot(chat_key: str, owner_key: str = "") -> str:
    """The (chat, owner) slot key for the latest-token index."""
    return f"{chat_key or ''}\x1f{owner_key or ''}"


class PickCache:
    """Short-lived in-memory pick-list store.  All classmethods, never raises."""

    _by_token: dict[str, PickEntry] = {}
    _by_chat: dict[str, str] = {}  # (chat, owner) slot -> latest token
    #: (chat, owner) slot -> time the slot's pick expired or was
    #: consumed. Lets a late bare-number reply tell "your list ran
    #: out" from "there never was a list". Pruned with the cache.
    _expired: dict[str, float] = {}

    @classmethod
    def _note_expired(cls, chat_key: str, owner_key: str = "") -> None:
        """Remember that this slot HAD a pick, now gone. Never raises."""
        try:
            if not chat_key:
                return
            cls._expired[_slot(chat_key, owner_key)] = time.monotonic()
        except Exception:  # noqa: BLE001
            pass

    @classmethod
    def store(cls, candidates: list[Any], chat_key: str,
              ttl: float = PICK_TTL, *, owner_key: str = "") -> str:
        """Store candidates, return the short token.  Never raises."""
        try:
            token = secrets.token_hex(4)
            entry = PickEntry(candidates=list(candidates or []),
                              chat_key=chat_key or "",
                              expires_at=time.time() + ttl,
                              owner_key=owner_key or "")
            cls._by_token[token] = entry
            if chat_key:
                slot = _slot(chat_key, owner_key)
                cls._by_chat[slot] = token
                # A fresh list supersedes the expired memory: the
                # chat has a LIVE pick again, not a gone one.
                cls._expired.pop(slot, None)
            cls.prune()
            return token
        except Exception:  # noqa: BLE001 — cache must never break chat
            _log.warning("PickCache.store failed", exc_info=True)
            return ""

    @classmethod
    def get(cls, token: str) -> PickEntry | None:
        """Fetch by token; expired/missing → None.  Never raises."""
        try:
            entry = cls._by_token.get((token or "").strip().lower())
            if entry is None:
                return None
            if entry.expired():
                cls._note_expired(entry.chat_key, entry.owner_key)
                cls._by_token.pop(token, None)
                return None
            return entry
        except Exception:  # noqa: BLE001
            return None

    @classmethod
    def get_for_chat(cls, chat_key: str,
                     owner_key: str = "") -> tuple[str, PickEntry] | None:
        """Latest live pick-list for a chat.  Never raises.

        With ``owner_key`` given, a list owned by a DIFFERENT user
        does not resolve (the bare-number collision fix); a list
        with no owner (the legacy chat binding) resolves for any
        requester.
        """
        try:
            slot = _slot(chat_key, owner_key)
            token = cls._by_chat.get(slot)
            if not token:
                # Fall back across the chat's slots: the requester's
                # own slot first, then the chat-shared slot, then —
                # for the legacy no-owner lookup — the chat's most
                # recent list under any owner slot.
                prefix = f"{chat_key or ''}\x1f"
                best: tuple[str, PickEntry] | None = None
                for s, t in cls._by_chat.items():
                    if not s.startswith(prefix):
                        continue
                    e = cls.get(t)
                    if e is not None and (best is None
                                          or e.expires_at > best[1].expires_at):
                        best = (t, e)
                if best is None:
                    return None
                token, entry = best
                if owner_key and entry.owner_key \
                        and entry.owner_key != owner_key:
                    return None
                return token, entry
            entry = cls.get(token)
            if entry is None:
                cls._by_chat.pop(slot, None)
                return None
            if owner_key and entry.owner_key \
                    and entry.owner_key != owner_key:
                return None
            return token, entry
        except Exception:  # noqa: BLE001
            return None

    @classmethod
    def had_expired_pick(cls, chat_key: str,
                         owner_key: str = "") -> bool:
        """True when this (chat, owner) slot HAD a pick-list that is
        now gone (expired or consumed) inside the tombstone window —
        the difference between "your list ran out" and "there never
        was a list". A bare number with a live pick never reaches
        here (the live lookup runs first); a bare number with no
        history at all returns False so the turn flows on untouched.
        Owner scoping mirrors :meth:`get_for_chat`: another user's
        expired list never answers this user's number. Never raises."""
        try:
            now = time.monotonic()
            slot = _slot(chat_key, owner_key)
            noted = cls._expired.get(slot)
            if noted is not None:
                if noted > now - PICK_TOMBSTONE_TTL:
                    return True
                cls._expired.pop(slot, None)
            # Fall back across the chat's slots, mirroring
            # get_for_chat: the most recent expired memory under
            # any owner slot, with the same owner guard.
            prefix = f"{chat_key or ''}\x1f"
            best_slot: str | None = None
            best_noted = 0.0
            for s, n in list(cls._expired.items()):
                if not s.startswith(prefix):
                    continue
                if n <= now - PICK_TOMBSTONE_TTL:
                    cls._expired.pop(s, None)
                    continue
                if n > best_noted:
                    best_noted, best_slot = n, s
            if best_slot is None:
                return False
            _chat, _, slot_owner = best_slot.partition("\x1f")
            return not (owner_key and slot_owner
                        and slot_owner != owner_key)
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def is_superseded(cls, token: str) -> bool:
        """True when a NEWER list has replaced ``token``'s list in
        its (chat, owner) slot — a tap on the old card must answer
        "replaced", not download from a list the chat has moved
        past.  Unknown/expired tokens are not superseded (they
        take the expired path).  Never raises."""
        try:
            entry = cls._by_token.get((token or "").strip().lower())
            if entry is None:
                return False
            latest = cls._by_chat.get(
                _slot(entry.chat_key, entry.owner_key))
            return bool(latest) and latest != (token or "").strip().lower()
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def consume(cls, token: str) -> PickEntry | None:
        """Fetch once and invalidate (a pick is single-use)."""
        entry = cls.get(token)
        if entry is not None:
            cls._by_token.pop((token or "").strip().lower(), None)
            if entry.chat_key:
                slot = _slot(entry.chat_key, entry.owner_key)
                if cls._by_chat.get(slot) == (token or "").strip().lower():
                    cls._by_chat.pop(slot, None)
            # Consumed, not vanished: a second number still gets
            # the honest expired answer inside the window.
            cls._note_expired(entry.chat_key, entry.owner_key)
        return entry

    @classmethod
    def prune(cls) -> None:
        """Drop expired entries.  Never raises."""
        try:
            now = time.time()
            dead = [t for t, e in cls._by_token.items() if e.expires_at <= now]
            for t in dead:
                entry = cls._by_token.pop(t, None)
                if entry and entry.chat_key:
                    slot = _slot(entry.chat_key, entry.owner_key)
                    if cls._by_chat.get(slot) == t:
                        cls._by_chat.pop(slot, None)
                    cls._note_expired(entry.chat_key, entry.owner_key)
            mono = time.monotonic()
            stale = [s for s, n in cls._expired.items()
                     if n <= mono - PICK_TOMBSTONE_TTL]
            for s in stale:
                cls._expired.pop(s, None)
        except Exception:  # noqa: BLE001
            pass

    @classmethod
    def clear(cls) -> None:
        """Test helper: empty the cache."""
        cls._by_token.clear()
        cls._by_chat.clear()
        cls._expired.clear()


def is_specific(query: str) -> bool:
    """Is this query specific enough to auto-download the top result?

    Specific: "artist - title" separator, "title by artist", quoted
    phrase, or 2+ significant words (``lifestyle ya man``).  Vague: a
    single word (``lifestyle``) — show the pick-list instead.  When in
    doubt the list wins: downloading the wrong song is worse than one
    extra tap.  Never raises.
    """
    try:
        q = (query or "").strip()
        if not q:
            return False
        if " - " in q:
            return True
        if re.search(r"\bby\b", q, re.IGNORECASE):
            return True
        if len(q) >= 2 and q[0] in "\"'“”" and q[-1] in "\"'“”":
            return True
        words = [w for w in re.findall(r"[a-z0-9]+", q.lower())
                 if len(w) > 1 and w not in _STOPWORDS]
        return len(words) >= 2
    except Exception:  # noqa: BLE001
        return False


def parse_title_artist(query: str) -> tuple[str, str]:
    """Split a query into (title, artist).  Never raises.

    - ``"lifestyle (YA MAN) by ayo maff"`` → (``"lifestyle (YA MAN)"``,
      ``"ayo maff"``)
    - ``"burna boy - last last"`` → (``"last last"``, ``"burna boy"``)
      (standard "Artist - Title" convention)
    - no separator → (``query``, ``""``); the caller still searches the
      full string, the specificity flag is what matters.
    """
    try:
        q = (query or "").strip()
        if not q:
            return "", ""
        # "title by artist" — word-boundary, case-insensitive
        parts = re.split(r"\bby\b", q, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) == 2:
            title, artist = parts[0].strip(), parts[1].strip()
            if title and artist:
                return title, artist
        # "artist - title"
        if " - " in q:
            left, _, right = q.partition(" - ")
            if left.strip() and right.strip():
                return right.strip(), left.strip()
        return q, ""
    except Exception:  # noqa: BLE001
        q = (query or "").strip()
        return q, ""


#: Auto-delivery confidence floors (owner delivery contract,
#: 2026-10-20).  A candidate is only auto-sent when it covers at
#: least this fraction of the requested title's significant words
#: AND its title F1 clears the score floor AND (below) the head-word
#: and artist gates pass.  Anything less goes to the pick-list —
#: never a silent substitution, never a hard refusal either.
MATCH_RECALL_FLOOR = 0.6
MATCH_SCORE_FLOOR = 0.5


def _match_tokens(text: str) -> list[str]:
    """Significant tokens of a title/artist string, in order.

    Same tokenisation the specificity heuristic uses (lowercase
    alnum words, >1 char, non-stopword) so the whole module shares
    one notion of what a word is.  Never raises.
    """
    try:
        return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
                if len(w) > 1 and w not in _STOPWORDS]
    except Exception:  # noqa: BLE001
        return []


def artists_contradict(artist_a: str, artist_b: str) -> bool:
    """Do two artist names name DIFFERENT artists?

    Word-boundary identity (see :func:`_names_agree`): agreeing names
    are equal once channel affixes are stripped, or one is a suffix
    of the other ("lil khaid" is still Khaid; a channel called
    "T.I Blaze_Music" is still T.I. Blaze). Anything else
    contradicts — "Deezy Blaze" is not "T.I Blaze" for sharing the
    token "blaze", "A.Ti" is not "ti blaze" for sharing "ti", "Famy"
    is not "Amy" for containing "amy" as a substring, and "Amy Root"
    is not "Amy" for starting with it (owner report 2026-12-06:
    "fast Ava by Amy" offered Famy and Amy Root as Amy). An empty
    name never contradicts: no artist was stated, so there is nothing
    to contradict. Never raises.
    """
    try:
        if not (artist_a or "").strip() or not (artist_b or "").strip():
            return False
        return not _names_agree(artist_a, artist_b)
    except Exception:  # noqa: BLE001
        return False


def _is_boundary(gap: str, adjacent_token: str | None) -> bool:
    """Does the text beside a name match end the name there?

    A boundary is the string edge (no adjacent token), a stopword
    ("by", "ft", "feat" — "Ava by Amy" names Amy), or a gap holding
    anything but plain spaces (" - ", " (", "|" — "T.I. Blaze - Lose
    My Mind" names T.I. Blaze). A plain space before another word is
    NOT a boundary: "Amy Root" does not end at "Amy".
    """
    if adjacent_token is None:
        return True
    if adjacent_token in _STOPWORDS:
        return True
    return gap.strip(" ") != ""


def title_names_artist(cand_title: str, query_artist: str) -> bool:
    """Does the candidate title itself name the requested artist?

    The requested name must appear as a CONTIGUOUS run of whole
    words, delimited on both sides by a boundary (see
    :func:`_is_boundary`): "T.I. Blaze - Lose My Mind" names
    "T.I. Blaze", "Sailor Song slowed - Gigi Perez" names
    "Gigi Perez". A squashed-substring test is NOT enough — "Famy"
    is not "Amy" (the word differs) and "Amy Root - AVA" does not
    name "Amy" (the name continues past "Amy" into "Root"), so the
    r2 veto must fire on both (owner report 2026-12-06). The squash
    is kept only for the dotted-name notion inside the tokeniser
    ("TI" is "T.I."). An empty artist is never named: there is
    nothing to name. Never raises.
    """
    try:
        want = _name_tokens(query_artist)
        if not want:
            return False
        raw = cand_title or ""
        stream = _name_token_stream(raw)
        toks = [t for t, _, _ in stream]
        n = len(want)
        for i in range(len(toks) - n + 1):
            if toks[i:i + n] != want:
                continue
            if i > 0:
                prev_tok, _, prev_end = stream[i - 1]
                if not _is_boundary(raw[prev_end:stream[i][1]],
                                    prev_tok):
                    continue
            if i + n < len(toks):
                next_tok, next_start, _ = stream[i + n]
                if not _is_boundary(
                        raw[stream[i + n - 1][2]:next_start], next_tok):
                    continue
            return True
        return False
    except Exception:  # noqa: BLE001
        return False


def title_claims_cover(cand_title: str, query_title: str) -> bool:
    """Does the candidate title carry an explicit standalone "cover"
    token the request did not ask for?

    "(cover)", "cover by X", "X cover" name a cover version, never
    the original — pick-list material even when the title names the
    requested artist and the artist field agrees.  The token test is
    exact ("discover" is not "cover"), and a request that itself
    asked for a cover is not a cover surprise.  Never raises.
    """
    try:
        if "cover" not in set(_match_tokens(cand_title)):
            return False
        return "cover" not in set(_match_tokens(query_title))
    except Exception:  # noqa: BLE001
        return False


#: Words that name a VERSION of a recording, not the song itself
#: ("Speed Up", "Slowed", "Nightcore", "Reverb", "Remix", "Version"
#: — the same family as the edit markers in
#: ``runtime_media._EDIT_MARKER_TOKENS`` plus the speed words).
#: They carry no identifying weight in a candidate title, so
#: :func:`match_confidence` does not let them dilute precision:
#: "Ava (Speed Up Version)" is the song "Ava", and a user who asked
#: for the fast Ava asked for exactly that variant. A cover is NOT
#: in this set — covers are vetoed outright by
#: :func:`title_claims_cover`, never merely unscored.
_VERSION_MARKER_TOKENS = frozenset({
    "speed", "up", "sped", "spedup", "slowed", "slow", "fast",
    "nightcore", "reverb", "remix", "remixed", "bootleg", "mashup",
    "edit", "flip", "remake", "parody", "daycore", "version",
})


def match_confidence(cand_title: str, cand_artist: str,
                     query_title: str, query_artist: str) -> float:
    """How well a candidate matches a parsed request, 0.0–1.0.

    Title F1 over significant tokens: recall = how much of the
    requested title the candidate covers (its artist counts toward
    coverage — uploaders put the artist in the title and the title
    in the channel name), precision = how much of the candidate's
    title is actually the requested title. Version-marker tokens
    ("Speed Up", "Version", "Nightcore"…) are stripped from the
    candidate side of precision only — they name a variant, never a
    different song, so "Ava (Speed Up Version)" scores as "Ava"
    while "Ava Maria (Official Video)" still scores as a different
    song (its extra word is a title word, not a version marker).
    This is the same word-overlap notion the resolver's workspace
    scan thresholds local files with, applied to search candidates.
    Never raises.
    """
    try:
        qt = set(_match_query_tokens(query_title))
        if not qt:
            return 0.0
        ct = set(_match_tokens(cand_title))
        hay = ct | set(_match_tokens(cand_artist))
        recall = len(qt & hay) / len(qt)
        pct = ct - _VERSION_MARKER_TOKENS
        precision = (len(qt & pct) / len(pct)) if pct else 0.0
        if recall <= 0.0 or precision <= 0.0:
            return 0.0
        return round(2.0 * recall * precision / (recall + precision), 3)
    except Exception:  # noqa: BLE001
        return 0.0


def is_confident_match(cand_title: str, cand_artist: str,
                       query_title: str, query_artist: str) -> bool:
    """May this candidate be auto-delivered for the request?

    All of these must hold:

    * the request's HEAD word is present — a namesake that only
      shares the parenthetical ("Ya Man Ain't Me" for "Lifestyle
      (YA MAN)") is a different song, however many words overlap;
    * title recall clears :data:`MATCH_RECALL_FLOOR`;
    * the candidate's artist field, when it names an artist, does
      not contradict the requested artist — UNLESS the title itself
      names the requested artist: a re-upload carries the artist
      in its title ("T.I. Blaze - Lose My Mind" by a fan uploader
      is the song, not a namesake), so the veto fires only when
      the title carries no trace of the requested artist (an empty
      artist field keeps the title-evidence fallback below);
    * an explicit "cover" in the title is never the original,
      unless the request itself asked for a cover;
    * when the request named an artist, the candidate's
      title/artist covers at least half of it;
    * the F1 clears :data:`MATCH_SCORE_FLOOR`.

    Borderline fails CLOSED to the pick-list, never to a coin flip.
    Never raises.
    """
    try:
        qt = _match_query_tokens(query_title)
        if not qt:
            return False
        ct = set(_match_tokens(cand_title))
        hay = ct | set(_match_tokens(cand_artist))
        if qt[0] not in hay:
            return False
        qset = set(qt)
        if len(qset & hay) / len(qset) < MATCH_RECALL_FLOOR:
            return False
        qa = set(_match_tokens(query_artist))
        # An explicit "cover" in the title names a cover version,
        # never the original — pick-list material, unless the
        # request itself asked for a cover (owner report 2026-12-05:
        # the re-upload allowance must not open a cover hole).
        if title_claims_cover(cand_title, query_title):
            return False
        if qa and _match_tokens(cand_artist) and artists_contradict(
                cand_artist, query_artist) and not title_names_artist(
                    cand_title, query_artist):
            return False
        if qa and len(qa & hay) / len(qa) < 0.5:
            return False
        return match_confidence(
            cand_title, cand_artist, query_title,
            query_artist) >= MATCH_SCORE_FLOOR
    except Exception:  # noqa: BLE001
        return False


def search_query_for(title: str, artist: str) -> str:
    """Search string with artist-first ordering (better SoundCloud/YouTube
    results).  Never raises."""
    try:
        title = (title or "").strip()
        artist = (artist or "").strip()
        if artist and title:
            return f"{artist} {title}"
        return title or artist
    except Exception:  # noqa: BLE001
        return (title or artist or "").strip()


def format_duration(seconds: float) -> str:
    """Seconds → "3:24".  Never raises."""
    try:
        total = max(0, int(seconds or 0))
        return f"{total // 60}:{total % 60:02d}"
    except Exception:  # noqa: BLE001
        return ""


#: Pick-list source labels, by candidate kind.  The list must name the
#: source — the user is choosing WHERE the track comes from, and a
#: bare title hides whether they are about to get a full track or a
#: 30-second preview clip.
_KIND_LABELS = {
    "file": "Local",
    "netnaija": "NetNaija",
    "notjustok": "NotJustOk",
    "tooxclusive": "TooXclusive",
    "soundcloud": "SoundCloud",
    "bandcamp": "Bandcamp",
    "youtube": "YouTube",
    "youtube-music": "YouTube Music",
    "archiveorg": "Archive",
    "boomplay": "Boomplay",
    "musicbrainz": "MusicBrainz",
    "openverse": "Openverse",
    "wikimedia": "Wikimedia",
    "itunes": "iTunes",
    "deezer": "Deezer",
    "spotify": "Spotify",
    "audiomack": "Audiomack",
    "url": "Link",
}


#: Page/site strings a grown freesound rung returns as "titles" —
#: the site's chrome, not a track (owner screenshot 2026-12-05:
#: "resend the verification email", "Collections", "Random sound"
#: [grown:cdn.freesound.org]; owner report 2026-12-06: "free sounds").
#: A candidate carrying one never reaches a pick list.
_JUNK_TRACK_TITLES = frozenset({
    "resend the verification email",
    "collections",
    "random sound",
    "free sounds",
})

#: Words that are only pagination, never a track ("next →" from a
#: grown source's page links). A title of nothing but these words is
#: junk ONLY when an arrow/symbol is present too — a bare real title
#: "Next" has no arrow and is never junked by shape.
_NAV_WORDS = frozenset({"next", "prev", "previous", "page"})
_NAV_ARROWS = ("→", "←", "↔", "⇒", "⇐", "»", "«", "›", "‹", "▶", "◀")


def is_junk_track_title(title: Any) -> bool:
    """True when ``title`` is a page/site string, not a track.

    Normalized (lowercased, whitespace collapsed); a trailing
    ``[...]`` bracket suffix (the grown source's domain tag) is
    stripped first, so ``"Collections [grown:cdn.freesound.org]"``
    is junk exactly like ``"Collections"``. A real track that
    merely shares a word (``"Collections of Love"``,
    ``"Random Sound Waves"``) is not junk — the match is on the
    whole title, never a substring — and a navigation row needs its
    arrow (``"next →"`` is junk, a bare ``"Next"`` is a title).
    Never raises.
    """
    try:
        t = re.sub(r"\s+", " ", str(title or "")).strip().lower()
        t = re.sub(r"\s*\[[^\]]*\]\s*$", "", t).strip()
        if t in _JUNK_TRACK_TITLES:
            return True
        words = re.findall(r"[a-z0-9]+", t)
        return bool(words) \
            and all(w in _NAV_WORDS for w in words) \
            and any(a in t for a in _NAV_ARROWS)
    except Exception:  # noqa: BLE001
        return False


def pick_list_eligible(cand_title: str, cand_artist: str,
                       query_title: str, query_artist: str) -> bool:
    """May this NON-confident candidate appear on a pick list for the
    request?

    A pick list is a choice between plausible tracks, not a dump of
    everything the sweep found (owner report 2026-12-06: "fast Ava
    by Amy" offered Famy, Add Me Up, a contradicting artist and
    freesound chrome as picks). Three gates, all cheap, all
    fail-closed:

    * not a junk page/site title;
    * shares at least one requested title token (``match_confidence``
      above zero) — "Add Me Up" for "Ava" is not a pick;
    * the artist field, when it names an artist, does not contradict
      the requested artist — "BURN feat. Ava Max" by BigXthaPlug is
      not a pick for "Ava" by Amy.

    An empty artist field keeps the title test only (the
    title-evidence fallback). Never raises.
    """
    try:
        if is_junk_track_title(cand_title):
            return False
        if (query_title or "").strip() \
                and match_confidence(cand_title, cand_artist,
                                     query_title, query_artist) <= 0:
            return False
        return not ((query_artist or "").strip()
                    and (cand_artist or "").strip()
                    and artists_contradict(cand_artist, query_artist))
    except Exception:  # noqa: BLE001
        return False


def format_picklist(candidates: list[Any], query: str, token: str) -> str:
    """Compact numbered pick-list.  Never raises.

    Every entry names its source, and 30s-preview entries say so —
    picking a preview blind is a wasted download and a confused user.

    The list is one rung of the message design system
    (``social.chat.design``): the house divider, the double-struck
    ``MUSIC PICK`` header, the requested song as a name in script —
    and the ROWS wear it too (title and artist as names in script).
    Two lines are load-bearing and stay byte-identical plain ASCII:

    * the row numbers (``1. …``) — the adapters derive the tappable
      buttons from lines starting with an ASCII digit + ``". "``;
      a styled number would silently kill every button;
    * the ``pick:<token>`` marker — the adapters match it with
      ``pick:([0-9a-f]{8})`` to resolve the tap.

    The ``"— pick one"`` phrase stays in the query line: the button
    derivation keys on it too.
    """
    try:
        from ..social.chat.design import divider, header, name

        lines = [
            divider(),
            f"🎵 {header('MUSIC PICK')}",
            f"“{name(query)}” — pick one (reply with the number):",
        ]
        from .caps import env_cap

        _limit = env_cap("NM_PICK_LIMIT", 0)
        for i, c in enumerate(
                candidates[:_limit] if _limit else candidates, 1):
            title = (getattr(c, "title", "") or "untitled").strip()
            artist = (getattr(c, "artist", "") or "").strip()
            dur = format_duration(getattr(c, "duration", 0))
            who = f" — {name(artist)}" if artist else ""
            when = f" ({dur})" if dur and dur != "0:00" else ""
            kind = str(getattr(c, "kind", "") or "").lower()
            label = _KIND_LABELS.get(kind, "") or kind
            source_name = str(getattr(c, "source_name", "") or "")
            if kind in ("itunes", "deezer") \
                    or "preview" in source_name.lower():
                tag = f" [{label} · 30s preview]" if label \
                    else " [30s preview]"
            elif getattr(c, "downloadable", True) is False:
                tag = f" [{label} · metadata only]" if label \
                    else " [metadata only]"
            elif label:
                tag = f" [{label}]"
            else:
                tag = ""
            # The row number stays plain ASCII (the derivation keys
            # on it); the title and artist wear the design.
            lines.append(f"{i}. {name(title)}{who}{when}{tag}")
        lines.append("tap a button below 👇")
        if token:
            lines.append(f"pick:{token}")
        return "\n".join(lines)
    except Exception:  # noqa: BLE001
        return f"🎵 “{query}” — pick one by number."
