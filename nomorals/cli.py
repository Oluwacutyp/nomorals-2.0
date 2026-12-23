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
"""

from __future__ import annotations

import threading as _threading
import time as _time
from typing import Any


_LAZY = frozenset(['main', 'CLI_ALIASES', '_BuildersBuildBackend', '_VIDEO_EXTS', '_attach_cli_session', '_canonical_command', '_cli_command_help', '_cli_overview', '_cli_subparsers', '_cmd_apps', '_cmd_arena', '_cmd_ask', '_cmd_autonomy', '_cmd_backup', '_cmd_benchmark', '_cmd_bet', '_cmd_book', '_cmd_braineval', '_cmd_briefing', '_cmd_captcha', '_cmd_cards', '_cmd_cipher', '_cmd_code', '_cmd_code_review', '_cmd_code_run', '_cmd_code_test', '_cmd_commands', '_cmd_connectors', '_cmd_cookies', '_cmd_crack', '_cmd_data', '_cmd_decode', '_cmd_deliver', '_cmd_doctor', '_cmd_exec', '_cmd_finance', '_cmd_fonts', '_cmd_goal', '_cmd_help', '_cmd_hub', '_cmd_idea', '_cmd_immune', '_cmd_improve', '_cmd_inbox', '_cmd_kg', '_cmd_learn', '_cmd_legal', '_cmd_media', '_cmd_media_convert', '_cmd_media_edit', '_cmd_media_jobs', '_cmd_media_probe', '_cmd_media_wait', '_cmd_memory', '_cmd_memory_action', '_cmd_mind', '_cmd_mission', '_cmd_missions', '_cmd_models', '_cmd_models_doctor', '_cmd_money', '_cmd_monitor', '_cmd_music', '_cmd_native', '_cmd_osint', '_cmd_owner', '_cmd_partner_ask', '_cmd_power', '_cmd_project', '_cmd_proxy', '_cmd_queue', '_cmd_reason', '_cmd_research_loop', '_cmd_room', '_cmd_run', '_cmd_sent', '_cmd_serve', '_cmd_setup', '_cmd_simulate', '_cmd_skill', '_cmd_skill_pkg', '_cmd_status', '_cmd_stream', '_cmd_structure', '_cmd_studio', '_cmd_swarm', '_cmd_timeline', '_cmd_tools', '_cmd_trade', '_cmd_train', '_cmd_trial', '_cmd_tui', '_cmd_vision', '_cmd_voice', '_cmd_voice_call', '_cmd_voice_catalogue_list', '_cmd_voice_clone', '_cmd_voice_consent', '_cmd_voice_current', '_cmd_voice_decrypt', '_cmd_voice_describe', '_cmd_voice_fetch', '_cmd_voice_listen', '_cmd_voice_purge', '_cmd_voice_rm', '_cmd_voice_say', '_cmd_voice_stats', '_cmd_voice_transcribe', '_cmd_voice_transcript', '_cmd_voice_use', '_cmd_watch', '_cmd_weather', '_cmd_workspace', '_cmd_zip', '_configure_log_file', '_confirm', '_critic_verdict', '_critique_from_json', '_dispatch', '_dispatch_tui_command', '_emit', '_env_update_home', '_inbox_obj', '_is_video_file', '_media_call', '_media_tools', '_parser', '_print_vision_result', '_render_config', '_render_result', '_render_timeline_row', '_reply_path_report', '_room_obj', '_set_daily_call_cap', '_status_section', '_vision_source', '_vision_tool_call', '_vision_tools', '_voice_data_dir', '_voice_read_key_file', '_voice_stt_from_tools', '_voice_think_runtime', '_work_from_json'])

__all__ = ['CLI_ALIASES', '_parser', '_emit', 'main', '_attach_cli_session', '_canonical_command', '_configure_log_file', '_dispatch', '_render_config', '_cmd_run', '_cmd_ask', '_cmd_autonomy', '_set_daily_call_cap', '_cmd_backup', '_BuildersBuildBackend', '_cmd_benchmark', '_cmd_bet', '_cmd_book', '_cmd_braineval', '_cmd_briefing', '_cmd_captcha', '_cmd_fonts', '_cmd_cards', '_cmd_code', '_cmd_code_run', '_critic_verdict', '_cmd_code_review', '_cmd_code_test', '_cmd_data', '_cmd_doctor', '_env_update_home', '_cmd_models', '_cmd_models_doctor', '_cmd_setup', '_cmd_exec', '_cmd_apps', '_cmd_finance', '_cmd_arena', '_cmd_trial', '_cmd_skill', '_cmd_skill_pkg', '_cmd_simulate', '_cmd_goal', '_cmd_idea', '_cmd_hub', '_inbox_obj', '_cmd_improve', '_cmd_inbox', '_cmd_learn', '_cmd_legal', '_cmd_immune', '_VIDEO_EXTS', '_media_tools', '_media_call', '_cmd_media', '_cmd_studio', '_is_video_file', '_cmd_media_edit', '_cmd_media_wait', '_cmd_media_probe', '_cmd_media_jobs', '_cmd_media_convert', '_cmd_memory', '_cmd_memory_action', '_reply_path_report', '_cmd_commands', '_cmd_deliver', '_cmd_zip', '_cmd_connectors', '_cli_subparsers', '_cli_command_help', '_cli_overview', '_cmd_help', '_cmd_mind', '_cmd_mission', '_cmd_missions', '_render_result', '_cmd_money', '_cmd_music', '_cmd_native', '_cmd_owner', '_cmd_reason', '_cmd_workspace', '_cmd_partner_ask', '_cmd_power', '_cmd_proxy', '_cmd_project', '_cmd_queue', '_cmd_sent', '_cmd_research_loop', '_cmd_kg', '_cmd_cookies', '_cmd_structure', '_room_obj', '_cmd_room', '_cmd_crack', '_cmd_decode', '_cmd_osint', '_cmd_cipher', '_cmd_monitor', '_cmd_watch', '_cmd_serve', '_status_section', '_cmd_status', '_cmd_stream', '_cmd_swarm', '_work_from_json', '_critique_from_json', '_render_timeline_row', '_cmd_timeline', '_cmd_tools', '_cmd_trade', '_cmd_train', '_cmd_tui', '_dispatch_tui_command', '_vision_tools', '_vision_tool_call', '_vision_source', '_confirm', '_print_vision_result', '_cmd_vision', '_voice_data_dir', '_voice_read_key_file', '_voice_stt_from_tools', '_voice_think_runtime', '_cmd_voice', '_cmd_voice_call', '_cmd_voice_say', '_cmd_voice_fetch', '_cmd_voice_clone', '_cmd_voice_catalogue_list', '_cmd_voice_use', '_cmd_voice_current', '_cmd_voice_rm', '_cmd_voice_describe', '_cmd_voice_transcript', '_cmd_voice_listen', '_cmd_voice_transcribe', '_cmd_voice_stats', '_cmd_voice_consent', '_cmd_voice_purge', '_cmd_voice_decrypt', '_cmd_weather']


_LOCK = _threading.Lock()
_STATS: dict[str, dict[str, Any]] = {}


def __getattr__(name: str) -> Any:
    if name not in _LAZY:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}")
    with _LOCK:
        if name in globals():  # a racing lane already loaded it
            return globals()[name]
        started = _time.perf_counter()
        try:
            from . import cmdline

            obj = getattr(cmdline, name)
        except Exception as exc:
            entry = _STATS.setdefault(
                name, {"loads": 0, "failures": 0, "last_ms": None,
                       "last_error": ""})
            entry["failures"] += 1
            entry["last_error"] = f"{type(exc).__name__}: {exc}"
            entry["last_ms"] = round(
                (_time.perf_counter() - started) * 1000.0, 3)
            # Not cached: next access retries cleanly.
            raise ImportError(
                f"nomorals.cli.{name}: lazy load from "
                f"nomorals.cmdline failed: {exc}") from exc
        globals()[name] = obj
        entry = _STATS.setdefault(
            name, {"loads": 0, "failures": 0, "last_ms": None,
                   "last_error": ""})
        entry["loads"] += 1
        entry["last_ms"] = round(
            (_time.perf_counter() - started) * 1000.0, 3)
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
        "department": "cli-entry",
        "lazy_names": len(_LAZY),
        "loaded": loaded,
        "not_loaded_count": len(_LAZY) - len(loaded),
        "lazy_load_stats": stats,
        "ok": all(e["failures"] == 0 for e in stats.values()),
    }


__all__ += ["surface", "lazy_load_stats"]


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY))


if __name__ == "__main__":  # pragma: no cover
    from .cmdline import main

    raise SystemExit(main())
