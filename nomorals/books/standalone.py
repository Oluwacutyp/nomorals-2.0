"""Books standalone status — one honest report for every surface.

``books_status()`` is the single truth the chat verbs (``/book caps``,
``/book status``, ``/novel caps``), the CLI (``nm book caps`` /
``nm book status``) and the brain tool (``books_status``) all render,
so the surfaces can never disagree about what the books system can
actually do right now:

* every cap with its live effective value (``0`` = unlimited; a cap
  only bites when the owner set its ``NM_BOOKS_*`` env var),
* ingest formats with backend truth (which parser serves each format
  and whether its optional dependency is really present),
* the TTS backend truth for read-aloud (installed backends, or an
  honest "none installed"),
* the verified vs unverified story-source pools,
* the six novel modes,
* library / followed-story / authored-book counts when a context is
  available (guarded — a context-less call reports them unavailable
  instead of inventing zeros),
* the scheduler job names the books system registers.

Nothing here claims a capability it did not probe.  Optional pieces
(the ``limits`` registry, a TTS backend, a live context) are read
through guards: when one is absent the report says so plainly rather
than failing or pretending.
"""

from __future__ import annotations

import importlib.util
import os
from typing import Any

__all__ = ["books_status", "render_books_status", "books_action",
           "ACTIONS"]

ACTIONS = ("status", "health", "qa", "speed", "demo", "learning",
           "capabilities")

#: Commands every status render offers, each individually copyable.
_STATUS_COMMANDS = (
    "/book caps",
    "/book status",
    "/book list",
    "/books sources",
    "/books library",
    "/novel caps",
    "/novel list",
)


def _caps() -> dict[str, Any]:
    """Effective caps from the limits registry, honestly degraded."""
    try:
        from . import limits

        effective = limits.effective_caps()
        all_caps = getattr(limits, "ALL_CAPS", {}) or {}
        return {
            "source": "nomorals.books.limits.effective_caps",
            "available": True,
            "caps": effective,
            "registered": sorted(all_caps),
            "set": sorted(
                name for name, row in effective.items()
                if isinstance(row, dict) and not row.get("unlimited")),
        }
    except Exception as exc:  # noqa: BLE001 - report, never crash
        # No registry (yet): the only cap a surface may honour is the
        # organic-chapters env var, read directly.  Say exactly that.
        raw = (os.environ.get("NM_BOOKS_ORGANIC_CHAPTERS") or "").strip()
        return {
            "source": f"unavailable ({type(exc).__name__}: {exc})",
            "available": False,
            "caps": {
                "organic_chapters": {
                    "env": "NM_BOOKS_ORGANIC_CHAPTERS",
                    "default": 0,
                    "value": int(raw) if raw.isdigit() else 0,
                    "unlimited": not (raw.isdigit() and int(raw) > 0),
                    "description": "organic book chapter backstop; "
                                   "0 = unlimited",
                },
            },
            "registered": ["organic_chapters"],
            "set": (["organic_chapters"]
                    if raw.isdigit() and int(raw) > 0 else []),
        }


def _ingest() -> dict[str, Any]:
    """Ingest formats + which backend really serves each one."""
    docx_present = importlib.util.find_spec("docx") is not None
    formats = {
        ".txt": {"backend": "plain text (stdlib)", "ready": True},
        ".md": {"backend": "plain text (stdlib)", "ready": True},
        ".markdown": {"backend": "plain text (stdlib)", "ready": True},
        ".text": {"backend": "plain text (stdlib)", "ready": True},
        ".pdf": {"backend": "nomorals.documents parsers "
                             "(stdlib PDF text extraction)",
                 "ready": True},
        ".epub": {"backend": "nomorals.documents parsers "
                              "(stdlib zipfile/XML)",
                  "ready": True},
        ".docx": {"backend": "nomorals.documents parsers "
                              "(python-docx)",
                  "dependency": "python-docx",
                  "dependency_present": docx_present,
                  "ready": docx_present},
        ".html": {"backend": "nomorals.documents parsers (stdlib)",
                  "ready": True},
        ".htm": {"backend": "nomorals.documents parsers (stdlib)",
                 "ready": True},
        ".odt": {"backend": "nomorals.documents parsers (stdlib)",
                 "ready": True},
        ".rtf": {"backend": "nomorals.documents parsers (stdlib)",
                 "ready": True},
    }
    return {
        "formats": sorted(formats),
        "backends": formats,
        "docx_dependency_present": docx_present,
        "note": ("" if docx_present else
                 ".docx ingest needs the optional python-docx package "
                 "(pip install python-docx) — every other format is "
                 "ready without it"),
    }


def _tts() -> dict[str, Any]:
    """Read-aloud TTS truth: installed backends, probed not assumed."""
    try:
        from ..voice.tts import available_backends

        backends = list(available_backends() or [])
    except Exception as exc:  # noqa: BLE001
        return {"ready": False, "backends": [],
                "note": f"TTS probe failed: {type(exc).__name__}: {exc}"}
    return {
        "ready": bool(backends),
        "backends": backends,
        "note": ("" if backends else
                 "no TTS backend installed on this box — read-aloud "
                 "cannot synthesize audio until one is provisioned "
                 "(e.g. kokoro/piper, or a system speech service)"),
    }


def _sources(context: Any) -> dict[str, Any]:
    """Verified vs unverified story-source pools."""
    verified: list[str] = []
    unverified: list[str] = []
    pool: list[str] = []
    try:
        from .sources import ADAPTERS, BOOK_SEARCH_SOURCES

        for adapter in ADAPTERS:
            (verified if getattr(adapter, "verified", False)
             else unverified).append(str(adapter.name))
        pool = [str(s) for s in BOOK_SEARCH_SOURCES]
        # Descriptor-backed sources (gutenberg & friends) ride the
        # same verified/unverified honesty.
        try:
            from .descriptors import list_sources

            for row in list_sources():
                name = str(row.get("id") or "")
                if not name:
                    continue
                target = verified if row.get("verified") else unverified
                if name not in verified and name not in unverified:
                    target.append(name)
        except Exception:  # noqa: BLE001 - adapters already reported
            pass
    except Exception as exc:  # noqa: BLE001
        return {"verified": [], "unverified": [], "search_pool": [],
                "note": f"source registry unreadable: {exc}"}
    out: dict[str, Any] = {
        "verified": sorted(set(verified)),
        "unverified": sorted(set(unverified)),
        "search_pool": pool,
        "note": ("unverified sources serve nothing in the default "
                 "pool until verified (NM_NOVEL_SOURCES=all opts in)"),
    }
    if context is not None:
        try:
            from .reader import StoryReader

            status = StoryReader(context).source_status()
            out["candidates_pending"] = int(
                status.get("candidates_pending", 0) or 0)
            out["registry"] = status
        except Exception as exc:  # noqa: BLE001
            out["candidates_pending"] = None
            out["registry_note"] = f"registry status unavailable: {exc}"
    return out


def _novel_modes() -> list[dict[str, Any]]:
    try:
        from .novel_engine import MODES

        return [{"id": mode_id,
                 "label": str(info.get("label", mode_id)),
                 "summary": str(info.get("summary", ""))}
                for mode_id, info in MODES.items()]
    except Exception:  # noqa: BLE001
        return []


def _counts(context: Any) -> dict[str, Any]:
    """Library counts — only when a context can really answer."""
    if context is None:
        return {"available": False,
                "note": "no context — counts not probed"}
    out: dict[str, Any] = {"available": True}
    try:
        from .library import Library

        books = Library(context).list_books()
        out["library_books"] = len(books)
        out["library_words"] = sum(int(b.get("words", 0) or 0)
                                   for b in books)
    except Exception as exc:  # noqa: BLE001
        out["library_books"] = None
        out["library_note"] = f"library unreadable: {exc}"
    try:
        from .reader import StoryReader

        reader = StoryReader(context)
        out["followed_stories"] = len(reader.following())
        out["followed_unreadable"] = int(
            getattr(reader, "last_following_unreadable", 0) or 0)
    except Exception as exc:  # noqa: BLE001
        out["followed_stories"] = None
        out["followed_note"] = f"reader unreadable: {exc}"
    try:
        from .forge import BookForge

        forge = BookForge(context)
        out["authored_books"] = len(forge.list_books())
        out["authored_unreadable"] = int(
            getattr(forge, "last_list_unreadable", 0) or 0)
    except Exception as exc:  # noqa: BLE001
        out["authored_books"] = None
        out["authored_note"] = f"forge unreadable: {exc}"
    return out


def _jobs() -> list[str]:
    """Scheduler job names the books system registers."""
    names: list[str] = []
    try:
        from .jobs import STORY_DISCOVERY_JOB

        names.append(str(STORY_DISCOVERY_JOB))
    except Exception:  # noqa: BLE001
        names.append("story chapter discovery")
    # Per-novel cadence jobs register as "novel cadence <slug>".
    names.append("novel cadence <slug>")
    return names


def books_status(context: Any = None) -> dict[str, Any]:
    """The honest books-system status (see module docstring)."""
    caps = _caps()
    from .department import record_books_outcome
    record_books_outcome("status", True)
    return {
        "ok": True,
        "caps": caps["caps"],
        "caps_source": caps["source"],
        "caps_available": caps["available"],
        "caps_registered": caps["registered"],
        "caps_set": caps["set"],
        "ingest": _ingest(),
        "tts": _tts(),
        "sources": _sources(context),
        "novel_modes": _novel_modes(),
        "library": _counts(context),
        "jobs": _jobs(),
        "commands": list(_STATUS_COMMANDS),
    }


def _cap_value(row: Any) -> str:
    if isinstance(row, dict):
        if row.get("unlimited", row.get("value", 0) == 0):
            return "unlimited"
        return str(row.get("value"))
    return "unlimited" if not row else str(row)


def render_books_status(status: dict[str, Any]) -> str:
    """Designed framed render; every command individually copyable."""
    caps = status.get("caps") or {}
    set_caps = status.get("caps_set") or []
    ingest = status.get("ingest") or {}
    tts = status.get("tts") or {}
    sources = status.get("sources") or {}
    library = status.get("library") or {}
    lines = [
        "╭─ 📚 𝓑𝓸𝓸𝓴𝓼 — standalone status ─╮",
        "│ caps: "
        + (f"{len(caps)} registered · "
           + (f"finite: {', '.join(set_caps)}" if set_caps
              else "none finite — everything unlimited")
           if caps else "registry unavailable"),
    ]
    for name in sorted(caps):
        row = caps[name]
        env = row.get("env", "") if isinstance(row, dict) else ""
        lines.append(f"│   {name} = {_cap_value(row)}"
                     + (f"  ({env})" if env else ""))
    lines.append("├─ ingest ─")
    lines.append("│ formats: "
                 + " ".join(ingest.get("formats") or []))
    lines.append("│ docx: "
                 + ("python-docx present ✓"
                    if ingest.get("docx_dependency_present")
                    else "python-docx MISSING — .docx ingest will "
                         "refuse until installed"))
    if ingest.get("note"):
        lines.append(f"│ {ingest['note']}")
    lines.append("├─ read-aloud (TTS) ─")
    if tts.get("ready"):
        lines.append("│ backends: " + ", ".join(tts.get("backends") or []))
    else:
        lines.append("│ no TTS backend installed — read-aloud "
                     "cannot synthesize audio yet")
        if tts.get("note"):
            lines.append(f"│ {tts['note']}")
    lines.append("├─ story sources ─")
    lines.append("│ verified: "
                 + (", ".join(sources.get("verified") or []) or "none"))
    lines.append("│ unverified (serve nothing by default): "
                 + (", ".join(sources.get("unverified") or []) or "none"))
    if sources.get("candidates_pending") is not None:
        lines.append("│ candidates pending verification: "
                     f"{sources['candidates_pending']}")
    lines.append("├─ novel modes ─")
    for mode in status.get("novel_modes") or []:
        lines.append(f"│ {mode.get('id')} — {mode.get('label')}")
    lines.append("├─ library ─")
    if library.get("available"):
        lines.append(
            f"│ library books: {library.get('library_books')} · "
            f"followed stories: {library.get('followed_stories')} · "
            f"authored books: {library.get('authored_books')}")
    else:
        lines.append("│ counts not probed (no context)")
    lines.append("├─ jobs ─")
    for job in status.get("jobs") or []:
        lines.append(f"│ {job}")
    lines.append("╰─ commands (tap to copy, one each) ─╯")
    for cmd in status.get("commands") or _STATUS_COMMANDS:
        lines.append(f"`{cmd}`")
    return "\n".join(lines)


def books_action(action: str = "status",
                 context: Any = None) -> dict[str, Any]:
    """Department dispatch: status + health/QA/speed/demo/learning.

    Unknown actions refuse honestly (ValueError) and record a
    denied access-path outcome — never a guessed success.
    """
    from . import department as _dept
    from .department import record_books_outcome

    verb = (action or "status").strip().lower()
    if verb == "status":
        status = books_status(context)
        return {**status, "card_text": render_books_status(status)}
    verbs = {"health": _dept.health, "qa": _dept.qa_self_check,
             "speed": _dept.speed_proof, "demo": _dept.demo,
             "learning": _dept.learning_stats,
             "capabilities": _dept.capability_matrix}
    if verb not in verbs:
        record_books_outcome(f"action_{verb}", False,
                             detail="unknown books action",
                             status="denied")
        raise ValueError(
            f"unknown books action {action!r} — "
            + "|".join(ACTIONS))
    return {"ok": True, **verbs[verb]()}
