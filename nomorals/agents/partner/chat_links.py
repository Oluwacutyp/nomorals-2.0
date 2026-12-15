"""Open a link that arrived in a chat message (reliability sweep).

A URL pasted in chat is information the owner handed Devon — it is
read and digested the same way a document attachment is, not left as
a bare string for the model to guess at. This module is the only
place that turns a URL in message text into a fetched page:

* :func:`find_links` — http(s) URLs in message text, in order, deduped.
* :func:`open_chat_link` — bounded fetch through the real HTTP path
  (``tools.browser.BrowserSession``, ``origin="owner"`` — he handed
  Devon the URL, so the robots gate does not apply), title + readable
  text, never a rendered browser. Every failure raises
  :class:`ChatLinkError` with an honest, user-facing reason.
* :func:`digest_link` — the deterministic digest: what the page IS,
  what it says (first readable paragraphs). The solid part the
  no-model reply serves, and the note the brain digests from when a
  model IS up. Never a raw dump.

A link to a document file (pdf/docx/...) is not fetched: the
document reader is the path for those — send the file instead.
The owner's files are his: a pasted link is read only to answer him
in that chat. Nothing is uploaded anywhere else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from ...core.limits import register_cap

__all__ = [
    "OPEN_LINK_NOTE_CHARS",
    "OPEN_LINK_STORE_CHARS",
    "ChatLinkError",
    "OpenedLink",
    "digest_link",
    "find_links",
    "link_note_from_dict",
    "open_chat_link",
]

#: Bounded excerpt of the fetched text fed to the brain per turn.
OPEN_LINK_NOTE_CHARS = 12_000

#: Bounded full text kept per open link (follow-up questions).
OPEN_LINK_STORE_CHARS = 50_000

#: Fetch bound: intake runs on the chat loop, so a slow page must fail
#: honestly and fast instead of stalling the loop. No retry — one
#: attempt at 10s; a flaky page is re-opened on the follow-up.
_LINK_FETCH_TIMEOUT_S = 10.0

#: How many URLs in one message are even considered (the first is
#: opened; the rest are only logged, like documents). Registered cap
#: (slice 27); 0 = consider every URL in the message.
_MAX_LINKS_PER_MESSAGE = register_cap(
    "NM_AGENTS_PARTNER_CHAT_LINKS_MAX_PER_MESSAGE",
    5,
    area="agents",
    what="most URLs considered in one partner message (0 = unlimited)",
)

#: Trailing punctuation that is sentence punctuation, not part of a URL.
_TRAILING_PUNCT = ".,;:!?)]}\"'`"

_LINK_RE = re.compile(r"https?://[^\s<>\"]+")

#: A link to one of these is a document, not a page — the document
#: reader owns those; the link reader says so instead of fetching
#: binary bytes through the DOM parser.
_DOCUMENT_EXTENSIONS = frozenset({
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".csv", ".pptx",
    ".odt", ".ods", ".rtf", ".epub",
})


class ChatLinkError(Exception):
    """An honest, user-facing reason a chat link could not be opened."""


@dataclass
class OpenedLink:
    """A fetched chat link, kept open in its chat for follow-ups."""

    url: str = ""
    final_url: str = ""
    title: str = ""
    text: str = ""
    digest: str = ""

    def to_note_dict(self) -> dict[str, Any]:
        """The plain-dict shape the brain's link note reads."""
        return {
            "url": self.url,
            "final_url": self.final_url,
            "title": self.title,
            "text": self.text[:OPEN_LINK_STORE_CHARS],
            "digest": self.digest,
        }

    @classmethod
    def from_note_dict(cls, data: dict[str, Any]) -> OpenedLink:
        return cls(
            url=str(data.get("url") or ""),
            final_url=str(data.get("final_url") or ""),
            title=str(data.get("title") or ""),
            text=str(data.get("text") or ""),
            digest=str(data.get("digest") or ""),
        )


def find_links(text: str) -> list[str]:
    """http(s) URLs in message text, in order, deduped."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in _LINK_RE.findall(str(text or "")):
        url = raw.rstrip(_TRAILING_PUNCT)
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(url)
        if _MAX_LINKS_PER_MESSAGE and len(out) >= _MAX_LINKS_PER_MESSAGE:
            break
    return out


def _is_document_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(path.endswith(ext) for ext in _DOCUMENT_EXTENSIONS)


def _readable_paragraphs(text: str, *, limit: int = 5) -> list[str]:
    """First substantial lines of the fetched text, in order."""
    out: list[str] = []
    for line in str(text or "").splitlines():
        stripped = " ".join(line.split()).strip()
        if len(stripped) < 40:
            continue
        if stripped in out:
            continue
        out.append(stripped)
        if len(out) >= limit:
            break
    return out


def digest_link(url: str, title: str, text: str) -> str:
    """Deterministic digest: what the page is, what it says.

    Title + host + the first readable paragraphs, capped — never a
    raw dump. The brain reworks this into her own words when a model
    is up; the no-model reply serves it as the solid part.
    """
    host = urlparse(url).netloc or url
    head = (title or "").strip() or host
    lines = [f"{head} ({host})."]
    paras = _readable_paragraphs(text)
    if paras:
        body = " ".join(paras)
        lines.append("It says: " + body[:1200])
    elif text.strip():
        first = " ".join(text.split())[:400]
        lines.append(f"It begins: {first}")
    return "\n".join(lines)


def link_note_from_dict(data: dict[str, Any]) -> str:
    """The brain note for an opened link (dict shape).

    Digest + a bounded excerpt of the fetched text, with the standing
    instruction: answer from this, in her own words, never dump it raw.
    """
    opened = OpenedLink.from_note_dict(data)
    url = opened.final_url or opened.url or "that link"
    header = f'link "{url}"'
    if opened.title:
        header += f' ("{opened.title}")'
    excerpt = opened.text[:OPEN_LINK_NOTE_CHARS].strip()
    parts = [header + ":", opened.digest]
    if excerpt:
        parts.append(
            "Page text excerpt — answer from this, in your own words, "
            "never dump it raw:")
        parts.append(excerpt)
    return "\n".join(parts)


def open_chat_link(*, url: str) -> OpenedLink:
    """Fetch an already-pasted chat link.

    Bounded (10s, one attempt) through the real HTTP path — never a
    rendered browser, never a second reader. A link to a document
    file is refused honestly (send the file; the document reader
    owns those). A page with no readable text fails honestly instead
    of faking a summary.
    """
    display = (url or "").strip()
    if not display:
        raise ChatLinkError("there is no link to open.")
    if _is_document_url(display):
        raise ChatLinkError(
            f"{display} looks like a document file — send the file "
            f"itself and I'll open it with the document reader "
            f"instead of fetching it as a page.")
    try:
        from ...tools.browser import BrowserSession
    except Exception as exc:  # noqa: BLE001 - browser tool missing
        raise ChatLinkError(
            f"I couldn't open {display} — the browser tool isn't "
            f"available here ({exc}).") from exc
    try:
        session = BrowserSession(origin="owner",
                                 timeout=_LINK_FETCH_TIMEOUT_S, retries=0)
        opened = session.open(display)
    except Exception as exc:  # noqa: BLE001 - ToolError and friends
        raise ChatLinkError(
            f"I couldn't open {display} ({exc}).") from exc
    if not opened.get("ok", False):
        raise ChatLinkError(
            f"{display} answered with status "
            f"{opened.get('status') or 'unknown'} — the page didn't load.")
    try:
        fetched = session.text(max_chars=OPEN_LINK_STORE_CHARS)
    except Exception as exc:  # noqa: BLE001 - no page loaded
        raise ChatLinkError(
            f"I couldn't read {display} ({exc}).") from exc
    text = str(fetched.get("text") or "")
    if not text.strip():
        raise ChatLinkError(
            f"{display} loaded but there is no readable text on it.")
    if "\x00" in text:
        raise ChatLinkError(
            f"{display} didn't come back as a readable page.")
    title = str(opened.get("title") or "").strip()
    final_url = str(opened.get("url") or display)
    return OpenedLink(
        url=display,
        final_url=final_url,
        title=title,
        text=text[:OPEN_LINK_STORE_CHARS],
        digest=digest_link(final_url, title, text),
    )


# Re-exported for the brain's link-note branch (kept local to avoid a
# circular import from brain.py at module level).
def link_media_note(data: dict[str, Any]) -> str:
    return link_note_from_dict(data)
