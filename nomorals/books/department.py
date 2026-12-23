"""The books department: a complete corporation, one system.

Specialists: forge (``forge.py`` — create/plan/write/build/send),
model (``model.py``), novel engine + fiction/serial/branches,
reader + reading engine + reader continuity, library + union
catalog, sources/descriptors/cache sync, bible/coherence/
continuity/continuation, craft/critique/voice/voiceprint/
humane/ai-tells/mechanical/prose/styles, outline/write/publish,
collab/jobs/limits/failures, literary house, the brain-tool
surface (``tools.py``) and the standalone status
(``standalone.py`` — one honest report every surface renders).

This module is the department around them: specialist registry
covering every module, true-label learning through
``nomorals.core.department_learning`` (wired into
:func:`~nomorals.books.standalone.books_status` and the
department surfaces — success, failure and denied access-paths
recorded as what they are), health/QA/speed surfaces, and a
standalone proof
(``python -m nomorals.books.department health|qa|speed|demo|learning``)
that is hermetic: status truth, model round-trip, caps honesty —
no network, no credentials, no library writes.  Truly free:
nothing here filters what the owner may write or read; caps are
0 = unlimited unless the owner pins ``NM_BOOKS_*``.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_books_outcome", "learning_stats", "metrics", "doctor",
    "department_status", "health", "qa_self_check", "speed_proof",
    "demo", "run_books_department", "main",
]

DEPARTMENT = "books"
SCHEMA = "books-department/1"
MODULES = (
    "__init__", "ai_tells", "bible", "branches", "cache_sync",
    "coherence", "collab", "continuation", "continuity", "craft",
    "critique_engine", "descriptors", "failures", "fiction",
    "forge", "humane", "jobs", "library", "limits",
    "literary_house", "manifest", "mechanical", "model",
    "novel_engine", "outline", "prose", "publish", "publish_ext",
    "reader", "reader_continuity", "reading_engine",
    "rewrite_proof", "serial", "sources", "standalone", "styles",
    "tools", "union_catalog", "voice", "voiceprint", "write",
    "department",
)
CAPABILITIES = (
    "forge", "model", "novel_engine", "fiction", "serial",
    "branches", "reader", "reading_engine", "library", "sources",
    "bible", "continuity", "continuation", "coherence", "craft",
    "critique", "voice", "outline", "write", "publish", "collab",
    "jobs", "limits", "failures", "standalone_status",
    "tool_surface", "learning", "health_qa", "speed_proof",
)


def _spec(name: str, unit: str, caps: tuple[str, ...],
          entrypoint: str, description: str) -> dict[str, Any]:
    return {"name": name, "unit": unit, "capabilities": caps,
            "entrypoint": entrypoint, "description": description}


SPECIALISTS = (
    _spec("forge", "forge", ("forge",),
          "nomorals.books.forge.BookForge",
          "Create/plan/write/build/send real books."),
    _spec("model", "model", ("model",),
          "nomorals.books.model.Book",
          "Book/Chapter durable model + slugify/word count."),
    _spec("novel-engine", "novel_engine", ("novel_engine",),
          "nomorals.books.novel_engine.MODES",
          "Six novel modes + cadence."),
    _spec("fiction", "fiction", ("fiction",),
          "nomorals.books.fiction",
          "Genre engines with real mechanics."),
    _spec("serial", "serial", ("serial",),
          "nomorals.books.serial", "Never-ending serial mode."),
    _spec("branches", "branches", ("branches",),
          "nomorals.books.branches", "Story branching."),
    _spec("reader", "reader", ("reader",),
          "nomorals.books.reader.StoryReader",
          "Follow stories, progress, chapter cache."),
    _spec("reading-engine", "reading_engine", ("reading_engine",),
          "nomorals.books.reading_engine", "Reading pipeline."),
    _spec("reader-continuity", "reader_continuity", ("continuity",),
          "nomorals.books.reader_continuity",
          "Reader-side continuity tracking."),
    _spec("library", "library", ("library",),
          "nomorals.books.library.Library", "Personal library."),
    _spec("union-catalog", "union_catalog", ("library",),
          "nomorals.books.union_catalog", "Union catalog view."),
    _spec("sources", "sources", ("sources",),
          "nomorals.books.sources",
          "Webnovel source adapters, verified pools."),
    _spec("descriptors", "descriptors", ("sources",),
          "nomorals.books.descriptors.list_sources",
          "Descriptor-backed sources (gutenberg & friends)."),
    _spec("cache-sync", "cache_sync", ("sources",),
          "nomorals.books.cache_sync", "Chapter cache sync."),
    _spec("bible", "bible", ("bible",),
          "nomorals.books.bible",
          "Story bibles: cast, threads, world rules, voice."),
    _spec("coherence", "coherence", ("coherence",),
          "nomorals.books.coherence", "Coherence checking."),
    _spec("continuity", "continuity", ("continuity",),
          "nomorals.books.continuity", "Continuity tracking."),
    _spec("continuation", "continuation", ("continuation",),
          "nomorals.books.continuation",
          "Continue a read story in its own voice."),
    _spec("craft", "craft", ("craft",),
          "nomorals.books.craft", "Writing craft mechanics."),
    _spec("critique", "critique_engine", ("critique",),
          "nomorals.books.critique_engine", "Critique engine."),
    _spec("voice", "voice", ("voice",),
          "nomorals.books.voice", "Voice modelling."),
    _spec("voiceprint", "voiceprint", ("voice",),
          "nomorals.books.voiceprint", "Voice fingerprinting."),
    _spec("humane", "humane", ("craft",),
          "nomorals.books.humane", "Humane prose pass."),
    _spec("ai-tells", "ai_tells", ("critique",),
          "nomorals.books.ai_tells", "AI-tell detection."),
    _spec("mechanical", "mechanical", ("craft",),
          "nomorals.books.mechanical", "Mechanical prose checks."),
    _spec("prose", "prose", ("craft",),
          "nomorals.books.prose", "Prose composition."),
    _spec("styles", "styles", ("craft",),
          "nomorals.books.styles", "Style profiles."),
    _spec("outline", "outline", ("outline",),
          "nomorals.books.outline", "Outlining."),
    _spec("write", "write", ("write",),
          "nomorals.books.write", "Chapter writing pipeline."),
    _spec("publish", "publish", ("publish",),
          "nomorals.books.publish", "Manuscript/PDF publishing."),
    _spec("publish-ext", "publish_ext", ("publish",),
          "nomorals.books.publish_ext", "Extended publishing."),
    _spec("rewrite-proof", "rewrite_proof", ("critique",),
          "nomorals.books.rewrite_proof", "Rewrite proofing."),
    _spec("collab", "collab", ("collab",),
          "nomorals.books.collab", "Collaborative writing."),
    _spec("jobs", "jobs", ("jobs",),
          "nomorals.books.jobs", "Discovery/cadence jobs."),
    _spec("limits", "limits", ("limits",),
          "nomorals.books.limits.effective_caps",
          "NM_BOOKS_* caps, 0 = unlimited."),
    _spec("failures", "failures", ("failures",),
          "nomorals.books.failures", "Books failure ledger."),
    _spec("literary-house", "literary_house", ("forge",),
          "nomorals.books.literary_house", "Literary house organ."),
    _spec("manifest", "manifest", ("model",),
          "nomorals.books.manifest", "Book manifests."),
    _spec("standalone", "standalone", ("standalone_status",),
          "nomorals.books.standalone.books_status",
          "One honest status for every surface."),
    _spec("tools", "tools", ("tool_surface",),
          "nomorals.books.tools.register",
          "Brain-tool surface."),
    _spec("department", "department",
          ("learning", "health_qa", "speed_proof"),
          "nomorals.books.department.health",
          "Learning ledger, health/QA/speed proof."),
)

TOOL_SPEC = {
    "name": "books_department",
    "description": "Books department: health, metrics, learning, "
                   "QA, status, capabilities, demo, speed proof, "
                   "specialists, doctor. Complete corporation, "
                   "standalone-proven, learns success and failure.",
    "actions": ["health", "metrics", "learning", "qa", "status",
                "capabilities", "demo", "speed-proof",
                "specialists", "doctor"],
    "handler": "nomorals.books.department.run_books_department",
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "specialists": specialist_registry()}


def record_books_outcome(action: str, success: bool, *,
                         detail: str = "",
                         latency_ms: float | None = None,
                         status: str | None = None
                         ) -> dict[str, Any]:
    """True-label department learning, fail-open."""
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning is fail-open
        return {"recorded": False, "department": DEPARTMENT,
                "action": action}


def learning_stats() -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def qa_self_check() -> dict[str, Any]:
    """Hermetic proof: status truth, model helpers, caps honesty,
    novel modes, registry coverage.  No network, no writes."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    from .model import count_words, slugify
    from .standalone import books_status, render_books_status
    status = books_status(None)
    check("status ok + caps reported",
          bool(status.get("ok")) and bool(status.get("caps")),
          str(status.get("caps_source")))
    check("status counts honestly unprobed without context",
          status.get("library", {}).get("available") is False)
    check("novel modes present",
          len(status.get("novel_modes") or []) >= 4,
          str([m.get("id") for m in status.get("novel_modes") or []]))
    check("ingest formats + backend truth",
          ".epub" in (status.get("ingest", {}).get("formats") or [])
          and "docx_dependency_present" in status.get("ingest", {}))
    check("sources verified/unverified split reported",
          "verified" in status.get("sources", {})
          and "unverified" in status.get("sources", {}))
    text = render_books_status(status)
    check("status render has copyable commands",
          "`/book status`" in text)
    check("slugify + word count",
          slugify("My Great Book!") == "my-great-book"
          and count_words("one two  three") == 3)
    from . import limits
    check("caps slice_cap 0 = unlimited",
          list(limits.slice_cap([1, 2, 3], 0)) == [1, 2, 3]
          and list(limits.slice_cap([1, 2, 3], 2)) == [1, 2])
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered",
          {s["unit"] for s in SPECIALISTS} >= set(MODULES)
          - {"__init__"}, "")
    ok_all = all(c["ok"] for c in checks)
    record_books_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT,
            "checks": checks, "capability_matrix": matrix}


def speed_proof() -> dict[str, Any]:
    from .model import count_words
    text = " ".join(["word"] * 20000)
    started = time.perf_counter()
    words = count_words(text)
    elapsed = time.perf_counter() - started
    ok = words == 20000
    record_books_outcome("speed_proof", ok,
                         latency_ms=elapsed * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "words": words,
            "seconds": round(elapsed, 4)}


def demo() -> dict[str, Any]:
    from .standalone import books_status
    status = books_status(None)
    return {"ok": bool(status.get("ok")),
            "novel_modes": [m.get("id")
                            for m in status.get("novel_modes") or []],
            "caps_registered": len(status.get("caps_registered")
                                   or []),
            "ingest_formats": status.get("ingest", {}).get("formats")}


def metrics() -> dict[str, Any]:
    """Department metrics: coverage counts + learning ledger."""
    matrix = capability_matrix()
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "modules": len(MODULES),
            "specialists": len(SPECIALISTS),
            "capabilities": len(CAPABILITIES),
            "uncovered_capabilities": matrix["uncovered"],
            "learning": learning_stats()}


def doctor() -> dict[str, Any]:
    """Doctor: health + QA + metrics in one honest report."""
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "health": {"ok": qa["ok"],
                       "checks_failed": [c["name"]
                                         for c in qa["checks"]
                                         if not c["ok"]]},
            "qa": qa, "metrics": metrics()}


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats()}


def run_books_department(action: str = "health",
                         args: str = "") -> dict[str, Any]:
    """Dispatch one department action for the books_department tool.

    Full surface (wave-13; previously TOOL_SPEC existed with no
    registered tool and no dispatch): health, metrics, learning,
    qa, status, capabilities, demo, speed-proof, specialists,
    doctor. Every dispatch records its true outcome; an unknown
    action raises ValueError naming the real actions.
    """
    act = (action or "health").strip().lower().replace("_", "-")
    started = time.perf_counter()
    handlers = {
        "health": health, "metrics": metrics,
        "learning": learning_stats, "qa": qa_self_check,
        "status": department_status,
        "department-status": department_status,
        "capabilities": capability_matrix, "demo": demo,
        "speed-proof": speed_proof, "speed": speed_proof,
        "specialists": lambda: {
            "specialists": specialist_registry()},
        "doctor": doctor,
    }
    if act not in handlers:
        record_books_outcome(
            act or "unknown", False,
            detail="unknown department action", status="errored")
        raise ValueError(
            f"unknown books department action {action!r} — "
            + " | ".join(TOOL_SPEC["actions"]))
    try:
        payload = handlers[act]()
    except Exception as exc:  # noqa: BLE001 - failure teaches too
        record_books_outcome(
            act, False,
            detail=f"{type(exc).__name__}: {exc}"[:200],
            status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    ok = payload.get("ok", True) if isinstance(payload, dict) \
        else True
    record_books_outcome(
        act, bool(ok),
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok else "errored")
    return {"ok": bool(ok), "action": act, "result": payload,
            "reply": json.dumps(payload, indent=2, default=str)}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "speed-proof": speed_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status, "metrics": metrics,
             "doctor": doctor,
             "specialists": lambda: {
                 "specialists": specialist_registry()},
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.books.department "
              "[health|metrics|learning|qa|status|capabilities|"
              "demo|speed-proof|specialists|doctor]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
