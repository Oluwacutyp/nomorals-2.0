"""``nm`` command implementations, grouped by domain."""

from __future__ import annotations

from .agent import _cmd_ask, _cmd_run
from .autonomy import _cmd_autonomy, _set_daily_call_cap
from .av import _cmd_av
from .airports import _cmd_airports
from .flight import _cmd_flight
from .evidence import _cmd_evidence
from .consensus import _cmd_consensus
from .scholar import _cmd_scholar
from .paper_graph import _cmd_paper_graph
from .paper_reader import _cmd_readpaper
from .soundtrack import _cmd_soundtrack
from .soundscape import _cmd_soundscape
from .burn import _cmd_burn
from .backup import _cmd_backup
from .storage import _cmd_storage
from .benchmark import _BuildersBuildBackend, _cmd_benchmark
from .bet import _cmd_bet
from .braineval import _cmd_braineval
from .sandbox import _cmd_sandbox
from .book import _cmd_book
from .books import _cmd_books
from .account import _cmd_account
from .briefing import _cmd_briefing
from .builders import _cmd_build
from .captcha import _cmd_captcha
from .fonts import _cmd_fonts
from .cards import _cmd_cards
from .code import _cmd_code, _cmd_code_review, _cmd_code_run, _cmd_code_test, _critic_verdict
from .completion import _cmd_completion
from .bench import _cmd_bench
from .consent import _cmd_consent
from .organs import _cmd_organs
from .brain import _cmd_brain
from .data import _cmd_data
from .decisions import _cmd_decisions
from .commitments import _cmd_commitments
from .planning import _cmd_planning
from .health import _cmd_health
from .household import _cmd_household
from .family import _cmd_family
from .iddocs import _cmd_iddocs
from .life import _cmd_life
from .people import _cmd_people
from .prefs import _cmd_prefs
from .focus import _cmd_focus
from .workflow import _cmd_workflow
from .plan import _cmd_plan
from .museum import _cmd_museum
from .file import _cmd_file
from .community import _cmd_community
from .control import _cmd_control
from .groups import _cmd_groups
from .digest import _cmd_digest
from .doctor import _cmd_doctor, _cmd_models, _cmd_models_doctor, _cmd_setup, _env_update_home
from .exec import _cmd_apps, _cmd_exec
from .finance import _cmd_finance
from .fx import _cmd_fx
from .games import _cmd_arena, _cmd_simulate, _cmd_skill, _cmd_trial
from .goal import _cmd_goal
from .idea import _cmd_idea
from .golden import _cmd_golden
from .hub import _cmd_hub
from .improve import _cmd_improve, _inbox_obj
from .inbox import _cmd_inbox
from .learn import _cmd_learn
from .legal import _cmd_legal
from .matching import _cmd_matching
from .immune import _cmd_immune
from .media import (
    _VIDEO_EXTS,
    _cmd_artist,
    _cmd_media,
    _cmd_media_convert,
    _cmd_media_edit,
    _cmd_media_jobs,
    _cmd_media_probe,
    _cmd_media_wait,
    _cmd_studio,
    _cmd_trendops,
    _is_video_file,
    _media_call,
    _media_tools,
)
from .maps import _cmd_maps
from .memory import _cmd_memory, _cmd_memory_action
from .meta import (
    _cli_command_help,
    _cli_overview,
    _cli_subparsers,
    _cmd_commands,
    _cmd_connectors,
    _cmd_integrations,
    _cmd_deliver,
    _cmd_help,
    _cmd_zip,
    _reply_path_report,
)
from .mind import _cmd_mind
from .mission import _cmd_mission
from .missions import _cmd_missions, _render_result
from .models import _cmd_model_broker
from .money import _cmd_money
from .music import _cmd_music
from .native import _cmd_native
from .offline import _cmd_offline
from .owner import _cmd_owner
from .partner import _cmd_partner_ask, _cmd_reason, _cmd_workspace
from .power import _cmd_power
from .proxy import _cmd_proxy
from .sources import _cmd_sources
from .project import _cmd_project
from .queue import _cmd_queue
from .recover import _cmd_recover
from .research import _cmd_arena_research, _cmd_cookies, _cmd_kg, _cmd_research_loop, _cmd_structure
from .room import _cmd_room, _room_obj
from .security import _cmd_cipher, _cmd_crack, _cmd_decode, _cmd_monitor, _cmd_osint, _cmd_watch
from .serve import _cmd_serve
from .sent import _cmd_sent
from .skills import _cmd_skill_pkg
from .snapshot import _cmd_snapshot
from .status import _cmd_status, _status_section
from .stream import _cmd_stream
from .swarm import _cmd_swarm, _critique_from_json, _work_from_json
from .timeline import _cmd_timeline, _render_timeline_row
from .tools import _cmd_tools
from .trade import _cmd_trade
from .train import _cmd_train
from .render import _cmd_render
from .tui import _cmd_tui, _dispatch_tui_command
from .update import _cmd_update
from .vision import (
    _cmd_vision,
    _confirm,
    _print_vision_result,
    _vision_source,
    _vision_tool_call,
    _vision_tools,
)
from .voice import (
    _cmd_voice,
    _cmd_voice_call,
    _cmd_voice_catalogue_list,
    _cmd_voice_clone,
    _cmd_voice_consent,
    _cmd_voice_current,
    _cmd_voice_decrypt,
    _cmd_voice_describe,
    _cmd_voice_fetch,
    _cmd_voice_listen,
    _cmd_voice_purge,
    _cmd_voice_rm,
    _cmd_voice_say,
    _cmd_voice_stats,
    _cmd_voice_transcribe,
    _cmd_voice_transcript,
    _cmd_voice_use,
    _voice_data_dir,
    _voice_read_key_file,
    _voice_stt_from_tools,
    _voice_think_runtime,
)
from .weather import _cmd_weather
from .why import _cmd_why

__all__ = [
    "_cmd_health", "_cmd_household", "_cmd_family", "_cmd_iddocs",
    "_cmd_life", "_cmd_people", "_cmd_prefs",
    "_cmd_run",
    "_cmd_ask",
    "_cmd_autonomy",
    "_set_daily_call_cap",
    "_cmd_backup",
    "_cmd_storage",
    "_BuildersBuildBackend",
    "_cmd_benchmark",
    "_cmd_bet",
    "_cmd_braineval",
    "_cmd_sandbox",
    "_cmd_soundtrack",
    "_cmd_evidence",
    "_cmd_consensus",
    "_cmd_scholar",
    "_cmd_paper_graph",
    "_cmd_readpaper",
    "_cmd_soundscape",
    "_cmd_book",
    "_cmd_account",
    "_cmd_briefing",
    "_cmd_build",
    "_cmd_captcha",
    "_cmd_fonts",
    "_cmd_cards",
    "_cmd_code",
    "_cmd_code_run",
    "_critic_verdict",
    "_cmd_code_review",
    "_cmd_code_test",
    "_cmd_completion",
    "_cmd_bench",
    "_cmd_consent",
    "_cmd_organs",
    "_cmd_av",
    "_cmd_airports",
    "_cmd_flight",
    "_cmd_burn",
    "_cmd_data",
    "_cmd_decisions",
    "_cmd_commitments",
    "_cmd_planning",
    "_cmd_focus",
    "_cmd_workflow",
    "_cmd_plan",
    "_cmd_museum",
    "_cmd_file",
    "_cmd_community",
    "_cmd_control",
    "_cmd_groups",
    "_cmd_digest",
    "_cmd_brain",
    "_cmd_doctor",
    "_env_update_home",
    "_cmd_models",
    "_cmd_models_doctor",
    "_cmd_setup",
    "_cmd_exec",
    "_cmd_apps",
    "_cmd_finance",
    "_cmd_fx",
    "_cmd_arena",
    "_cmd_trial",
    "_cmd_skill",
    "_cmd_simulate",
    "_cmd_goal",
    "_cmd_idea",
    "_cmd_hub",
    "_inbox_obj",
    "_cmd_improve",
    "_cmd_inbox",
    "_cmd_learn",
    "_cmd_legal",
    "_cmd_matching",
    "_cmd_immune",
    "_VIDEO_EXTS",
    "_media_tools",
    "_media_call",
    "_cmd_maps",
    "_cmd_media",
    "_cmd_artist",
    "_cmd_studio",
    "_cmd_trendops",
    "_is_video_file",
    "_cmd_media_edit",
    "_cmd_media_wait",
    "_cmd_media_probe",
    "_cmd_media_jobs",
    "_cmd_media_convert",
    "_cmd_memory",
    "_cmd_memory_action",
    "_reply_path_report",
    "_cmd_commands",
    "_cmd_deliver",
    "_cmd_zip",
    "_cmd_connectors",
    "_cmd_integrations",
    "_cli_subparsers",
    "_cli_command_help",
    "_cli_overview",
    "_cmd_help",
    "_cmd_mind",
    "_cmd_mission",
    "_cmd_missions",
    "_render_result",
    "_cmd_model_broker",
    "_cmd_money",
    "_cmd_music",
    "_cmd_native",
    "_cmd_offline",
    "_cmd_owner",
    "_cmd_reason",
    "_cmd_workspace",
    "_cmd_partner_ask",
    "_cmd_power",
    "_cmd_proxy",
    "_cmd_sources",
    "_cmd_project",
    "_cmd_queue",
    "_cmd_sent",
    "_cmd_research_loop",
    "_cmd_arena_research",
    "_cmd_kg",
    "_cmd_cookies",
    "_cmd_structure",
    "_room_obj",
    "_cmd_room",
    "_cmd_crack",
    "_cmd_decode",
    "_cmd_osint",
    "_cmd_cipher",
    "_cmd_monitor",
    "_cmd_watch",
    "_cmd_serve",
    "_cmd_skill_pkg",
    "_status_section",
    "_cmd_status",
    "_cmd_snapshot",
    "_cmd_recover",
    "_cmd_update",
    "_cmd_golden",
    "_cmd_swarm",
    "_work_from_json",
    "_critique_from_json",
    "_render_timeline_row",
    "_cmd_timeline",
    "_cmd_tools",
    "_cmd_trade",
    "_cmd_train",
    "_cmd_render",
    "_cmd_tui",
    "_dispatch_tui_command",
    "_vision_tools",
    "_vision_tool_call",
    "_vision_source",
    "_confirm",
    "_print_vision_result",
    "_cmd_vision",
    "_voice_data_dir",
    "_voice_read_key_file",
    "_voice_stt_from_tools",
    "_voice_think_runtime",
    "_cmd_voice",
    "_cmd_voice_call",
    "_cmd_voice_say",
    "_cmd_voice_fetch",
    "_cmd_voice_clone",
    "_cmd_voice_catalogue_list",
    "_cmd_voice_use",
    "_cmd_voice_current",
    "_cmd_voice_rm",
    "_cmd_voice_describe",
    "_cmd_voice_transcript",
    "_cmd_voice_listen",
    "_cmd_voice_transcribe",
    "_cmd_voice_stats",
    "_cmd_voice_consent",
    "_cmd_voice_purge",
    "_cmd_voice_decrypt",
    "_cmd_weather",
    "_cmd_why",
]
