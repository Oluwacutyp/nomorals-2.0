"""Slice 169 guard: PEP 562 lazy constants must stay lazy.

Slices 160-167 replaced import-time ``_DEFAULT_DB`` (and sibling)
constants with lazy module ``__getattr__`` values resolved via
``nm_path``/``nm_home`` at access time. Slice 166 found the freeze
trap: ``monkeypatch.setattr(mod, "_DEFAULT_DB", ...)`` and manual
save/restore write the captured lazy value back as a permanent real
attribute in the module ``__dict__``, freezing the constant for the
rest of the process. Slice 168 audited every patch site in the tree
and converted the two freezing sites to ``mock.patch.object`` (which
deletes on exit and restores laziness). This test makes that audit
self-enforcing: it fails if a lazy constant ever becomes a real
``__dict__`` attribute again, or if a new freezing patch site
appears.

The probe that specifies this guard lives in scratch
(``~/workspace/cap-sweep-scratch/s169/probe_freeze_spec.py``):
fresh process, ``NM_HOME`` A then B — the constants read the A
paths, are absent from ``__dict__``, and follow the home to B;
``monkeypatch.setattr`` + undo leaves the name in ``__dict__`` and
the value stuck on the captured home (FROZEN); ``mock.patch.object``
in a clean process wins inside the patch and leaves laziness intact
after exit. The guard must fail in the frozen case and pass in the
``mock.patch`` case.

Design decisions (from the repo's guard conventions --
``test_nie_guard.py`` and ``test_slice141_dynamic_imports.py`` are
AST live scans with a pinned inventory; ``test_no_direct_clock.py``
is a ratchet):

* One file, ``unittest.TestCase`` with a shared ``setUpClass`` scan
  (the AST passes run once, not per test).
* Enumeration is live-scan + pinned inventory (the slices 141/144
  shape: re-measure live, re-pin). ``test_inventory_matches_live_scan``
  extracts the names served by every module-level ``__getattr__`` in
  ``nomorals/`` and asserts they equal the pinned
  ``LAZY_CONSTANTS`` / ``LAZY_IMPORTS`` / ``CLASS_FALLBACKS``. A new
  lazy constant, a new lazy import, or a new ``__getattr__`` site
  anywhere fails this test until it is classified and the pin is
  updated -- so the inventory cannot go stale silently. The dynamic
  legs iterate over the pinned list, so a newly pinned constant is
  covered as soon as it is pinned.
* Scope: the dynamic legs (``__dict__`` absence + home-following
  reads) cover lazy CONSTANTS only. Lazy imports are NOT covered
  there, because at least one of them caches into ``globals()`` by
  design (``console/__init__.py:118`` writes the imported class
  into the module dict on first access), so a ``__dict__``-absence
  assertion would false-fail on it. Lazy imports ARE covered by the
  static freeze-site scan (slice 168's note: the same freeze
  mechanism would apply if one ever gains a ``monkeypatch.setattr``
  site; its bounded scan found none today) and by the inventory
  test. Class-level instance fallbacks (``def __getattr__(self,
  ...)`` inside a class, 6 sites) are OUT of both legs: they are not
  PEP 562 at all -- patching an instance attribute cannot freeze a
  module constant -- but their sites are pinned so a new one is
  noticed.
* Execution shape: the ``__dict__`` leg runs BOTH in-process and in
  a fresh interpreter. The in-process leg catches a freeze made by
  an earlier test in the same process (the slice-166 combined-run
  failure mode); a fresh-subprocess-only check would never see it
  and would be useless against the trap. The subprocess leg (one
  fresh interpreter importing all 18 modules, ``NM_HOME`` A then B,
  plus the ``mock.patch.object`` leg) proves the constants are lazy
  by construction and really follow the current home -- the
  laziness proof, not just the ``__dict__`` check. The subprocess
  runs under a sacrificial ``HOME``/``NM_HOME`` so it never writes
  to the real home (imports and reads create no files there; proven
  by the probe -- ``FILES-CREATED-UNDER-SACRIFICIAL-HOME: []``).
* The static leg scans ``tests/`` + ``nomorals/`` for the freezing
  mechanisms only: ``monkeypatch.setattr`` (including the ``mp.``
  alias, ``MonkeyPatch().setattr``, and the string-target form),
  bare ``setattr(...)``, plain assignment to a lazy name, and
  ``__dict__`` subscript assignment. ``mock.patch`` /
  ``mock.patch.object`` / ``mocker.patch`` are explicitly NOT
  flagged -- they are the safe mechanism. A ``monkeypatch.setattr``
  on a lazy module with a variable (unresolvable) attribute name is
  flagged: it cannot be proven safe statically. ``del`` on a lazy
  name is not flagged: deleting a ``__getattr__``-served name that
  is not in ``__dict__`` raises, it cannot freeze. The scan parses
  only candidate files (text pre-filter: the file mentions
  ``setattr``, ``__dict__``, a lazy-constant name, or a lazy-module
  import path) so it stays fast; a plain assignment to a lazy name
  in a file that imports the module only via ``from nomorals import
  <name>`` with no other marker is the one uncovered shape, and is
  recorded here as a known limit.
* The guard asserts its own premises: ``setUpClass`` aborts unless
  ``nomorals`` resolves to this worktree (the editable-install trap
  -- the shared venv carries an editable install pointing at a
  different checkout), and the subprocess worker asserts the same.
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG = REPO_ROOT / "nomorals"
TESTS_DIR = REPO_ROOT / "tests"

#: (relpath -> names) The 23 lazy constants in 18 modules, verified
#: against slice 168's inventory (git history) by a
#: live re-scan in this slice's probe (proto_extract.py:
#: CONSTANTS MATCH SLICE-168 INVENTORY: True) -- plus slice 197's
#: ``SANDBOX_ROOT`` (nomorals/tools/sandbox_code.py), the last
#: import-time home constant in nomorals/tools/.
LAZY_CONSTANTS: dict[str, frozenset[str]] = {
    "nomorals/books/outline.py": frozenset({"MAX_ORGANIC_CHAPTERS", "MAX_ORGANIC_WORDS"}),
    "nomorals/commerce/price_history.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/community/miniapps.py": frozenset({"_DEFAULT_DIR", "_PANEL_DIR"}),
    "nomorals/health/challenges.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/legal/portfolio.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/legal/regulatory.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/marketing/competitor.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/marketing/guardrails.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/matching/batches.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/matching/questionnaire.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/social/profiles.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/social/voice_notes.py": frozenset({"_DEFAULT_DB", "_DEFAULT_VAULT"}),
    "nomorals/tools/sandbox_code.py": frozenset({"SANDBOX_ROOT"}),
    "nomorals/travel/groups.py": frozenset({"_DEFAULT_DIR"}),
    "nomorals/travel/itinerary.py": frozenset({"TRIP_DB", "TRIP_VAULT_DIR"}),
    "nomorals/travel/watchers.py": frozenset({"_DEFAULT_DB"}),
    "nomorals/travel/whitelabel.py": frozenset({"_DEFAULT_DB", "_KNOWLEDGE_DIR"}),
    "nomorals/triggers/saved_search.py": frozenset({"_DEFAULT_DB"}),
}

#: (module relpath, name) -> (subdir, filename) the value must equal
#: ``NM_HOME / subdir / filename``. The two outline names are
#: env-driven instead -- see OUTLINE_ENV.
EXPECTED_PATH: dict[tuple[str, str], tuple[str, str]] = {
    ("nomorals/commerce/price_history.py", "_DEFAULT_DB"): ("commerce", "price_history.db"),
    ("nomorals/community/miniapps.py", "_DEFAULT_DIR"): ("community", "miniapps"),
    ("nomorals/community/miniapps.py", "_PANEL_DIR"): ("community", "panels"),
    ("nomorals/health/challenges.py", "_DEFAULT_DB"): ("health", "challenges.db"),
    ("nomorals/legal/portfolio.py", "_DEFAULT_DB"): ("legal", "portfolio.db"),
    ("nomorals/legal/regulatory.py", "_DEFAULT_DB"): ("legal", "regulatory.db"),
    ("nomorals/marketing/competitor.py", "_DEFAULT_DB"): ("marketing", "competitor.db"),
    ("nomorals/marketing/guardrails.py", "_DEFAULT_DB"): ("marketing", "guardrails.db"),
    ("nomorals/matching/batches.py", "_DEFAULT_DB"): ("matching", "batches.db"),
    ("nomorals/matching/questionnaire.py", "_DEFAULT_DB"): ("matching", "questionnaire.db"),
    ("nomorals/social/profiles.py", "_DEFAULT_DB"): ("social", "profiles.db"),
    ("nomorals/social/voice_notes.py", "_DEFAULT_DB"): ("social", "voice_notes.db"),
    ("nomorals/social/voice_notes.py", "_DEFAULT_VAULT"): ("social", "voice_notes"),
    # SANDBOX_ROOT is a top-level dir under the home, not a
    # <subdir>/<filename> pair: the empty subdir keeps the worker's
    # ``NM_HOME / subdir / filename`` shape (NM_HOME / "" / "sandbox").
    ("nomorals/tools/sandbox_code.py", "SANDBOX_ROOT"): ("", "sandbox"),
    ("nomorals/travel/groups.py", "_DEFAULT_DIR"): ("community", "group_trips"),
    ("nomorals/travel/itinerary.py", "TRIP_DB"): ("travel", "trips.db"),
    ("nomorals/travel/itinerary.py", "TRIP_VAULT_DIR"): ("travel", "vault"),
    ("nomorals/travel/watchers.py", "_DEFAULT_DB"): ("travel", "watches.db"),
    ("nomorals/travel/whitelabel.py", "_DEFAULT_DB"): ("travel", "clients.db"),
    ("nomorals/travel/whitelabel.py", "_KNOWLEDGE_DIR"): ("travel", "knowledge"),
    ("nomorals/triggers/saved_search.py", "_DEFAULT_DB"): ("triggers", "saved_search.db"),
}

#: (module relpath, name) -> env var the value must follow live.
OUTLINE_ENV: dict[tuple[str, str], str] = {
    ("nomorals/books/outline.py", "MAX_ORGANIC_CHAPTERS"): "NM_BOOKS_ORGANIC_CHAPTERS",
    ("nomorals/books/outline.py", "MAX_ORGANIC_WORDS"): "NM_BOOKS_ORGANIC_WORDS",
}

#: Names served by ``nomorals/media/__init__.py``'s ``__getattr__``:
#: every subpackage in ``media/standalone.py::SUBPACKAGES`` plus every
#: top-level ``*.py`` module in ``nomorals/media/`` (``_MEDIA_MODULES``
#: is a directory listing at import time, so the stem set is pinned
#: from the live listing -- adding a top-level media module moves
#: this pin, by design: re-measure live, re-pin).
#: Re-based 2026-12-19: "promo" (nomorals/media/promo.py) and the 5
#: music lyric-form names below exist only on the rebased tree
#: (main-side, absent from the original chain) -- added at their
#: live values; converting them is not this pin's job.
MEDIA_SUBPACKAGES: frozenset[str] = frozenset({
    "animation", "artist", "cad", "camwall", "cloudcam", "contentops",
    "design", "directed", "director", "edit_engine", "effects",
    "explore", "facemcap", "facemesh", "film", "g2p_learned",
    "highlight_model", "imggen", "layout", "material", "mocap",
    "motion_studio", "photo_editor", "project", "render3d_rs", "rig",
    "scene_intel", "show", "sound", "textures", "trendclip",
    "trendops", "typography", "upgrade", "vector", "videogen",
    "vtuber",
})
MEDIA_TOP_MODULES: frozenset[str] = frozenset({
    "abc_melody", "ace_step", "afrobeats", "anr", "arpabet",
    "beat_producer", "beat_study", "blender_live", "caps",
    "cloudflare_gate", "composer_llm", "cookies", "cover_video",
    "deliverables", "distribute", "dj", "dj_desk", "dj_engine",
    "dj_live", "dj_long", "dj_mixdrop", "download_failures",
    "download_kit", "download_kit_failures", "download_orchestrator",
    "download_service", "download_swarm", "downloader",
    "downloader_failures", "draft_perform", "errors", "failures",
    "fidelity", "film_sources", "freestyle", "g2p_en", "genedit",
    "global_rhythm", "label_catalogue", "label_voice", "library",
    "listen_back", "lora_global", "lyrics", "mix_chat", "mix_surface",
    "model_license", "motion_rungs", "music", "music_card",
    "music_critique", "musicgen_chain", "notation", "picklist",
    "platforms", "play_album", "play_service", "playback", "poster",
    "producer", "promo", "render_failures", "resolver", "rhythm", "sentence",
    "site_auth", "site_descriptors", "song_draft", "songspec",
    "sonic_bible", "soundcloud_credentials", "source_jobs",
    "source_registry", "source_registry_failures", "sources",
    "spotify_meta", "standalone", "stem_mix", "stems",
    "studio_automation", "studio_automation_failures", "studio_color",
    "style", "synth", "synth_backend", "taste", "taste_model",
    "tonal_g2p", "tone", "trellis", "unirig", "video", "video_brief",
    "video_download", "video_watch", "vocal_lite",
    "vocal_lite_failures", "vocals",
})

#: (relpath -> names) The lazy-import ``__getattr__`` sites.
#: Re-pinned wave 49 from the live scan (department PEP 562
#: surfaces + cmdline lazy commands spread since the last pin;
#: scheduler's CronJob/EventHook/Reminder/ScheduledTask/Scheduler
#: are eager now and left the pin). These
#: names are covered by the inventory test and the static freeze-site
#: scan, NOT by the dynamic ``__dict__`` legs (see the module
#: docstring: console caches into globals() by design). The
#: ``media/imggen`` entry has three names, not the two slice 168's
#: summary named -- the live scan in this slice found
#: ``MaskProvisionFlow`` as well (a third ``if name ==`` branch);
#: the inventory here records the live truth.
LAZY_IMPORTS: dict[str, frozenset[str]] = {
    "nomorals/__init__.py": frozenset({
        "PersistedBus", "family", "location", "offline",
        "promotion_status", "promotions", "record_promotion", "rollback",
        "rollback_all",
    }),
    "nomorals/accounts/__init__.py": frozenset({
        "AccountsPipeline", "accounts_department_health", "health_sweep_parallel", "run_accounts_department",
    }),
    "nomorals/agents/partner/__init__.py": frozenset({
        "PartnerPipeline", "partner_department_health", "partner_department_status", "partner_sizing",
        "record_partner_outcome", "run_partner_department",
    }),
    "nomorals/anime/__init__.py": frozenset({
        "AnimePipeline", "CAPABILITIES", "SPECIALISTS", "SyntheticTransport",
        "TOOL_SPEC", "anime_sizing", "build_service", "build_synthetic_service",
        "capability_matrix", "department_status", "doctor", "health",
        "learning_stats", "lookup", "metrics", "outcome_dict",
        "qa_self_check", "record_anime_outcome", "run_anime_department", "search_many",
        "self_test", "specialist_registry", "speed_proof", "synthetic_queries",
    }),
    "nomorals/api/__init__.py": frozenset({
        "department_health", "docs_drift", "docs_qa", "health_many",
        "public_route_audit", "register_department_routes", "render_markdown_docs",
    }),
    # Pre-rename hidden-compat aliases (waves 49/50): served via each
    # module's _LEGACY_NAMES __getattr__ so delivered buttons/state and
    # old imports keep resolving; never advertised under these names.
    "nomorals/arena/empire.py": frozenset({
        "SeptorchError", "SeptorchWorld", "audit_septorch",
        "septorch_integrator_bundle",
    }),
    "nomorals/arena/life_sim.py": frozenset({
        "LAGOS_LIFE_INTENTS", "LagosLife", "lagos_canonical_account",
    }),
    "nomorals/arena/rich_list.py": frozenset({
        "FORBES_ACTIONS", "ForbesError", "audit_forbes",
        "build_forbes_packet", "deliver_forbes_packet", "forbes_caption",
        "forbes_integrator_bundle", "forbes_menu", "forbes_menu_payloads",
        "forbes_parity_cells", "handle_forbes_button", "parse_forbes_reply",
        "render_forbes_svg",
    }),
    "nomorals/characters/__init__.py": frozenset({
        "CharactersPipeline", "cast_batch", "characters_department_health", "run_characters_department",
    }),
    "nomorals/cmdline/__init__.py": frozenset({
        "CLI_ALIASES", "Table", "Theme", "_BuildersBuildBackend",
        "_COMMANDS", "_VIDEO_EXTS", "_attach_cli_session", "_canonical_command",
        "_cli_command_help", "_cli_overview", "_cli_subparsers", "_cmd_account",
        "_cmd_apps", "_cmd_arena", "_cmd_artist", "_cmd_ask",
        "_cmd_autonomy", "_cmd_backup", "_cmd_benchmark", "_cmd_bet",
        "_cmd_book", "_cmd_books", "_cmd_brain", "_cmd_braineval",
        "_cmd_briefing", "_cmd_captcha", "_cmd_cards", "_cmd_cipher",
        "_cmd_code", "_cmd_code_review", "_cmd_code_run", "_cmd_code_test",
        "_cmd_commands", "_cmd_completion", "_cmd_connectors", "_cmd_control",
        "_cmd_cookies", "_cmd_crack", "_cmd_data", "_cmd_decode",
        "_cmd_deliver", "_cmd_doctor", "_cmd_exec", "_cmd_finance",
        "_cmd_fonts", "_cmd_fx", "_cmd_goal", "_cmd_help",
        "_cmd_hub", "_cmd_idea", "_cmd_immune", "_cmd_improve",
        "_cmd_inbox", "_cmd_integrations", "_cmd_kg", "_cmd_learn",
        "_cmd_legal", "_cmd_matching", "_cmd_media", "_cmd_media_convert",
        "_cmd_media_edit", "_cmd_media_jobs", "_cmd_media_probe", "_cmd_media_wait",
        "_cmd_memory", "_cmd_memory_action", "_cmd_mind", "_cmd_mission",
        "_cmd_missions", "_cmd_model_broker", "_cmd_models", "_cmd_models_doctor",
        "_cmd_money", "_cmd_monitor", "_cmd_music", "_cmd_native",
        "_cmd_osint", "_cmd_owner", "_cmd_partner_ask", "_cmd_power",
        "_cmd_project", "_cmd_proxy", "_cmd_queue", "_cmd_reason",
        "_cmd_research_loop", "_cmd_room", "_cmd_run", "_cmd_sandbox",
        "_cmd_sent", "_cmd_serve", "_cmd_setup", "_cmd_simulate",
        "_cmd_skill", "_cmd_skill_pkg", "_cmd_sources", "_cmd_status",
        "_cmd_stream", "_cmd_structure", "_cmd_studio", "_cmd_swarm",
        "_cmd_timeline", "_cmd_tools", "_cmd_trade", "_cmd_train",
        "_cmd_trendops", "_cmd_trial", "_cmd_tui", "_cmd_vision",
        "_cmd_voice", "_cmd_voice_call", "_cmd_voice_catalogue_list", "_cmd_voice_clone",
        "_cmd_voice_consent", "_cmd_voice_current", "_cmd_voice_decrypt", "_cmd_voice_describe",
        "_cmd_voice_fetch", "_cmd_voice_listen", "_cmd_voice_purge", "_cmd_voice_rm",
        "_cmd_voice_say", "_cmd_voice_stats", "_cmd_voice_transcribe", "_cmd_voice_transcript",
        "_cmd_voice_use", "_cmd_watch", "_cmd_weather", "_cmd_workspace",
        "_cmd_zip", "_configure_log_file", "_confirm", "_critic_verdict",
        "_critique_from_json", "_dispatch", "_dispatch_tui_command", "_emit",
        "_ensure_console_utf8", "_env_update_home", "_inbox_obj", "_is_video_file",
        "_media_call", "_media_tools", "_parser", "_print_vision_result",
        "_render_config", "_render_result", "_render_timeline_row", "_reply_path_report",
        "_room_obj", "_set_daily_call_cap", "_status_section", "_suggest_command",
        "_vision_source", "_vision_tool_call", "_vision_tools", "_voice_data_dir",
        "_voice_read_key_file", "_voice_stt_from_tools", "_voice_think_runtime", "_work_from_json",
        "accent", "cli_command_lane", "color_enabled", "command_index",
        "dim", "dispatch_many", "err", "icon",
        "info", "kv", "main", "ok",
        "parse_cli_args", "register_command", "run_command_string", "set_no_color",
        "spinner", "stylize", "title", "warn",
    }),
    "nomorals/cmdline/commands/__init__.py": frozenset({
        "_BuildersBuildBackend", "_VIDEO_EXTS", "_cli_command_help", "_cli_overview",
        "_cli_subparsers", "_cmd_account", "_cmd_airports", "_cmd_apps",
        "_cmd_arena", "_cmd_arena_research", "_cmd_artist", "_cmd_ask",
        "_cmd_autonomy", "_cmd_av", "_cmd_backup", "_cmd_bench",
        "_cmd_benchmark", "_cmd_bet", "_cmd_book", "_cmd_books",
        "_cmd_brain", "_cmd_braineval", "_cmd_briefing", "_cmd_build",
        "_cmd_burn", "_cmd_captcha", "_cmd_cards", "_cmd_cipher",
        "_cmd_code", "_cmd_code_review", "_cmd_code_run", "_cmd_code_test",
        "_cmd_commands", "_cmd_commitments", "_cmd_community", "_cmd_completion",
        "_cmd_connectors", "_cmd_consensus", "_cmd_consent", "_cmd_control",
        "_cmd_cookies", "_cmd_crack", "_cmd_data", "_cmd_decisions",
        "_cmd_decode", "_cmd_deliver", "_cmd_digest", "_cmd_doctor",
        "_cmd_evidence", "_cmd_exec", "_cmd_family", "_cmd_file",
        "_cmd_finance", "_cmd_flight", "_cmd_focus", "_cmd_fonts",
        "_cmd_fx", "_cmd_goal", "_cmd_golden", "_cmd_groups",
        "_cmd_health", "_cmd_help", "_cmd_household", "_cmd_hub",
        "_cmd_iddocs", "_cmd_idea", "_cmd_immune", "_cmd_improve",
        "_cmd_inbox", "_cmd_integrations", "_cmd_kg", "_cmd_learn",
        "_cmd_legal", "_cmd_life", "_cmd_maps", "_cmd_matching",
        "_cmd_media", "_cmd_media_convert", "_cmd_media_edit", "_cmd_media_jobs",
        "_cmd_media_probe", "_cmd_media_wait", "_cmd_memory", "_cmd_memory_action",
        "_cmd_mind", "_cmd_mission", "_cmd_missions", "_cmd_model_broker",
        "_cmd_models", "_cmd_models_doctor", "_cmd_money", "_cmd_monitor",
        "_cmd_museum", "_cmd_music", "_cmd_native", "_cmd_offline",
        "_cmd_organs", "_cmd_osint", "_cmd_owner", "_cmd_paper_graph",
        "_cmd_partner_ask", "_cmd_people", "_cmd_plan", "_cmd_planning",
        "_cmd_power", "_cmd_prefs", "_cmd_project", "_cmd_proxy",
        "_cmd_queue", "_cmd_readpaper", "_cmd_reason", "_cmd_recover",
        "_cmd_render", "_cmd_research_loop", "_cmd_room", "_cmd_run",
        "_cmd_sandbox", "_cmd_scholar", "_cmd_sent", "_cmd_serve",
        "_cmd_setup", "_cmd_simulate", "_cmd_skill", "_cmd_skill_pkg",
        "_cmd_snapshot", "_cmd_soundscape", "_cmd_soundtrack", "_cmd_sources",
        "_cmd_status", "_cmd_storage", "_cmd_stream", "_cmd_structure",
        "_cmd_studio", "_cmd_swarm", "_cmd_timeline", "_cmd_tools",
        "_cmd_trade", "_cmd_train", "_cmd_trendops", "_cmd_trial",
        "_cmd_tui", "_cmd_update", "_cmd_vision", "_cmd_voice",
        "_cmd_voice_call", "_cmd_voice_catalogue_list", "_cmd_voice_clone", "_cmd_voice_consent",
        "_cmd_voice_current", "_cmd_voice_decrypt", "_cmd_voice_describe", "_cmd_voice_fetch",
        "_cmd_voice_listen", "_cmd_voice_purge", "_cmd_voice_rm", "_cmd_voice_say",
        "_cmd_voice_stats", "_cmd_voice_transcribe", "_cmd_voice_transcript", "_cmd_voice_use",
        "_cmd_watch", "_cmd_weather", "_cmd_why", "_cmd_workflow",
        "_cmd_workspace", "_cmd_zip", "_confirm", "_critic_verdict",
        "_critique_from_json", "_dispatch_tui_command", "_env_update_home", "_inbox_obj",
        "_is_video_file", "_media_call", "_media_tools", "_print_vision_result",
        "_render_result", "_render_timeline_row", "_reply_path_report", "_room_obj",
        "_set_daily_call_cap", "_status_section", "_vision_source", "_vision_tool_call",
        "_vision_tools", "_voice_data_dir", "_voice_read_key_file", "_voice_stt_from_tools",
        "_voice_think_runtime", "_work_from_json",
    }),
    "nomorals/cmdline/dispatch.py": frozenset({
        "CLI_ALIASES", "RedactionFilter", "_cmd_account", "_cmd_agency",
        "_cmd_agent", "_cmd_airports", "_cmd_analytics", "_cmd_anime",
        "_cmd_apk", "_cmd_apps", "_cmd_archives", "_cmd_arena",
        "_cmd_arena_research", "_cmd_artist", "_cmd_ask", "_cmd_assets",
        "_cmd_audio", "_cmd_autonomy", "_cmd_av", "_cmd_backup",
        "_cmd_bench", "_cmd_benchmark", "_cmd_bet", "_cmd_book",
        "_cmd_books", "_cmd_brain", "_cmd_braineval", "_cmd_breach",
        "_cmd_briefing", "_cmd_browse", "_cmd_build", "_cmd_burn",
        "_cmd_camwall", "_cmd_captcha", "_cmd_cards", "_cmd_careers",
        "_cmd_characters", "_cmd_chat", "_cmd_ci", "_cmd_cipher",
        "_cmd_cloudcam", "_cmd_code", "_cmd_cognition", "_cmd_commands",
        "_cmd_commerce", "_cmd_commitments", "_cmd_community", "_cmd_completion",
        "_cmd_compute", "_cmd_computer", "_cmd_connectors", "_cmd_consensus",
        "_cmd_consent", "_cmd_console", "_cmd_context", "_cmd_control",
        "_cmd_cookies", "_cmd_core", "_cmd_crack", "_cmd_craft",
        "_cmd_data", "_cmd_datasci", "_cmd_db", "_cmd_decisions",
        "_cmd_decode", "_cmd_deep_eval", "_cmd_deliver", "_cmd_desk",
        "_cmd_devask", "_cmd_digest", "_cmd_doc", "_cmd_doctor",
        "_cmd_engage", "_cmd_env", "_cmd_errors", "_cmd_evidence",
        "_cmd_exec", "_cmd_explain", "_cmd_extensions", "_cmd_facemcap",
        "_cmd_facemesh", "_cmd_failures", "_cmd_family", "_cmd_fed",
        "_cmd_fedban", "_cmd_file", "_cmd_finance", "_cmd_fleet",
        "_cmd_flight", "_cmd_fmt", "_cmd_focus", "_cmd_fonts",
        "_cmd_fx", "_cmd_g2p", "_cmd_game", "_cmd_goal",
        "_cmd_goals", "_cmd_godtier", "_cmd_golden", "_cmd_graph",
        "_cmd_groups", "_cmd_hardware", "_cmd_heal", "_cmd_health",
        "_cmd_help", "_cmd_hijack_guard", "_cmd_host", "_cmd_household",
        "_cmd_hub", "_cmd_hubserver", "_cmd_i18n", "_cmd_iddocs",
        "_cmd_idea", "_cmd_immune", "_cmd_impossible", "_cmd_improve",
        "_cmd_inbox", "_cmd_installed", "_cmd_integrations", "_cmd_kg",
        "_cmd_kinect", "_cmd_ladder", "_cmd_learn", "_cmd_ledger",
        "_cmd_legacy", "_cmd_legal", "_cmd_life", "_cmd_location",
        "_cmd_maps", "_cmd_marketing", "_cmd_markets", "_cmd_matching",
        "_cmd_mcp", "_cmd_media", "_cmd_memory", "_cmd_menu",
        "_cmd_mesh", "_cmd_mind", "_cmd_mission", "_cmd_missions",
        "_cmd_mocap", "_cmd_model_broker", "_cmd_models", "_cmd_models_doctor",
        "_cmd_money", "_cmd_monitor", "_cmd_museum", "_cmd_museum_failures",
        "_cmd_music", "_cmd_native", "_cmd_notify", "_cmd_offline",
        "_cmd_organs", "_cmd_os", "_cmd_osint", "_cmd_outcomes",
        "_cmd_owner", "_cmd_paper_graph", "_cmd_partner", "_cmd_pattern",
        "_cmd_people", "_cmd_plan", "_cmd_planning", "_cmd_plugin",
        "_cmd_power", "_cmd_prefs", "_cmd_profile", "_cmd_project",
        "_cmd_prompt", "_cmd_property", "_cmd_proxy", "_cmd_publicface",
        "_cmd_pulse", "_cmd_pulses", "_cmd_pump", "_cmd_queue",
        "_cmd_re", "_cmd_readpaper", "_cmd_reason", "_cmd_recover",
        "_cmd_recruit", "_cmd_redteam", "_cmd_regex", "_cmd_render",
        "_cmd_repair", "_cmd_repo", "_cmd_research_loop", "_cmd_retrieval",
        "_cmd_robot", "_cmd_room", "_cmd_run", "_cmd_sandbox",
        "_cmd_scam", "_cmd_sceneproject", "_cmd_schedule", "_cmd_scholar",
        "_cmd_search", "_cmd_sec", "_cmd_security", "_cmd_sent",
        "_cmd_sentence", "_cmd_serve", "_cmd_session", "_cmd_setup",
        "_cmd_show", "_cmd_shows", "_cmd_simulate", "_cmd_skill",
        "_cmd_skill_pkg", "_cmd_smarthome", "_cmd_snapshot", "_cmd_soundscape",
        "_cmd_soundtrack", "_cmd_sources", "_cmd_status", "_cmd_storage",
        "_cmd_stream", "_cmd_structure", "_cmd_studio", "_cmd_swarm",
        "_cmd_sync", "_cmd_sysprofile", "_cmd_ticket", "_cmd_tier0_rollback",
        "_cmd_timeline", "_cmd_tools", "_cmd_trace", "_cmd_trade",
        "_cmd_train", "_cmd_travel", "_cmd_trendops", "_cmd_trial",
        "_cmd_trigger", "_cmd_tui", "_cmd_update", "_cmd_verification",
        "_cmd_verify_matrix", "_cmd_vision", "_cmd_visuals", "_cmd_voice",
        "_cmd_vtuber", "_cmd_watch", "_cmd_weather", "_cmd_webgame",
        "_cmd_why", "_cmd_wiki", "_cmd_wisdom", "_cmd_workflow",
        "_cmd_workspace", "_cmd_workspace_home", "_cmd_zip", "_emit",
        "_parser", "_style", "cmd_animato", "cmd_board",
        "cmd_director", "cmd_download", "cmd_imggen", "cmd_scene",
        "cmd_shorts", "cmd_video", "get_logger", "setup_logging",
    }),
    "nomorals/codews/__init__.py": frozenset({
        "CAPABILITIES", "CodewsPipeline", "SPECIALISTS", "TOOL_SPEC",
        "batch_jobs", "capability_matrix", "codews_sizing", "department_status",
        "doctor", "health", "learning_stats", "metrics",
        "qa_self_check", "record_codews_outcome", "run_codews_department", "run_job",
        "self_test", "specialist_registry", "speed_proof", "synthetic_jobs",
        "workspace_snapshot",
    }),
    "nomorals/cognition/__init__.py": frozenset({
        "CognitionLedger", "DEPARTMENT", "SPECIALISTS", "TOOL_SPEC",
        "catalog", "cognition_health", "dispatch_batch", "doctor",
        "learning_stats", "metrics", "qa_self_check", "record_outcome",
        "register_tool", "self_proof",
    }),
    "nomorals/compat/__init__.py": frozenset({
        "capture_snapshot", "diff_snapshots", "environment_report", "readiness",
        "remediation_plan", "snapshot_history",
    }),
    "nomorals/computer/__init__.py": frozenset({
        "department", "failures", "loop", "protocol",
        "provision", "screen_join", "service", "sessions",
        "watch",
    }),
    "nomorals/console/__init__.py": frozenset({
        "EventBuffer", "GodConsole", "InputLine", "department",
    }),
    "nomorals/craft/__init__.py": frozenset({
        "CraftGraph", "CraftGraphEdge", "CraftGraphNode", "GraphEdge",
        "GraphNode", "NODE_KINDS", "craft_capability_matrix", "craft_health",
        "project_graph", "record_craft_outcome",
    }),
    "nomorals/craftlibs/__init__.py": frozenset({
        "CAPABILITIES", "CraftlibsPipeline", "SPECIALISTS", "TOOL_SPEC",
        "ai_check", "capability_matrix", "codec_roundtrip", "craftlibs_sizing",
        "department_status", "doctor", "health", "i18n_check",
        "learning_stats", "metrics", "noise_sample", "parity_check",
        "pdf_check", "qa_self_check", "record_craftlibs_outcome", "run_craftlibs_department",
        "run_job", "run_many", "self_test", "specialist_registry",
        "speed_proof", "synthetic_jobs",
    }),
    "nomorals/device_takeover/__init__.py": frozenset({
        "apps", "benchmark", "browser_host", "commands",
        "department", "deployment", "devices", "drivers",
        "errors", "games", "host", "inputs",
        "loop", "provision", "sovereignty", "vision",
    }),
    "nomorals/goals/__init__.py": frozenset({
        "GOALS_SPECIALISTS", "batch_check_in", "batch_create", "batch_update_progress",
        "goals_health", "goals_learning_stats", "goals_metrics", "goals_qa_self_check",
        "integrity_audit", "repair_goals_store", "stale_sweep",
    }),
    "nomorals/integrations/__init__.py": frozenset({
        "ControlGate", "ControlNotEnabledError", "HomeBackend", "HomeDevice",
        "RazberryBackend", "SpeechToText", "TranscriptionResult", "WemoBackend",
        "department", "expose", "home", "integrations_catalog",
        "integrations_dispatch_batch", "integrations_doctor", "integrations_health", "integrations_learning_stats",
        "integrations_self_proof", "make_calendar", "make_email", "make_home_twin",
        "make_naija_shopping", "make_payments", "make_shopping", "make_smart_home",
        "sentinel_bridge",
    }),
    "nomorals/learning/__init__.py": frozenset({
        "CAPABILITIES", "LearningPipeline", "SPECIALISTS", "TOOL_SPEC",
        "capability_matrix", "department_status", "doctor", "health",
        "learning_sizing", "learning_stats", "metrics", "qa_self_check",
        "record_learning_outcome", "run_learning_department", "self_test", "specialist_registry",
        "speed_proof", "teach", "teach_many",
    }),
    "nomorals/media/__init__.py": MEDIA_SUBPACKAGES | MEDIA_TOP_MODULES,
    "nomorals/media/contentops/publish/__init__.py": frozenset({
        "MetaPublisher", "PublishLedger", "TikTokPublisher", "XPublisher",
        "YouTubePublisher",
    }),
    "nomorals/media/imggen/__init__.py": frozenset({
        "ImageDocument", "MaskProvisionFlow", "MaskRef",
    }),
    "nomorals/media_edit/__init__.py": frozenset({
        "CV_FILTERS", "CV_FILTER_BACKENDS", "apply_filter_to_video", "boomerang",
        "chroma_key", "create_timelapse", "cv2_available", "cv_extract_frames",
        "cv_ops", "denoise_video", "find_blurry_frames", "frame_diff_highlights",
        "freeze_frame", "grab_frame_at", "kenburns", "motion_heatmap",
        "pip", "reverse_video", "slideshow", "slow_motion",
        "split_on_scenes", "stabilize_basic",
    }),
    "nomorals/missions/__init__.py": frozenset({
        "MissionPipeline", "PlanVerdict", "VerdictStep", "execute_verdict",
        "missions_department_health", "missions_department_status", "missions_sizing", "record_mission_outcome",
        "resume_parallel", "run_missions_department", "verdict_from_steps",
    }),
    "nomorals/music/__init__.py": frozenset({
        "AFROBEATS_FORM", "DownloadRecord", "DownloadStore", "HtmlCanvasDept",
        "LYRIC_FORMS", "LyricVideoPipeline", "MusicSettings", "PerformerDept",
        "PerformerState", "PersonalListStore", "RecentPlays", "SearchResult",
        "ShaderDept", "ShuffleDeck", "Track", "TrackMessageRegistry",
        "UnifiedSearch", "best_match", "build_lyric_video", "check_lyric_form",
        "choose_ambiguous", "count_syllables", "find_similar", "list_variants",
        "lyrics_for", "music_capability_matrix", "music_health", "music_settings",
        "parse_ambiguous_mode", "preview_for", "rank_candidates", "record_music_outcome",
        "render_album", "render_lyric_form", "render_variant", "score_candidate",
        "unified_search", "write_lyrics",
    }),
    "nomorals/native/__init__.py": frozenset({
        "bpe_encode_batch", "dot_batch", "kernel_status", "mem_batch",
        "normalize_batch", "topk_batch", "verify_kernels",
    }),
    "nomorals/partner/__init__.py": frozenset({
        "PartnerCorePipeline", "partner_department_health", "run_partner_department", "score_affect_batch",
    }),
    "nomorals/power/__init__.py": frozenset({
        "CAPABILITIES", "PowerPipeline", "SPECIALISTS", "TOOL_SPEC",
        "capability_matrix", "department_status", "dispatch_many", "doctor",
        "health", "learning_stats", "metrics", "power_sizing",
        "qa_self_check", "record_power_outcome", "run_power_department", "self_test",
        "specialist_registry", "speed_proof", "synthetic_monitor", "synthetic_scheduler",
        "synthetic_status",
    }),
    "nomorals/preferences/__init__.py": frozenset({
        "CAPABILITIES", "PreferencesPipeline", "SPECIALISTS", "TOOL_SPEC",
        "batch_rank", "batch_record", "capability_matrix", "department_status",
        "doctor", "health", "learning_stats", "metrics",
        "preferences_sizing", "qa_self_check", "record_preferences_outcome", "run_preferences_department",
        "self_test", "specialist_registry", "speed_proof", "synthetic_taste",
        "teach_and_rank",
    }),
    "nomorals/property/__init__.py": frozenset({
        "CAPABILITIES", "PropertyPipeline", "SPECIALISTS", "TOOL_SPEC",
        "assess_listing", "assess_many", "capability_matrix", "cross_listing_groups",
        "department_status", "doctor", "health", "learning_stats",
        "metrics", "property_sizing", "qa_self_check", "record_property_outcome",
        "run_property_department", "self_test", "specialist_registry", "speed_proof",
    }),
    "nomorals/scheduler/__init__.py": frozenset({
        "CONDITION_OPS", "CronNeverMatchesError", "CronParser", "CronSpec",
        "CronTimezoneError", "RRule", "describe_cron", "describe_rrule",
        "evaluate_conditions", "fmt_next", "inspect_cron", "next_cron",
        "next_n_cron", "parse_cron", "parse_natural_datetime", "parse_natural_schedule",
        "parse_quiet_hours", "parse_rrule", "parse_rrule_set", "prev_cron",
        "quiet_shift", "validate_cron",
    }),
    "nomorals/sources/__init__.py": frozenset({
        "SOURCES_SPECIALISTS", "refresh_all", "sources_department_main", "sources_health",
        "sources_learning_stats", "sources_metrics", "sources_parallel_map", "sources_qa_self_check",
        "sources_record_outcome",
    }),
    "nomorals/voice/vits/__init__.py": frozenset({
        "SynthesizerTrn", "VITSBackend", "VITSFrontend", "VITSTrainer",
        "export_torchscript", "list_vits_models", "train_from_config", "vits_model_dir",
    }),
    "nomorals/voice/vits/moji/__init__.py": frozenset({
        "TorchMoji",
    }),
}

#: (relpath, class) Class-level instance fallbacks -- ``def
#: __getattr__(self, ...)`` inside a class, not PEP 562. Pinned so a
#: new one is noticed; neither leg asserts anything about them.
CLASS_FALLBACKS: frozenset[tuple[str, str]] = frozenset({
    ("nomorals/agents/context.py", "_LazyAgentScheduler"),
    ("nomorals/browser/shared_tab.py", "SharedTab"),
    ("nomorals/cognition/ledger_ext.py", "ExtendedRepresentationLedger"),
    ("nomorals/media/downloader.py", "_RenderedCaptureTab"),
    ("nomorals/storage/db.py", "AsyncDatabase"),
    ("nomorals/tools/finance.py", "_ContextBoundRegistry"),
    ("nomorals/device_takeover/commands.py", "UnboundBrowserLeg"),
    ("nomorals/device_takeover/drivers.py", "UnboundDriver"),
    ("nomorals/device_takeover/host.py", "UnboundHostLeg"),
})

# ---------------------------------------------------------------------------
# Live scan: names served by module-level __getattr__ defs
# ---------------------------------------------------------------------------

def _literal_names(node: ast.AST) -> set[str]:
    """String values of a Tuple/Set/List/Dict literal (dict -> keys),
    or of a frozenset(...) call wrapping one."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == "frozenset" and node.args:
        return _literal_names(node.args[0])
    out: set[str] = set()
    if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                out.add(elt.value)
    elif isinstance(node, ast.Dict):
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                out.add(key.value)
    return out


def _module_assignments(tree: ast.Module) -> dict[str, set[str]]:
    """Top-level NAME -> literal names for collection assigns."""
    out: dict[str, set[str]] = {}
    for node in tree.body:
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and value is not None:
            names = _literal_names(value)
            if names:
                out[target.id] = names
    return out


def _served_names(path: Path) -> set[str]:
    """Names served by the module-level ``__getattr__`` in ``path``.

    Handles ``name == "X"``, ``name in ("X", ...)``, ``name in NAME``
    / ``NAME.get(name)`` / ``NAME[name]`` where NAME is a module-level
    or function-local literal collection. ``nomorals/media/__init__.py``
    is special-cased: its names come from ``standalone.SUBPACKAGES``
    plus the top-level ``*.py`` stems in ``nomorals/media/`` (its
    ``_MEDIA_MODULES`` is a directory listing, not a literal).
    """
    src = path.read_text(errors="replace")
    tree = ast.parse(src)
    if path == PKG / "media" / "__init__.py":
        sub = PKG / "media" / "standalone.py"
        sub_tree = ast.parse(sub.read_text(errors="replace"))
        subs: set[str] = set()
        for node in sub_tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                    and node.target.id == "SUBPACKAGES":
                subs |= _literal_names(node.value) if node.value else set()
        stems = {
            p.stem for p in (PKG / "media").glob("*.py")
            if not p.name.startswith("_")
        }
        return subs | stems
    mod_assigns = _module_assignments(tree)
    names: set[str] = set()
    for node in tree.body:
        if not (isinstance(node, ast.FunctionDef) and node.name == "__getattr__"):
            continue
        param = node.args.args[0].arg if node.args.args else "name"
        local_assigns: dict[str, set[str]] = {}
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign) and len(sub.targets) == 1:
                tgt = sub.targets[0]
                if isinstance(tgt, ast.Name):
                    got = _literal_names(sub.value)
                    if got:
                        local_assigns[tgt.id] = got
        assigns = {**mod_assigns, **local_assigns}
        for sub in ast.walk(node):
            if isinstance(sub, ast.Compare):
                left = sub.left
                for op, comp in zip(sub.ops, sub.comparators, strict=False):
                    if isinstance(op, ast.Eq):
                        for side in (left, comp):
                            if isinstance(side, ast.Constant) \
                                    and isinstance(side.value, str):
                                other = comp if side is left else left
                                if isinstance(other, ast.Name) and other.id == param:
                                    names.add(side.value)
                    elif isinstance(op, ast.In) and isinstance(left, ast.Name) \
                            and left.id == param:
                        names |= _literal_names(comp)
                        if isinstance(comp, ast.Name) and comp.id in assigns:
                            names |= assigns[comp.id]
            elif isinstance(sub, ast.Call):
                func = sub.func
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr == "get"
                    and isinstance(func.value, ast.Name)
                    and func.value.id in assigns
                    and sub.args
                    and isinstance(sub.args[0], ast.Name)
                    and sub.args[0].id == param
                ):
                    names |= assigns[func.value.id]
            elif isinstance(sub, ast.Subscript) and (
                isinstance(sub.value, ast.Name)
                and sub.value.id in assigns
                and isinstance(sub.slice, ast.Name)
                and sub.slice.id == param
            ):
                names |= assigns[sub.value.id]
    return names


def _getattr_facts(path: Path, raw: bytes):
    """[served names, class fallbacks] for one __getattr__ file.

    Cached per file via core.source_index (wave 68).  The media
    package's served set also depends on standalone.py and the
    directory listing, so it is stored empty here and computed
    live by the scan — never served stale from this cache.
    """
    text = raw.decode("utf-8", errors="replace")
    if "__getattr__" not in text:
        return None
    tree = ast.parse(text)
    served: set[str] = set()
    fallbacks: set[str] = set()
    has_module_getattr = False
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "__getattr__":
            has_module_getattr = True
            if path != PKG / "media" / "__init__.py":
                served |= _served_names(path)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, ast.FunctionDef) \
                        and child.name == "__getattr__":
                    fallbacks.add(node.name)
    if not served and not fallbacks and \
            path != PKG / "media" / "__init__.py":
        # A module-level __getattr__ serving no literal names
        # still counts as a site only through its served names;
        # with none, it contributes nothing (old behaviour).
        return None
    return [sorted(served), sorted(fallbacks),
            has_module_getattr]


def _scan_getattr_sites() -> tuple[set[tuple[str, str]], set[tuple[str, str]],
                                   set[tuple[str, str]]]:
    """Live scan of every ``__getattr__`` in ``nomorals/``.

    Returns (lazy-constant (module, name) pairs, lazy-import (module,
    name) pairs, class-fallback (module, class) pairs). Only files
    whose text mentions ``__getattr__`` are parsed — per-file
    facts cached via core.source_index, so a warm scan stats
    instead of re-reading the package (wave 68).
    """
    import re

    from nomorals.core.source_index import cached_file_facts, python_files

    facts = cached_file_facts(
        "lazy-getattr-sites", REPO_ROOT, python_files(PKG),
        prefilter=re.compile(rb"__getattr__"), extract=_getattr_facts)
    constants: set[tuple[str, str]] = set()
    imports: set[tuple[str, str]] = set()
    fallbacks: set[tuple[str, str]] = set()
    for rel, (served, classes, has_getattr) in facts.items():
        if rel == "nomorals/media/__init__.py" and has_getattr:
            served = sorted(_served_names(PKG / "media" / "__init__.py"))
        for name in served:
            pair = (rel, name)
            if rel in LAZY_CONSTANTS:
                constants.add(pair)
            elif rel in LAZY_IMPORTS:
                imports.add(pair)
            else:
                # A module-level __getattr__ in a module the pin
                # does not know: record it under its own module
                # so the inventory test fails on it.
                imports.add(pair)
        for cls in classes:
            fallbacks.add((rel, cls))
    return constants, imports, fallbacks


# ---------------------------------------------------------------------------
# Static scan: freezing patch sites on lazy names
# ---------------------------------------------------------------------------

#: All served names, for the freeze scan: constants + lazy imports.
LAZY_MODULES: dict[str, frozenset[str]] = {
    **LAZY_CONSTANTS,
    **LAZY_IMPORTS,
}
LAZY_DOTTED: dict[str, frozenset[str]] = {
    rel[:-3].replace("/", ".").replace(".__init__", ""): names
    for rel, names in LAZY_MODULES.items()
}


def _dotted_prefixes() -> set[str]:
    """Every dotted prefix of every lazy module, e.g.
    ``nomorals.media`` for ``nomorals.media.contentops.publish`` --
    a file importing the module in any form mentions one."""
    out: set[str] = set()
    for dotted in LAZY_DOTTED:
        parts = dotted.split(".")
        for i in range(2, len(parts) + 1):
            out.add(".".join(parts[:i]))
    return out


def _candidate_files() -> list[Path]:
    """Files that could contain a freezing site (text pre-filter, so
    the AST pass stays fast): they mention ``setattr`` or ``__dict__``
    or a lazy-constant name or a lazy-module import path.

    The needle set is hashed into the cache namespace and the
    per-file verdict cached via core.source_index (wave 68):
    re-reading tests+package to substring-search ~200 needles
    was the other half of this file's recorded 106 s.
    """
    import hashlib
    import re

    from nomorals.core.source_index import cached_file_facts, python_files

    const_names = {n for names in LAZY_CONSTANTS.values() for n in names}
    needles = sorted({"setattr", "__dict__"} | const_names
                     | _dotted_prefixes())
    digest = hashlib.sha256(
        "\0".join(needles).encode()).hexdigest()[:12]
    paths = python_files(TESTS_DIR) + python_files(PKG)
    facts = cached_file_facts(
        f"lazy-freeze-candidates-{digest}", REPO_ROOT, paths,
        prefilter=re.compile(
            rb"(?:" + b"|".join(re.escape(n.encode()) for n in needles)
            + rb")"),
        extract=lambda _p, raw: True)
    return [p for p in paths
            if p.relative_to(REPO_ROOT).as_posix() in facts]


def _alias_map(tree: ast.Module) -> dict[str, str]:
    """Local name -> dotted module path for imports in this file."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    out[alias.asname] = alias.name
                else:
                    out[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            if node.module is None:
                continue
            for alias in node.names:
                out[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return out


def _resolve_target(node: ast.AST, aliases: dict[str, str]) -> tuple[str, list[str]] | None:
    """Resolve a Name/Attribute chain to (dotted base, rest attrs).

    The root name must be an import alias; the dotted base is the
    alias's module path plus any further chain elements consumed as
    module path only when they extend the alias (they do not -- the
    rest is returned for the caller to interpret).
    """
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if not isinstance(cur, ast.Name):
        return None
    parts.append(cur.id)
    parts.reverse()
    root = parts[0]
    if root not in aliases:
        return None
    return (aliases[root], parts[1:])


def _freezing_facts(_path: Path, raw: bytes):
    """Potential freezing sites in one file, unfiltered:
    [[lineno, mechanism, module, attr-or-None], ...], or
    {"syntax": True}.  Filtering against LAZY_DOTTED happens in
    the scan, live, so pin edits never serve stale verdicts;
    the AST walk itself is cached per file (wave 68: parsing
    every candidate file per run was ~100 s of setup)."""
    hits: list = []

    def check(_path, lineno, mechanism, mod_dotted, attr):
        hits.append([lineno, mechanism, mod_dotted, attr])

    try:
        tree = ast.parse(raw.decode("utf-8", errors="replace"))
    except SyntaxError:
        return {"syntax": True}
    aliases = _alias_map(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            is_mp_setattr = False
            if isinstance(func, ast.Attribute) and func.attr == "setattr":
                val = func.value
                if isinstance(val, ast.Name) and val.id in ("monkeypatch", "mp"):
                    is_mp_setattr = True
                elif isinstance(val, ast.Call):
                    inner = val.func
                    if (isinstance(inner, ast.Attribute)
                            and inner.attr == "MonkeyPatch") or (
                            isinstance(inner, ast.Name)
                            and inner.id == "MonkeyPatch"):
                        is_mp_setattr = True
            is_bare_setattr = isinstance(func, ast.Name) and func.id == "setattr"
            if not (is_mp_setattr or is_bare_setattr):
                continue
            mechanism = "monkeypatch.setattr" if is_mp_setattr else "setattr"
            args = node.args
            if not args:
                continue
            first = args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                dotted = first.value
                if "." in dotted:
                    mod, _, attr = dotted.rpartition(".")
                    check(_path, node.lineno, mechanism + " (string form)", mod, attr)
                continue
            res = _resolve_target(first, aliases)
            if res is None:
                continue
            mod_dotted, rest = res
            attr: str | None = None
            known = False
            if len(args) >= 2 and isinstance(args[1], ast.Constant) \
                    and isinstance(args[1].value, str):
                attr, known = args[1].value, True
            elif rest:
                if len(rest) > 1:
                    continue
                attr, known = rest[-1], True
            if not known:
                check(_path, node.lineno, mechanism, mod_dotted, None)
            else:
                check(_path, node.lineno, mechanism, mod_dotted, attr)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for tgt in targets:
                if isinstance(tgt, ast.Attribute):
                    res = _resolve_target(tgt.value, aliases)
                    if res is None:
                        continue
                    mod_dotted, rest = res
                    if rest:
                        continue
                    check(_path, node.lineno, "plain assignment",
                          mod_dotted, tgt.attr)
                elif isinstance(tgt, ast.Subscript):
                    val = tgt.value
                    if isinstance(val, ast.Attribute) and val.attr == "__dict__":
                        res = _resolve_target(val.value, aliases)
                        if res is None:
                            continue
                        mod_dotted, rest = res
                        if rest:
                            continue
                        sl = tgt.slice
                        attr = sl.value if isinstance(sl, ast.Constant) else None
                        check(_path, node.lineno, "__dict__ subscript assignment",
                              mod_dotted, attr)
    return hits or None


def _scan_freezing_sites() -> list[str]:
    """Every freezing patch site on a lazy name, as ``file:line`` notes.

    Freezing mechanisms: ``monkeypatch.setattr`` (``mp.`` alias,
    ``MonkeyPatch().setattr``, string-target form), bare
    ``setattr(...)``, plain assignment to a lazy name, ``__dict__``
    subscript assignment. ``mock.patch`` / ``mock.patch.object`` /
    ``mocker.patch`` are safe and never flagged.
    """
    from nomorals.core.source_index import cached_file_facts

    facts = cached_file_facts(
        "lazy-freezing-sites", REPO_ROOT, _candidate_files(),
        prefilter=None, extract=_freezing_facts)
    hits: list[str] = []
    for rel, sites in facts.items():
        path = REPO_ROOT / rel
        if isinstance(sites, dict):
            hits.append(
                f"{path}: SYNTAX ERROR (unparsable -- inspect by hand)")
            continue
        for lineno, mechanism, mod_dotted, attr in sites:
            if mod_dotted not in LAZY_DOTTED:
                continue
            if attr is None:
                hits.append(
                    f"{path}:{lineno}: {mechanism} on lazy module "
                    f"{mod_dotted} with UNRESOLVABLE attribute "
                    "(variable name -- prove it safe or convert to "
                    "mock.patch.object)")
            elif attr in LAZY_DOTTED[mod_dotted]:
                hits.append(
                    f"{path}:{lineno}: {mechanism} FREEZES "
                    f"{mod_dotted}.{attr} -- use mock.patch.object")
    return sorted(hits)


# ---------------------------------------------------------------------------
# Fresh-interpreter worker (run as: python test_lazy_constants_guard.py
# --worker <homeA> <homeB>). Prints one JSON line: {"failures": [...],
# "checks": N}. The guard test spawns it with a sacrificial HOME and
# NM_HOME=<homeA>, so it never touches the real home.
# ---------------------------------------------------------------------------

def _rel_to_dotted(rel: str) -> str:
    return rel[:-3].replace("/", ".").replace(".__init__", "")


def _worker_main(home_a: str, home_b: str) -> int:
    import nomorals

    failures: list[str] = []
    checks = 0
    if not str(Path(nomorals.__file__).resolve()).startswith(str(REPO_ROOT.resolve())):
        print(json.dumps({"failures": [
            f"EDITABLE-INSTALL TRAP: nomorals resolves to "
            f"{nomorals.__file__}, not the worktree {REPO_ROOT}"], "checks": 0}))
        return 1
    mods = {}
    for rel in LAZY_CONSTANTS:
        mods[rel] = importlib.import_module(_rel_to_dotted(rel))
    # Phase A: read under NM_HOME=A, absent from __dict__.
    for (rel, name), (subdir, filename) in sorted(EXPECTED_PATH.items()):
        checks += 1
        mod = mods[rel]
        value = getattr(mod, name)
        if name in mod.__dict__:
            failures.append(f"{rel} {name}: in __dict__ after fresh import")
        if value != str(Path(home_a) / subdir / filename):
            failures.append(
                f"{rel} {name}: A-read {value!r} != "
                f"{str(Path(home_a) / subdir / filename)!r}")
    # Outline names follow their env vars live.
    for (rel, name), env_var in sorted(OUTLINE_ENV.items()):
        mod = mods[rel]
        os.environ[env_var] = "111"
        checks += 1
        if getattr(mod, name) != 111:
            failures.append(f"{rel} {name}: did not read {env_var}=111")
        if name in mod.__dict__:
            failures.append(f"{rel} {name}: in __dict__ after fresh import")
        os.environ[env_var] = "222"
        checks += 1
        if getattr(mod, name) != 222:
            failures.append(f"{rel} {name}: did not follow {env_var} 111 -> 222")
    # Phase B: switch NM_HOME, re-read, still lazy and following.
    os.environ["NM_HOME"] = home_b
    for (rel, name), (subdir, filename) in sorted(EXPECTED_PATH.items()):
        checks += 1
        mod = mods[rel]
        value = getattr(mod, name)
        if name in mod.__dict__:
            failures.append(f"{rel} {name}: in __dict__ after NM_HOME switch")
        if value != str(Path(home_b) / subdir / filename):
            failures.append(
                f"{rel} {name}: B-read {value!r} != "
                f"{str(Path(home_b) / subdir / filename)!r}")
    # mock.patch.object leg: wins inside, laziness intact after exit.
    for rel, names in sorted(LAZY_CONSTANTS.items()):
        for name in sorted(names):
            mod = mods[rel]
            checks += 1
            with mock.patch.object(mod, name, "PATCHED"):
                if getattr(mod, name) != "PATCHED":
                    failures.append(f"{rel} {name}: mock.patch.object did not win")
            if name in mod.__dict__:
                failures.append(f"{rel} {name}: in __dict__ after mock.patch.object exit")
            if (rel, name) in EXPECTED_PATH:
                subdir, filename = EXPECTED_PATH[(rel, name)]
                if getattr(mod, name) != str(Path(home_b) / subdir / filename):
                    failures.append(f"{rel} {name}: not lazy after mock.patch.object exit")
            else:
                env_var = OUTLINE_ENV[(rel, name)]
                os.environ[env_var] = "222"
                if getattr(mod, name) != 222:
                    failures.append(f"{rel} {name}: not lazy after mock.patch.object exit")
    print(json.dumps({"failures": failures, "checks": checks}))
    return 1 if failures else 0


class TestLazyConstantsGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Editable-install trap: abort loudly if nomorals resolves to
        # the shared venv's editable install (a different checkout)
        # instead of this worktree -- a guard that checks the wrong
        # tree would pass vacuously.
        import nomorals

        if not str(Path(nomorals.__file__).resolve()).startswith(
                str(REPO_ROOT.resolve())):
            raise AssertionError(
                "EDITABLE-INSTALL TRAP: nomorals resolves to "
                f"{nomorals.__file__}, not the worktree {REPO_ROOT} -- "
                "run pytest from inside the worktree with "
                "PYTHONPATH=<worktree>")
        cls.live_constants, cls.live_imports, cls.live_fallbacks = _scan_getattr_sites()
        cls.freezing_sites = _scan_freezing_sites()

    def test_inventory_matches_live_scan(self):
        """Every served name is pinned, and no pinned name is gone.

        A new lazy constant / lazy import / __getattr__ site fails
        here until it is classified and the pin above is updated.
        """
        pinned_constants = {
            (rel, name) for rel, names in LAZY_CONSTANTS.items() for name in names
        }
        pinned_imports = {
            (rel, name) for rel, names in LAZY_IMPORTS.items() for name in names
        }
        problems: list[str] = []
        missing = pinned_constants - self.live_constants
        if missing:
            problems.append(
                "pinned lazy constants the live scan no longer finds "
                f"(removed or renamed -- drop them from LAZY_CONSTANTS): {sorted(missing)}")
        extra = self.live_constants - pinned_constants
        if extra:
            problems.append(
                "lazy constants the live scan finds but LAZY_CONSTANTS "
                f"does not pin (classify them and add them): {sorted(extra)}")
        missing_imp = pinned_imports - self.live_imports
        if missing_imp:
            problems.append(
                "pinned lazy imports the live scan no longer finds "
                f"(drop them from LAZY_IMPORTS): {sorted(missing_imp)}")
        extra_imp = self.live_imports - pinned_imports
        if extra_imp:
            problems.append(
                "lazy imports the live scan finds but LAZY_IMPORTS does "
                f"not pin (classify them and add them -- an unknown "
                f"module-level __getattr__ also lands here): {sorted(extra_imp)}")
        stale_fallbacks = CLASS_FALLBACKS - self.live_fallbacks
        if stale_fallbacks:
            problems.append(
                "pinned class fallbacks the live scan no longer finds "
                f"(drop them from CLASS_FALLBACKS): {sorted(stale_fallbacks)}")
        extra_fallbacks = self.live_fallbacks - CLASS_FALLBACKS
        if extra_fallbacks:
            problems.append(
                "class-level __getattr__ fallbacks the live scan finds "
                f"but CLASS_FALLBACKS does not pin: {sorted(extra_fallbacks)}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_no_freezing_patch_site(self):
        """No freezing patch site on any lazy name, anywhere.

        ``monkeypatch.setattr`` / bare ``setattr`` / plain assignment
        / ``__dict__`` subscript assignment on a lazy constant or
        lazy-import name freezes it. The safe mechanism is
        ``mock.patch`` / ``mock.patch.object`` -- it is never flagged.
        """
        self.assertEqual(
            self.freezing_sites, [],
            "freezing patch site(s) on lazy name(s) -- convert to "
            "mock.patch.object (slice 166/168 shape):\n"
            + "\n".join(self.freezing_sites))

    def test_lazy_constants_not_frozen_in_process(self):
        """No lazy constant is a real __dict__ attribute in this process.

        This catches a freeze made by an earlier test in the same
        process -- the slice-166 combined-run failure mode. A
        fresh-subprocess-only check would never see it. Reading a
        lazy constant does not freeze it (``__getattr__`` does not
        write to ``__dict__``), so this test itself is side-effect
        free and creates no files.
        """
        frozen: list[str] = []
        for rel, names in sorted(LAZY_CONSTANTS.items()):
            mod = importlib.import_module(_rel_to_dotted(rel))
            for name in sorted(names):
                if name in mod.__dict__:
                    frozen.append(
                        f"{rel} {name}: real __dict__ attribute "
                        f"(value {mod.__dict__[name]!r}) -- a patch site "
                        "froze it earlier in this process")
        self.assertEqual(
            frozen, [],
            "lazy constant(s) frozen in this process:\n" + "\n".join(frozen))

    def test_lazy_constants_follow_home_in_fresh_interpreter(self):
        """Fresh interpreter: constants are lazy and follow NM_HOME.

        One subprocess imports all 18 modules under NM_HOME=A, reads
        every constant (absent from ``__dict__``, value under A),
        switches to NM_HOME=B (values move to B, still absent), and
        proves ``mock.patch.object`` leaves laziness intact after
        exit. Runs under a sacrificial HOME so it never writes to the
        real home.
        """
        with tempfile.TemporaryDirectory(prefix="s169_guard_home_") as home:
            home_a = os.path.join(home, "nmA")
            home_b = os.path.join(home, "nmB")
            env = dict(os.environ)
            env["HOME"] = home
            env["NM_HOME"] = home_a
            env["PYTHONPATH"] = str(REPO_ROOT)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env.pop("NM_BOOKS_ORGANIC_CHAPTERS", None)
            env.pop("NM_BOOKS_ORGANIC_WORDS", None)
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()),
                 "--worker", home_a, home_b],
                env=env, cwd=str(REPO_ROOT),
                capture_output=True, text=True, timeout=300)
            last_line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
            try:
                result = json.loads(last_line)
            except (ValueError, IndexError):
                self.fail(
                    "guard worker produced no JSON result "
                    f"(exit {proc.returncode}, stdout={proc.stdout!r}, "
                    f"stderr={proc.stderr[-2000:]!r})")
            self.assertEqual(
                result["failures"], [],
                "lazy constant(s) not lazy in a fresh interpreter:\n"
                + "\n".join(result["failures"]))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        raise SystemExit(_worker_main(sys.argv[2], sys.argv[3]))
    unittest.main()
