"""PartnerBrain: stateless-per-message cognition for the partner."""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from typing import Any, Callable

from ...core.config import Settings
from ...core.ids import ulid_now
from ...core.logging_setup import get_logger
from ...core.turn_extras import TURN_EXTRA_KEYS
from ...core.turn_extras import turn_extra as _turn_extra
from ...llm.base import Message, SamplingParams
from ...partner.background import BackgroundSelector
from ...partner.gating import gate_decision, is_owner_chat, is_restricted
from ...partner.lexicon_feed import LexiconFeed, seed_partner_lexicon
from ...partner.mood import MoodEngine
from ...partner.persona import Persona, default_persona
from ...partner.presence import decide_presence
from ...partner.relationship import Relationship
from ...partner.responder import PartnerResponder, detect_signals
from ...social.chat.base import ChatKind, ChatMessage, ChatRef
from ...storage.kv import KVStore
from .outcome import PresenceOutcome


def _extras_for_turn(context: Any) -> dict[str, Any]:
    """This turn's extras: the thread-local turn slot first, the shared
    context extras when no turn is active on this thread (see
    :mod:`nomorals.core.turn_extras`). Turns now run concurrently, so
    reading the shared slot directly could return another turn's
    attachments / open document / open link."""
    return {k: _turn_extra(context, k) for k in TURN_EXTRA_KEYS}
from .approvals import _key_set
from .failures import record_failure

_log = get_logger(__name__)


# One STT-failure formatter (infra spec §4.2): the canonical implementation
# lives in nomorals.core.errors.short_stt_reason; this is an alias so the
# two former copies (brain + pingpong) can never drift again.
from ...core.errors import short_stt_reason as _short_stt_reason


def _style_overrides_for(chat_key: str) -> dict[str, Any]:
    """This chat's style-override deltas (spec §3.4). Never raises —
    a store failure falls back to no overrides, never breaks a reply."""
    try:
        from ...partner.style_overrides import get_overrides

        return get_overrides(chat_key or "")
    except Exception as e:
        record_failure("brain._style_overrides_for", e)
        return {}


def apply_context_budget(lines, budget_tokens):
    """Budget layer over brain context lines (context/ standalone round).

    The tool-loop prompt used to take context lines unbounded. Now the
    configured ``memory.context_budget_tokens`` (0 = unlimited, the
    no-cap rule) bounds them: mode from ``NM_CONTEXT_BRAIN_BUDGET``
    (compress|report|off, default compress). Compress mode shrinks the
    longest lines first with the context engine's extractive summary,
    keeps order, and appends an honest marker naming what shrank —
    never silently drops a line. Report mode only logs. Never raises:
    a budget failure must not cost the reply.
    """
    lines = [str(ln) for ln in (lines or [])]
    try:
        budget = int(budget_tokens or 0)
        mode = os.environ.get("NM_CONTEXT_BRAIN_BUDGET", "compress").strip().lower()
        if budget <= 0 or mode == "off" or not lines:
            return lines
        from ...context.compress import extractive_summary
        from ...context.sections import token_count

        total = sum(token_count(ln) for ln in lines)
        if total <= budget:
            return lines
        if mode == "report":
            _log.info("context budget: %d tokens over budget %d "
                      "(report mode, lines unchanged)", total, budget)
            return lines
        out = list(lines)
        shrank = 0
        # Longest first; each pass at least halves its target line.
        while sum(token_count(ln) for ln in out) > budget:
            idx = max(range(len(out)), key=lambda i: token_count(out[i]))
            cur = token_count(out[idx])
            if cur <= 8:
                break
            over = sum(token_count(ln) for ln in out) - budget
            target = max(8, cur - over)
            new = extractive_summary(out[idx], target)
            if token_count(new) >= cur:
                new = out[idx][: max(32, len(out[idx]) // 2)]
            if new == out[idx]:
                break
            out[idx] = new
            shrank += 1
        if shrank:
            out.append(
                f"[context budget: {shrank} background line(s) compressed "
                f"to fit {budget} tokens; ask /context budget]")
        return out
    except Exception as e:  # noqa: BLE001 — never load-bearing
        record_failure("brain.apply_context_budget", e)
        return lines


# ── calibrated abstention (owner phase: the gate's first consumer) ──
# The abstention discipline lives in ``llm/abstention.py``; these
# helpers measure the gate's inputs from one ordinary turn.  Nothing
# here invents a confidence: every number is measured from the turn's
# own text and the evidence it actually retrieved — the calibration
# loop's own rule (trajectory rows carry no stated confidence, and
# inventing one would be fake data) applies to brain answers too.

#: Words that carry no knowledge content in a question: question
#: words, auxiliaries, articles, prepositions, pronouns, knowledge
#: verbs ("tell", "explain"), and the social-opener tokens ("up",
#: "new", "going") that make "what's up?" and "how are you?" greetings
#: rather than knowledge questions.  A question with no word left
#: after removing them asks about nothing in particular.
_ABSTAIN_STOPWORDS = frozenset((
    "what", "why", "how", "when", "where", "who", "which", "whose", "whom",
    "is", "are", "was", "were", "do", "does", "did", "can", "could", "will",
    "would", "should", "shall", "may", "might", "must",
    "am", "be", "been", "being", "have", "has", "had", "get", "got",
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "at", "for",
    "with", "by", "about", "as", "it", "its", "this", "that", "these",
    "those", "there", "here",
    "i", "you", "he", "she", "we", "they", "me", "him", "her", "us", "them",
    "my", "your", "his", "our", "their", "mine", "yours", "ours",
    "please", "tell", "explain", "describe", "summarise", "summarize",
    "list", "show", "know", "remember", "recall",
    "up", "new", "going", "doing", "happening",
    "s", "not", "no", "yes",
))

#: Imperative knowledge starts ("tell me about X", "explain Y").
_ABSTAIN_KNOWLEDGE_VERBS = (
    "tell me", "explain", "describe", "summarise", "summarize", "list ",
)

#: Polite prefixes stripped before the knowledge-verb check, so "can
#: you explain X" reads as the knowledge request it is.
_ABSTAIN_POLITE_PREFIXES = ("can you ", "could you ", "please ")

#: Her-directed question starts — questions about her own plans,
#: feelings, or actions ("are you coming?", "do you want to go?").
#: These are not knowledge questions: she answers them from her own
#: state, not from retrieved evidence.
_ABSTAIN_HER_DIRECTED_RE = re.compile(
    r"^\s*(?:are you|do you (?:want|like|need|mind)|can you|could you"
    r"|will you|would you|should you)\b",
    re.IGNORECASE)
#: ...except the knowledge-seeking "do you" forms, which stay gated.
_ABSTAIN_KNOWLEDGE_DO_YOU_RE = re.compile(
    r"^\s*do you (?:know|remember|recall|have)\b", re.IGNORECASE)

#: Opinion-seeking questions ("what do you think?", "how do you
#: feel?") — the answer is her stance, not a retrievable fact, so
#: they are not knowledge questions either.  Same category as the
#: her-directed exclusion: the answer comes from her, not from
#: evidence.  A question framed as an opinion ("do you think the
#: venue is booked?") is left to the model for the same reason.
_ABSTAIN_OPINION_RE = re.compile(
    r"\byou (?:think|feel|reckon)\b", re.IGNORECASE)

#: Question-word / auxiliary starts (mirrors the shape of
#: ``memory.extract._looks_like_question``).
_ABSTAIN_QUESTION_START_RE = re.compile(
    r"^\s*(?:what|why|how|when|where|who|which|do|does|did|can|could"
    r"|will|would|should|is|are|was|were)\b",
    re.IGNORECASE)


def _stem(word: str) -> str:
    """Light lexical stem: strip one inflectional suffix, then a
    trailing "e" — so "decide"/"decided"/"deciding" all read "decid"
    and "venue"/"venues" both read "venu".  Deterministic, no NLTK;
    applied to both sides of every overlap, so over-stemming can only
    match words that stem identically."""
    w = word
    if len(w) > 4 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 3 and (w.endswith("ed") or w.endswith("es")):
        w = w[:-2]
    elif len(w) > 2 and w.endswith("s"):
        w = w[:-1]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


def _content_words(text: str) -> list[str]:
    """The question's content words: lowercase word tokens minus the
    stopwords above, in order, duplicates kept."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [w for w in words if w not in _ABSTAIN_STOPWORDS]


def _is_knowledge_question(text: str) -> bool:
    """True when the text asks a knowledge question — the only turns
    the abstention gate applies to.

    Shape mirrors ``memory.extract._looks_like_question`` (ends with
    "?" or starts with a question word / auxiliary), plus the
    imperative knowledge starts, plus polite-prefixed knowledge
    requests ("can you explain X").  Three exclusions keep the gate
    off social turns: her-directed questions ("are you coming?")
    answer from her own state, opinion questions ("what do you
    think?") answer from her stance, and a question with no content
    word left ("how are you?", "what's up?") is a greeting, not a
    question about something.  Known residual, named not hidden:
    polite action requests ("could you send me the file?") bypass
    the gate by the her-directed rule even when the file's contents
    would be knowledge — a future pass can fold them in.
    """
    stripped = (text or "").strip()
    if not stripped:
        return False
    lowered = stripped.lower()
    for prefix in _ABSTAIN_POLITE_PREFIXES:
        if lowered.startswith(prefix):
            rest = lowered[len(prefix):]
            if (rest.startswith(_ABSTAIN_KNOWLEDGE_VERBS)
                    or _ABSTAIN_QUESTION_START_RE.match(rest)):
                return bool(_content_words(stripped))
            break
    if (_ABSTAIN_HER_DIRECTED_RE.match(stripped)
            and not _ABSTAIN_KNOWLEDGE_DO_YOU_RE.match(stripped)):
        return False
    if _ABSTAIN_OPINION_RE.search(stripped):
        return False
    question_shaped = (
        stripped.endswith("?")
        or bool(_ABSTAIN_QUESTION_START_RE.match(stripped))
        or lowered.startswith(_ABSTAIN_KNOWLEDGE_VERBS))
    if not question_shaped:
        return False
    return bool(_content_words(stripped))


def _abstention_confidence(
    question: str, evidence_texts: list[str] | tuple[str, ...],
    *, reply_to_text: str = "",
) -> tuple[float, int]:
    """(confidence, evidence_count) for one knowledge question,
    measured from the turn — the research formula, generalized.

    ``strength`` is the best single evidence item's coverage of the
    question's content words (research's top-score term, lexical
    instead of BM25); ``coverage`` is how many evidence items back
    the answer, capped at three (research's ``n_docs / 3``);
    ``source_quality`` is the documented 0.8 default — the evidence
    here is the owner's own retrieved records, first-party by
    construction.  No evidence at all scores 0.16: below the hard
    floor, so it abstains.

    A reply-to quote anchors the question: the user is asking about
    the quoted message, so its text grounds the answer by
    construction — the referent is resolved by the reply-to link,
    not by word overlap (a question like "did you sort that thing
    out?" shares no words with the quote it is about).  A quoted
    question therefore scores full strength on the quote.
    """
    from ...llm.abstention import calibrate_confidence

    evidence = [str(t) for t in (evidence_texts or []) if str(t).strip()]
    content = [_stem(w) for w in _content_words(question)]
    if not content:
        return 0.0, len(evidence)
    strength = 0.0
    for item in evidence:
        item_stems = {_stem(w) for w in
                      re.findall(r"[a-z0-9]+", item.lower())}
        if not item_stems:
            continue
        hit = len(set(content) & item_stems) / len(set(content))
        strength = max(strength, hit)
    if str(reply_to_text or "").strip():
        # The question is about the quoted message: the quote is the
        # grounding, whatever words the question happens to share.
        strength = 1.0
        evidence = [*evidence, str(reply_to_text).strip()]
    coverage = min(1.0, len(evidence) / 3.0)
    confidence = calibrate_confidence(strength, coverage)
    return confidence, len(evidence)


def _parts_from_tool_loop_result(result: Any, *, is_owner: bool) -> list[str]:
    """``ToolLoopResult`` -> reply parts, the conversion that used to
    live inline in :meth:`PartnerBrain.generate_with_tools`.

    A failed loop with no answer is one honest error part; an empty
    answer with no failure is no parts at all (the caller falls
    through to the single-shot responder); a degraded loop appends
    its note for the owner only.
    """
    if result is None:
        return []
    if not getattr(result, "ok", True) and not getattr(result, "answer", ""):
        _log.warning("tool loop failed: %s", getattr(result, "error", ""))
        return [f"couldn't do that: {getattr(result, 'error', '')}"]
    parts = [result.answer] if getattr(result, "answer", "") else []
    if (getattr(result, "degraded", False)
            and getattr(result, "degrade_note", "") and is_owner):
        # The owner sees the degradation honestly; outsiders get the
        # clean surface.
        parts.append(f"⏬ {result.degrade_note}")
    return parts


_LOOP_STOPWORDS = frozenset({
    "the", "a", "an", "any", "working", "proper", "real", "good",
    "own", "such", "that", "this", "my", "your", "his", "her", "its",
    "our", "their", "able", "to", "do", "have", "has", "had", "not",
    "no", "tool", "tools", "capability", "capabilities", "feature",
    "function", "functionality", "way", "means", "ability", "right",
    "suitable", "appropriate", "needed", "necessary", "required",
    "use", "used", "using", "available", "access", "built", "in",
    "on", "at", "for", "of", "and", "or", "but", "so", "yet", "with",
    "without", "here", "there", "currently", "still", "even", "just",
    "only", "really", "actually", "direct", "native",
})


def _loop_claims_missing_tool(text: str, registry: Any) -> bool:
    """True when ``text`` claims a tool/capability is missing that the
    LIVE registry actually has (video-defects, 2026-11-19): the digest
    curator folds the LLM's own loop texts in without validating
    capability claims, so a stale refusal ("I don't have an image
    generation tool") was re-reported even though ``image_generate``
    and ``artist`` are registered. A loop that claims a missing tool
    is dropped at store time and at feed time when any capability
    word in the claim matches a registered tool's name token, or the
    whole capability phrase appears in a tool's description. Vague
    claims ("I don't have the right tool for this") match nothing
    and are kept — the filter only drops what the registry proves
    wrong. Fails safe: no registry, no claim, or no match → False.
    """
    if not text or registry is None:
        return False
    low = str(text).lower()
    match = re.search(
        r"(?:don't|do not|doesn't|does not|can't|cannot|haven't|have not)"
        r"\s+(?:have|do|offer|support|got)\b[^.;\n]{0,60}?\btool\b"
        r"|\b(?:no|lack|lacking|missing|without)\b[^.;\n]{0,60}?\btool\b",
        low)
    capability = ""
    if match is not None:
        span = match.group(0)
        span = re.sub(
            r"^(?:don't|do not|doesn't|does not|can't|cannot|haven't|have not)"
            r"\s+(?:have|do|offer|support|got)\b", "", span)
        span = re.sub(r"^(?:no|lack|lacking|missing|without)\b", "", span)
        span = re.sub(r"\btools?\b\s*$", "", span)
        capability = span
    if not capability.strip():
        # "tool for X" shape — the capability follows the word tool.
        after = re.search(r"\btools?\s+(?:for|of)\s+([a-z][a-z ]{2,40})",
                          low)
        if after is not None:
            capability = after.group(1)
    words = [w for w in re.findall(r"[a-z][a-z\-]{2,}", capability)
             if w not in _LOOP_STOPWORDS]
    if not words:
        return False
    phrase = " ".join(words)

    def _loop_stem(word: str) -> str:
        return word[:-1] if word.endswith("s") and not word.endswith("ss") else word

    try:
        names = registry.names()
    except Exception:  # noqa: BLE001 - no registry read: keep the loop
        return False
    for name in names or []:
        tokens = {_loop_stem(tok) for tok in str(name or "").lower().split("_")
                  if tok}
        if any(_loop_stem(w) in tokens for w in words):
            return True
        try:
            spec = registry.get(name)
            desc = str(getattr(spec, "description", "") or "").lower()
        except Exception:  # noqa: BLE001 - one bad spec: skip it
            desc = ""
        if phrase and phrase in desc:
            return True
    return False


class PartnerBrain:
    """All the cognition. The runtime calls :meth:`handle_message` per message."""

    def __init__(
        self,
        context: Any,
        persona: Persona | None = None,
        *,
        settings: Settings | None = None,
        curator: Callable[[str], None] | None = None,
    ) -> None:
        self.context = context
        self.settings = settings or context.settings
        self.persona = persona or default_persona()
        partner_cfg = self.settings.partner
        if partner_cfg.persona_name and partner_cfg.persona_name != self.persona.name:
            self.persona.name = partner_cfg.persona_name
            self.persona.one_liner = self.persona.one_liner  # name swap only
        self.mood = MoodEngine(self.persona.baselines, db=context.db)
        self.relationship = Relationship.load(context.db)
        if partner_cfg.disclosure:
            self.persona.disclosure = partner_cfg.disclosure
        self.background = BackgroundSelector(mode=partner_cfg.background_gate)
        # Dynamic voice feed: scored lexicon terms blended into her phrasing.
        # None when the owner disabled it — lexical influence never overrides
        # owner-set persona/style preferences, and off means off.
        self.lexicon: LexiconFeed | None = None
        if partner_cfg.lexicon_voice:
            self.lexicon = LexiconFeed(context.db)
            if partner_cfg.lexicon_seed and context.db is not None:
                try:
                    seed_partner_lexicon(context.db)
                except Exception as exc:  # noqa: BLE001 - seeding must never break boot
                    _log.warning("partner lexicon seed failed: %s", exc)
        self.responder = PartnerResponder(
            context.router,
            self.persona,
            self.mood,
            self.relationship,
            context.memory,
            self.background,
            lexicon=self.lexicon,
        )
        self.curator_hook = curator
        #: Group chatbot switch, injected by the runtime:
        #: (chat_key) -> bool. None = no group store wired,
        #: listen-first exactly as before.
        self.chatbot_hook = None
        # Last STT failure reason ("" = last attempt worked). Diagnostic
        # only — _spoken_command surfaces it onto the message meta.
        self._last_stt_failure_reason = ""
        self._last_user_seen: dict[str, float] = {}
        # Presence (typing pace, busy gaps) gets its own rng so the mood and
        # sampling randomness stay independent and tests can seed just one.
        self.presence_rng = random.Random()
        # wave 94: the status beacon — how `nm status` (a separate process)
        # knows this one is alive, what is answering, and the last error.
        self._last_reply: dict[str, Any] = {}
        self._last_error = ""

    # ── chat classification ──────────────────────────────────────────────────
    def _chat_flags(self, chat: ChatRef) -> dict[str, Any]:
        row = self.context.db.query_one("SELECT * FROM chats WHERE id = ?", (chat.key,)) or {}
        # Single owner test (nomorals/partner/gating.py) — the gateway's
        # inbound path uses the same function, so rate-limit exemption and
        # reply gating can never disagree about who the owner is.
        is_owner = is_owner_chat(
            chat,
            owner_chats=_key_set(self.settings.partner.owner_chats),
            db_is_owner=bool(row.get("is_owner")),
        )
        in_us = bool(row.get("in_us"))
        last_active = float(row.get("last_active") or 0.0)
        return {
            "is_owner": is_owner,
            "in_us": in_us,
            "last_active": last_active,
        }

    # ── context snapshot (multi-group adoption) ─────────────────────
    def _context_scope(self, message: ChatMessage,
                       is_owner: bool) -> dict[str, Any]:
        """What context this turn may read — the snapshot scope.

        Own-room only for every group, channel, gated surface, and
        stranger DM; owner-private + cross-chat context enter ONLY
        an owner DM on an ungated surface.  This is stricter than
        the persona gate (an owner speaking in a group keeps owner
        treatment there, but the group's prompt still holds only
        the group's context).  The owner's explicit per-turn
        override (``meta["owner_context_override"]`` from the
        owner) wins — sovereignty, not a leak."""
        from .group_runtime import context_scope

        scope = context_scope(message, is_owner_chat=is_owner)
        meta = getattr(message, "meta", None) or {}
        if is_owner and isinstance(meta, dict) \
                and meta.get("owner_context_override"):
            scope = {**scope, "restricted": False,
                     "allow_owner_private": True,
                     "allow_cross_chat": True,
                     "owner_override": True}
        return scope

    def _snapshot_budget_tokens(self) -> int:
        """Capability-invariant context budget: the sizing
        envelope's 12000 on every profile, else settings, else
        12000.  Never shrinks with the machine."""
        try:
            tune = (getattr(self.context, "extras", None) or {}).get(
                "tune")
            sizing = getattr(tune, "sizing", None)
            budget = int(getattr(sizing, "context_budget_tokens", 0)
                         or getattr(tune, "context_budget_tokens", 0)
                         or 0)
            if budget > 0:
                return budget
        except Exception:  # noqa: BLE001
            pass
        try:
            budget = int(getattr(
                getattr(self.settings, "memory", None),
                "context_budget_tokens", 0) or 0)
            if budget > 0:
                return budget
        except Exception:  # noqa: BLE001
            pass
        return 12000

    def assemble_context_snapshot(
            self, message: ChatMessage, *, is_owner: bool,
            categories: dict[str, list[dict[str, Any]]],
    ) -> tuple[dict[str, Any], dict[str, list[str]]]:
        """Scope-filter tagged context records into prompt lines.

        Every candidate line arrives tagged with its room
        (``chat_key``) and ``owner_private``; the snapshot keeps
        only what this turn's scope may see, compacts long
        categories extractively (hot-cached), and returns lines per
        category for prompt assembly.  This — not the restricted
        flag alone — is what feeds generation: a line from another
        group or the owner's private context cannot enter a group
        prompt however it was fetched."""
        from .group_runtime import scoped_lines, snapshot_keep_from_tune

        scope = self._context_scope(message, is_owner)
        keep = snapshot_keep_from_tune(
            None, self._snapshot_budget_tokens())
        cache = getattr(self, "_snapshot_cache", None)
        if cache is None:
            from .group_actors import ContextCache

            cache = self._snapshot_cache = ContextCache(
                keep_recent=keep)
        out: dict[str, list[str]] = {}
        for category, records in categories.items():
            lines = scoped_lines(records, scope)
            snap = cache.snapshot(
                f"{scope['chat_key']}:{category}", lines,
                keep_recent=keep)
            out[category] = list(snap.lines)
        return scope, out

    @staticmethod
    def _tagged(lines: Any, chat_key: str,
                owner_private: bool = False) -> list[dict[str, Any]]:
        return [{"text": str(ln), "chat_key": chat_key,
                 "owner_private": owner_private}
                for ln in (lines or ()) if str(ln).strip()]

    @staticmethod
    def _origin_in_scope(origin_key: str, scope: dict[str, Any],
                         kind: str) -> bool:
        """True when a history row's origin room is this turn's room
        (Telegram family views collapse; a threaded scope contains
        its unthreaded room history)."""
        if not origin_key:
            return True
        if scope.get("allow_cross_chat"):
            return True
        from types import SimpleNamespace

        from .group_runtime import canonical_chat_key

        platform, _, chat_id = origin_key.partition(":")
        canon = canonical_chat_key(SimpleNamespace(
            platform=platform, chat_id=chat_id, kind=kind,
            thread_id="", key=origin_key))
        own = str(scope.get("chat_key") or "")
        return canon == own or own.startswith(canon + ":")

    # ── media ────────────────────────────────────────────────────────────────
    def _is_document_media_item(self, media: Any) -> bool:
        """True when this media item is a document to open (gapfix191)."""
        try:
            from .chat_documents import is_document_media

            return bool(is_document_media(media))
        except Exception:  # noqa: BLE001 - unproven: not a document
            return False

    def _open_document_note(self, data: dict[str, Any]) -> str:
        """The brain note for an opened document (plain-dict shape)."""
        from .chat_documents import document_note_from_dict

        return document_note_from_dict(data)

    def _message_asks_about_document(self, message: ChatMessage) -> bool:
        """True when the sender's words ask about the document.

        A bare send ("", "here", a sticker of a file) is NOT a
        question — a person sent a PDF out of nowhere gets "what's
        this?" first, not an unprompted summary (owner order,
        2026-12-01). The check is deliberately generous: answering
        is never wrong, asking when he already asked is.
        """
        text = str(getattr(message, "text", "") or "").strip().lower()
        if not text:
            return False
        if "?" in text:
            return True
        return any(word in text for word in (
            "what", "summar", "read", "about", "explain", "tell",
            "check", "look", "open", "mean", "say", "inside",
            "content", "review", "meant", "about", "give",
        ))

    def _message_asks_about_link(self, message: ChatMessage) -> bool:
        """True when the sender's words ask about the link.

        The check is question-shaped, not document-shaped — a link
        gets the same ask-first rule as a document, so this delegates
        to the document check instead of forking it.
        """
        return self._message_asks_about_document(message)

    def _document_media_note(self, media: Any,
                             message: ChatMessage | None = None
                             ) -> str | None:
        """The note for a document attachment in this message.

        The runtime's open record (matched by local path, falling back
        to file name) carries the digest + text; an open failure for
        this file carries the honest reason. None when the runtime seam
        never ran for this media — the caller keeps the bare note.

        Ask-first (owner order, 2026-12-01): a document that arrives
        with no question gets "what's this?" first, like a person
        would — the note then carries that instruction and NOT the
        digest, so the model doesn't summarize unprompted. The digest
        stays in the runtime's open record for the follow-up, once
        they say what they want.
        """
        extras = _extras_for_turn(self.context)
        opened = extras.get("open_document")
        if (isinstance(opened, dict) and opened.get("name")
                and (str(opened.get("path") or "")
                     == str(getattr(media, "path", "") or "")
                     or str(opened.get("name") or "")
                     == str(getattr(media, "name", "") or ""))):
            if (message is not None
                    and not self._message_asks_about_document(message)):
                _name = str(opened.get("name") or "the document")
                return (
                    f"a document just arrived ({_name}) with no "
                    f"question attached — ask what's this first, "
                    f"like a person would, don't summarize it "
                    f"unprompted. You already opened it, so once "
                    f"they say what they want, answer from it.")
            return self._open_document_note(opened)
        err = extras.get("document_error")
        if (isinstance(err, dict) and err.get("reason")
                and (str(err.get("name") or "")
                     == str(getattr(media, "name", "") or "")
                     or not err.get("name"))):
            return (
                f"document {getattr(media, 'name', '') or 'the document'}"
                f" — I couldn't open it: {err.get('reason')} Say that "
                f"plainly if asked, never pretend I read it.")
        return None

    def _no_model_document_parts(self, message: ChatMessage) -> list[str] | None:
        """Deterministic document reply when no model rung answers.

        She answers like a person (owner order, 2026-12-01 — she IS
        human in his chats): no system-voice disclaimer, no "no model
        up" line. A document that arrives with no question gets
        "What's this?" first; one that arrives with a question gets
        the digest, minus its report-style stats header, as the
        answer. The digest is the solid part. None when this turn has
        no document — the generic fallback owns those turns.
        """
        extras = _extras_for_turn(self.context)
        opened = extras.get("open_document")
        if isinstance(opened, dict) and opened.get("name"):
            if not self._message_asks_about_document(message):
                return ["What's this?"]
            digest = str(opened.get("digest") or "").strip()
            lines = [line for line in digest.split("\n") if line.strip()]
            if len(lines) > 1:
                lines = lines[1:]
            return lines if lines else [digest]
        err = extras.get("document_error")
        if isinstance(err, dict) and err.get("reason"):
            name = str(err.get("name") or "the document")
            return [f"I couldn't open {name}: {err.get('reason')}"]
        return None

    def _link_note(self, data: dict[str, Any],
                   message: ChatMessage | None = None) -> str | None:
        """The note for a link opened in this chat (reliability sweep).

        Ask-first, like documents: a bare link gets "what's this?"
        first — the note carries that instruction and NOT the digest,
        so the model doesn't summarize unprompted. The digest stays
        in the runtime's open record for the follow-up.
        """
        from .chat_links import link_note_from_dict

        if (message is not None
                and not self._message_asks_about_link(message)):
            _url = str(data.get("final_url") or data.get("url")
                       or "that link")
            return (
                f"a link just arrived ({_url}) with no question "
                f"attached — ask what's this first, like a person "
                f"would, don't summarize it unprompted. You already "
                f"opened it, so once they say what they want, answer "
                f"from it.")
        return link_note_from_dict(data)

    def _no_model_link_parts(self, message: ChatMessage) -> list[str] | None:
        """Deterministic link reply when no model rung answers.

        She answers like a person: a link that arrives with no
        question gets "What's this?" first; one that arrives with a
        question gets the digest, minus its report-style header, as
        the answer. The digest is the solid part. None when this turn
        has no link — the document parts (or the generic fallback)
        own those turns.
        """
        extras = _extras_for_turn(self.context)
        opened = extras.get("open_link")
        if isinstance(opened, dict) and opened.get("url"):
            if not self._message_asks_about_link(message):
                return ["What's this?"]
            digest = str(opened.get("digest") or "").strip()
            lines = [line for line in digest.split("\n") if line.strip()]
            if len(lines) > 1:
                lines = lines[1:]
            return lines if lines else [digest]
        err = extras.get("link_error")
        if isinstance(err, dict) and err.get("reason"):
            url = str(err.get("url") or "that link")
            return [f"I couldn't open {url}: {err.get('reason')}"]
        return None

    def _media_notes(self, message: ChatMessage) -> list[str]:
        notes: list[str] = []
        tools = getattr(self.context, "tools", None)
        # Aggregate across this call: a failed transcription only
        # counts as "untranscribed" if NO media in this message
        # produced a transcript. The guard in _generate_and_persist
        # short-circuits on the flag this sets.
        first_reason = ""
        any_transcribed = bool(
            (getattr(message, "meta", None) or {}).get("voice_transcript"))
        for media in message.media[:3]:
            if media.kind == "image" or media.mime.startswith("image/"):
                described = False
                if tools is not None and media.path:
                    result = tools.call("vision_describe", path=media.path,
                                        prompt="Describe this photo in one or two plain sentences: what's in it, and the mood of it.")
                    if result.ok:
                        payload = result.value
                        description = payload.get("description") if isinstance(payload, dict) else str(payload)
                        notes.append(f"photo — {description}")
                        described = True
                if described:
                    continue
                # The photo ARRIVED — it sits in the chat the reply
                # lands in. The old note ("photo (could not see
                # it)") let the model paraphrase a vision failure
                # into a receipt claim: "photo didn't come through"
                # (owner's Telegram, 2026-11-06, sent as him about
                # a photo plainly in the chat). The note now states
                # receipt as fact and constrains the claim, and the
                # turn is marked vision-degraded so the competence
                # gate holds the reply on personal surfaces (see
                # _generate_and_persist).
                self._mark_photo_unseen(message)
                notes.append(
                    "photo (it DID arrive — never say it didn't "
                    "come through or that it wasn't received; I "
                    "couldn't view it just now, so if I mention it "
                    "at all, I say I can't view images right now)")
                continue
            elif media.kind == "video":
                notes.append(f"video: {media.name or media.path}")
            elif media.kind == "video_note":
                notes.append(f"video note: {media.name or media.path}")
            elif media.kind == "audio" or media.kind == "voice" or media.mime.startswith("audio/"):
                # Music voice note (non-owner path — the owner got the
                # Find/Create ask in the runtime instead and never
                # reaches here): the runtime already detected music in
                # this clip and stamped it on the meta. Do NOT
                # re-transcribe it (STT already failed with an empty
                # transcript) and do NOT label it SPOKEN — it IS music,
                # and the model gets it as context to decide its own
                # reply from. This note counts as handled, never as
                # "untranscribed", so the guard below never fires on it.
                music_note = (getattr(message, "meta", None) or {}).get(
                    "music_note") or {}
                if (isinstance(music_note, dict)
                        and music_note.get("path")
                        and str(music_note.get("path")) == str(media.path)):
                    any_transcribed = True
                    notes.append(
                        "voice note — music playing "
                        f"({music_note.get('heard') or 'no description'}; "
                        "use it as context for the reply — do NOT ask "
                        "what it is, do NOT ask to identify it)")
                    continue
                # Reuse a transcript an earlier stage already produced
                # (_spoken_command / pingpong) — never re-transcribe a
                # note that already transcribed, and never lose it to a
                # transient failure on a later attempt. Keyed per media
                # path: two voice notes in one message keep their own
                # transcripts instead of sharing the last one.
                from ...voice.pingpong import get_cached_transcript as _get_cached
                cached = _get_cached(
                    getattr(message, "meta", None), getattr(media, "path", ""))
                if cached:
                    any_transcribed = True
                    label = ("voice note (transcribed)"
                             if getattr(media, "is_voice", False)
                             or media.kind == "voice"
                             else "audio (transcribed)")
                    notes.append(f"{label} — {cached}")
                    continue
                note, reason = self._transcribe_media_note_with_reason(media)
                if note:
                    any_transcribed = True
                    from ...voice.pingpong import cache_transcript as _cache_t
                    _cache_t(getattr(message, "meta", None),
                             getattr(media, "path", ""),
                             note.split("—", 1)[-1].strip())
                    notes.append(note)
                elif reason:
                    if not first_reason:
                        first_reason = reason
                    try:
                        meta = getattr(message, "meta", None)
                        if isinstance(meta, dict):
                            meta["stt_failure_reason"] = reason
                    except Exception as e:
                        record_failure("brain.PartnerBrain._media_notes", e)
                    # NEVER the bare "audio: <name>" fallback here: that
                    # bare file reference is what made the model guess
                    # the attachment was a music clip and reply "what's
                    # the clip? upload the audio file". A voice note is
                    # a SPOKEN message — say so explicitly, and say
                    # what NOT to do with it.
                    if getattr(media, "is_voice", False) or media.kind == "voice":
                        notes.append(
                            "voice note (spoken message — could not "
                            f"transcribe: {reason}; this is a SPOKEN "
                            "message, not a song; do NOT ask to identify "
                            "it as music, do NOT ask for re-upload)")
                    else:
                        notes.append(
                            "audio file (could not transcribe: "
                            f"{reason}; do NOT assume it is music — only "
                            "identify it if the user explicitly asked "
                            "with /sham)")
                else:
                    notes.append(f"audio: {media.name or media.path}")
            else:
                # Documents (gapfix191): the runtime opened this one
                # already — the note carries the digest + parsed text,
                # never the bare file reference the old code served
                # (a bare "file: name" is what let the model say only
                # "you sent a file"). No open record (a direct brain
                # caller that skipped the runtime seam) keeps the old
                # bare note instead of inventing a summary.
                _doc_note = self._document_media_note(media, message)
                if _doc_note is not None:
                    notes.append(_doc_note)
                    continue
                notes.append(f"file: {media.name or media.path}")
        # An open document in this chat (follow-up turn, no new media):
        # the runtime keeps it in context.extras — the model answers
        # from the parsed content, not from memory of the file name.
        _doc_media_seen = any(
            self._is_document_media_item(m)
            for m in (message.media or [])[:3])
        _extras = _extras_for_turn(self.context)
        _open_doc = _extras.get("open_document")
        if (not _doc_media_seen and isinstance(_open_doc, dict)
                and _open_doc.get("name")):
            notes.append(self._open_document_note(_open_doc))
        _doc_err = _extras.get("document_error")
        if (not _doc_media_seen and isinstance(_doc_err, dict)
                and _doc_err.get("reason")):
            _err_name = str(_doc_err.get("name") or "the document")
            notes.append(
                f"document {_err_name} — I couldn't open it: "
                f"{_doc_err.get('reason')} Say that plainly if "
                f"asked, never pretend I read it.")
        # A link opened in this chat (reliability sweep): the runtime
        # fetched it in intake — the model answers from the digest +
        # excerpt, never the bare URL. Ask-first, like documents: a
        # bare link gets "what's this?" first.
        _open_link = _extras.get("open_link")
        if isinstance(_open_link, dict) and _open_link.get("url"):
            _link_note = self._link_note(_open_link, message)
            if _link_note is not None:
                notes.append(_link_note)
        _link_err = _extras.get("link_error")
        if isinstance(_link_err, dict) and _link_err.get("reason"):
            notes.append(
                f"link {_link_err.get('url') or 'that link'} — I couldn't "
                f"open it: {_link_err.get('reason')} Say that plainly if "
                f"asked, never pretend I read it.")
        # Media the adapter KNOWS arrived but could not fetch
        # (download failed on Telegram; the bridge reported the
        # item without a local path on WhatsApp) is stamped on
        # meta["media_unavailable"] by the adapters. It never
        # entered message.media — without this, the photo's very
        # existence was erased before the brain saw the turn, and
        # the model could claim it never arrived. A photo known
        # to have arrived gets the same truthful note + mark as
        # an attached-but-unviewable one.
        _meta0 = getattr(message, "meta", None) or {}
        for _missed in (_meta0.get("media_unavailable") or [])[:3]:
            if not isinstance(_missed, dict):
                continue
            _mkind = str(_missed.get("kind") or "")
            if _mkind in ("image", "photo"):
                self._mark_photo_unseen(message)
                notes.append(
                    "photo (it DID arrive — never say it didn't "
                    "come through or that it wasn't received; the "
                    "file couldn't be fetched just now, so if I "
                    "mention it at all, I say I can't view images "
                    "right now)")
            elif _mkind in ("document", "file"):
                notes.append(
                    "a document was sent but its download failed, so "
                    "I can't open it — say that plainly if asked, "
                    "never pretend I read it")
        try:
            meta = getattr(message, "meta", None)
            if isinstance(meta, dict):
                if any_transcribed:
                    meta.pop("voice_untranscribed_reason", None)
                elif first_reason:
                    meta["voice_untranscribed_reason"] = first_reason
        except Exception as e:
            record_failure("brain.PartnerBrain._media_notes:233", e)
        return notes

    def _mark_photo_unseen(self, message: ChatMessage) -> None:
        """Stamp the turn as vision-degraded: a photo is part of
        this message and no vision rung viewed it.

        ``_generate_and_persist`` folds the stamp into the turn's
        degraded fact, so the competence gate holds the composed
        reply on personal surfaces — a reply written blind about
        a photo she holds is a degraded-brain reply in the
        owner's voice, whatever the text rung's health."""
        try:
            meta = getattr(message, "meta", None)
            if isinstance(meta, dict):
                meta["photo_unseen"] = True
        except Exception as e:
            record_failure("brain.PartnerBrain._mark_photo_unseen", e)

    def _spoken_command(self, message: ChatMessage) -> str:
        """Raw transcript if an audio attachment transcribes to a /command.

        Returns "" when there is no audio, no transcript, or the transcript
        isn't a command — the caller leaves the message untouched.
        On transcription failure the short reason is recorded on
        ``message.meta["stt_failure_reason"]`` so the caller can answer
        honestly instead of dropping the note silently.
        """
        for media in message.media or []:
            kind = str(getattr(media, "kind", "") or "")
            mime = str(getattr(media, "mime", "") or "")
            if kind not in ("audio", "voice") and not mime.startswith("audio"):
                continue
            note = self._transcribe_media_note(media)
            text = note.split("—", 1)[-1].strip() if "—" in note else ""
            if text:
                # Cache the transcript keyed by media path: the caller
                # discards non-command transcripts, but pingpong and
                # _media_notes run AFTER this and used to transcribe the
                # same attachment again. A later transient failure lost
                # a transcript that had already succeeded — leaving the
                # brain with a bare "audio: ..." note and an LLM
                # guessing music-ID. Per-path so two notes in one
                # message never share a transcript.
                try:
                    from ...voice.pingpong import cache_transcript as _cache_t2
                    _cache_t2(getattr(message, "meta", None),
                              getattr(media, "path", ""), text)
                    meta = getattr(message, "meta", None)
                    if isinstance(meta, dict):
                        meta.pop("stt_failure_reason", None)
                        meta.pop("voice_untranscribed_reason", None)
                except Exception as e:
                    record_failure("brain.PartnerBrain._spoken_command", e)
            if text.startswith("/"):
                try:
                    meta = getattr(message, "meta", None)
                    if isinstance(meta, dict):
                        meta.pop("stt_failure_reason", None)
                except Exception as e:
                    record_failure("brain.PartnerBrain._spoken_command:278", e)
                return text
            if not note:
                reason = getattr(self, "_last_stt_failure_reason", "")
                if reason:
                    try:
                        meta = getattr(message, "meta", None)
                        if isinstance(meta, dict):
                            meta["stt_failure_reason"] = reason
                    except Exception as e:
                        record_failure("brain.PartnerBrain._spoken_command:288", e)
        return ""

    def _transcribe_media_note(self, media: Any) -> str:
        """Voice input: transcribe an incoming voice note so the model HEARS it.

        Best-effort — if no STT backend is configured/available this returns
        "" and the caller falls back to the plain "audio: name" note.
        The failure reason is kept on ``self._last_stt_failure_reason``
        (see :meth:`_transcribe_media_note_with_reason`); callers that
        need it read it from there or use the with-reason variant.
        """
        note, _reason = self._transcribe_media_note_with_reason(media)
        return note

    def _transcribe_media_note_with_reason(
            self, media: Any) -> tuple[str, str]:
        """Transcribe one voice note. Returns ``(note, reason)`` — ``reason``
        is "" on success, otherwise a short reason ("no STT backend" /
        "STT API error" / "empty transcript" / "no audio file"). The
        reason is also stored on ``self._last_stt_failure_reason`` so
        :meth:`_spoken_command` (which must keep calling the plain
        ``_transcribe_media_note`` for compatibility) can surface it.
        """
        if not getattr(media, "path", ""):
            # None OR "" — "" is the adapter placeholder for "media
            # arrived but the file download failed". No file, no call.
            self._last_stt_failure_reason = "no audio file"
            return "", "no audio file"
        try:
            outcome = self.context.tools.call("transcribe", path=str(media.path),
                                              provider="auto")
            if not outcome.ok:
                reason = _short_stt_reason(
                    getattr(outcome, "error", "") or "STT error")
                self._last_stt_failure_reason = reason
                return "", reason
            text = (outcome.value or {}).get("text", "").strip()
            if text:
                self._last_stt_failure_reason = ""
                return f"voice note (transcribed) — {text}", ""
            self._last_stt_failure_reason = "empty transcript"
            return "", "empty transcript"
        except Exception as exc:  # noqa: BLE001 - hearing is a bonus, never a failure
            _log.debug("voice-note transcription failed", exc_info=True)
            reason = _short_stt_reason(exc)
            self._last_stt_failure_reason = reason
            return "", reason

    # ── history ─────────────────────────────────────────────────────────────
    def _history(self, chat_key: str, limit: int, *,
                 exclude_id: str = "",
                 attribute_speakers: bool = False) -> list[Message]:
        """The last ``limit`` usable turns of a conversation, oldest first.

        The SQL fetches ``limit * 2`` rows as headroom for the rows the
        filter drops (non-chat roles, empty content) and for the excluded
        row — the filter's survivors are then sliced to ``limit`` so the
        configured window is a hard bound, not a suggestion. ``exclude_id``
        is the row id of the inbound message currently being answered: it
        is already persisted (crash safety), but the generation paths
        append the live turn themselves, so it must not ALSO arrive via
        history or the model sees the message twice.
        """
        if limit <= 0:
            return []
        from ...memory.total_recall import conversation_keys_for
        from ...storage.conversations import ConversationLog
        _log = ConversationLog(self.context.db)
        rows = []
        for _key in conversation_keys_for(chat_key):
            for _row in _log.history(_key, limit=limit * 2):
                _row = dict(_row)
                _row["_origin_chat_key"] = _key
                rows.append(_row)
        rows.sort(key=lambda r: float(r.get("created_at") or 0),
                  reverse=True)
        rows = rows[:limit * 2]
        rows.reverse()
        out: list[Message] = []
        for row in rows:
            if exclude_id and str(row.get("id") or "") == exclude_id:
                continue
            if row["role"] not in {"user", "assistant"} or not (row["content"] or "").strip():
                continue
            # Name is carried so the style layer can tell the OWNER's own
            # messages apart from other people's (spec §3.2: style is
            # mined from the owner's messages only).
            name = str(row.get("name") or "")
            content = row["content"]
            if attribute_speakers:
                # Groups: attribution lives in the content, not only
                # Message.name — several provider rungs drop `name`,
                # collapsing every member into one "user" voice.
                from ...partner.group_context import speaker_label
                content = (f"{speaker_label(name, row['role'])}: "
                           f"{content}")
            _msg = (Message.user(content, name=name)
                    if row["role"] == "user"
                    else Message.assistant(content, name=name))
            # Origin room rides the message so prompt assembly can
            # scope-filter history through the context snapshot.
            _msg._origin_chat_key = str(  # type: ignore[attr-defined]
                row.get("_origin_chat_key") or chat_key)
            out.append(_msg)
        return out[-limit:]

    # ── persistence ──────────────────────────────────────────────────────────
    def _persist_turn(
        self, message: ChatMessage, reply_parts: list[str], model: str
    ) -> None:
        """Inbound + outbound in one go (the no-presence fast path)."""
        self._persist_inbound(message)
        if reply_parts:
            self._persist_outbound(
                message.chat, reply_parts, model,
                session_id=message.meta.get("os_session_id") or message.chat.key)

    def _persist_inbound(self, message: ChatMessage) -> float:
        """The user's message — written the moment she READS it, even if the
        reply comes minutes later or not at all.

        Returns the ``created_at`` timestamp used, so callers can query for
        strictly-newer messages (double-reply discipline).
        """
        chat = message.chat
        db = self.context.db
        # Total recall already stored this message at the gateway
        # choke point — don't double-write it. Return the TURN
        # START (now), not the message's arrival ts: the caller uses
        # this as the double-reply threshold, and the arrival ts
        # predates the previous turn's reply for consecutive
        # messages in one chat — the guard would fire spuriously
        # and silence every message after the first (the burst
        # test proved it: 10/18 replies, the rest stood down as
        # "already addressed"). The fresh-write branch below
        # already returns now; this branch must match it. The
        # row's own created_at keeps the original ts — history
        # ordering is untouched.
        if (message.meta or {}).get("total_recall_row_id"):
            message.meta["_inbound_row_id"] = message.meta[
                "total_recall_row_id"]
            return time.time()
        # Session-scoped conversation id (falls back to chat.key).
        conv_id = message.meta.get("os_session_id") or chat.key
        title = chat.title or chat.peer or chat.chat_id
        # Own-message echoes (the owner's own outgoing messages in
        # shared-account mode) persist under a stable marker so the
        # double-reply check and the chat profile can see them.
        sender = "__owner__" if message.meta.get("own_message") else message.sender
        now = time.time()
        row_id = ulid_now()
        try:
            from ...storage.conversations import ConversationLog
            log = ConversationLog(db)
            with log.transaction():
                log.ensure_conversation(
                    conv_id, title=title, agent="partner",
                    channel=chat.platform, now=now)
                log.append_message(
                    row_id=row_id, conversation_id=conv_id, role="user",
                    content=message.text, name=sender, model="", created_at=now)
            # Remember WHICH row this turn is, so history assembly can
            # keep it out of the prompt's history (the live turn is
            # appended separately by both generation paths).
            message.meta["_inbound_row_id"] = row_id
        except Exception as exc:  # noqa: BLE001 - persistence must never block a reply
            _log.warning("persist turn failed: %s", exc)
        return now

    def owner_reply_ledger(self) -> Any:
        """The owner-replied suppression ledger (register #28).

        The runtime attaches its ledger (fed by every adapter's
        own-echo seam) after construction; a brain without one forms
        its own, so the check degrades to the pre-existing
        double-reply discipline rather than failing.
        """
        ledger = getattr(self, "_owner_reply_ledger_obj", None)
        if ledger is None:
            from .owner_replies import OwnerReplyLedger
            ledger = OwnerReplyLedger()
            self._owner_reply_ledger_obj = ledger
        return ledger

    def _owner_already_replied(self, message: ChatMessage) -> str:
        """Ledger verdict for this message: "" or the reason."""
        try:
            return self.owner_reply_ledger().owner_answered(
                message.chat.key,
                str(getattr(message, "message_id", "") or ""))
        except Exception:  # noqa: BLE001 - a ledger fault must not silence chat
            return ""

    def _already_addressed(self, chat_key: str, persisted_at: float) -> bool:
        """True when something newer than this message was already answered.

        Checks for a strictly-newer message from the owner (__owner__
        marker) or from the bot itself (assistant role). Either means the
        conversation moved past this message — replying now would double up.
        """
        try:
            from ...storage.conversations import ConversationLog
            rows = ConversationLog(self.context.db).messages_after(
                chat_key, persisted_at, limit=5)
            for r in rows:
                if (r.get("name") or "") == "__owner__":
                    return True
                if (r.get("role") or "") == "assistant":
                    return True
        except Exception as e:
            record_failure("brain.PartnerBrain._already_addressed", e)
        return False

    def _refresh_profile_async(self, chat_key: str) -> None:
        """Refresh the per-chat context profile off-thread, never fatal."""
        def _work() -> None:
            try:
                from ...partner.chat_profile import refresh_profile
                refresh_profile(self.context.db, chat_key)
            except Exception:  # noqa: BLE001
                _log.exception("chat profile refresh crashed (%s)", chat_key)

        try:
            threading.Thread(target=_work,
                             name=f"chat-profile-{chat_key[:24]}",
                             daemon=True).start()
        except Exception:  # noqa: BLE001
            _log.exception("chat profile hook failed to start")

    def _persist_outbound(self, chat: ChatRef, reply_parts: list[str], model: str,
                          *, session_id: str = "") -> None:
        if not reply_parts:
            return
        conv_id = session_id or chat.key
        try:
            from ...storage.conversations import ConversationLog
            ConversationLog(self.context.db).append_message(
                row_id=ulid_now(), conversation_id=conv_id,
                role="assistant", content="\n".join(reply_parts),
                name=self.persona.name, model=model,
                created_at=time.time())
        except Exception as exc:  # noqa: BLE001 - persistence must never block a reply
            _log.warning("persist turn failed: %s", exc)

    def _tool_loop(self) -> Any:
        """The brain-driven tool-calling loop (the spine). Built lazily."""
        loop = getattr(self, "_tool_loop_inst", None)
        if loop is None:
            from .tool_loop import ToolCallingLoop
            llm = self.responder._brain_for_reply()
            registry = getattr(self.context, "tools", None)
            # Partner tool-loop knobs (settings.partner.tool_loop_*):
            # caps default unlimited (0), timeouts sane + configurable.
            cfg = getattr(self.settings, "partner", None)
            def _knob(name, default):
                value = getattr(cfg, name, default)
                return default if value is None else value
            loop = ToolCallingLoop(
                llm, registry,
                max_iterations=_knob("tool_loop_max_iterations", 0),
                max_tool_calls_per_turn=_knob(
                    "tool_loop_max_calls_per_turn", 0),
                tool_timeout_s=_knob("tool_loop_tool_timeout_s", 90.0),
                total_timeout_s=_knob("tool_loop_total_timeout_s", 300.0),
                model_timeout_s=_knob("tool_loop_model_timeout_s", 120.0),
                park_after_s=_knob("tool_loop_park_after_s", 5.0),
                listing_limit=_knob("tool_loop_listing_limit", 40),
                observation_chars=_knob(
                    "tool_loop_observation_chars", 4000),
                stall_repeats=_knob("tool_loop_stall_repeats", 3),
                parallel_per_turn=bool(_knob(
                    "tool_loop_parallel_per_turn", False)),
            )
            self._tool_loop_inst = loop
        return loop

    def generate_with_tools(
        self,
        message: ChatMessage,
        *,
        context_lines: list[Any] | tuple[Any, ...] = (),
        history: list[Any] | tuple[Any, ...] = (),
        gate_mode: str = "open",
        is_owner: bool = False,
        restricted_grant: str = "outsider",
        media_notes: list[str] | tuple[str, ...] = (),
        context_records: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    ) -> Any:
        """Generate a reply via the tool-calling loop.

        The LLM sees the full tool registry and dynamically selects tools
        from plain language — no hardcoded intent routing. Gating is
        enforced at execution: restricted actors get a filtered tool list
        AND capability denial at call time.

        ``media_notes`` are the notes :meth:`_media_notes` already
        computed for this message (vision descriptions, video/audio
        notes, document digests). They ride the loop's context lines
        so the model sees what arrived — the loop previously never
        received them, so a photo/video turn was blind to its own
        media — and when the message has no text they ARE the goal:
        a textless turn otherwise ranks by an empty query and the
        listing falls through to the full 814-tool dump, which blows
        the serving window and blocks on iteration 1 (live defect
        2026-12-02: ``/trendops apply roadster`` + 1s video).

        Context scope: this path goes through the SAME
        scope-filtered snapshot as the main generation path
        (:meth:`assemble_context_snapshot`) — no prompt path
        bypasses scope filtering.  ``context_records`` (and any
        dict entries in ``context_lines``) carry their room /
        ``owner_private`` tags and are filtered to what this turn
        may see: owner-private and other-group lines cannot enter
        a group/gated/stranger prompt however they were fetched,
        while an owner DM (or the owner's explicit
        ``owner_context_override``) keeps everything.  Plain-string
        ``context_lines`` are caller-composed lines for THIS turn
        (intent note, handler output, media notes — the same trust
        as ``message.text`` itself) and tag as own-room; ``history``
        rows are filtered by their origin room exactly as in the
        main path.

        Returns the raw ``ToolLoopResult`` — the caller converts it to
        parts with :func:`_parts_from_tool_loop_result` and reads its
        ``trace`` observations as the answer's tool grounding for the
        abstention gate.  (It used to return the parts directly; the
        result carries the grounding the gate needs.)
        """
        from ...core.policy import Capability, CapabilitySet
        loop = self._tool_loop()
        chat = message.chat
        # Claim #16: capabilities follow AUDIENCE, not identity.
        # Owner in a group/channel is a public room — outsider
        # actor, narrowed grant, no GeneralAgent delegation. Only
        # owner + DM is a private audience. (The digest strips
        # owner_context_override before it reaches here; the
        # override widens prompt context only, never tool caps.)
        private_audience = bool(
            is_owner and str(getattr(chat, "kind", "") or "") == "dm")
        actor = "owner" if private_audience else "outsider"
        # Restricted chats: the model only sees public-safe tools, and the
        # registry denies anything else at call time. Code-enforced, not
        # prompt-only. Outsiders get model-call + public game playing:
        # no writes, no execution, no private memory.
        # Owner: pass the context's own grant EXPLICITLY. Passing
        # None used to resolve (registry default grant "none") to an
        # empty CapabilitySet — Devon denied herself every
        # capability-bearing tool. The registry's "context" default
        # now also covers None, but the owner path states its grant.
        capabilities: Any = getattr(self.context, "capabilities", None)
        if capabilities is None and private_audience:
            capabilities = CapabilitySet.all()
        if not private_audience:
            try:
                # Digest/wisdom turns are minimal (MODEL_CALL only);
                # conversational restricted turns keep the outsider
                # set. Neither carries MEM_READ/MEM_WRITE or exec.
                capabilities = CapabilitySet.of(
                    Capability.MODEL_CALL,
                ) if restricted_grant == "digest" else CapabilitySet.of(
                    Capability.MODEL_CALL,
                    Capability.SOCIAL_PLAY,
                    Capability.FS_READ,
                )
            except Exception as e:
                record_failure("brain.PartnerBrain.generate_with_tools", e)
                # Fail closed for restricted actors: an empty grant,
                # never None (which now means the context grant).
                capabilities = CapabilitySet.none()
        notes = [str(n) for n in (media_notes or ()) if str(n).strip()]
        goal = message.text or ""
        if not goal.strip() and notes:
            # Textless turn: the media notes are the turn. They give
            # the tool ranking a real query ("video: ..." ranks video
            # tools) and the model something to answer about.
            goal = " ".join(notes)
        loop_ctx = {
            "platform": getattr(chat, "platform", ""),
            "chat_key": getattr(chat, "key", ""),
            "chat_kind": str(getattr(chat, "kind", "")),
            # Tools reading loop_ctx is_owner get the audience
            # truth, not bare identity (claim #16).
            "is_owner": private_audience,
            "owner_identity": bool(is_owner),
            "private_audience": private_audience,
            "gate_mode": gate_mode,
            "sender_id": str(getattr(message, "sender_id", "") or ""),
            # Host-verified person identity (gateway identity store
            # stamp); tools bind player/owner to this + sender_id
            # instead of trusting caller-supplied strings.
            "person_id": str((getattr(message, "meta", None) or {})
                             .get("person_id") or ""),
            # The replay identity for this turn's tool effects: if the
            # platform redelivers this message (or the process restarts
            # mid-turn), identical tool calls replay instead of
            # re-applying. Empty when the adapter supplied no id — the
            # loop then runs unkeyed rather than inventing one.
            "message_id": str(getattr(message, "message_id", "") or ""),
            # The turn's own text, so a tool that must only fire on
            # a matching intent (finance_send) can check what the
            # owner actually asked — the LLM's args alone are not
            # evidence of intent (video-defects, 2026-11-19).
            "turn_text": message.text or "",
        }
        # Per-turn profile (Track B, items 2/4): the active profile
        # for this chat resolves here, once per turn — its id and
        # settings ride loop_ctx, and its model/provider override
        # becomes the route the loop chats with (falling back to the
        # global chain when the profile sets none). Best-effort and
        # never raising: a profile failure must never break a turn.
        _route: dict[str, Any] | None = None
        try:
            from ...profiles.service import ProfileService

            _svc = ProfileService(context=self.context)
            _profile = _svc.active_profile(
                str(getattr(chat, "key", "") or ""))
            loop_ctx["profile_id"] = _profile.id
            loop_ctx["profile_settings"] = dict(_profile.settings())
            _db = getattr(self.context, "db", None)
            if _db is not None:
                from ..context import provider_route_for_profile

                _route = provider_route_for_profile(_db, _profile.id)
        except Exception as exc:  # noqa: BLE001 - owner default on failure
            _log.debug("per-turn profile resolution failed: %s", exc)
            loop_ctx["profile_id"] = "owner"
            loop_ctx["profile_settings"] = {}
        _budget = 0
        try:
            _budget = int(getattr(
                getattr(self.settings, "memory", None),
                "context_budget_tokens", 0) or 0)
        except Exception:  # noqa: BLE001
            _budget = 0
        # ── CONTEXT SNAPSHOT GATE (no bypass) ─────────────────────
        # Direct callers used to hand raw context_lines/history
        # straight to the loop: a group turn could carry
        # owner-private or another group's lines if the caller
        # fetched them.  Everything now re-filters through the
        # snapshot scope before generation, exactly like the main
        # path.  Fail-closed for tagged records: if snapshot
        # assembly itself breaks, tagged/foreign context drops
        # (plain own-room lines + own-room history still run, so a
        # turn never dies for the gate).
        _scope = self._context_scope(message, is_owner)
        _own = str(_scope.get("chat_key") or "")
        _plain: list[str] = []
        _tagged_records: list[dict[str, Any]] = []
        for _entry in list(context_lines or ()):
            if isinstance(_entry, dict):
                _tagged_records.append(_entry)
            elif str(_entry).strip():
                _plain.append(str(_entry))
        _tagged_records.extend(
            r for r in (context_records or ()) if isinstance(r, dict))
        try:
            _scope, _snap = self.assemble_context_snapshot(
                message, is_owner=is_owner, categories={
                    "context": (
                        self._tagged(_plain, _own) + _tagged_records),
                    "media": self._tagged(notes, _own),
                })
            _scoped_lines = list(_snap["context"])
            notes = list(_snap["media"])
        except Exception as exc:  # noqa: BLE001 - fail closed, keep turn
            record_failure(
                "brain.PartnerBrain.generate_with_tools.snapshot", exc)
            # Plain lines are own-room by construction; tagged
            # records are dropped rather than risk a leak.
            _scoped_lines = list(_plain)
        history = [
            h for h in (history or ())
            if self._origin_in_scope(
                str(getattr(h, "_origin_chat_key", "")), _scope,
                str(getattr(chat, "kind", "")))]
        try:
            message.meta["context_scope"] = {
                k: _scope[k] for k in (
                    "chat_key", "restricted", "allow_owner_private",
                    "allow_cross_chat") if k in _scope}
            message.meta["context_snapshot_lines"] = (
                len(_scoped_lines) + len(notes) + len(history))
        except Exception:  # noqa: BLE001 — observability only
            pass
        loop_ctx["context_scope"] = {
            k: _scope.get(k) for k in (
                "chat_key", "restricted", "allow_owner_private",
                "allow_cross_chat")}
        lines = apply_context_budget(_scoped_lines + notes, _budget)
        # Owner shape (2026-12-02): the brain directs, the general
        # agent does.  Owner NL work delegates to GeneralAgent
        # under this brain's direction (directive + living-learning
        # digest + outcome grading); the same loop/harness runs,
        # so the ToolLoopResult contract is unchanged.  Restricted
        # actors keep the direct loop with their narrowed grant.
        # partner.general_agent_nl=0 restores brain-runs-loop.
        _general_nl = getattr(
            getattr(self.settings, "partner", None),
            "general_agent_nl", True)
        if private_audience and _general_nl is not False:
            try:
                from ..general import GeneralAgent
                agent = GeneralAgent(
                    self.context, brain=self,
                    loop_factory=lambda _registry: loop)
                outcome = agent.run({
                    "goal": goal, "mode": "inline",
                    "actor": actor, "capabilities": capabilities,
                    "context_lines": lines, "history": list(history),
                    "loop_ctx": loop_ctx, "route": _route,
                })
                if outcome.ok and isinstance(outcome.output, dict):
                    loop_result = outcome.output.get("loop_result")
                    if loop_result is not None:
                        return loop_result
                _log.debug(
                    "general agent NL delegation degraded: %s",
                    outcome.error or outcome.output)
            except Exception as exc:  # noqa: BLE001 - fall through to loop
                record_failure(
                    "brain.PartnerBrain.general_agent_nl", exc)
        result = loop.run(
            goal,
            context_lines=lines,
            history=history,
            actor=actor,
            capabilities=capabilities,
            loop_ctx=loop_ctx,
            route=_route,
        )
        return result

    def _note_reply(self, bundle: Any, chat: ChatRef) -> None:
        """Record the reply for the status beacon (which model answered,
        latency, whether it fell back).  Fallback replies also capture the
        router's latest provider error so `nm status` can say WHY."""
        self._last_reply = {
            "ts": time.time(),
            "model": getattr(bundle, "model", "") or "",
            "chat": chat.key,
            "latency_ms": round(float(getattr(bundle, "latency_ms", 0.0) or 0.0), 1),
            "fallback": bool(getattr(bundle, "fallback", False)),
            "lexicon_dynamic": bool(getattr(bundle, "lexicon_dynamic", False)),
            "lexicon_terms_used": int(getattr(bundle, "lexicon_terms_used", 0) or 0),
        }
        if not self._last_reply["fallback"]:
            return
        try:
            router = getattr(self.context, "router", None)
            snap = getattr(router, "stats_snapshot", lambda: {})() or {}
            health = snap.get("health") or {}
            # the provider that is actually failing right now: in cooldown,
            # or on a run of consecutive failures — with a recorded error
            failing = [h for h in health.values()
                       if h.get("last_error") and
                       (h.get("cooling_down") or
                        int(h.get("consecutive_failures") or 0) > 0)]
            if not failing:
                failing = [h for h in health.values() if h.get("last_error")]
            if failing:
                latest = max(failing,
                             key=lambda h: int(h.get("consecutive_failures") or 0))
                self._last_error = f"{latest.get('name', '?')}: " \
                    f"{latest.get('last_error', '')}"[:200]
        except Exception as e:
            record_failure("brain.PartnerBrain._note_reply", e)
            self._last_error = "all providers failed"

    def _log_training_pair(self, chat: ChatRef, user_text: str, reply: str, model: str, label: str) -> None:
        if not self.settings.partner.train_collect:
            return
        try:
            data_dir = self.settings.resolve(self.settings.training.data_dir)
            data_dir.mkdir(parents=True, exist_ok=True)
            record = {
                "ts": time.time(),
                "chat": chat.key,
                "user": user_text,
                "assistant": reply,
                "mood": label,
                "model": model,
            }
            with open(data_dir / "conversations.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as exc:  # noqa: BLE001
            _log.debug("training pair log failed: %s", exc)

    # ── the per-message pipeline ─────────────────────────────────────────────
    def handle_message(self, message: ChatMessage) -> PresenceOutcome:
        chat = message.chat
        flags = self._chat_flags(chat)
        is_owner = flags["is_owner"]
        # OS Session: the gateway attaches message.meta["os_session_id"] when
        # a SessionBridge is injected at boot. It is the canonical
        # conversation scope — memory, history, and extraction key off it.
        # Falls back to chat.key (identical scoping) when no bridge is wired.
        session_id = message.meta.get("os_session_id") or chat.key
        message.meta["os_session_id"] = session_id

        # 0. Own-message echo (shared-account mode): the owner's own
        #    outgoing messages arrive as informational events. Persist them
        #    (drives the per-chat profile + the double-reply check) but
        #    never generate a reply to oneself.
        if message.meta.get("own_message"):
            self._persist_inbound(message)
            self._refresh_profile_async(chat.key)
            return PresenceOutcome()

        # 1. Advance time: decay, circadian energy, and the cost of silence.
        self.mood.tick()
        if is_owner:
            now = time.time()
            last = flags["last_active"] or self._last_user_seen.get(chat.key, 0.0)
            if last:
                hours_idle = max(0.0, (now - last) / 3600.0)
                if hours_idle >= 1.0:
                    self.mood.note_silence(hours_idle)
            self._last_user_seen[chat.key] = now

        # 2. Conversation rules per chat kind. Channels are read-only; in
        #    groups she only speaks when addressed. Checked BEFORE generation
        #    so a message we'll stay quiet on never spends a model call.
        if chat.kind == ChatKind.CHANNEL:
            self._persist_inbound(message)
            return PresenceOutcome()
        if chat.kind == ChatKind.GROUP and not self._should_speak_in_group(message):
            self._persist_inbound(message)
            _log.info("group message in %s: staying quiet", chat.key)
            return PresenceOutcome()

        # 3. Read the message for emotional events; move the state first.
        events = detect_signals(message.text)
        for event in events:
            self.mood.note_event(event.kind, event.intensity, note=event.note)
        if any(e.kind == "fight" for e in events) and self.mood.open_fight is None:
            self.mood.open_fight_now(message.text[:80])
        if any(e.kind == "apology" for e in events) and self.mood.open_fight is not None:
            reason = self.mood.open_fight.get("reason", "a fight")
            self.mood.resolve_fight(repaired=True, repaired_by="partner")
            try:
                self.relationship.record_fight(reason, repaired=True, repaired_by="partner")
            except Exception as _partner_exc:
                record_failure("brain.PartnerBrain.handle_message", _partner_exc)

        # 3b. Presence: a real person is sometimes busy. A low-stakes message
        #     may be read and left; a substantive one may be answered minutes
        #     later. Either way she HEARD it — the mood state above already
        #     moved, so a busy gap never costs the conversation its history.
        presence = decide_presence(
            self.mood,
            message.text,
            chat_kind=chat.kind,
            is_owner=is_owner,
            rng=self.presence_rng,
        )
        persisted_at = self._persist_inbound(message)
        # 3c-owner. Owner-replied suppression (register #28,
        # restored): the owner answered this message/thread himself
        # — on ANY surface — so Devon stays quiet on it. The ledger
        # is fed by the runtime's own-echo seam, independent of the
        # persistence-based discipline below (which needs the echo
        # to have been persisted under the owner marker AND newer;
        # the ledger also covers targeted replies and the delayed
        # path). Commands never reach this path.
        owner_why = self._owner_already_replied(message)
        if owner_why:
            _log.info("owner-replied suppression in %s: %s",
                      chat.key, owner_why)
            self._refresh_profile_async(chat.key)
            return PresenceOutcome()
        # 3c. Double-reply discipline: if the owner (or the bot itself) has
        #     already addressed something newer than this message, it is
        #     stale — stay silent instead of answering twice. The owner's
        #     own messages arrive as own_message echoes (see step 0) and
        #     persist under the __owner__ marker.
        if self._already_addressed(chat.key, persisted_at):
            _log.info("double-reply guard in %s: already addressed, staying quiet",
                      chat.key)
            self._refresh_profile_async(chat.key)
            return PresenceOutcome()
        if not presence.reply:
            _log.info("presence in %s: %s", chat.key, presence.reason)
            return PresenceOutcome(presence=presence)
        if presence.delay_seconds > 0:
            _log.info("presence in %s: %s (%.0fs)", chat.key, presence.reason,
                      presence.delay_seconds)
            return PresenceOutcome(presence=presence)

        parts, degraded, degraded_note = self._generate_and_persist(
            message, flags)
        return PresenceOutcome(parts=parts, presence=presence,
                               degraded=degraded,
                               degraded_note=degraded_note)

    def deliver_reply(self, message: ChatMessage) -> PresenceOutcome:
        """The generation half of :meth:`handle_message`, for the busy case.

        The mood clock is NOT re-ticked and signals are NOT re-detected — she
        already heard the message when it arrived; this is just the reply
        landing once she's free. Returns the turn's outcome (parts +
        the brain-quality flag), like :meth:`handle_message`.
        """
        # Own-message echo (shared-account mode): the delayed half
        # of handle_message's step 0 — an echo must never generate,
        # even if a delayed reply was ever scheduled for it. Live
        # defect 2026-12-05: the abstention text answered the
        # owner's own message seven minutes after he sent it,
        # because this half had no own-message guard at all.
        if message.meta.get("own_message"):
            self._persist_inbound(message)
            self._refresh_profile_async(message.chat.key)
            return PresenceOutcome()
        # Owner-replied re-check (register #28): the owner may have
        # answered while this reply waited out the busy delay — hold
        # it rather than talk over him.
        if self._owner_already_replied(message):
            return PresenceOutcome()
        parts, degraded, degraded_note = self._generate_and_persist(
            message, self._chat_flags(message.chat))
        return PresenceOutcome(parts=parts, degraded=degraded,
                               degraded_note=degraded_note)

    def _record_abstention_decision(
        self, *, answered: bool, confidence: float, threshold: float,
        model: str, evidence_count: int, reason: str = "",
    ) -> None:
        """Feed one gate decision back as a trajectory row.

        The gate previously decided and vanished: no record Devon (or
        the calibration loop) could learn from. Each decision now
        lands in ``cog_trajectories`` under its own slice
        (task_kind="abstention_gate", capability="chat",
        model_id=<model>) with success=answered and the measured
        confidence/threshold/evidence in the error/detail field —
        its own slice, so gate decisions never masquerade as chat
        outcomes in the ("chat", model) calibration replay. A metric
        rides along. Fail-open: recording must never break a reply.
        """
        try:
            metrics = getattr(self.context, "metrics", None)
            if metrics is not None:
                metrics.incr(
                    "brain.abstention_answered" if answered
                    else "brain.abstention", 1)
        except Exception:  # noqa: BLE001 - telemetry is fail-open
            pass
        try:
            db = getattr(self.context, "db", None)
            if db is None:
                return
            from ...cognition.trajectories import TrajectoryStore

            detail = json.dumps({
                "decision": "answered" if answered else "abstained",
                "confidence": round(float(confidence), 4),
                "threshold": round(float(threshold), 4),
                "slice": ["chat", model or "unknown"],
                "evidence_count": int(evidence_count),
                "reason": reason,
            }, ensure_ascii=False)
            TrajectoryStore(db).record(
                task_kind="abstention_gate",
                capability="chat",
                model_id=model or "unknown",
                tool="brain.abstention_gate",
                success=bool(answered),
                error=detail,
            )
        except Exception as exc:  # noqa: BLE001 - never break a reply
            record_failure("brain._record_abstention_decision", exc)

    def _apply_abstention_gate(
        self,
        parts: list[str],
        message: ChatMessage,
        bundle: Any,
        *,
        evidence_texts: list[str] | tuple[str, ...],
    ) -> tuple[list[str], bool]:
        """Calibrated-abstention gate for one model-produced reply.

        The first live consumer of ``CalibratedAbstention``
        (cognition/calibration_loop.py:40): when the turn asked a
        knowledge question and the answer has no grounding behind it
        — no recalled memories, no proactive lines, no media notes,
        no tool observations — the reply is replaced with
        ``ABSTAIN_TEXT``, which names what would help ("tell me where
        to look") instead of fabricating.  The threshold comes from
        the persisted calibration (``threshold_for`` on
        ``cog_calibration_thresholds`` for the ("chat", model) slice;
        base 0.55 when the loop has recorded none) — never a hardcoded
        number in the wiring.

        Returns ``(parts, abstained)``.  Never raises and never
        breaks a reply: any failure inside the gate fails open to the
        original parts.  The gate does not apply to the deterministic
        STT-failure reply (no model call happened) or to a template
        fallback bundle (already an honest non-answer), nor to turns
        that are not knowledge questions.
        """
        try:
            from ...cognition.calibration_loop import threshold_for
            from ...llm.abstention import ABSTAIN_TEXT, CalibratedAbstention
        except Exception as exc:  # noqa: BLE001 - gate must never break a reply
            record_failure("brain._apply_abstention_gate.import", exc)
            return parts, False
        try:
            model = str(getattr(bundle, "model", "") or "")
            if model == "stt-failure":
                return parts, False
            if bool(getattr(bundle, "fallback", False)):
                return parts, False
            text = str(message.text or "")
            if not _is_knowledge_question(text):
                return parts, False
            confidence, evidence_count = _abstention_confidence(
                text, evidence_texts,
                reply_to_text=str(
                    message.meta.get("reply_to_text") or ""))
            threshold = threshold_for(
                self.context.db, "chat", model or "unknown")
            gate = CalibratedAbstention(threshold=threshold)
            reply, decision = gate.wrap(
                "\n".join(parts), confidence,
                evidence_count=evidence_count, question=text)
            self._record_abstention_decision(
                answered=bool(decision.answered),
                confidence=confidence, threshold=threshold,
                model=model, evidence_count=evidence_count,
                reason=str(getattr(decision, "reason", "") or ""))
            if decision.answered:
                return parts, False
            _log.info(
                "abstaining in %s: %s (confidence %.2f, threshold %.2f)",
                message.chat.key, decision.reason, confidence, threshold)
            return [decision.abstention_text or ABSTAIN_TEXT], True
        except Exception as exc:  # noqa: BLE001 - the gate never breaks a reply
            record_failure("brain._apply_abstention_gate", exc)
            return parts, False

    def _generate_and_persist(self, message: ChatMessage, flags: dict[str, Any]) -> tuple[list[str], bool, str]:
        """Generation under this turn's provider-gate priority:
        owner ungated DM rides the owner reserve, an owner command
        anywhere outranks public work, offloaded slow work yields
        to live turns, public groups are standard."""
        scope = self._context_scope(message, bool(flags.get("is_owner")))
        meta = getattr(message, "meta", None) or {}
        if scope.get("allow_owner_private"):
            gate_priority: Any = "owner"
        elif flags.get("is_owner") and str(
                getattr(message, "text", "") or "").strip().startswith("/"):
            gate_priority = "owner-command"
        elif isinstance(meta, dict) and meta.get("slow_offloaded"):
            gate_priority = "background"
        else:
            gate_priority = "standard"
        try:
            from ...llm.router import provider_gate_priority

            with provider_gate_priority(gate_priority):
                return self._generate_and_persist_inner(message, flags)
        except ImportError:  # noqa: BLE001 — priority is best-effort
            return self._generate_and_persist_inner(message, flags)

    def _generate_and_persist_inner(self, message: ChatMessage, flags: dict[str, Any]) -> tuple[list[str], bool, str]:
        """Generate one reply; returns ``(parts, degraded, note)``.

        ``degraded`` is the turn's brain-quality fact, made explicit
        for the outcome: True when the responder's no-model template
        fallback served the parts (``ReplyBundle.fallback``) rather
        than any model rung. Provider failover (a real model answered
        on a lower rung) is NOT degraded by this measure — a model
        still produced the text.
        """
        chat = message.chat
        # Canonical session scope (set by handle_message; deliver_reply path
        # ensures it too). Memory, history, and extraction key off this.
        session_id = message.meta.get("os_session_id") or chat.key
        is_owner = flags["is_owner"]

        # Ownership-aware gating: the full version of her lives in the
        # owner's DMs (and the owner's messages anywhere). Everyone else
        # gets the restricted, human-like version — with the owner-private
        # context (shared memories, cross-platform continuity, romantic
        # background) kept OUT of the prompt, not merely covered by a
        # "don't tell them" instruction.
        gate_mode = gate_decision(
            chat,
            is_owner=is_owner,
            restricted_enabled=self.settings.partner.gate_restricted_chats,
        )
        restricted = is_restricted(gate_mode)
        # Context scope (snapshot authority): owner-private and
        # cross-chat context only in an owner ungated DM.  Fetch
        # conditions below follow the scope, and the assembled
        # snapshot re-filters everything before generation — the
        # restricted flag alone is no longer the boundary.
        scope = self._context_scope(message, is_owner)
        allow_private = bool(scope.get("allow_owner_private"))
        try:
            message.meta["context_scope"] = {
                k: scope[k] for k in (
                    "chat_key", "restricted", "allow_owner_private",
                    "allow_cross_chat") if k in scope}
        except Exception:  # noqa: BLE001 — stamp is observability
            pass

        # Media, memory, background.
        media_notes = self._media_notes(message)
        # Deterministic guard: a voice note / audio file that could
        # not be transcribed and carries no user text must NEVER reach
        # the model. The model only ever saw the bare "audio: <name>"
        # note and guessed the attachment was a music clip — producing
        # the "hey, what's the clip? … upload the audio file" reply for
        # a voice note it had already received. Answer honestly here,
        # with no model call, and let the persist tail below run.
        untranscribed_guard_parts: list[str] | None = None
        _meta = getattr(message, "meta", None) or {}
        if (not message.text.strip()
                and _meta.get("voice_untranscribed_reason")
                and not _meta.get("voice_transcript")):
            _reason = str(_meta.get("voice_untranscribed_reason") or "")
            _is_voice = any(
                getattr(m, "is_voice", False)
                or getattr(m, "kind", "") == "voice"
                for m in (message.media or []))
            if _is_voice:
                untranscribed_guard_parts = [
                    f"I couldn't transcribe that voice note ({_reason})."]
            else:
                untranscribed_guard_parts = [
                    f"I couldn't transcribe that audio file ({_reason})."]
        _origin = f"chat:{message.chat.key}" if message.chat else ""
        # Group full-context (owner 2026-12-14): read the room before
        # replying to one message. Bounded speaker-attributed
        # transcript of THIS group's own history + current sender +
        # reply target; recall/background queries see the room's
        # recent topic, not the triggering text alone. Group-own
        # history only — restricted groups get it too, no owner facts.
        group_lines: list[str] = []
        room_query = message.text
        if chat.kind == ChatKind.GROUP:
            try:
                from ...memory.total_recall import conversation_keys_for
                from ...partner.group_context import build_group_context, recent_texts
                from ...storage.conversations import ConversationLog
                _clog = ConversationLog(self.context.db)
                _rows = []
                for _key in conversation_keys_for(session_id):
                    _rows.extend(_clog.history(
                        _key,
                        limit=self.settings.partner.history_window * 2))
                _rows.sort(key=lambda r: float(
                    r.get("created_at") or 0))
                _seen = set()
                _deduped = []
                for _r in _rows:
                    _sig = (str(_r.get("id") or ""),)
                    if _sig in _seen:
                        continue
                    _seen.add(_sig)
                    _deduped.append(_r)
                _rows = _deduped
                _exclude = str(message.meta.get("_inbound_row_id") or "")
                _rows = [r for r in _rows
                         if str(r.get("id") or "") != _exclude]
                group_lines = build_group_context(
                    _rows,
                    current_sender=str(getattr(message, "sender", "") or ""),
                    current_text=message.text,
                    reply_to_sender=str(
                        message.meta.get("reply_to_sender") or ""),
                    reply_to_text=str(
                        message.meta.get("reply_to_text") or ""))
                _recent = recent_texts(_rows, limit=8)
                if _recent:
                    room_query = "\n".join(_recent + [message.text])
            except Exception as e:  # noqa: never load-bearing
                record_failure("brain.group_context", e)
                group_lines = []
        if not allow_private:
            memories = ()
        else:
            from ...memory.timing import RoomContext

            memories = self.responder.recall(
                room_query, limit=5, origin=_origin,
                room=RoomContext(
                    is_owner=bool(is_owner),
                    chat_kind=str(getattr(chat, "kind", "group") or "group")))
        # Proactive recall: memories relevant enough to surface unprompted.
        # Spine-native — the loop can also call memory_recall deliberately,
        # but high-value memories shouldn't wait to be asked for.
        proactive_lines: list[str] = []
        if allow_private and self.context.memory is not None:
            try:
                from ...memory.proactive import surface as _proactive_surface
                proactive_lines = _proactive_surface(
                    message.text, self.context.memory, origin=_origin)
            except Exception as e:  # noqa: never load-bearing
                record_failure("brain.PartnerBrain._generate_and_persist", e)
                proactive_lines = []
        # Per-adapter partner context (two-bot split): the adapter stamps
        # ``meta["partner_context"]`` on every inbound message — True on
        # the personal bot (every chat there is the owner, so partner
        # context always rides along), False on the gated bot.
        # Adapters that don't stamp (userbot, Discord, …) keep the
        # legacy rule: owner ⇒ partner context allowed.
        # Surface rule (owner's model, 2026-10-20): the gated bot is
        # gated for EVERYONE on it, owner included — ``restricted``
        # (from the surface-aware gate decision above) vetoes romantic
        # context there even when the adapter fallback would allow it
        # for an owner DM.
        _adapter_partner = message.meta.get("partner_context")
        if _adapter_partner is None:
            _partner_allowed = True
        elif _adapter_partner:
            _partner_allowed = True
        else:
            _partner_allowed = bool(
                is_owner and chat.kind == ChatKind.DM)
        romantic = (is_owner and allow_private and _partner_allowed
                    and self.relationship.is_romantic())
        background_lines = self.background.context(
            message.text,
            user_in_us=flags["in_us"],
            romantic=romantic,
        )
        # Total recall: draw on every other chat seamlessly —
        # natural memory, no provenance narration by default
        # (provenance_mode=always narrates; tools answer on demand).
        if allow_private and self.context.memory is not None:
            try:
                _mem_settings = getattr(self.settings, "memory", None)
                _limit = int(getattr(
                    _mem_settings, "total_recall_context_limit", 5) or 0)
                _unified = self.context.memory.unified_recall(
                    message.text, limit=_limit or 5,
                    current_chat=chat.key)
                _lines = [ln for ln in _unified.get("context_lines", [])
                          if not ln.startswith("You remember:")]
                if _lines:
                    proactive_lines = list(proactive_lines) + _lines[:_limit or None]
            except Exception as e:  # noqa: never load-bearing
                record_failure("brain.total_recall_lines", e)
        # Per-chat context profile: who talks here, what it's about. Mined
        # from this chat's own history — keeps replies grounded instead of
        # weird. Best-effort; a missing profile is just no extra context.
        profile_lines: list[str] = []
        try:
            from ...partner.chat_profile import build_context_lines, get_profile
            profile_lines = build_context_lines(
                get_profile(self.context.db, chat.key))
        except Exception as e:
            record_failure("brain.PartnerBrain._generate_and_persist:799", e)

        # Generate. History excludes the row of the message being
        # answered (persisted above for crash safety): both generation
        # paths append the live turn themselves.
        history = self._history(
            session_id, limit=self.settings.partner.history_window,
            exclude_id=str(message.meta.get("_inbound_row_id") or ""),
            attribute_speakers=chat.kind == ChatKind.GROUP)
        continuity = () if not allow_private \
            else self._continuity_lines(session_id)
        if allow_private:
            digest = self._reasoning_digest(message.text)
            if digest:
                continuity = list(continuity) + [digest]
            # Living-learning lessons: graded from Devon's own action
            # outcomes, digested by the brain — never dumped raw.
            try:
                from ...cognition.living_learning import (
                    digest_for_brain as _ll_digest,
                )
                _ll = _ll_digest(self.context.db)
                if _ll:
                    continuity = list(continuity) + [_ll]
            except Exception as e:  # noqa: never load-bearing
                record_failure("brain.living_learning_digest", e)
        # ── CONTEXT SNAPSHOT: the prompt-assembly gate ───────────────
        # Every candidate line is tagged with its room / privacy and
        # scope-filtered here, whatever the fetch paths above did.
        # Group/gated/stranger prompts hold own-room lines only;
        # owner-private + cross-chat lines survive only in an owner
        # ungated DM (or the owner's explicit override).
        _own = scope["chat_key"]
        _scope, _snap = self.assemble_context_snapshot(
            message, is_owner=is_owner, categories={
                "background": (
                    self._tagged(background_lines, _own,
                                 owner_private=bool(romantic))
                    + self._tagged(profile_lines, _own)
                    + self._tagged(group_lines, _own)),
                "memories": self._tagged(memories, "",
                                         owner_private=True),
                "proactive": self._tagged(proactive_lines, "",
                                          owner_private=True),
                "continuity": self._tagged(continuity, "",
                                           owner_private=True),
                "media": self._tagged(media_notes, _own),
            })
        background_lines = _snap["background"]
        memories = tuple(_snap["memories"])
        proactive_lines = _snap["proactive"]
        continuity = _snap["continuity"]
        media_notes = _snap["media"]
        # History through the same scope: a history row whose origin
        # room is not this room (and not cross-chat-allowed) drops.
        history = [
            h for h in history
            if self._origin_in_scope(
                str(getattr(h, "_origin_chat_key", "")), scope,
                str(chat.kind))]
        try:
            message.meta["context_snapshot_lines"] = (
                len(background_lines) + len(memories)
                + len(proactive_lines) + len(continuity)
                + len(media_notes) + len(history))
        except Exception:  # noqa: BLE001 — observability only
            pass
        # ── THE SPINE: brain-driven tool-calling loop ──────────────────
        # The owner gets the full loop: the LLM sees every tool and uses
        # them dynamically from plain language. Restricted chats keep the
        # single-shot path (the loop is available via generate_with_tools
        # when explicitly invoked). If the loop fails, we fall back to
        # single-shot rather than dropping the reply.
        tool_loop_result: Any = None
        tool_loop_parts: list[str] | None = None
        if untranscribed_guard_parts is None and is_owner and not restricted:
            try:
                tool_loop_result = self.generate_with_tools(
                    message,
                    context_lines=(list(background_lines) + list(continuity)
                                   + list(proactive_lines)),
                    history=list(history),
                    gate_mode=gate_mode,
                    is_owner=True,
                    media_notes=media_notes,
                )
                tool_loop_parts = _parts_from_tool_loop_result(
                    tool_loop_result, is_owner=True)
            except Exception as exc:  # noqa: BLE001 — fall back, never drop
                _log.warning("tool loop failed, falling back: %s", exc)
                tool_loop_result = None
                tool_loop_parts = None
        # Interactive budget: the provider chain behind router.chat can stall
        # for minutes; the chat thread gets INTERACTIVE_REPLY_TIMEOUT_S and
        # then an honest fallback — never a ~90s polite wait.
        if untranscribed_guard_parts is not None:
            # Deterministic STT-failure reply — no model call happened.
            from types import SimpleNamespace
            bundle = SimpleNamespace(
                parts=untranscribed_guard_parts, model="stt-failure",
                degraded=False, degraded_note="")
        elif tool_loop_parts:
            # Wrap the loop's answer in the bundle shape the tail expects.
            from types import SimpleNamespace
            bundle = SimpleNamespace(
                parts=tool_loop_parts, model="tool-loop",
                degraded=False, degraded_note="")
        else:
            bundle = self.responder.respond_bounded(
                chat_platform=chat.platform,
                user_text=message.text,
                gate_mode=gate_mode,
                history=history,
                memories=memories,
                background_lines=background_lines,
                continuity_lines=continuity,
                media_notes=media_notes,
                sender_name=str(getattr(message, "sender", "") or ""),
                style_overrides=_style_overrides_for(chat.key),
            )

        # Chat documents, no-model rule (gapfix191): the model is down
        # or timed out (bundle.fallback) but the turn opened a document
        # — serve the deterministic digest + the honest note instead of
        # the generic one-liner. The digest is the solid part; the
        # SimpleNamespace bundle shape mirrors the STT-failure guard
        # above, and the persist tail below reads it the same way.
        if getattr(bundle, "fallback", False):
            _doc_parts = self._no_model_document_parts(message)
            if _doc_parts:
                from types import SimpleNamespace

                bundle = SimpleNamespace(
                    parts=_doc_parts, model="document-digest",
                    degraded=False, degraded_note="")
            else:
                # Chat links, same seam (reliability sweep): the model
                # is down but the turn opened a link — serve its
                # digest instead of the generic one-liner.
                _link_parts = self._no_model_link_parts(message)
                if _link_parts:
                    from types import SimpleNamespace

                    bundle = SimpleNamespace(
                        parts=_link_parts, model="link-digest",
                        degraded=False, degraded_note="")

        # Persist + downstream hooks.
        parts = bundle.parts
        # Calibrated abstention — the gate's first live consumer
        # (cognition/calibration_loop.py:40).  A model-produced answer
        # to a knowledge question with no grounding abstains instead
        # of fabricating.  Runs BEFORE the persist tail, so the
        # persisted turn and training pair record the abstention, not
        # the fabrication; and before the failover note, so an
        # abstention never carries a degradation footnote.
        tool_observations: list[str] = []
        if tool_loop_result is not None:
            for _step in (getattr(tool_loop_result, "trace", None) or []):
                for _obs in (getattr(_step, "observations", None) or []):
                    if str(_obs).strip():
                        tool_observations.append(str(_obs))
        # UX producer: stash a septorch result carrying a ux
        # envelope for the gateway to auto-send as a tappable
        # card after this reply. Structured trace provenance
        # ONLY: entries captured at _invoke time from a real
        # septorch execution this turn. Observation strings are
        # prefixed + trace-truncated and model text is never
        # parsed, so neither can forge a card. The gateway
        # re-derives actor from platform+sender and ux_plan
        # refuses buttons bound to someone else. Last wins;
        # consumed once by the gateway.
        if tool_loop_result is not None:
            for _step in (getattr(tool_loop_result, "trace", None)
                          or []):
                for _entry in (getattr(
                        _step, "structured_results", None) or []):
                    if not isinstance(_entry, dict) or _entry.get(
                            "tool") != "septorch":
                        continue
                    _stamp = _entry.get("stamp") or {}
                    if _stamp.get("chat_key") and _stamp.get(
                            "chat_key") != str(getattr(
                                message.chat, "key", "") or ""):
                        continue
                    if _stamp.get("sender_id") and _stamp.get(
                            "sender_id") != str(getattr(
                                message, "sender_id", "") or ""):
                        continue
                    _val = _entry.get("value")
                    _scope = str((_val.get("ux") or {}).get(
                        "scope") or "") if isinstance(
                        _val, dict) else ""
                    _kind = "group" if str(getattr(
                        message.chat, "kind", "")).lower()                         == "group" else "dm"
                    if _scope in ("dm", "group")                             and _scope != _kind:
                        continue
                    if isinstance(_val, dict) and _val.get(
                            "action") and isinstance(
                            _val.get("ux"), dict) and _val.get(
                            "real_money") is False:
                        message.meta["ux_producer_result"] = _val
        parts, _abstained = self._apply_abstention_gate(
            parts, message, bundle,
            evidence_texts=(list(memories) + list(proactive_lines)
                            + list(media_notes) + tool_observations))
        if (getattr(bundle, "degraded", False) and not restricted
                and not _abstained):
            # Provider failover: the owner sees WHICH provider failed and
            # WHAT fallback ran — the final answer alone would hide the
            # degradation. Restricted (non-owner) chats keep the human
            # surface clean; the bundle + logs still carry it.
            note = getattr(bundle, "degraded_note", "") or "provider failover"
            _log.warning("reply to %s served degraded: %s", chat.key, note)
            parts = parts + [f"⏬ {note}"]
        # Persist + downstream hooks. The bookkeeping tail must never break
        # reply delivery: during shutdown the context's DB can close while a
        # drained-but-slow worker is still here (the "database is closed"
        # race). A dropped training pair beats a dropped reply — same
        # contract as note_fast_turn's fast path below.
        try:
            self._persist_outbound(chat, parts, bundle.model, session_id=session_id)
            self._note_reply(bundle, chat)
            self._log_training_pair(chat, message.text, "\n".join(parts), bundle.model,
                                    self.mood.current().label)
            self.relationship.save(self.context.db)
            self._maybe_curate(session_id, is_owner)
            self._maybe_extract(message, session_id, is_owner)
            self._refresh_profile_async(chat.key)
        except Exception as exc:  # noqa: BLE001 - persistence must never break a reply
            _log.warning("reply persist tail failed: %s", exc)
        degraded = bool(getattr(bundle, "fallback", False))
        degraded_note = ""
        if degraded:
            degraded_note = str(
                getattr(bundle, "degraded_note", "") or "") \
                or "template fallback served (no model rung)"
        if _meta.get("photo_unseen"):
            # Vision-degraded turn (2026-11-06): a photo arrived
            # but no vision rung viewed it. Until now this fact
            # existed nowhere downstream — the outcome read as a
            # healthy model reply, the competence gate passed it,
            # and the model's paraphrase of "could not see it"
            # went out in the owner's voice as "photo didn't come
            # through". A reply composed blind is degraded
            # however healthy the text rung is: on personal
            # surfaces the gate holds it (silence over a false
            # performance); on bot surfaces it still sends, with
            # the media note constraining what it may claim.
            degraded = True
            if not degraded_note:
                degraded_note = ("vision unavailable — a photo "
                                 "arrived but could not be viewed")
        return parts, degraded, degraded_note

    def note_fast_turn(self, message: "ChatMessage", reply_text: str) -> None:
        """Record a Core-Mind fast-path turn without any model call.

        The fast path answers trivially ("hey", "what time is it") with zero
        LLM latency, but the turn must still be persisted and run the
        downstream hooks (training pairs, curator, memory extraction) —
        otherwise history, training data, and the curator silently lose
        turns. Persistence must never break the reply.
        """
        try:
            chat = message.chat
            is_owner = self._chat_flags(chat)["is_owner"]
            self._persist_inbound(message)
            self._persist_outbound(
                chat, [reply_text], "fast-path",
                session_id=message.meta.get("os_session_id") or chat.key)
            self._log_training_pair(chat, message.text, reply_text, "fast-path",
                                    self.mood.current().label)
            self.relationship.save(self.context.db)
            self._maybe_curate(chat.key, is_owner)
            self._maybe_extract(message, chat.key, is_owner)
        except Exception as exc:  # noqa: BLE001 - persistence must never block a reply
            _log.warning("fast turn persist failed: %s", exc)

    def _maybe_extract(self, message: "ChatMessage", chat_key: str, is_owner: bool) -> None:
        """Mine the turn for durable memories — off-thread, never fatal."""
        try:
            mem_settings = getattr(self.settings, "memory", None)
            if not getattr(mem_settings, "extract_enabled", True):
                return
            if self.context.memory is None:
                return
            speaker = message.sender or message.chat.peer or message.chat.title
            assistant_text = ""

            def _work() -> None:
                try:
                    from ...memory.extract import MemoryExtractor

                    actions = MemoryExtractor(self.context).extract_turn(
                        message.text,
                        assistant_text=assistant_text,
                        chat_key=chat_key,
                        speaker=speaker,
                        is_owner=is_owner,
                    )
                    stored = [a for a in actions if a["action"] == "stored"]
                    if stored:
                        self.context.metrics.incr("memory.extracted", len(stored))
                        _log.info(
                            "memory: stored %d from %s: %s",
                            len(stored), chat_key,
                            "; ".join(f"{a['kind']}: {a['content'][:50]}" for a in stored),
                        )
                except Exception:  # noqa: BLE001 - extraction never breaks chat
                    _log.exception("memory extraction thread crashed (%s)", chat_key)

            threading.Thread(target=_work, name=f"memory-extract-{chat_key[:24]}", daemon=True).start()
        except Exception:  # noqa: BLE001
            _log.exception("memory extraction hook failed to start")

    def _continuity_lines(self, chat_key: str, *, hours: float = 6.0) -> list[str]:
        """What happened on the OTHER platforms recently, plus open threads.

        This is the cross-platform glue: she remembers that she told him on
        WhatsApp what's happening, even when he asks her about it on Discord.
        """
        db = self.context.db
        lines: list[str] = []
        cutoff = time.time() - hours * 3600
        try:
            rows = db.query(
                "SELECT conversation_id, role, content, created_at FROM messages "
                "WHERE conversation_id != ? AND role IN ('user','assistant') AND created_at > ? "
                "ORDER BY created_at DESC LIMIT 8",
                (chat_key, cutoff),
            )
            by_chat: dict[str, list[str]] = {}
            for row in rows:
                content = " ".join((row["content"] or "").split())
                if not content:
                    continue
                platform = row["conversation_id"].split(":", 1)[0]
                who = "you" if row["role"] == "assistant" else "them"
                by_chat.setdefault(row["conversation_id"], []).append(
                    f"({platform}) {who}: {content[:90]}"
                )
            for chat_id, msgs in list(by_chat.items())[:2]:
                lines.extend(msgs[-2:])
        except Exception as e:  # noqa: never fatal
            record_failure("brain.PartnerBrain._continuity_lines", e)
        try:
            loops = KVStore(db).get("partner.open_loops", default=[])
            fresh = [
                loop for loop in loops
                if isinstance(loop, dict)
                and time.time() - float(loop.get("ts", 0.0)) < 48 * 3600
            ]
            for loop in fresh[-3:]:
                    platform = loop.get("platform", "somewhere")
                    text = str(loop.get("text", "")).strip()
                    # A loop claiming a missing tool the live registry
                    # actually has is a stale refusal, not an open
                    # thread — never feed it back (video-defects).
                    if text and not _loop_claims_missing_tool(
                            text, getattr(self.context, "tools", None)):
                        lines.append(f"open thread from {platform}: {text[:90]}")
        except Exception as e:
            record_failure("brain.PartnerBrain._continuity_lines:993", e)
        return lines[-5:]

    def _reasoning_digest(self, text: str) -> str:
        """A private reasoning pass before she answers.

        Mode comes from ``settings.partner.reasoning``: off | auto | always.
        Pass #67: the pass runs on EVERY owner turn the mode permits —
        the old auto-mode gate (the message had to "look complex" by
        length/keyword shape) silently skipped the review for short
        messages over consequential asks.  Depth is tiered by the
        owner's mode instead: auto gets a focused budget, always the
        full one; off remains the owner's veto.
        The digest is folded into her context so her reply is *informed by*
        the reasoning — in her own voice, never a raw chain-of-thought dump.
        A failed pass is invisible: reasoning must never break the chat.
        """
        mode = (self.settings.partner.reasoning or "auto").lower()
        if mode == "off":
            return ""
        from ..reasoning import ReasoningEngine
        if mode == "always":
            budget = {"max_llm_calls": 6, "max_seconds": 45.0}
        else:  # auto — every turn, at the focused tier
            budget = {"max_llm_calls": 3, "max_seconds": 30.0}
        try:
            engine = ReasoningEngine(self.context, **budget)
            result = engine.reason(text, strategy="auto")
            if not result.answer or result.stopped != "complete":
                return ""
            steps = " | ".join(
                s.text[:110] for s in result.trace
                if s.kind in {"note", "subgoal", "critique"}
            )[:400]
            return (f"[my working reasoning on this, verify it before "
                    f"answering] {steps or 'straight chain of steps'} → "
                    f"working answer: {result.answer[:300]}")
        except Exception as e:
            record_failure("brain.PartnerBrain._reasoning_digest", e)
            _log.debug("partner reasoning pass failed", exc_info=True)
            return ""

    def _should_speak_in_group(self, message: ChatMessage) -> bool:
        """Groups: she listens more than she talks. She speaks when her name
        comes up, the platform tags/mentions the account, or someone is
        replying to a message in that chat.

        The owner is the master: a message from the owner always earns
        attention, even without a mention.
        """
        if self._is_owner_sender(message):
            return True
        text = message.text.lower()
        if message.mentioned:
            return True
        if message.reply_to:
            return True
        if self._addressed_by_name(text):
            return True
        # Chatbot semantics: this group's admins switched
        # conversational mode on — plain text earns a reply
        # without being addressed. Media-only arrivals (no
        # text) never trigger it, and a broken hook fails
        # back to listen-first, never to chatter.
        hook = getattr(self, "chatbot_hook", None)
        if hook is not None and text.strip():
            try:
                if hook(message.chat.key):
                    return True
            except Exception as e:  # noqa: BLE001
                record_failure(
                    "brain.PartnerBrain.chatbot_hook", e)
        return False

    def _addressed_by_name(self, text: str) -> bool:
        """True when the message addresses her by name OR nickname.

        The nickname is how people actually address her in groups
        (``Persona.nickname``, e.g. "wren") — matching only
        ``persona.name`` meant a group message saying "wren, what do
        you think?" was treated as not addressed to her at all. Same
        substring semantics as the original name check; the
        isinstance guard keeps MagicMock personas in tests from
        exploding on ``in``.
        """
        for candidate in (self.persona.name,
                          getattr(self.persona, "nickname", "")):
            if (isinstance(candidate, str) and candidate
                    and candidate.lower() in text):
                return True
        return False

    def _is_owner_sender(self, message: ChatMessage) -> bool:
        """Message-level owner recognition for groups.

        The adapter flags the owner's own messages (``meta['from_owner']``);
        the configured ``owner_sender_ids`` allowlist covers the
        separate-account case.
        """
        if message.meta.get("from_owner"):
            return True
        sid = (message.sender_id or "").strip()
        if not sid:
            return False
        try:
            allowed = {s.strip() for s in
                       (self.settings.partner.owner_sender_ids or "").split(",")
                       if s.strip()}
        except Exception as e:
            record_failure("brain.PartnerBrain._is_owner_sender", e)
            return False
        return sid in allowed

    def should_speak_in_group(self, message: ChatMessage) -> bool:
        """Public, side-effect-free pre-check: would this group message earn a
        reply?

        The runtime consults this BEFORE showing any typing indicator, so a
        group message she'll stay quiet on never flashes "typing..." with no
        reply after it. Cheap — no model call, no state changes, safe to
        call twice (``handle_message`` runs the same check again).
        """
        return self._should_speak_in_group(message)

    # ── curator ──────────────────────────────────────────────────────────────
    def _maybe_curate(self, chat_key: str, is_owner: bool) -> None:
        if not is_owner:
            return
        db = self.context.db
        try:
            data = KVStore(db).get(f"curated.{chat_key}", default={})
            last = float(data.get("ts", 0.0))
        except Exception as e:
            record_failure("brain.PartnerBrain._maybe_curate", e)
            last = 0.0
        count = int(db.scalar(
            "SELECT COUNT(*) FROM messages WHERE conversation_id = ? AND role = 'user' "
            "AND created_at > ?", (chat_key, last),
            default=0,
        ))
        if count < 6 or (time.time() - last) < 900:
            return
        try:
            KVStore(db).set(f"curated.{chat_key}", {"ts": time.time()})
        except Exception as e:
            record_failure("brain.PartnerBrain._maybe_curate:1122", e)
        if self.curator_hook is not None:
            try:
                self.curator_hook(chat_key)
            except Exception as exc:  # noqa: BLE001
                _log.warning("curator hook failed: %s", exc)
        else:
            self.curate(chat_key)

    def curate(self, chat_key: str) -> dict[str, Any]:
        """Distill a conversation segment into long-term memory. Sub-agent work."""
        db = self.context.db
        rows = db.query(
            "SELECT role, content FROM messages WHERE conversation_id = ? AND role IN ('user','assistant') "
            "ORDER BY created_at DESC LIMIT 24",
            (chat_key,),
        )
        rows.reverse()
        if len(rows) < 4:
            return {"curated": False, "reason": "too short"}
        transcript = "\n".join(f"{'them' if r['role'] == 'user' else self.persona.name}: {r['content']}"
                               for r in rows if r["content"])
        prompt = (
            "You are a memory-distillation service for a companion AI. Summarize this "
            "conversation segment into long-term memory. Respond with ONLY JSON:\n"
            '{"summary": "<2-4 sentences, third person, what happened and how it felt>", '
            '"facts": [{"subject": "user|partner|world", "predicate": "<verb phrase>", '
            '"object": "<value>", "confidence": 0.0-1.0}], '
            '"milestone": "<a relationship milestone, or null>", '
            '"open_loops": ["<a thread left hanging — a promise, a plan not made, an '
            'unanswered question, something to follow up on. None if nothing is open>"], '
            '"mood_after": "<one word>"}\n\n'
            f"Segment:\n{transcript[:6000]}"
        )
        try:
            from ...llm.brain import brain_for

            # chat_json runs the repair loop natively: the old code did
            # one shot + regex + json.loads and gave up on malformed
            # output; now a bad draft gets a repair nudge automatically.
            data, response = brain_for(self.context).chat_json(
                [Message.user(prompt)],
                task_kind="judge",
                params=SamplingParams(temperature=0.2, max_tokens=700),
            )
        except Exception as exc:  # noqa: BLE001
            _log.warning("curator LLM failed: %s", exc)
            return {"curated": False, "error": str(exc)}
        if not isinstance(data, dict):
            return {"curated": False,
                    "error": response.error or "no json in response"}

        summary = str(data.get("summary") or "").strip()
        written: dict[str, Any] = {"curated": bool(summary), "summary": summary[:200]}
        # The summary memory is written LAST, as the segment's commit
        # marker: facts, milestone, open loops and the relationship
        # save land first, so any observer that sees the curate:*
        # memory row sees the whole distilled segment, never a
        # summary whose facts are still in flight (wave 75: the
        # memory row was visible ~1s before its fact row, so
        # recall/tests reading on the marker found no fact).
        _facts = data.get("facts")
        for fact in (_facts if isinstance(_facts, list) else [])[:8]:
            if not isinstance(fact, dict):
                continue
            subject = str(fact.get("subject") or "user").lower()
            predicate = str(fact.get("predicate") or "").strip()
            object_ = str(fact.get("object") or "").strip()
            try:
                confidence = max(0.0, min(1.0, float(
                    fact.get("confidence") or 0.7)))
            except (TypeError, ValueError):
                # A model emitting "high" must not abort the segment.
                confidence = 0.7
            if subject == "user" and predicate and object_:
                try:
                    self.relationship.note_user_fact(predicate, object_)
                except Exception as e:
                    record_failure("brain.PartnerBrain.curate", e)
            if predicate and object_:
                try:
                    db.execute(
                        "INSERT INTO facts (id, subject, predicate, object, confidence, provenance, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (ulid_now(), subject, predicate, object_, confidence, f"curate:{chat_key}", time.time()),
                    )
                except Exception as exc:  # noqa: BLE001
                    _log.debug("curator fact write failed: %s", exc)
        milestone = data.get("milestone")
        if isinstance(milestone, str) and milestone.strip():
            try:
                self.relationship.add_milestone(milestone.strip()[:200], kind="moment")
                self.mood.note_event("milestone", intensity=0.6)
            except Exception as e:
                record_failure("brain.PartnerBrain.curate:1208", e)
        written["open_loops"] = self._merge_open_loops(data.get("open_loops"), chat_key)
        try:
            self.relationship.save(db)
        except Exception as e:
            record_failure("brain.PartnerBrain.curate:1213", e)
        if summary:
            try:
                self.context.memory.remember(summary, kind="episode", source=f"curate:{chat_key}")
            except Exception as exc:  # noqa: BLE001
                _log.warning("curator memory write failed: %s", exc)
                written["curated"] = False
        return written

    def _merge_open_loops(self, new_loops: Any, chat_key: str) -> list[str]:
        """Fold the curator's fresh open threads into the running list.

        Loops age out after 48h; duplicates (same thread re-noticed) are
        refreshed instead of duplicated. Kept under kv 'partner.open_loops'.
        """
        db = self.context.db
        try:
            existing = KVStore(db).get("partner.open_loops", default=[])
        except Exception as e:
            record_failure("brain.PartnerBrain._merge_open_loops", e)
            existing = []
        if not isinstance(existing, list):
            existing = []
        now = time.time()

        def _safe_ts(loop: dict) -> float:
            try:
                return float(loop.get("ts", 0))
            except (TypeError, ValueError):
                return 0.0

        fresh = [loop for loop in existing if isinstance(loop, dict) and now - _safe_ts(loop) < 48 * 3600]
        for text in new_loops if isinstance(new_loops, list) else []:
            if not isinstance(text, str) or not text.strip():
                continue
            text = text.strip()[:140]
            # A loop claiming a missing tool the live registry
            # actually has is a stale refusal, not an open thread —
            # never store it (video-defects, 2026-11-19).
            if _loop_claims_missing_tool(
                    text, getattr(self.context, "tools", None)):
                continue
            for loop in fresh:
                if str(loop.get("text", "")).lower() == text.lower():
                    loop["ts"] = now
                    break
            else:
                platform = chat_key.split(":", 1)[0]
                fresh.append({"text": text, "platform": platform, "ts": now})
        fresh = fresh[-10:]
        try:
            KVStore(db).set("partner.open_loops", fresh)
        except Exception as exc:  # noqa: BLE001
            _log.debug("open_loops write failed: %s", exc)
        return [str(loop.get("text", "")) for loop in fresh]
