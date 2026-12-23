"""Command-line interface: ``nm`` / ``python -m nomorals``.

Wave H3: the implementation moved to :mod:`nomorals.cmdline`. This
module is a compatibility façade — every name below is re-exported
from the new package, so ``from nomorals.cli import X`` keeps working
and returns the identical object.  Re-exports resolve lazily
(PEP 562): importing this façade (the ``nm`` boot path) imports nothing
at all (wave 5); the chosen command's parser builder and handler
import on first dispatch.

Wave 13 entry contract: first-touch loads are thread-safe
(double-checked under a lock — parallel command lanes racing the
façade get one identical object, never two half-built ones),
failures are named, counted, and *not* cached (fix and retry),
and :func:`surface` / :func:`lazy_load_stats` expose the measured
boot evidence.  Importing the façade still imports nothing.

Wave 14 completes the entry corporation: the lock is re-entrant
(a cmdline submodule touching the façade during its own import
cannot deadlock dispatch), :func:`preload` fans first-touch
loads over parallel lanes for eager boot, :func:`metrics` /
:func:`health` / :func:`qa_self_check` give doctor/QA/standalone
proof without importing cmdline, and every first-touch outcome
records into department learning under ``cli-entry`` with true
labels (success vs errored; ``NM_CLI_ENTRY_LEARNING=0`` is the
owner's off switch).  Docs: ``docs/ROOT_ENTRY.md``.
"""

from __future__ import annotations

import os as _os
import threading as _threading
import time as _time
from typing import Any

DEPARTMENT = "cli-entry"
SCHEMA = "nomorals.cli-entry/v2"


_LAZY = frozenset(['main', 'CLI_ALIASES', '_BuildersBuildBackend', '_VIDEO_EXTS', '_attach_cli_session', '_canonical_command', '_cli_command_help', '_cli_overview', '_cli_subparsers', '_cmd_apps', '_cmd_arena', '_cmd_ask', '_cmd_autonomy', '_cmd_backup', '_cmd_benchmark', '_cmd_bet', '_cmd_book', '_cmd_braineval', '_cmd_briefing', '_cmd_captcha', '_cmd_cards', '_cmd_cipher', '_cmd_code', '_cmd_code_review', '_cmd_code_run', '_cmd_code_test', '_cmd_commands', '_cmd_connectors', '_cmd_cookies', '_cmd_crack', '_cmd_data', '_cmd_decode', '_cmd_deliver', '_cmd_doctor', '_cmd_exec', '_cmd_finance', '_cmd_fonts', '_cmd_goal', '_cmd_help', '_cmd_hub', '_cmd_idea', '_cmd_immune', '_cmd_improve', '_cmd_inbox', '_cmd_kg', '_cmd_learn', '_cmd_legal', '_cmd_media', '_cmd_media_convert', '_cmd_media_edit', '_cmd_media_jobs', '_cmd_media_probe', '_cmd_media_wait', '_cmd_memory', '_cmd_memory_action', '_cmd_mind', '_cmd_mission', '_cmd_missions', '_cmd_models', '_cmd_models_doctor', '_cmd_money', '_cmd_monitor', '_cmd_music', '_cmd_native', '_cmd_osint', '_cmd_owner', '_cmd_partner_ask', '_cmd_power', '_cmd_project', '_cmd_proxy', '_cmd_queue', '_cmd_reason', '_cmd_research_loop', '_cmd_room', '_cmd_run', '_cmd_sent', '_cmd_serve', '_cmd_setup', '_cmd_simulate', '_cmd_skill', '_cmd_skill_pkg', '_cmd_status', '_cmd_stream', '_cmd_structure', '_cmd_studio', '_cmd_swarm', '_cmd_timeline', '_cmd_tools', '_cmd_trade', '_cmd_train', '_cmd_trial', '_cmd_tui', '_cmd_vision', '_cmd_voice', '_cmd_voice_call', '_cmd_voice_catalogue_list', '_cmd_voice_clone', '_cmd_voice_consent', '_cmd_voice_current', '_cmd_voice_decrypt', '_cmd_voice_describe', '_cmd_voice_fetch', '_cmd_voice_listen', '_cmd_voice_purge', '_cmd_voice_rm', '_cmd_voice_say', '_cmd_voice_stats', '_cmd_voice_transcribe', '_cmd_voice_transcript', '_cmd_voice_use', '_cmd_watch', '_cmd_weather', '_cmd_workspace', '_cmd_zip', '_configure_log_file', '_confirm', '_critic_verdict', '_critique_from_json', '_dispatch', '_dispatch_tui_command', '_emit', '_env_update_home', '_inbox_obj', '_is_video_file', '_media_call', '_media_tools', '_parser', '_print_vision_result', '_render_config', '_render_result', '_render_timeline_row', '_reply_path_report', '_room_obj', '_set_daily_call_cap', '_status_section', '_vision_source', '_vision_tool_call', '_vision_tools', '_voice_data_dir', '_voice_read_key_file', '_voice_stt_from_tools', '_voice_think_runtime', '_work_from_json'])

__all__ = ['CLI_ALIASES', '_parser', '_emit', 'main', '_attach_cli_session', '_canonical_command', '_configure_log_file', '_dispatch', '_render_config', '_cmd_run', '_cmd_ask', '_cmd_autonomy', '_set_daily_call_cap', '_cmd_backup', '_BuildersBuildBackend', '_cmd_benchmark', '_cmd_bet', '_cmd_book', '_cmd_braineval', '_cmd_briefing', '_cmd_captcha', '_cmd_fonts', '_cmd_cards', '_cmd_code', '_cmd_code_run', '_critic_verdict', '_cmd_code_review', '_cmd_code_test', '_cmd_data', '_cmd_doctor', '_env_update_home', '_cmd_models', '_cmd_models_doctor', '_cmd_setup', '_cmd_exec', '_cmd_apps', '_cmd_finance', '_cmd_arena', '_cmd_trial', '_cmd_skill', '_cmd_skill_pkg', '_cmd_simulate', '_cmd_goal', '_cmd_idea', '_cmd_hub', '_inbox_obj', '_cmd_improve', '_cmd_inbox', '_cmd_learn', '_cmd_legal', '_cmd_immune', '_VIDEO_EXTS', '_media_tools', '_media_call', '_cmd_media', '_cmd_studio', '_is_video_file', '_cmd_media_edit', '_cmd_media_wait', '_cmd_media_probe', '_cmd_media_jobs', '_cmd_media_convert', '_cmd_memory', '_cmd_memory_action', '_reply_path_report', '_cmd_commands', '_cmd_deliver', '_cmd_zip', '_cmd_connectors', '_cli_subparsers', '_cli_command_help', '_cli_overview', '_cmd_help', '_cmd_mind', '_cmd_mission', '_cmd_missions', '_render_result', '_cmd_money', '_cmd_music', '_cmd_native', '_cmd_owner', '_cmd_reason', '_cmd_workspace', '_cmd_partner_ask', '_cmd_power', '_cmd_proxy', '_cmd_project', '_cmd_queue', '_cmd_sent', '_cmd_research_loop', '_cmd_kg', '_cmd_cookies', '_cmd_structure', '_room_obj', '_cmd_room', '_cmd_crack', '_cmd_decode', '_cmd_osint', '_cmd_cipher', '_cmd_monitor', '_cmd_watch', '_cmd_serve', '_status_section', '_cmd_status', '_cmd_stream', '_cmd_swarm', '_work_from_json', '_critique_from_json', '_render_timeline_row', '_cmd_timeline', '_cmd_tools', '_cmd_trade', '_cmd_train', '_cmd_tui', '_dispatch_tui_command', '_vision_tools', '_vision_tool_call', '_vision_source', '_confirm', '_print_vision_result', '_cmd_vision', '_voice_data_dir', '_voice_read_key_file', '_voice_stt_from_tools', '_voice_think_runtime', '_cmd_voice', '_cmd_voice_call', '_cmd_voice_say', '_cmd_voice_fetch', '_cmd_voice_clone', '_cmd_voice_catalogue_list', '_cmd_voice_use', '_cmd_voice_current', '_cmd_voice_rm', '_cmd_voice_describe', '_cmd_voice_transcript', '_cmd_voice_listen', '_cmd_voice_transcribe', '_cmd_voice_stats', '_cmd_voice_consent', '_cmd_voice_purge', '_cmd_voice_decrypt', '_cmd_weather']


_LOCK = _threading.RLock()
_STATS: dict[str, dict[str, Any]] = {}
_METRICS: dict[str, Any] = {
    "lazy_loads": 0, "lazy_failures": 0, "preloads": 0,
    "preload_failures": 0, "qa_runs": 0, "qa_failures": 0,
    "last_load_ms": None, "last_qa_ok": None,
}


def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: float | None = None,
                    status: str | None = None) -> dict[str, Any]:
    """Record one cli-entry outcome; learning never breaks dispatch.

    The shared contract imports lazily here — first touch already
    pays for cmdline, and importing this façade stays weightless.
    """
    if _os.environ.get("NM_CLI_ENTRY_LEARNING", "").strip() == "0":
        return {"recorded": False, "error": "learning disabled by env"}
    try:
        from .core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"recorded": False, "error": str(exc)}


def __getattr__(name: str) -> Any:
    """PEP 562 lazy façade: one load, identical object, retryable."""
    if name not in _LAZY:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}")
    failure: ImportError | None = None
    elapsed_ms = 0.0
    with _LOCK:
        if name in globals():  # a racing lane already loaded it
            return globals()[name]
        started = _time.perf_counter()
        try:
            from . import cmdline

            obj = getattr(cmdline, name)
        except Exception as exc:
            elapsed_ms = (_time.perf_counter() - started) * 1000.0
            entry = _STATS.setdefault(
                name, {"loads": 0, "failures": 0, "last_ms": None,
                       "last_error": ""})
            entry["failures"] += 1
            entry["last_error"] = f"{type(exc).__name__}: {exc}"
            entry["last_ms"] = round(elapsed_ms, 3)
            _METRICS["lazy_failures"] += 1
            _METRICS["last_load_ms"] = round(elapsed_ms, 3)
            # Not cached: next access retries cleanly.
            failure = ImportError(
                f"nomorals.cli.{name}: lazy load from "
                f"nomorals.cmdline failed: {exc}")
            failure.__cause__ = exc
        else:
            elapsed_ms = (_time.perf_counter() - started) * 1000.0
            globals()[name] = obj
            entry = _STATS.setdefault(
                name, {"loads": 0, "failures": 0, "last_ms": None,
                       "last_error": ""})
            entry["loads"] += 1
            entry["last_ms"] = round(elapsed_ms, 3)
            _METRICS["lazy_loads"] += 1
            _METRICS["last_load_ms"] = round(elapsed_ms, 3)
    # Learning records outside the lock: no lane ever queues
    # behind another lane's bookkeeping.
    if failure is not None:
        _record_outcome(f"lazy_load:{name}", False,
                        detail=str(failure), latency_ms=elapsed_ms,
                        status="errored")
        raise failure
    _record_outcome(f"lazy_load:{name}", True,
                    latency_ms=elapsed_ms)
    return obj


def lazy_load_stats() -> dict[str, dict[str, Any]]:
    """Measured first-touch cost / failures per façade name."""
    with _LOCK:
        return {name: dict(e) for name, e in _STATS.items()}


def surface() -> dict[str, Any]:
    """Façade surface report: names, loaded state, load evidence."""
    loaded = sorted(n for n in _LAZY if n in globals())
    stats = lazy_load_stats()
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "lazy_names": len(_LAZY),
        "loaded": loaded,
        "not_loaded_count": len(_LAZY) - len(loaded),
        "lazy_load_stats": stats,
        "ok": all(e["failures"] == 0 for e in stats.values()),
    }


def preload(*names: str, parallel: bool = False,
            workers: int = 0) -> dict[str, bool]:
    """Eagerly load façade names (all by default), owner override.

    ``parallel=True`` fans first-touch loads over worker lanes —
    no serial boot queue; identical objects either way.  Failures
    are reported per name, never raised, never cached.
    """
    wanted = list(names) if names else sorted(_LAZY)

    def load_one(name: str) -> bool:
        try:
            if name in _LAZY and name not in globals():
                __getattr__(name)
            else:
                globals()[name]
            return True
        except Exception:  # noqa: BLE001 - reported in the dict
            return False

    if parallel and len(wanted) > 1:
        from .core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        lanes = workers or min(8, len(wanted))
        with ThreadPoolExecutor(max_workers=lanes, work_kind="unknown") as pool:
            result = dict(zip(wanted, pool.map(load_one, wanted)))
    else:
        result = {name: load_one(name) for name in wanted}
    with _LOCK:
        _METRICS["preloads"] += 1
        _METRICS["preload_failures"] += sum(
            1 for ok in result.values() if not ok)
    return result


def metrics() -> dict[str, Any]:
    """Façade metrics: lazy loads/failures, preloads, QA verdicts."""
    with _LOCK:
        return {**_METRICS, "department": DEPARTMENT,
                "schema": SCHEMA, "lazy_names": len(_LAZY),
                "loaded": sum(1 for n in _LAZY if n in globals())}


def health() -> dict[str, Any]:
    """Department health: surface + learning stats consumption."""
    report = surface()
    learning: dict[str, Any] = {"department": DEPARTMENT}
    try:
        from .core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        learning["stats"] = department_learning_stats(DEPARTMENT)
        learning["evolution_targets"] = evolution_targets(5)
    except Exception as exc:  # noqa: BLE001 - honest absence
        learning["known"] = False
        learning["error"] = f"{type(exc).__name__}: {exc}"
    report["learning"] = learning
    report["metrics"] = metrics()
    return report


def qa_self_check() -> dict[str, Any]:
    """Standalone proof of the façade contract, cmdline unimported.

    Checks surface declaration, dir coverage, and that an unknown
    name fails named without caching.  Records the true verdict.
    """
    checks: dict[str, bool] = {}
    checks["surface_declared"] = set(_LAZY) <= set(__all__)
    checks["dir_covers_lazy"] = set(_LAZY) <= set(__dir__())
    checks["main_declared"] = "main" in _LAZY
    try:
        __getattr__("_qa_probe_missing")
        checks["unknown_raises_named"] = False
    except AttributeError as exc:
        checks["unknown_raises_named"] = \
            "_qa_probe_missing" in str(exc)
    checks["unknown_not_cached"] = \
        "_qa_probe_missing" not in globals()
    ok = all(checks.values())
    with _LOCK:
        _METRICS["qa_runs"] += 1
        _METRICS["qa_failures"] += 0 if ok else 1
        _METRICS["last_qa_ok"] = ok
    _record_outcome("qa_self_check", ok, detail=str(checks),
                    status=None if ok else "errored")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "metrics": metrics(),
            "standalone": "python -m nomorals --help"}


__all__ += ["DEPARTMENT", "SCHEMA", "health", "metrics", "preload",
            "qa_self_check", "surface", "lazy_load_stats"]


def __dir__() -> list[str]:
    """Façade surface plus lazy names, without loading any."""
    return sorted(set(globals()) | set(_LAZY))


if __name__ == "__main__":  # pragma: no cover
    from .cmdline import main

    raise SystemExit(main())
