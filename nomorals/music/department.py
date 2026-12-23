"""Music department: a complete corporation, one system.

Specialists (every module in ``nomorals.music``, including
subpackages) are registered below with the capability each owns.
This module is the department around them: specialist registry,
capability matrix, honest backend/state report, true-label learning
through ``nomorals.core.department_learning`` (success, failure,
denied access-paths and stale work recorded as what they are —
wired into the department's real surfaces, see README), health /
QA / speed / parallel-lane proofs, and a standalone CLI
(``python -m nomorals.music.department
health|qa|speed|parallel|demo|learning|status|capabilities``)
that is hermetic: no network, no credentials, no downloads, no
real traffic.  Truly free: nothing here filters what the owner may
do; caps are owner-configurable and default unlimited, sizing
adapts to the machine while capability never designs down, and
the owner-interactive lane never waits behind background work.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_music_outcome", "learning_stats", "backend_status",
    "department_status", "health", "qa_self_check", "speed_proof",
    "parallel_proof", "demo", "run_music_department", "main",
]

DEPARTMENT = "music"
SCHEMA = "music-department/1"
MODULES = ('__init__', 'ambiguous', 'download', 'identify', 'learn', 'library', 'lyric_video', 'lyric_video.benchmark', 'lyric_video.common', 'lyric_video.config', 'lyric_video.html_canvas', 'lyric_video.hyperframes', 'lyric_video.lighting', 'lyric_video.lyrics', 'lyric_video.performer', 'lyric_video.pipeline', 'lyric_video.quality', 'lyric_video.remotion', 'lyric_video.rendering', 'lyric_video.shader', 'lyric_video.timing', 'lyric_video.typography', 'lyrics_write', 'maker', 'match', 'mylist', 'radio', 'search', 'settings', 'sources', 'tagging', 'themes', 'tools', 'track', 'variants', 'department')
CAPABILITIES = ('search', 'sources', 'download', 'match', 'tagging', 'library', 'variants', 'lyrics', 'maker', 'lyric_video', 'radio', 'identify', 'ambiguous', 'mylist', 'themes', 'settings', 'learn', 'tool_surface', 'learning', 'health_qa', 'speed_proof', 'parallel_lanes', 'backend_honesty')


def _spec(name: str, unit: str, caps: tuple[str, ...],
          entrypoint: str, description: str) -> dict[str, Any]:
    return {"name": name, "unit": unit, "capabilities": caps,
            "entrypoint": entrypoint, "description": description}


SPECIALISTS = (
    _spec('ambiguous', 'ambiguous', ('ambiguous',),
          'nomorals.music.ambiguous', 'Ambiguous titles — what to play when the user names a song but no artist.'),
    _spec('download', 'download', ('download',),
          'nomorals.music.download', 'Downloading — the spotDL-shaped download department.'),
    _spec('identify', 'identify', ('identify',),
          'nomorals.music.identify', 'Identify a song from a voice note or a hum.'),
    _spec('learn', 'learn', ('learn',),
          'nomorals.music.learn', 'Music plug-in for the universal learner (slice C).'),
    _spec('library', 'library', ('library',),
          'nomorals.music.library', 'The downloads registry — what the music system has fetched, where'),
    _spec('lyric-video', 'lyric_video', ('lyric_video',),
          'nomorals.music.lyric_video', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-benchmark', 'lyric_video.benchmark', ('lyric_video',),
          'nomorals.music.lyric_video.benchmark', 'Benchmark harness — HyperFrames vs Remotion (vs the incumbents).'),
    _spec('lyric-video-common', 'lyric_video.common', ('lyric_video',),
          'nomorals.music.lyric_video.common', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-config', 'lyric_video.config', ('lyric_video',),
          'nomorals.music.lyric_video.config', 'Renderer configuration for the lyric-video pipeline.'),
    _spec('lyric-video-html-canvas', 'lyric_video.html_canvas', ('lyric_video',),
          'nomorals.music.lyric_video.html_canvas', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-hyperframes', 'lyric_video.hyperframes', ('lyric_video',),
          'nomorals.music.lyric_video.hyperframes', 'HyperFrames backend — lyric video as an HTML composition.'),
    _spec('lyric-video-lighting', 'lyric_video.lighting', ('lyric_video',),
          'nomorals.music.lyric_video.lighting', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-lyrics', 'lyric_video.lyrics', ('lyric_video',),
          'nomorals.music.lyric_video.lyrics', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-performer', 'lyric_video.performer', ('lyric_video',),
          'nomorals.music.lyric_video.performer', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-pipeline', 'lyric_video.pipeline', ('lyric_video',),
          'nomorals.music.lyric_video.pipeline', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-quality', 'lyric_video.quality', ('lyric_video',),
          'nomorals.music.lyric_video.quality', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-remotion', 'lyric_video.remotion', ('lyric_video',),
          'nomorals.music.lyric_video.remotion', 'Remotion backend — lyric video as a React composition.'),
    _spec('lyric-video-rendering', 'lyric_video.rendering', ('lyric_video',),
          'nomorals.music.lyric_video.rendering', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-shader', 'lyric_video.shader', ('lyric_video',),
          'nomorals.music.lyric_video.shader', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-timing', 'lyric_video.timing', ('lyric_video',),
          'nomorals.music.lyric_video.timing', 'Lyric video — the production-team pipeline.'),
    _spec('lyric-video-typography', 'lyric_video.typography', ('lyric_video',),
          'nomorals.music.lyric_video.typography', 'Lyric video — the production-team pipeline.'),
    _spec('lyrics-write', 'lyrics_write', ('lyrics',),
          'nomorals.music.lyrics_write', "Writing lyrics — the lyrics department's second chair."),
    _spec('maker', 'maker', ('maker',),
          'nomorals.music.maker', 'Making music — the AI-assisted creation department.'),
    _spec('match', 'match', ('match',),
          'nomorals.music.match', 'YouTube match scoring — the spotDL heart of the downloader.'),
    _spec('mylist', 'mylist', ('mylist',),
          'nomorals.music.mylist', 'Personal lists — "this is my list".'),
    _spec('radio', 'radio', ('radio',),
          'nomorals.music.radio', 'Radio mode — play one song, and it keeps going.'),
    _spec('search', 'search', ('search',),
          'nomorals.music.search', 'Unified search — one query, every music source, one ranked list.'),
    _spec('settings', 'settings', ('settings',),
          'nomorals.music.settings', 'Music settings — where the music system keeps its files and how'),
    _spec('sources', 'sources', ('sources',),
          'nomorals.music.sources', 'External music sources wired into `UnifiedSearch <nomorals.music.search.UnifiedSearch>`.'),
    _spec('tagging', 'tagging', ('tagging',),
          'nomorals.music.tagging', 'Tagging + artwork — the spotDL finish on a downloaded file.'),
    _spec('themes', 'themes', ('themes',),
          'nomorals.music.themes', 'Party themes — what a theme means for the DJ.'),
    _spec('tools', 'tools', ('tool_surface',),
          'nomorals.music.tools', 'Tool registrations for the music system (music_search,'),
    _spec('track', 'track', ('search',),
          'nomorals.music.track', 'The canonical track model for the music system.'),
    _spec('variants', 'variants', ('variants',),
          'nomorals.music.variants', "Song variants — the production team's version department."),
    _spec("department", "department",
          ("learning", "health_qa", "speed_proof", "parallel_lanes",
           "backend_honesty"),
          "nomorals.music.department.health",
          "Learning ledger, health/QA/speed/parallel proof, "
          "honest backend report."),
)

TOOL_SPEC = {
    "name": "music_department",
    "description": "Music department: status, health, QA, speed, "
                   "parallel lanes, demo, learning, capabilities, "
                   "backends.",
    "actions": ["status", "health", "qa", "speed", "parallel",
                "demo", "learning", "capabilities", "backends"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    units = {s["unit"] for s in SPECIALISTS}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES
                          if c not in covered],
            "modules_uncovered": [m for m in MODULES
                                  if m not in units
                                  and m != "__init__"],
            "specialists": specialist_registry()}


def record_music_outcome(action: str, success: bool, *,
                         detail: str = "",
                         latency_ms: float | None = None,
                         status: str | None = None
                         ) -> dict[str, Any]:
    """True-label department learning, fail-open.

    ``status`` carries the honest label when it is not plain
    success/failure: ``errored`` (ran and failed), ``denied``
    (access-path blocked, department untested), ``stale``
    (abandoned/cancelled — silence is failure), ``permission``
    (allowed, no work yet — never success)."""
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



def backend_status() -> dict[str, Any]:
    """Honest source/backend census — wired vs configured vs gated,
    never invented verification.  No network probe is made."""
    import shutil

    from .settings import music_settings
    from .sources import source_status
    rows = source_status()
    settings = music_settings()
    tools = {name: bool(shutil.which(name))
             for name in ("ffmpeg", "ffprobe", "yt-dlp")}
    missing = [r["id"] for r in rows if not r["configured"]]
    missing += [n for n, present in tools.items() if not present]
    return {
        "ok": True,  # core (track/match/tag/settings) always works
        "core_ready": True,
        "sources": rows,
        "sources_wired": sum(1 for r in rows if r["wired"]),
        "sources_configured": sum(1 for r in rows
                                  if r["configured"]),
        "sources_unconfigured": [r["id"] for r in rows
                                 if not r["configured"]],
        "tools": tools,
        "suno_configured": bool(settings.suno_api_base
                                and settings.suno_api_key),
        "settings": settings.to_dict(),
        "download_lanes": settings.resolve_concurrency(),
        "missing": missing,
        "note": ("source rows are wiring/configuration truth, not "
                 "live verification; no network probe was made"),
    }


def _dept_checks(check: Any) -> None:
    import os

    from .match import best_match, rank_candidates
    from .settings import MusicSettings
    from .tagging import filename_for, sanitize_filename
    from .track import Track, parse_artist_title

    track = Track(title="Blue Suede Shoes", artist="Elvis Presley",
                  duration_s=119.0, source="spotify")
    check("track round-trip + key",
          Track.from_dict(track.to_dict()).key == track.key
          and track.has_duration)
    check("artist/title parse",
          parse_artist_title("Elvis Presley - Blue Suede Shoes")
          == ("Elvis Presley", "Blue Suede Shoes"))
    ranked = rank_candidates(track, [
        {"title": "Blue Suede Shoes", "uploader": "Elvis Presley",
         "duration": 119},
        {"title": "Unrelated Song", "uploader": "Someone",
         "duration": 300}])
    check("match ranks exact above unrelated",
          ranked[0].score > ranked[1].score
          and best_match(track, []) is None,
          f"{ranked[0].score:.2f} vs {ranked[1].score:.2f}")
    check("filename sanitized, no traversal",
          "/" not in sanitize_filename("../../etc/passwd")
          and filename_for(track).endswith(".mp3"))
    saved = {k: os.environ.get(k) for k in
             ("NM_MUSIC_MAX_TRACKS", "NM_MUSIC_MAX_CONCURRENT",
              "NM_MUSIC_MAX_LIBRARY_ENTRIES")}
    try:
        os.environ["NM_MUSIC_MAX_TRACKS"] = "0"
        os.environ["NM_MUSIC_MAX_CONCURRENT"] = "not-a-number"
        os.environ["NM_MUSIC_MAX_LIBRARY_ENTRIES"] = "-3"
        settings = MusicSettings.from_env()
        check("invalid/zero caps = unlimited, never crash",
              settings.max_tracks is None
              and settings.max_library_entries is None
              and settings.resolve_concurrency() >= 4,
              str(settings.to_dict()))
        os.environ["NM_MUSIC_MAX_CONCURRENT"] = "7"
        check("owner concurrency pin honoured exactly",
              MusicSettings.from_env().resolve_concurrency() == 7)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    from .sources import source_status
    rows = source_status()
    check("source census honest (wired/configured split)",
          bool(rows) and all("configured" in r for r in rows)
          and any(not r["wired"] for r in rows),
          f"{len(rows)} rows")


def _dept_workload(i: int) -> float:
    from .match import score_candidate
    from .track import Track
    track = Track(title=f"Song {i}", artist="Artist",
                  duration_s=180.0)
    total = 0.0
    for j in range(200):
        total += score_candidate(
            track, {"title": f"Song {i}", "uploader": "Artist",
                    "duration": 180 + (j % 5)}).score
    import hashlib
    blob = (f"music-{i}-{total}".encode()) * 4096
    for _ in range(60):
        blob = hashlib.sha256(blob).digest() * 4096
    return round(total, 6) + len(blob)


def demo() -> dict[str, Any]:
    from .match import rank_candidates
    from .track import Track
    track = Track(title="Blue Suede Shoes", artist="Elvis Presley",
                  duration_s=119.0)
    ranked = rank_candidates(track, [
        {"title": "Blue Suede Shoes (Official Audio)",
         "uploader": "Elvis Presley", "duration": 120}])
    backends = backend_status()
    return {"ok": bool(ranked and ranked[0].accepted),
            "best_score": round(ranked[0].score, 3) if ranked else 0,
            "sources_wired": backends["sources_wired"],
            "sources_configured": backends["sources_configured"],
            "download_lanes": backends["download_lanes"]}


def qa_self_check() -> dict[str, Any]:
    """Hermetic department proof.  No network, no credentials."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": str(detail)[:300]})

    try:
        _dept_checks(check)
    except Exception as exc:  # noqa: BLE001 - QA failure is data
        check("department checks completed", False,
              f"{type(exc).__name__}: {exc}")
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered", not matrix["modules_uncovered"],
          str(matrix["modules_uncovered"]))
    backends = backend_status()
    check("backend report honest (present/missing named)",
          isinstance(backends, dict) and "ok" in backends
          and "missing" in backends, str(backends.get("missing")))
    ok_all = all(c["ok"] for c in checks)
    record_music_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT,
            "checks": checks, "capability_matrix": matrix,
            "backends": backends}


def parallel_proof() -> dict[str, Any]:
    """Owner lane never waits behind background; per-key FIFO;
    failure isolation — on the one shared lane executor."""
    from ..core.lanes import (BACKGROUND, INTERACTIVE,
                              PriorityLaneExecutor)
    started = time.perf_counter()
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1, work_kind="io")
    try:
        slow = [executor.submit(time.sleep, 0.3,
                                priority=BACKGROUND)
                for _ in range(3)]
        t0 = time.perf_counter()
        owner = executor.submit(lambda: "owner",
                                priority=INTERACTIVE)
        owner_wait = time.perf_counter() - t0
        owner_result = owner.result(timeout=5)
        order: list[int] = []
        futs = [executor.submit(order.append, i, key="same-key")
                for i in range(20)]
        for fut in futs:
            fut.result(timeout=5)
        bad = executor.submit(
            lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        isolated = False
        try:
            bad.result(timeout=5)
        except RuntimeError:
            isolated = True
        for fut in slow:
            fut.result(timeout=5)
        ok = (owner_result == "owner" and owner_wait < 0.25
              and order == list(range(20)) and isolated)
    finally:
        executor.shutdown(wait=True)
    elapsed = time.perf_counter() - started
    record_music_outcome("parallel_proof", ok,
                         latency_ms=elapsed * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "owner_wait_s": round(owner_wait, 4),
            "per_key_fifo": order == list(range(20)),
            "failure_isolated": isolated,
            "seconds": round(elapsed, 4)}


def speed_proof() -> dict[str, Any]:
    """Department workload: serial vs parallel lanes, measured."""
    from ..core.lanes import PriorityLaneExecutor
    items = list(range(24))
    t0 = time.perf_counter()
    serial = [_dept_workload(i) for i in items]
    serial_s = time.perf_counter() - t0
    executor = PriorityLaneExecutor(workers=8, interactive_reserve=1, work_kind="cpu")
    try:
        t0 = time.perf_counter()
        futs = [executor.submit(_dept_workload, i) for i in items]
        parallel = [f.result(timeout=30) for f in futs]
        parallel_s = time.perf_counter() - t0
    finally:
        executor.shutdown(wait=True)
    ok = serial == parallel and len(serial) == len(items)
    record_music_outcome("speed_proof", ok,
                         latency_ms=parallel_s * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "items": len(items),
            "serial_s": round(serial_s, 4),
            "parallel_s": round(parallel_s, 4),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s > 0 else None}


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "backends": backend_status(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]],
            "backends_missing": qa["backends"].get("missing")}


def run_music_department(action: str = "health") -> dict[str, Any]:
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "parallel": parallel_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix,
             "backends": backend_status}
    fn = verbs.get((action or "health").strip().lower())
    if fn is None:
        return {"ok": False, "department": DEPARTMENT,
                "error": f"unknown action {action!r}",
                "actions": sorted(verbs)}
    return fn()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    data = run_music_department(verb)
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
