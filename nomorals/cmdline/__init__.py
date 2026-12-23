"""The ``nm`` command-line interface (implementation package).

Wave H3 split the former ``nomorals/cli.py`` monolith into this
package; ``nomorals/cli.py`` remains as a compatibility façade that
re-exports the same objects.

Boot cost (wave 5): importing this package imports NOTHING — every
name resolves lazily (PEP 562) from parser / emit / style / dispatch
/ commands on first access, and the parser tree itself is lazy
(``parse_cli_args`` materialises only the chosen command).  So
``python -m nomorals --help`` pays for the shallow command index,
not ~244 subparser builders, ~180 command modules, or the security
package that used to ride in through the engage import.
"""

from __future__ import annotations

from typing import Any

# name -> (submodule, attribute): the non-command surface.
_LAZY_MODULE_ATTRS: dict[str, tuple[str, str]] = {'CLI_ALIASES': ('.parser', 'CLI_ALIASES'), '_parser': ('.parser', '_parser'), 'parse_cli_args': ('.parser', 'parse_cli_args'), 'command_index': ('.parser', 'command_index'), '_emit': ('.emit', '_emit'), 'Table': ('.style', 'Table'), 'Theme': ('.style', 'Theme'), 'accent': ('.style', 'accent'), 'color_enabled': ('.style', 'color_enabled'), 'dim': ('.style', 'dim'), 'err': ('.style', 'err'), 'icon': ('.style', 'icon'), 'info': ('.style', 'info'), 'kv': ('.style', 'kv'), 'ok': ('.style', 'ok'), 'set_no_color': ('.style', 'set_no_color'), 'spinner': ('.style', 'spinner'), 'stylize': ('.style', 'stylize'), 'title': ('.style', 'title'), 'warn': ('.style', 'warn'), '_COMMANDS': ('.dispatch', '_COMMANDS'), '_attach_cli_session': ('.dispatch', '_attach_cli_session'), '_canonical_command': ('.dispatch', '_canonical_command'), '_configure_log_file': ('.dispatch', '_configure_log_file'), '_dispatch': ('.dispatch', '_dispatch'), '_ensure_console_utf8': ('.dispatch', '_ensure_console_utf8'), '_render_config': ('.dispatch', '_render_config'), '_suggest_command': ('.dispatch', '_suggest_command'), 'dispatch_many': ('.dispatch', 'dispatch_many'), 'cli_command_lane': ('.dispatch', 'cli_command_lane'), 'main': ('.dispatch', 'main'), 'register_command': ('.dispatch', 'register_command'), 'run_command_string': ('.dispatch', 'run_command_string')}

_LAZY_COMMANDS = frozenset(['_BuildersBuildBackend', '_VIDEO_EXTS', '_cli_command_help', '_cli_overview', '_cli_subparsers', '_cmd_account', '_cmd_apps', '_cmd_arena', '_cmd_artist', '_cmd_ask', '_cmd_autonomy', '_cmd_backup', '_cmd_benchmark', '_cmd_bet', '_cmd_book', '_cmd_books', '_cmd_brain', '_cmd_braineval', '_cmd_briefing', '_cmd_captcha', '_cmd_cards', '_cmd_cipher', '_cmd_code', '_cmd_code_review', '_cmd_code_run', '_cmd_code_test', '_cmd_commands', '_cmd_completion', '_cmd_connectors', '_cmd_control', '_cmd_cookies', '_cmd_crack', '_cmd_data', '_cmd_decode', '_cmd_deliver', '_cmd_doctor', '_cmd_exec', '_cmd_finance', '_cmd_fonts', '_cmd_fx', '_cmd_goal', '_cmd_help', '_cmd_hub', '_cmd_idea', '_cmd_immune', '_cmd_improve', '_cmd_inbox', '_cmd_integrations', '_cmd_kg', '_cmd_learn', '_cmd_legal', '_cmd_matching', '_cmd_media', '_cmd_media_convert', '_cmd_media_edit', '_cmd_media_jobs', '_cmd_media_probe', '_cmd_media_wait', '_cmd_memory', '_cmd_memory_action', '_cmd_mind', '_cmd_mission', '_cmd_missions', '_cmd_model_broker', '_cmd_models', '_cmd_models_doctor', '_cmd_money', '_cmd_monitor', '_cmd_music', '_cmd_native', '_cmd_osint', '_cmd_owner', '_cmd_partner_ask', '_cmd_power', '_cmd_project', '_cmd_proxy', '_cmd_queue', '_cmd_reason', '_cmd_research_loop', '_cmd_room', '_cmd_run', '_cmd_sandbox', '_cmd_sent', '_cmd_serve', '_cmd_setup', '_cmd_simulate', '_cmd_skill', '_cmd_skill_pkg', '_cmd_sources', '_cmd_status', '_cmd_stream', '_cmd_structure', '_cmd_studio', '_cmd_swarm', '_cmd_timeline', '_cmd_tools', '_cmd_trade', '_cmd_train', '_cmd_trendops', '_cmd_trial', '_cmd_tui', '_cmd_vision', '_cmd_voice', '_cmd_voice_call', '_cmd_voice_catalogue_list', '_cmd_voice_clone', '_cmd_voice_consent', '_cmd_voice_current', '_cmd_voice_decrypt', '_cmd_voice_describe', '_cmd_voice_fetch', '_cmd_voice_listen', '_cmd_voice_purge', '_cmd_voice_rm', '_cmd_voice_say', '_cmd_voice_stats', '_cmd_voice_transcribe', '_cmd_voice_transcript', '_cmd_voice_use', '_cmd_watch', '_cmd_weather', '_cmd_workspace', '_cmd_zip', '_confirm', '_critic_verdict', '_critique_from_json', '_dispatch_tui_command', '_env_update_home', '_inbox_obj', '_is_video_file', '_media_call', '_media_tools', '_print_vision_result', '_render_result', '_render_timeline_row', '_reply_path_report', '_room_obj', '_set_daily_call_cap', '_status_section', '_vision_source', '_vision_tool_call', '_vision_tools', '_voice_data_dir', '_voice_read_key_file', '_voice_stt_from_tools', '_voice_think_runtime', '_work_from_json'])

__all__ = ['CLI_ALIASES', '_parser', '_emit', 'main', '_COMMANDS', 'register_command', '_suggest_command', 'Theme', 'Table', 'stylize', 'color_enabled', 'set_no_color', 'icon', 'ok', 'err', 'warn', 'info', 'title', 'dim', 'accent', 'kv', 'spinner', '_attach_cli_session', '_canonical_command', '_configure_log_file', '_dispatch', '_ensure_console_utf8', '_render_config', '_cmd_run', '_cmd_ask', '_cmd_autonomy', '_set_daily_call_cap', '_cmd_backup', '_BuildersBuildBackend', '_cmd_benchmark', '_cmd_bet', '_cmd_book', '_cmd_braineval', '_cmd_sandbox', '_cmd_books', '_cmd_briefing', '_cmd_captcha', '_cmd_fonts', '_cmd_account', '_cmd_cards', '_cmd_code', '_cmd_code_run', '_critic_verdict', '_cmd_code_review', '_cmd_code_test', '_cmd_completion', '_cmd_data', '_cmd_brain', '_cmd_doctor', '_env_update_home', '_cmd_models', '_cmd_models_doctor', '_cmd_setup', '_cmd_exec', '_cmd_apps', '_cmd_finance', '_cmd_fx', '_cmd_arena', '_cmd_trial', '_cmd_skill', '_cmd_skill_pkg', '_cmd_control', '_cmd_simulate', '_cmd_goal', '_cmd_idea', '_cmd_hub', '_inbox_obj', '_cmd_improve', '_cmd_inbox', '_cmd_learn', '_cmd_legal', '_cmd_matching', '_cmd_immune', '_VIDEO_EXTS', '_media_tools', '_media_call', '_cmd_media', '_cmd_studio', '_cmd_trendops', '_is_video_file', '_cmd_media_edit', '_cmd_media_wait', '_cmd_media_probe', '_cmd_media_jobs', '_cmd_media_convert', '_cmd_memory', '_cmd_memory_action', '_reply_path_report', '_cmd_commands', '_cmd_deliver', '_cmd_zip', '_cmd_connectors', '_cmd_integrations', '_cli_subparsers', '_cli_command_help', '_cli_overview', '_cmd_help', '_cmd_mind', '_cmd_mission', '_cmd_missions', '_render_result', '_cmd_model_broker', '_cmd_money', '_cmd_music', '_cmd_native', '_cmd_owner', '_cmd_reason', '_cmd_workspace', '_cmd_partner_ask', '_cmd_power', '_cmd_proxy', '_cmd_sources', '_cmd_project', '_cmd_queue', '_cmd_sent', '_cmd_research_loop', '_cmd_kg', '_cmd_cookies', '_cmd_structure', '_room_obj', '_cmd_room', '_cmd_crack', '_cmd_decode', '_cmd_osint', '_cmd_cipher', '_cmd_monitor', '_cmd_watch', '_cmd_serve', '_status_section', '_cmd_status', '_cmd_stream', '_cmd_swarm', '_work_from_json', '_critique_from_json', '_render_timeline_row', '_cmd_timeline', '_cmd_tools', '_cmd_trade', '_cmd_train', '_cmd_tui', '_dispatch_tui_command', '_vision_tools', '_vision_tool_call', '_vision_source', '_confirm', '_print_vision_result', '_cmd_vision', '_voice_data_dir', '_voice_read_key_file', '_voice_stt_from_tools', '_voice_think_runtime', '_cmd_voice', '_cmd_voice_call', '_cmd_voice_say', '_cmd_voice_fetch', '_cmd_voice_clone', '_cmd_voice_catalogue_list', '_cmd_voice_use', '_cmd_voice_current', '_cmd_voice_rm', '_cmd_voice_describe', '_cmd_voice_transcript', '_cmd_voice_listen', '_cmd_voice_transcribe', '_cmd_voice_stats', '_cmd_voice_consent', '_cmd_voice_purge', '_cmd_voice_decrypt', '_cmd_weather']


def __getattr__(name: str) -> Any:
    entry = _LAZY_MODULE_ATTRS.get(name)
    if entry is not None:
        import importlib

        module = importlib.import_module(entry[0], __package__)
        obj = getattr(module, entry[1])
        globals()[name] = obj
        return obj
    if name in _LAZY_COMMANDS:
        from . import commands

        obj = getattr(commands, name)
        globals()[name] = obj
        return obj
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_MODULE_ATTRS)
                  | set(_LAZY_COMMANDS))
