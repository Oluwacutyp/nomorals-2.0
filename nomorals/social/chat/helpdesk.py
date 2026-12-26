"""Helpdesk: search the command catalog by what you want to DO.

The catalog tables in :mod:`.control` (CONTROL_COMMANDS,
COMMAND_DETAILS, LIST_ONELINERS, LIST_GROUPS, PUBLIC_COMMANDS) are
the single source of truth — this module builds a read-only
:class:`CommandDoc` view over them and ranks it. No command data is
duplicated here; the only authored data is the synonym/intent map
(words people say that no command page happens to contain, e.g.
"remind" for /schedule) and the query preprocessing.

Ranking is lexical + hash-embedder, fused with reciprocal-rank
fusion from the retrieval spine (``nomorals.retrieval.spine``):
field-weighted token overlap (kind/alias > oneliner > what >
usage/example) is one ranking, cosine over HashEmbedder vectors of
the same weighted text is the other, RRF fuses them. Pure,
offline, deterministic — no model, no network, no I/O except the
explicit usage/gap ledger at the bottom.

Public safety: ``public_only=True`` filters to PUBLIC_COMMANDS
(+ public games, which caller_may_run also admits) BEFORE ranking,
so an owner-only command can never leak into a public result,
suggestion, or related row. ``platform="whatsapp"`` drops the
kinds WhatsApp cannot execute (WHATSAPP_UNSUPPORTED_KINDS).

Config (env, read at call time so tests/operators can flip live):
``NM_HELP_NL_MODE`` off|suggest|auto (default suggest),
``NM_HELP_UNKNOWN_MODE`` off|suggest|auto (default suggest),
``NM_HELP_NEXT_STEP`` off|related|smart (default related),
``NM_HELP_ONBOARDING`` guided|checklist|off (default guided),
``NM_HELP_NL_THRESHOLD`` float confidence floor for auto/suggest.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "CommandDoc", "SearchHit", "command_docs", "doc_for",
    "search_commands", "answer_how", "suggest_for",
    "preprocess_query", "is_how_question", "render_search_page",
    "search_button_rows", "related_button_row", "safe_run_example",
    "help_config", "HelpLedger", "default_ledger",
    "render_gaps", "accuracy_probe", "suggest_unknown",
]

# ── config ──────────────────────────────────────────────────────

_MODES = {
    "nl_mode": ("NM_HELP_NL_MODE", "suggest", ("off", "suggest", "auto")),
    "unknown_mode": ("NM_HELP_UNKNOWN_MODE", "suggest",
                     ("off", "suggest", "auto")),
    "next_step": ("NM_HELP_NEXT_STEP", "related",
                  ("off", "related", "smart")),
    "onboarding": ("NM_HELP_ONBOARDING", "guided",
                   ("guided", "checklist", "off")),
}


def help_config() -> dict[str, Any]:
    """Live help configuration (env-backed, invalid → default)."""
    out: dict[str, Any] = {}
    for key, (env, default, allowed) in _MODES.items():
        raw = (os.environ.get(env, "") or "").strip().lower()
        out[key] = raw if raw in allowed else default
    try:
        out["nl_threshold"] = float(
            os.environ.get("NM_HELP_NL_THRESHOLD", "") or 0.35)
    except ValueError:
        out["nl_threshold"] = 0.35
    return out


# ── the doc view ────────────────────────────────────────────────

@dataclass(frozen=True)
class CommandDoc:
    """One command's help page as a searchable document.

    Built from the control tables at call time (cached per process
    in :func:`command_docs`); never authored here.
    """

    kind: str
    oneliner: str
    what: str
    usage: str
    example: str
    related: tuple[str, ...] = ()
    group: str = ""
    aliases: tuple[str, ...] = ()
    public: bool = False
    min_args: int = 0
    max_args: int | None = None

    @property
    def command(self) -> str:
        return f"/{self.kind}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "command": self.command,
            "oneliner": self.oneliner, "what": self.what,
            "usage": self.usage, "example": self.example,
            "related": list(self.related), "group": self.group,
            "aliases": list(self.aliases), "public": self.public,
        }


_RELATED_RE = re.compile(r"/([a-z0-9][a-z0-9_-]*)")
_ALIAS_OF_RE = re.compile(r"alias of /([a-z0-9][a-z0-9_-]*)", re.I)

_DOCS_CACHE: tuple[CommandDoc, ...] | None = None
_DOCS_FINGERPRINT: Any = None

#: Hash-embedder vectors per kind, derived from the docs above —
#: cleared whenever the docs rebuild, so a stale vector never
#: answers for a changed doc.
_EMBED_CACHE: dict[str, list[float]] = {}


def _docs_fingerprint() -> tuple:
    """The source tables' shape, for cache validation.

    Keys of every registry :func:`_build_docs` reads, plus the
    group structure — a plugin registering a command, or a test
    patching a table, changes the fingerprint, so the docs are
    rebuilt instead of serving a stale snapshot.
    """
    from .control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        GAME_ALIASES,
        GAME_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
    )

    return (
        tuple(sorted(CONTROL_COMMANDS)),
        tuple(sorted(COMMAND_DETAILS)),
        tuple(sorted(LIST_ONELINERS)),
        tuple(sorted(PUBLIC_COMMANDS)),
        tuple(sorted(GAME_COMMANDS)),
        tuple(sorted(GAME_ALIASES)),
        tuple((title, tuple(kinds)) for title, kinds in LIST_GROUPS),
    )


def _build_docs() -> tuple[CommandDoc, ...]:
    from .control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        GAME_ALIASES,
        GAME_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
    )

    group_of: dict[str, str] = {}
    for title, kinds in LIST_GROUPS:
        for kind in kinds:
            group_of.setdefault(kind, title)

    # Aliases from the tables themselves: "alias of /x" in a page's
    # what, plus the game-alias map (quizduel → duel). Both
    # directions are indexed: the alias kind names its target, and
    # the target gains the alias as a searchable name.
    aliases: dict[str, set[str]] = {k: set() for k in CONTROL_COMMANDS}
    for kind, detail in COMMAND_DETAILS.items():
        m = _ALIAS_OF_RE.search(str(detail.get("what", "")))
        if m and m.group(1) in CONTROL_COMMANDS and m.group(1) != kind:
            aliases[kind].add(m.group(1))
            aliases[m.group(1)].add(kind)
    for alias, target in GAME_ALIASES.items():
        if alias in aliases and target in aliases:
            aliases[alias].add(target)
            aliases[target].add(alias)

    docs = []
    for kind, (min_args, max_args) in CONTROL_COMMANDS.items():
        detail = COMMAND_DETAILS.get(kind, {})
        related = tuple(
            r for r in _RELATED_RE.findall(str(detail.get("related", "")))
            if r in CONTROL_COMMANDS and r != kind)
        docs.append(CommandDoc(
            kind=kind,
            oneliner=LIST_ONELINERS.get(kind, ""),
            what=str(detail.get("what", "")),
            usage=str(detail.get("usage", f"/{kind}")),
            example=str(detail.get("example", f"/{kind}")),
            related=related,
            group=group_of.get(kind, ""),
            aliases=tuple(sorted(aliases.get(kind, ()))),
            public=kind in PUBLIC_COMMANDS or kind in GAME_COMMANDS,
            min_args=min_args, max_args=max_args,
        ))
    return tuple(docs)


def command_docs() -> tuple[CommandDoc, ...]:
    """Every command doc, built once per process from the tables.

    Rebuilt when the source tables change: the tables are mutable
    module-level registries — plugins register commands at runtime
    and tests patch them — and a cache built under a patched table
    used to outlive the patch. The tour test's 20-command stub
    (``test_chat_jobs.TourCancelTest`` patches CONTROL_COMMANDS
    while ``_tour_all`` probes) built the docs from 20 fake kinds
    and every later search in the process saw only those 20
    (16 helpdesk failures after test_chat_jobs.py). The embed
    cache is derived from the docs, so it clears with them.
    """
    global _DOCS_CACHE, _DOCS_FINGERPRINT
    fingerprint = _docs_fingerprint()
    if _DOCS_CACHE is None or fingerprint != _DOCS_FINGERPRINT:
        _DOCS_CACHE = _build_docs()
        _DOCS_FINGERPRINT = fingerprint
        _EMBED_CACHE.clear()
    return _DOCS_CACHE


def doc_for(kind: str) -> CommandDoc | None:
    kind = (kind or "").strip().lstrip("/").lower()
    for doc in command_docs():
        if doc.kind == kind:
            return doc
    return None


def _visible(doc: CommandDoc, public_only: bool,
             platform: str) -> bool:
    if public_only and not doc.public:
        return False
    if (platform or "").strip().lower() in ("whatsapp", "wa"):
        from .control import WHATSAPP_UNSUPPORTED_KINDS
        if doc.kind in WHATSAPP_UNSUPPORTED_KINDS:
            return False
    return True


# ── query preprocessing + synonyms ──────────────────────────────

_HOW_PREFIXES = (
    "how do i", "how can i", "how to", "how would i", "how does one",
    "can you", "could you", "please", "i want to", "i need to",
    "i wanna", "help me", "show me how to", "tell me how to",
    "is there a way to", "what command", "which command",
    "what's the command to", "whats the command to",
)

_STOP = frozenset(
    "the a an and or of to in on at for with is it i me my you your "
    "do does can could would please how what which someone somebody "
    "something anything this that from into out up down".split())


def preprocess_query(query: str) -> str:
    """Strip how-do-I framing; keep the intent words."""
    q = " ".join(str(query or "").strip().lower().rstrip("?!.").split())
    changed = True
    while changed:
        changed = False
        for prefix in _HOW_PREFIXES:
            if q == prefix:
                return ""
            if q.startswith(prefix + " "):
                q = q[len(prefix):].strip()
                changed = True
    return q


def is_how_question(text: str) -> bool:
    """True when plain text is asking how to do something here."""
    t = " ".join(str(text or "").strip().lower().split())
    if not t or t.startswith("/"):
        return False
    return any(t == p or t.startswith(p + " ") for p in _HOW_PREFIXES[:12])


#: Intent synonyms: words people say → catalog words/kinds they
#: mean. Expansion tokens join the query (lower weight than typed
#: words); a value that is a kind name also boosts that kind.
#: Derived from the alias families where they exist (tl/translate,
#: wis/wisdom, ttdl/tiktok…) plus plain-English intent words no
#: page contains (remind, background, playlist…).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "remind": ("schedule", "task", "reminder"),
    "reminder": ("schedule", "task"),
    "reminders": ("schedule", "task"),
    "alarm": ("schedule",),
    "playlist": ("mylist", "play", "music", "list"),
    "favourite": ("favorite", "mylist"),
    "favorites": ("favorite", "mylist"),
    "favourites": ("favorite", "mylist"),
    "song": ("play", "music"),
    "songs": ("play", "music"),
    "track": ("play", "music"),
    "background": ("removebg", "transparent", "cut"),
    "transparent": ("removebg",),
    "photo": ("image", "picture"),
    "picture": ("image", "photo"),
    "pic": ("image", "photo"),
    "sticker": ("sticker",),
    "ban": ("ban", "kick", "mute"),
    "kick": ("kick", "ban"),
    "mute": ("mute", "silence"),
    "silence": ("mute",),
    "download": ("download", "video"),
    "video": ("video", "download"),
    "translate": ("translate", "tl"),
    "translation": ("translate", "tl"),
    "language": ("translate",),
    "weather": ("weather",),
    "news": ("news", "headline"),
    "joke": ("joke",),
    "game": ("game",),
    "play": ("play", "game", "music"),
    "save": ("save", "mylist"),
    "list": ("list", "mylist", "commands"),
    "thank": ("thanks",),
    "thanks": ("thanks",),
    "member": ("member", "ban", "kick"),
    "group": ("groups", "gsettings", "rules"),
    "schedule": ("schedule", "calendar"),
    "calendar": ("calendar", "schedule"),
    "search": ("search",),
    "find": ("search", "find"),
    "make": ("create",),
    "create": ("create", "make"),
    "remove": ("removebg", "remove"),
    "delete": ("delete", "forget"),
    "remember": ("remember", "memories"),
    "forget": ("forget",),
    "voice": ("tts", "voice", "speak"),
    "speak": ("tts", "speak"),
    "read": ("read", "book"),
    "book": ("book", "books", "novel"),
    "novel": ("novel", "book"),
    "stickerpack": ("sticker",),
    "qr": ("qr",),
    "ocr": ("ocr",),
    "link": ("shorturl", "download"),
    "url": ("download", "shorturl"),
    "price": ("price", "value"),
    "money": ("money", "balance", "spend"),
    "balance": ("balance",),
    "poll": ("poll", "vote"),
    "vote": ("vote", "poll"),
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9_-]*", text.lower())
            if t not in _STOP]


def _stem(token: str) -> str:
    for suffix in ("ing", "edly", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            return token[: -len(suffix)]
    return token


# ── search ──────────────────────────────────────────────────────

@dataclass
class SearchHit:
    doc: CommandDoc
    score: float = 0.0          # fused RRF score
    confidence: float = 0.0     # 0..1, lexical coverage based
    matched: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        out = self.doc.to_dict()
        out["score"] = round(self.score, 6)
        out["confidence"] = round(self.confidence, 4)
        out["matched"] = list(self.matched)
        return out


_FIELD_WEIGHTS = (
    ("kind", 12.0), ("aliases", 10.0), ("oneliner", 6.0),
    ("what", 3.0), ("group", 2.0), ("usage", 1.5), ("example", 1.0),
)


def _doc_text(doc: CommandDoc) -> str:
    # Weighted by repetition so the hash embedder sees the same
    # field priorities the lexical lane uses.
    return " ".join(
        [doc.kind.replace("-", " ").replace("_", " ")] * 3
        + list(doc.aliases) * 2
        + [doc.oneliner] * 2
        + [doc.what, doc.group, doc.usage, doc.example])


def search_commands(query: str, *, public_only: bool = False,
                    platform: str = "", limit: int | None = 8,
                    ) -> list[SearchHit]:
    """Rank commands for a natural-language query.

    ``limit=None`` means unlimited (no hard cap — the caller
    chooses). Empty/garbage queries return [].
    """
    cleaned = preprocess_query(query)
    qtokens = _tokens(cleaned)
    if not qtokens:
        return []
    docs = [d for d in command_docs() if _visible(d, public_only, platform)]
    if not docs:
        return []

    # Query expansion: typed tokens weight 1, synonym tokens 0.6,
    # stems of typed tokens 0.8 (so "saving" finds "save").
    weights: dict[str, float] = {}
    for tok in qtokens:
        weights[tok] = max(weights.get(tok, 0.0), 1.0)
        weights[_stem(tok)] = max(weights.get(_stem(tok), 0.0), 0.8)
        for syn in SYNONYMS.get(tok, ()) + SYNONYMS.get(_stem(tok), ()):
            weights[syn] = max(weights.get(syn, 0.0), 0.6)

    lexical: dict[str, float] = {}
    matched: dict[str, set[str]] = {}
    coverage: dict[str, float] = {}
    _strength = {"kind": 1.0, "aliases": 1.0, "oneliner": 0.9,
                 "what": 0.6, "group": 0.5, "usage": 0.4,
                 "example": 0.4}
    for doc in docs:
        fields = {
            "kind": {doc.kind} | set(_tokens(doc.kind.replace("-", " ")
                                             .replace("_", " "))),
            "aliases": set(doc.aliases),
            "oneliner": set(_tokens(doc.oneliner)),
            "what": set(_tokens(doc.what)),
            "group": set(_tokens(doc.group)),
            "usage": set(_tokens(doc.usage)),
            "example": set(_tokens(doc.example)),
        }
        stemmed = {name: {_stem(t) for t in toks}
                   for name, toks in fields.items()}
        score = 0.0
        hit_tokens: set[str] = set()
        token_strength: dict[str, float] = {}
        for tok, w in weights.items():
            best = 0.0
            for name, fw in _FIELD_WEIGHTS:
                if tok in fields[name] or _stem(tok) in stemmed[name]:
                    best = max(best, fw)
                elif name in ("kind", "aliases") and len(tok) >= 4 and any(
                        tok in cand or cand in tok
                        for cand in fields[name] if len(cand) >= 4):
                    best = max(best, fw * 0.5)
            if best:
                score += best * w
                if w >= 1.0:
                    hit_tokens.add(tok)
        # Confidence strength per TYPED token: where it matched
        # (kind/oneliner strong, buried in what weak), or 0.85
        # when the doc is a synonym target of the typed word
        # ("remind" -> /schedule, whose page never says remind).
        for tok in set(qtokens):
            strength = 0.0
            for name, _fw in _FIELD_WEIGHTS:
                if tok in fields[name] or _stem(tok) in stemmed[name]:
                    strength = max(strength, _strength[name])
            if doc.kind in SYNONYMS.get(tok, ()) or \
                    doc.kind in SYNONYMS.get(_stem(tok), ()):
                strength = max(strength, 0.85)
            token_strength[tok] = strength
        # Synonym-target kind: the intent map is authored truth
        # ("remind" -> /schedule); a page that merely mentions
        # "reminders" in passing (cgroup events) must not outrank
        # the command the intent names.
        if any(doc.kind in SYNONYMS.get(tok, ()) or
               doc.kind in SYNONYMS.get(_stem(tok), ())
               for tok in set(qtokens)):
            score += 2.0
        # Exact kind / alias typed verbatim wins outright.
        if cleaned.replace(" ", "") in (
                doc.kind.replace("-", "").replace("_", ""),) or \
                cleaned in doc.aliases:
            score += 100.0
            hit_tokens.update(qtokens)
        if score > 0:
            lexical[doc.kind] = score
            matched[doc.kind] = hit_tokens
            coverage[doc.kind] = (
                sum(token_strength.values()) / len(token_strength)
                if token_strength else 0.0)

    if not lexical:
        return []

    lexical_ranking = sorted(lexical, key=lambda k: (-lexical[k], k))

    # Semantic lane: hash-embedder cosine over the same docs.
    semantic_ranking: list[str] = []
    try:
        from ...retrieval.spine import HashEmbedder, cosine_sim, rrf_fuse
        embedder = HashEmbedder()
        qvec = embedder.embed(
            [" ".join(qtokens + [s for t in qtokens
                                 for s in SYNONYMS.get(t, ())])])[0]
        by_kind = {d.kind: d for d in docs}
        sims: dict[str, float] = {}
        for kind in lexical:
            if kind not in _EMBED_CACHE:
                _EMBED_CACHE[kind] = embedder.embed(
                    [_doc_text(by_kind[kind])])[0]
            sims[kind] = cosine_sim(qvec, _EMBED_CACHE[kind])
        semantic_ranking = sorted(
            sims, key=lambda k: (-sims[k], k))
        fused = rrf_fuse([lexical_ranking, semantic_ranking],
                         weights=[2.0, 1.0])
    except Exception:  # noqa: BLE001 — lexical alone still answers
        fused = {k: 1.0 / (60 + i + 1)
                 for i, k in enumerate(lexical_ranking)}

    by_kind = {d.kind: d for d in docs}
    top_lexical = max(lexical.values()) or 1.0
    # Final rank folds typed-token coverage into the fused score:
    # RRF alone lets a page that mentions the words in passing
    # (cgroup "reminders") outrank the command the intent names
    # (/schedule, coverage 0.85 via the synonym map).
    final = {k: fused[k] * (0.25 + coverage.get(k, 0.0))
             for k in fused}
    hits = []
    for kind in sorted(final, key=lambda k: (-final[k], -lexical[k], k)):
        # Confidence: typed-token coverage dominates, relative
        # lexical strength breaks ties. A single exact kind hit
        # is 1.0 by construction (coverage 1, strength 1).
        conf = 0.7 * coverage.get(kind, 0.0) + 0.3 * (
            lexical[kind] / top_lexical)
        hits.append(SearchHit(
            doc=by_kind[kind], score=final[kind],
            confidence=min(1.0, conf),
            matched=tuple(sorted(matched.get(kind, ())))))
    if limit is not None:
        hits = hits[: max(0, int(limit))]
    return hits


def answer_how(query: str, *, public_only: bool = False,
               platform: str = "", limit: int | None = 5,
               ) -> dict[str, Any]:
    """Structured how-do-I answer: best command + alternatives.

    Commands are cited copyable (``/kind`` in backticks in the
    text rendering; structured fields carry the raw strings).
    """
    hits = search_commands(query, public_only=public_only,
                           platform=platform, limit=limit)
    if not hits:
        return {"ok": False, "query": query, "best": None,
                "alternatives": [], "confidence": 0.0,
                "text": (f"no command matches {query!r} yet — "
                         "/help shows the catalog, and this gap "
                         "is logged for the owner.")}
    best, rest = hits[0], hits[1:]
    lines = [
        f"use `{best.doc.example}` — {best.doc.oneliner}",
        f"usage: `{best.doc.usage}`",
        f"full page: `/help {best.doc.kind}`",
    ]
    if rest:
        lines.append("also close: " + " · ".join(
            f"`/{h.doc.kind}`" for h in rest))
    return {"ok": True, "query": query,
            "best": best.to_dict(),
            "alternatives": [h.to_dict() for h in rest],
            "confidence": round(best.confidence, 4),
            "text": "\n".join(lines)}


def suggest_for(kind: str, *, public_only: bool = False,
                platform: str = "", limit: int | None = 4,
                ) -> list[CommandDoc]:
    """Related commands: the related graph first, then same-group
    neighbours (catalog order), aliases resolved to their target
    family. Never suggests the command itself; public filtering
    applies to every suggestion."""
    doc = doc_for(kind)
    if doc is None:
        return []
    out: list[CommandDoc] = []
    seen = {doc.kind}

    def _add(candidate: CommandDoc | None) -> None:
        if candidate is None or candidate.kind in seen:
            return
        if not _visible(candidate, public_only, platform):
            return
        seen.add(candidate.kind)
        out.append(candidate)

    for rel in doc.related:
        _add(doc_for(rel))
    for alias in doc.aliases:
        _add(doc_for(alias))
    if doc.group:
        for other in command_docs():
            if other.group == doc.group:
                _add(other)
            if limit is not None and len(out) >= limit:
                break
    return out if limit is None else out[: max(0, int(limit))]


def suggest_unknown(typed: str, *, public_only: bool = False,
                    platform: str = "", limit: int | None = 4,
                    ) -> list[SearchHit]:
    """Did-you-mean for an unknown slash command: edit-distance
    over kind/alias names, then intent search as backfill."""
    import difflib
    name = (typed or "").strip().lstrip("/").lower().split("@")[0]
    if not name:
        return []
    docs = [d for d in command_docs()
            if _visible(d, public_only, platform)]
    scored = []
    for doc in docs:
        best = difflib.SequenceMatcher(None, name, doc.kind).ratio()
        for alias in doc.aliases:
            best = max(best, difflib.SequenceMatcher(
                None, name, alias).ratio())
        if doc.kind.startswith(name) or name.startswith(doc.kind):
            best = max(best, 0.85)
        if best >= 0.55:
            scored.append((best, doc))
    scored.sort(key=lambda kv: (-kv[0], kv[1].kind))
    hits = [SearchHit(doc=doc, score=ratio, confidence=ratio,
                      matched=(name,)) for ratio, doc in scored]
    if limit is not None:
        hits = hits[:limit]
    if not hits:
        hits = search_commands(name, public_only=public_only,
                               platform=platform, limit=limit)
    return hits


# ── rendering (designed system surface, copyable commands) ─────

def safe_run_example(doc: CommandDoc) -> str:
    """The example as a runnable button payload, or "".

    Only arg-free examples (exactly ``/kind``) or examples whose
    tail is a plain safe verb get a Run button — a button must
    never fire a command with placeholder args (``<url>``,
    ``@member``) or a destructive verb.
    """
    example = (doc.example or "").strip()
    if not example.startswith("/"):
        return ""
    head, _, tail = example[1:].partition(" ")
    if head.lower() != doc.kind:
        return ""
    tail = tail.strip()
    if not tail:
        return doc.kind
    if re.fullmatch(r"[a-z][a-z-]*", tail) and tail not in (
            "confirm", "cancel", "delete", "rm", "remove", "clear",
            "off", "stop", "quit", "forget"):
        return f"{doc.kind} {tail}"
    return ""


def search_button_rows(hits: Iterable[SearchHit], *,
                       public_only: bool = False,
                       platform: str = "",
                       ) -> list[list[tuple[str, str]]]:
    """Actionable rows for search hits: per hit a help-page
    button (and a Run button only for a safe example), then Home.
    Every button names the thing displayed beside it."""
    rows: list[list[tuple[str, str]]] = []
    for hit in hits:
        row = [(f"📖 /{hit.doc.kind}", f"help {hit.doc.kind}")]
        run = safe_run_example(hit.doc)
        if run:
            row.append((f"▶️ Run /{run}", run))
        rows.append(row)
    rows.append([("🏠 Home", "menu"), ("🧭 Catalog", "help")])
    return rows


def related_button_row(kind: str, *, public_only: bool = False,
                       platform: str = "", limit: int | None = 3,
                       ) -> list[tuple[str, str]]:
    """Next-step row: related commands' help pages + Home."""
    row = [(f"➡️ /{doc.kind}", f"help {doc.kind}")
           for doc in suggest_for(kind, public_only=public_only,
                                  platform=platform, limit=limit)]
    if row:
        row.append(("🏠 Home", "menu"))
    return row


def render_search_page(query: str, hits: list[SearchHit], *,
                       public_only: bool = False) -> str:
    """The /help <words> results page: designed, copyable."""
    from .style import cmd, escape, section
    if not hits:
        return (f"{section('🔎', 'help search')}\n"
                f"no command matches {escape(repr(query))} yet.\n"
                f"{cmd('/help')} — the catalog · "
                f"{cmd('/menu')} — browse by system")
    lines = [section("🔎", f"help — {query}"), ""]
    for i, hit in enumerate(hits, 1):
        doc = hit.doc
        lines.append(
            f"{i}. {cmd('/' + doc.kind)} — {escape(doc.oneliner)}")
        lines.append(f"   try: {cmd(doc.example)}")
    lines.append("")
    lines.append(
        f"{cmd('/help')} <command> — full page · "
        f"{cmd('/menu')} — Home")
    return "\n".join(lines)


# ── usage ledger + help-gap analytics ───────────────────────────

class HelpLedger:
    """Per-chat command usage + help gaps, one small JSON store.

    ``path=None`` keeps it in memory (tests). Reads never raise;
    a corrupt file reads as a fresh ledger. No caps: history is
    kept whole unless the caller prunes — counts and recency are
    derived, never truncated silently.
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._load() if self._path else {}

    def _load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
        return raw if isinstance(raw, dict) else {}

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, sort_keys=True),
                           encoding="utf-8")
            os.replace(tmp, self._path)
        except Exception:  # noqa: BLE001 — memory copy stands
            pass

    def record_use(self, chat_key: str, kind: str) -> None:
        with self._lock:
            chats = dict(self._data.get("chats") or {})
            entry = dict(chats.get(chat_key) or {})
            counts = dict(entry.get("counts") or {})
            counts[kind] = int(counts.get(kind, 0)) + 1
            entry["counts"] = counts
            recent = [k for k in (entry.get("recent") or [])
                      if k != kind]
            recent.append(kind)
            entry["recent"] = recent
            entry["last_at"] = time.time()
            chats[chat_key] = entry
            self._data["chats"] = chats
            self._save()

    def recent(self, chat_key: str, limit: int | None = None,
               ) -> list[str]:
        entry = (self._data.get("chats") or {}).get(chat_key) or {}
        out = list(reversed(entry.get("recent") or []))
        return out if limit is None else out[:limit]

    def frequent(self, chat_key: str, limit: int | None = None,
                 ) -> list[tuple[str, int]]:
        entry = (self._data.get("chats") or {}).get(chat_key) or {}
        out = sorted((entry.get("counts") or {}).items(),
                     key=lambda kv: (-int(kv[1]), kv[0]))
        out = [(str(k), int(v)) for k, v in out]
        return out if limit is None else out[:limit]

    def seen_chat(self, chat_key: str) -> bool:
        return chat_key in (self._data.get("chats") or {}) or \
            chat_key in (self._data.get("first_run") or {})

    def mark_first_run(self, chat_key: str) -> bool:
        """True exactly once per chat (the first /start)."""
        with self._lock:
            first = dict(self._data.get("first_run") or {})
            if chat_key in first:
                return False
            first[chat_key] = time.time()
            self._data["first_run"] = first
            self._save()
            return True

    def record_gap(self, query: str, *, chat_key: str = "",
                   public_only: bool = False,
                   best_kind: str = "", confidence: float = 0.0,
                   ) -> None:
        """A help search that found nothing (or nothing confident)
        — the raw material for fixing the catalog."""
        with self._lock:
            gaps = list(self._data.get("gaps") or [])
            gaps.append({
                "query": str(query)[:200], "chat": chat_key,
                "public_only": bool(public_only),
                "best_kind": best_kind,
                "confidence": round(float(confidence), 4),
                "at": time.time(),
            })
            self._data["gaps"] = gaps
            self._save()

    def gaps(self, limit: int | None = None) -> list[dict[str, Any]]:
        out = list(reversed(self._data.get("gaps") or []))
        return out if limit is None else out[:limit]

    def gap_summary(self, limit: int | None = 10,
                    ) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for gap in self._data.get("gaps") or []:
            q = str(gap.get("query", "")).strip().lower()
            if q:
                counts[q] = counts.get(q, 0) + 1
        out = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        return out if limit is None else out[:limit]


_LEDGER: HelpLedger | None = None
_LEDGER_LOCK = threading.Lock()


def default_ledger(home: str | Path | None = None) -> HelpLedger:
    """The process-wide ledger under the Devon home."""
    global _LEDGER
    with _LEDGER_LOCK:
        if _LEDGER is None:
            base = Path(home) if home else Path(
                os.environ.get("NM_HOME", "")
                or Path.home() / ".nomorals")
            _LEDGER = HelpLedger(path=base.expanduser() / "helpdesk.json")
        return _LEDGER


def render_gaps(ledger: HelpLedger | None = None, *,
                limit: int | None = 15) -> str:
    """Owner surface: what people asked help for and didn't find."""
    from .style import cmd, escape, section
    ledger = ledger or default_ledger()
    summary = ledger.gap_summary(limit=limit)
    if not summary:
        return (f"{section('🕳️', 'help gaps')}\n"
                "no gaps logged — every help search so far found "
                "its command.")
    lines = [section("🕳️", "help gaps — asked, not found"), ""]
    for query, count in summary:
        lines.append(f"• {escape(repr(query))} ×{count} — "
                     f"try {cmd('/help ' + query)}")
    lines.append("")
    lines.append(f"{cmd('/help')} — catalog · {cmd('/menu')} — Home")
    return "\n".join(lines)


# ── accuracy probe ──────────────────────────────────────────────

#: Fixed fixture set: (query, acceptable top kinds). The probe
#: reports top-1 / top-5 over these; tests pin the floor.
ACCURACY_FIXTURES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("save a song to my list", ("mylist", "save")),
    ("remind me tomorrow", ("schedule", "task")),
    ("download a video", ("download", "video")),
    ("ban someone", ("ban",)),
    ("make a sticker", ("sticker",)),
    ("remove background from photo", ("removebg",)),
    ("play a song", ("play",)),
    ("translate this to french", ("translate", "tl")),
    ("what is the weather", ("weather",)),
    ("tell me a joke", ("joke", "dadjoke")),
    ("start a game", ("game",)),
    ("thank a member", ("thanks",)),
    ("make a qr code", ("qr",)),
    ("read the text in this photo", ("ocr",)),
    ("search the web", ("search",)),
    ("write a book", ("book", "books", "novel")),
)


def accuracy_probe(fixtures=ACCURACY_FIXTURES, *,
                   public_only: bool = False) -> dict[str, Any]:
    """Top-1/top-5 accuracy over the fixture set (report, not gate
    — tests assert the floor so regressions are visible)."""
    rows = []
    top1 = top5 = 0
    for query, acceptable in fixtures:
        hits = search_commands(query, public_only=public_only, limit=5)
        kinds = [h.doc.kind for h in hits]
        hit1 = bool(kinds) and kinds[0] in acceptable
        hit5 = any(k in acceptable for k in kinds)
        top1 += hit1
        top5 += hit5
        rows.append({"query": query, "acceptable": list(acceptable),
                     "got": kinds, "top1": hit1, "top5": hit5})
    total = len(fixtures) or 1
    return {"total": len(fixtures), "top1": top1, "top5": top5,
            "top1_rate": round(top1 / total, 4),
            "top5_rate": round(top5 / total, 4), "rows": rows}
