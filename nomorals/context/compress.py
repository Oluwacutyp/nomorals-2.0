"""Summarize-then-truncate compression for context sections.

Compression never silently drops load-bearing content: a section's ``keep``
strings are carried verbatim, and whenever content is removed the section is
marked ``truncated`` and the marker names what happened.  A section that
"vanishes" is a bug; a section that says it was cut is information.

Honesty rules enforced here:

* Every summarizer respects ``max_tokens`` — including single-paragraph /
  two-sentence inputs (the old no-op returned them whole, so a "summary"
  could be thousands of tokens).  When paragraph/sentence selection cannot
  shrink the text, it falls back to salience extraction and then to a
  hard truncation, always with an explicit omission marker.
* The omission marker counts against the allocation: the result is
  ``<= max_tokens`` unless pinned ``keep`` text alone exceeds it, in which
  case the section is flagged ``over_allocation`` rather than cutting the
  pinned text or hiding the overage.
* The marker's omitted-token count is measured from what was actually
  removed; pinned ``keep`` text is never counted as omitted.
* ``keep`` strings absent from the source are still pinned into the output
  and recorded on ``section.missing_keep`` so the absence is reported.

Two summarization strategies ship with the module:

* :func:`extractive_summary` — deterministic head/tail paragraph selection.
* :func:`salient_extract` — salience-scored extractive summary: sentences are
  scored by term rarity (TF-IDF style) plus information-density signals
  (identifiers, numbers, code), the highest-utility sentences survive in
  original order.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable

from .sections import Section, token_count

__all__ = [
    "compress_section",
    "summarize_then_truncate",
    "extractive_summary",
    "salient_extract",
]

#: A compressor callback: (text, max_tokens) -> condensed text.
Summarizer = Callable[[str, int], str]

_WORD_RE = re.compile(r"[A-Za-z][\w\-/.:]{1,}")
_DENSE_RE = re.compile(r"[A-Za-z]*\d[\w\-/.:]*|[A-Z]{2,}|`[^`]+`")
_STOPWORDS = frozenset(
    "a an the and or but if then else for of to in on at as is are was were "
    "be been being it its this that these those with from by we you he she "
    "they them his her our your their will would can could should shall may "
    "might do does did done have has had not no yes so such than too very "
    "just also more most some any each other into over after before between "
    "during under again once here there when where which who whom whose what "
    "how why because while until".split()
)


def _truncate_to(text: str, max_tokens: int, *, keep_tail: bool = False) -> str:
    """Hard-truncate ``text`` so ``token_count(result) <= max_tokens``.

    Uses the active token counter (not just the estimator), so a custom
    counter cannot be overshot.  A trailing/leading ``…`` marks the cut
    when there is room for it.
    """
    if max_tokens <= 0:
        return ""
    if token_count(text) <= max_tokens:
        return text
    if max_tokens == 1:
        return "…"
    room = max_tokens - 1  # reserve the ellipsis
    if keep_tail:
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi) // 2
            if token_count(text[mid:]) <= room:
                hi = mid
            else:
                lo = mid + 1
        return "…" + text[lo:].lstrip()
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if token_count(text[:mid]) <= room:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def _marker(name: str, original_tokens: int, removed_tokens: int) -> str:
    removed = max(0, removed_tokens)
    return (
        f"\n[… '{name}' truncated: ~{removed} of ~{original_tokens} "
        f"tokens omitted …]"
    )


def _omission_marker(omitted: int, omitted_tokens: int, unit: str) -> str:
    return (
        f"\n[… {omitted} {unit} omitted "
        f"(~{max(0, omitted_tokens)} tokens) …]"
    )


def _enforce(body: str, marker: str, max_tokens: int) -> str:
    """Join ``body`` + ``marker`` keeping the total within ``max_tokens``.

    The marker is not free: body room shrinks by the marker's token cost.
    When even the marker alone does not fit, the marker itself is
    truncated to the allocation (still an explicit omission signal).
    """
    if max_tokens <= 0:
        return ""
    marker_tokens = token_count(marker)
    if marker_tokens >= max_tokens:
        return _truncate_to(marker.strip(), max_tokens)
    room = max_tokens - marker_tokens
    if token_count(body) > room:
        body = _truncate_to(body, room)
    return (body + marker) if body else marker.strip()


def extractive_summary(text: str, max_tokens: int) -> str:
    """Deterministic extractive summary: keep head and tail paragraphs.

    Paragraphs are split on blank lines; head and tail alternate until the
    budget is spent and the omitted middle is named explicitly.  The result
    always respects ``max_tokens`` (marker included): inputs with too few
    paragraphs for head/tail selection fall back to
    :func:`salient_extract`, then to marker-carrying truncation.
    """
    if token_count(text) <= max_tokens:
        return text
    if max_tokens <= 0:
        return ""
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    if len(paras) <= 2:
        salient = salient_extract(text, max_tokens)
        if token_count(salient) <= max_tokens and salient != text:
            return salient
        marker = _omission_marker(
            max(1, len(paras)), token_count(text), "paragraph(s)")
        return _enforce(_truncate_to(text, max_tokens), marker, max_tokens)

    marker_probe = _omission_marker(len(paras), token_count(text),
                                    "paragraph(s)")
    room = max(0, max_tokens - token_count(marker_probe))
    head: list[str] = []
    tail: list[str] = []
    used = 0
    omitted = 0
    i, j = 0, len(paras) - 1
    take_head = True
    while i <= j:
        para = paras[i] if take_head else paras[j]
        cost = token_count(para)
        if used + cost > room:
            omitted += 1
            if take_head:
                i += 1
            else:
                j -= 1
            continue
        used += cost
        if take_head:
            head.append(para)
            i += 1
        else:
            tail.append(para)
            j -= 1
        take_head = not take_head
    body = "\n\n".join(head + tail[::-1])
    if not body:
        salient = salient_extract(text, max_tokens)
        if token_count(salient) <= max_tokens and salient != text:
            return salient
        body = _truncate_to(text, room)
        omitted = len(paras)
    if omitted:
        marker = _omission_marker(
            omitted, token_count(text) - token_count(body),
            "paragraph(s)")
        return _enforce(body, marker, max_tokens)
    return body


def _sentences(text: str) -> list[str]:
    """Split into sentences, keeping line-oriented entries (logs, lists) whole."""
    out: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^[-*•\d.)\]]", line) or len(line) < 220:
            out.append(line)
            continue
        for part in re.split(r"(?<=[.!?])\s+", line):
            part = part.strip()
            if part:
                out.append(part)
    return out


def salient_extract(text: str, max_tokens: int) -> str:
    """Salience-scored extractive summary.

    Every sentence is scored by ``tf * idf`` over the document plus a density
    bonus for identifier/number/code tokens (the "facts per token" utility
    score).  The highest-utility sentences fill the budget and are emitted in
    original document order, so the summary reads like the source.
    Deterministic — no model calls, no randomness.  The result always
    respects ``max_tokens`` (marker included), even for one/two-sentence
    inputs, which are truncated with a marker instead of returned whole.
    """
    if token_count(text) <= max_tokens:
        return text
    if max_tokens <= 0:
        return ""
    sentences = _sentences(text)
    if len(sentences) <= 2:
        marker = _omission_marker(
            max(1, len(sentences)), token_count(text),
            "lower-salience sentence(s)")
        return _enforce(_truncate_to(text, max_tokens), marker, max_tokens)

    tokenized = []
    for sent in sentences:
        words = [
            w.lower() for w in _WORD_RE.findall(sent)
            if w.lower() not in _STOPWORDS
        ]
        tokenized.append(words)

    doc_count = len(tokenized)
    df: Counter[str] = Counter()
    for words in tokenized:
        for word in set(words):
            df[word] += 1
    idf = {w: math.log((1 + doc_count) / (1 + c)) + 1.0 for w, c in df.items()}

    scored: list[tuple[float, int, str, int]] = []
    for idx, (sent, words) in enumerate(zip(sentences, tokenized)):
        if not words:
            continue
        tf = Counter(words)
        utility = sum(tf[w] * idf.get(w, 1.0) for w in tf)
        utility /= math.sqrt(len(words))  # length-normalized
        density_bonus = 1.0 + 0.5 * len(_DENSE_RE.findall(sent))
        cost = token_count(sent)
        scored.append((utility * density_bonus, idx, sent, cost))

    marker_probe = _omission_marker(len(sentences), token_count(text),
                                    "lower-salience sentence(s)")
    room = max(0, max_tokens - token_count(marker_probe))
    if not scored or room <= 0:
        return _enforce(_truncate_to(text, max_tokens), marker_probe,
                        max_tokens)

    scored.sort(key=lambda s: s[0], reverse=True)
    picked: list[tuple[float, int, str, int]] = []
    used = 0
    for score, idx, sent, cost in scored:
        if used + cost > room:
            continue
        picked.append((score, idx, sent, cost))
        used += cost
    if not picked:
        _score, _idx, sent, _cost = scored[0]
        body = _truncate_to(sent, room)
        marker = _omission_marker(
            len(sentences), token_count(text) - token_count(body),
            "lower-salience sentence(s)")
        return _enforce(body, marker, max_tokens)
    picked.sort(key=lambda s: s[1])

    omitted = len(sentences) - len(picked)
    body = "\n".join(sent for _, _, sent, _ in picked)
    if omitted:
        marker = _omission_marker(
            omitted, token_count(text) - token_count(body),
            "lower-salience sentence(s)")
        return _enforce(body, marker, max_tokens)
    return body


def _hybrid_summary(text: str, max_tokens: int) -> str:
    """Default section summarizer: salience first, paragraph head/tail next."""
    salient = salient_extract(text, max_tokens)
    if token_count(salient) <= max_tokens and salient != text:
        return salient
    return extractive_summary(text, max_tokens)


def summarize_then_truncate(
    text: str,
    max_tokens: int,
    *,
    section_name: str = "section",
    summarizer: Summarizer | None = None,
    keep: tuple[str, ...] = (),
    keep_tail: bool = False,
) -> tuple[str, bool]:
    """Condense ``text`` to ``max_tokens``.  Returns ``(text, truncated)``.

    Order of operations: pinned ``keep`` strings are lifted out verbatim
    (absent ones are still pinned — and are the caller's to report via
    ``section.missing_keep``), the summarizer condenses the remainder,
    then any remainder still over its room is truncated.  ``keep_tail=True``
    truncates from the front instead (history: newest entries live at the
    end) and skips summarization so the newest entries survive verbatim.

    The truncation marker counts against ``max_tokens`` and its
    omitted-token count excludes pinned text.  The result exceeds
    ``max_tokens`` only when pinned ``keep`` text alone does — callers
    flag that honestly (``section.over_allocation``).
    """
    original_tokens = token_count(text)
    keep = tuple(k for k in keep if k)
    present = [k for k in keep if k in text]
    absent = [k for k in keep if k not in text]
    if original_tokens <= max_tokens and not absent:
        return text, False

    body = text
    for keep_str in present:
        body = body.replace(keep_str, "", 1)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    pinned = present + absent
    keep_text = "\n".join(pinned)
    keep_tokens = token_count(keep_text)
    body_tokens = token_count(body)

    if keep_tokens + body_tokens <= max_tokens:
        parts = [p for p in (keep_text, body) if p]
        return "\n".join(parts), False

    marker_probe = _marker(section_name, original_tokens, original_tokens)
    marker_tokens = token_count(marker_probe)
    room = max(0, max_tokens - keep_tokens - marker_tokens)

    rest = body
    if keep_tail:
        rest = _truncate_to(rest, room, keep_tail=True) if room else ""
        lines = body.splitlines()
        kept: list[str] = []
        used = 0
        for line in reversed(lines):
            cost = token_count(line) + 1
            if used + cost > room and kept:
                break
            used += cost
            kept.append(line)
        line_rest = "\n".join(reversed(kept))
        if line_rest and token_count(line_rest) <= room:
            rest = line_rest
    elif room > 0 and body_tokens > room:
        summarizer = summarizer if summarizer is not None else _hybrid_summary
        try:
            summarized = summarizer(body, room)
        except Exception:  # noqa: BLE001 - summarizer must never break assembly
            summarized = ""
        if summarized and token_count(summarized) <= room \
                and summarized != body:
            rest = summarized
        elif summarized and summarized != body:
            rest = _truncate_to(summarized, room)
        else:
            rest = _truncate_to(body, room)
    elif room <= 0:
        rest = ""
    if token_count(rest) > room:
        rest = _truncate_to(rest, room, keep_tail=keep_tail)

    kept_source = token_count(keep_text) - token_count("\n".join(absent)) \
        + min(token_count(rest), body_tokens)
    removed = max(0, original_tokens - kept_source)
    truncated = removed > 0
    parts = [p for p in (keep_text, rest) if p]
    out = "\n".join(parts)
    if truncated:
        out += _marker(section_name, original_tokens, removed)
    return out, truncated


def compress_section(
    section: Section,
    max_tokens: int,
    *,
    summarizer: Summarizer | None = None,
    keep_tail: bool = False,
) -> Section:
    """Compress one section in place to ``max_tokens``.

    ``section.keep`` is preserved verbatim even for load-bearing sections —
    it is pinned, never silently removed.  Absent ``keep`` strings are
    pinned in and recorded on ``section.missing_keep``.  When anything is
    cut, ``section.truncated`` is set and the content carries an explicit
    marker (counted against ``max_tokens``).  When pinned text alone
    exceeds ``max_tokens`` the result stays over and
    ``section.over_allocation`` is set — flagged, never hidden.
    """
    section.missing_keep = tuple(
        k for k in section.keep if k and k not in section.content)
    if section.tokens <= max_tokens and not section.missing_keep:
        section.truncated = False
        section.over_allocation = False
        return section
    text, truncated = summarize_then_truncate(
        section.content,
        max_tokens,
        section_name=section.name,
        summarizer=summarizer,
        keep=section.keep,
        keep_tail=keep_tail,
    )
    section.content = text
    section.truncated = truncated
    section.over_allocation = token_count(text) > max_tokens
    if section.missing_keep:
        section.meta["missing_keep"] = list(section.missing_keep)
    section.meta["over_allocation"] = section.over_allocation
    return section
