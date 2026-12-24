"""Extract stage: concrete techniques with named sources.

The extractor turns researched sources into technique drafts:
``{"name", "description", "sources": [{"url", "title"}]}``.  It is
deliberately mechanical — sections under a heading, plus numbered
steps — so it never invents a technique the sources do not state.
Extraction quality is a property of the sources, not of a hidden
model: a module that needs sharper extraction supplies its own
``implement`` hook at registration, and a future LLM-backed
extractor can replace this function without touching the pipeline.

A technique is a *candidate* until the verify stage runs it.  The
extractor never claims anything is learned.
"""

from __future__ import annotations

import re
from typing import Any

from .research import Source

__all__ = ["extract_techniques"]

#: A markdown heading, or a line that reads like one (short, no
#: trailing period, title-ish).  Headings are the section boundary.
_HEADING_RE = re.compile(r"^#{1,4}\s+(.+?)\s*$")
#: A numbered step ("1. Do X" / "1) Do X").
_STEP_RE = re.compile(r"^\s*\d+[.)]\s+(.{8,160}?)\s*$")
#: A bullet line that states a technique ("- Use X to ...").
_BULLET_RE = re.compile(r"^\s*[-*]\s+(.{8,160}?)\s*$")

#: Words that mark a section as navigation/chrome rather than a
#: technique (menus, cookie banners, footers).
_CHROME_WORDS = (
    # Banner phrases, not the bare word "cookie" — a technique
    # about HTTP cookies is content, not chrome.
    "cookie policy", "cookie banner", "accept cookies",
    "we use cookies", "privacy policy", "terms of", "subscribe",
    "newsletter", "all rights reserved", "skip to content",
    "table of contents",
)


def _is_chrome(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in _CHROME_WORDS)


def _clean_name(text: str) -> str:
    name = re.sub(r"\s+", " ", text or "").strip(" #*-:. ")
    name = re.sub(r"^(step|technique|method|tip)\s*\d*\s*[:.-]\s*",
                  "", name, flags=re.IGNORECASE)
    return name.strip()[:160]


def _norm_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def extract_techniques(sources: list[Source] | list[dict[str, Any]],
                       *, max_techniques: int = 0) -> list[dict[str, Any]]:
    """Extract technique drafts from researched sources.

    ``max_techniques`` 0 = unlimited.  Each draft names its sources
    (url + title) so the record stage can cite them, and carries the
    raw section text as its description.  Drafts are deduped by
    normalized name across sources; when two sources describe the
    same technique, both are cited.
    """
    drafts: dict[str, dict[str, Any]] = {}

    def _add(name: str, description: str, src: Source) -> None:
        name = _clean_name(name)
        # Chrome is a property of the candidate's own name/short
        # blurb, not of any long section that merely mentions e.g.
        # cookies — a technique *about* cookies is not a banner.
        if len(name) < 4 or _is_chrome(name):
            return
        if len(description or "") < 120 and _is_chrome(description):
            return
        key = _norm_key(name)
        if not key:
            return
        citation = {"url": src.url, "title": src.title or src.url}
        if key in drafts:
            existing = drafts[key]["sources"]
            if all(c["url"] != src.url for c in existing):
                existing.append(citation)
            if len(description) > len(drafts[key]["description"]):
                drafts[key]["description"] = description
            return
        drafts[key] = {
            "name": name,
            "description": (description or "").strip()[:4000],
            "sources": [citation],
        }

    for raw in sources or []:
        src = raw if isinstance(raw, Source) else Source(
            url=str(raw.get("url") or ""),
            title=str(raw.get("title") or ""),
            text=str(raw.get("text") or ""),
            snippet=str(raw.get("snippet") or ""))
        if not src.url:
            continue
        text = (src.text or src.snippet or "").strip()
        if not text:
            continue
        _extract_from_text(text, src, _add)
        if max_techniques and len(drafts) >= int(max_techniques):
            break

    out = sorted(drafts.values(), key=lambda d: d["name"].lower())
    if max_techniques and len(out) > int(max_techniques):
        out = out[:int(max_techniques)]
    return out


def _extract_from_text(text: str, src: Source, add: Any) -> None:
    lines = text.splitlines()
    # Sections: a heading line, then the body until the next heading.
    current_heading = ""
    body: list[str] = []

    def _add(name: str, description: str) -> None:
        add(name, description, src)

    def _flush() -> None:
        if current_heading and body:
            _add(current_heading, "\n".join(body).strip())

    for line in lines:
        stripped = line.strip()
        m = _HEADING_RE.match(stripped)
        if m:
            _flush()
            current_heading = m.group(1)
            body = []
            continue
        if current_heading:
            body.append(line)
        # Numbered steps and bullets are techniques wherever they
        # appear — before the first heading AND inside a section
        # (they used to be swallowed into the section body and
        # never extracted as their own candidates).
        sm = _STEP_RE.match(stripped) or _BULLET_RE.match(stripped)
        if sm:
            # Wave 28: a step's meaning lives in its section — carry
            # the heading as description context. Bare steps ("Look
            # for the Messages label…") lost the site/flow they
            # belong to, so downstream implement hooks could not map
            # them and honestly refused techniques the source fully
            # states. The name stays the step itself.
            desc = (f"{current_heading}\n{sm.group(1)}"
                    if current_heading else sm.group(1))
            _add(sm.group(1), desc)
    _flush()
    # A page with no headings at all still yields its steps and
    # bullets via the step/bullet branch above.
