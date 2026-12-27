"""``nm`` entry point: ``main()``, dispatch, session attach, log config.

Boot cost: command handlers are lazy (see ``_LAZY_HANDLERS``) and
Wave 5 made the parser tree lazy too — importing this module imports
no parser/style/logging machinery, ``--help``/``--version`` parse
against the shallow command index, and a known command materialises
only its own subparser builder.  Settings-only
(``needs_context=False``) commands never pay for the ~180 command
modules or ``build_context``.  The chosen command's handler module
imports on first dispatch, in full.
"""

from __future__ import annotations

__all__ = [
    "main",
    "TERMINAL_COMMANDS",
    "run_command_string",
    "cli_command_lane",
    "dispatch_many",
    "reset_shared_dispatcher",
    "_cmd_config",
    "register_command",
]

import argparse
import contextlib
import io
import logging
import shlex
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NamedTuple

# stdlib logger under the same name core.logging_setup.get_logger
# would return — importing logging_setup (and style/emit/parser) is
# deferred to first use so CLI boot stays cheap (wave 5).
_log = logging.getLogger(__name__)


def _parse_args(argv: Any) -> argparse.Namespace:
    """Parse via the lazy parser tree (shallow index for help/version/
    unknown, chosen command's builder only for a real command).  A
    ``_parser`` patched into this module's globals (tests) is honored
    exactly as before."""
    from .parser import _parser as _real_parser
    from .parser import parse_cli_args

    parser_fn = globals().get("_parser")
    if parser_fn is not None and parser_fn is not _real_parser:
        return parser_fn().parse_args(argv)
    return parse_cli_args(argv)


def _setup_logging(level: str) -> None:
    patched = globals().get("setup_logging")
    if patched is not None:
        patched(level, force=True)
        return
    from ..core.logging_setup import setup_logging

    setup_logging(level, force=True)


# ── lazy command handlers ─────────────────────────────────────────────
# Every ``nm`` command handler lives in .commands.<module>; importing
# all ~180 modules at CLI boot made even ``nm --help`` / ``nm config``
# pay for the whole estate.  Handlers now resolve on first use:
# ``_resolve("_cmd_doctor")`` imports exactly that module, caches the
# object in this module's globals (so ``from .dispatch import
# _cmd_doctor`` keeps returning the identical object), and
# ``_CommandSpec.handler`` resolves its stored name the same way.
_LAZY_HANDLERS: dict[str, tuple[str, str]] = {
    "_cmd_account": ("commands.account", "_cmd_account"),
    "_cmd_agency": ("commands.agency", "_cmd_agency"),
    "_cmd_agent": ("commands.agent", "_cmd_agent"),
    "_cmd_airports": ("commands.airports", "_cmd_airports"),
    "_cmd_analytics": ("commands.analytics", "_cmd_analytics"),
    "_cmd_anime": ("commands.anime", "_cmd_anime"),
    "_cmd_apk": ("commands.apk", "_cmd_apk"),
    "_cmd_apps": ("commands.exec", "_cmd_apps"),
    "_cmd_arena": ("commands.games", "_cmd_arena"),
    "_cmd_arena_research": ("commands.research", "_cmd_arena_research"),
    "_cmd_artist": ("commands.media", "_cmd_artist"),
    "_cmd_ask": ("commands.agent", "_cmd_ask"),
    "_cmd_audio": ("commands.audio", "_cmd_audio"),
    "_cmd_autonomy": ("commands.autonomy", "_cmd_autonomy"),
    "_cmd_av": ("commands.av", "_cmd_av"),
    "_cmd_backup": ("commands.backup", "_cmd_backup"),
    "_cmd_bench": ("commands.bench", "_cmd_bench"),
    "_cmd_benchmark": ("commands.benchmark", "_cmd_benchmark"),
    "_cmd_bet": ("commands.bet", "_cmd_bet"),
    "_cmd_book": ("commands.book", "_cmd_book"),
    "_cmd_books": ("commands.books", "_cmd_books"),
    "_cmd_brain": ("commands.brain", "_cmd_brain"),
    "_cmd_braineval": ("commands.braineval", "_cmd_braineval"),
    "_cmd_breach": ("commands.breach", "_cmd_breach"),
    "_cmd_briefing": ("commands.briefing", "_cmd_briefing"),
    "_cmd_browse": ("commands.browse", "_cmd_browse"),
    "_cmd_build": ("commands.builders", "_cmd_build"),
    "_cmd_burn": ("commands.burn", "_cmd_burn"),
    "_cmd_camwall": ("commands.camwall", "_cmd_camwall"),
    "_cmd_calendar": ("commands.calendar", "_cmd_calendar"),
    "_cmd_captcha": ("commands.captcha", "_cmd_captcha"),
    "_cmd_cards": ("commands.cards", "_cmd_cards"),
    "_cmd_characters": ("commands.characters", "_cmd_characters"),
    "_cmd_chat": ("commands.chat", "_cmd_chat"),
    "_cmd_ci": ("commands.tools", "_cmd_ci"),
    "_cmd_cipher": ("commands.security", "_cmd_cipher"),
    "_cmd_cloudcam": ("commands.cloudcam", "_cmd_cloudcam"),
    "_cmd_code": ("commands.code", "_cmd_code"),
    "_cmd_cognition": ("commands.cognition", "_cmd_cognition"),
    "_cmd_commands": ("commands.meta", "_cmd_commands"),
    "_cmd_commerce": ("commands.finance_commerce", "_cmd_commerce"),
    "_cmd_commitments": ("commands.commitments", "_cmd_commitments"),
    "_cmd_community": ("commands.community", "_cmd_community"),
    "_cmd_completion": ("commands.completion", "_cmd_completion"),
    "_cmd_compute": ("commands.compute", "_cmd_compute"),
    "_cmd_computer": ("commands.computer", "_cmd_computer"),
    "_cmd_connectors": ("commands.meta", "_cmd_connectors"),
    "_cmd_consensus": ("commands.consensus", "_cmd_consensus"),
    "_cmd_consent": ("commands.consent", "_cmd_consent"),
    "_cmd_context": ("commands.core_surfaces", "_cmd_context"),
    "_cmd_control": ("commands.control", "_cmd_control"),
    "_cmd_cookies": ("commands.research", "_cmd_cookies"),
    "_cmd_core": ("commands.core_surfaces", "_cmd_core"),
    "_cmd_crack": ("commands.security", "_cmd_crack"),
    "_cmd_craft": ("commands.craft", "_cmd_craft"),
    "_cmd_data": ("commands.data", "_cmd_data"),
    "_cmd_datasci": ("commands.datasci", "_cmd_datasci"),
    "_cmd_db": ("commands.db", "_cmd_db"),
    "_cmd_decisions": ("commands.decisions", "_cmd_decisions"),
    "_cmd_decode": ("commands.security", "_cmd_decode"),
    "_cmd_deep_eval": ("commands.studios", "_cmd_deep_eval"),
    "_cmd_deliver": ("commands.meta", "_cmd_deliver"),
    "_cmd_desk": ("commands.desk", "_cmd_desk"),
    "_cmd_devask": ("commands.devask", "_cmd_devask"),
    "_cmd_digest": ("commands.digest", "_cmd_digest"),
    "_cmd_doc": ("commands.doc", "_cmd_doc"),
    "_cmd_doctor": ("commands.doctor", "_cmd_doctor"),
    "_cmd_engage": ("commands.engage", "_cmd_engage"),
    "_cmd_env": ("commands.env", "_cmd_env"),
    "_cmd_errors": ("commands.errors", "_cmd_errors"),
    "_cmd_evidence": ("commands.evidence", "_cmd_evidence"),
    "_cmd_exec": ("commands.exec", "_cmd_exec"),
    "_cmd_explain": ("commands.explain", "_cmd_explain"),
    "_cmd_extensions": ("commands.extensions", "_cmd_extensions"),
    "_cmd_facemcap": ("commands.facemcap", "_cmd_facemcap"),
    "_cmd_facemesh": ("commands.facemesh", "_cmd_facemesh"),
    "_cmd_failures": ("commands.failures", "_cmd_failures"),
    "_cmd_family": ("commands.family", "_cmd_family"),
    "_cmd_fed": ("commands.fed", "_cmd_fed"),
    "_cmd_fedban": ("commands.fedban", "_cmd_fedban"),
    "_cmd_file": ("commands.file", "_cmd_file"),
    "_cmd_finance": ("commands.finance", "_cmd_finance"),
    "_cmd_fleet": ("commands.fleet", "_cmd_fleet"),
    "_cmd_flight": ("commands.flight", "_cmd_flight"),
    "_cmd_fmt": ("commands.fmt", "_cmd_fmt"),
    "_cmd_focus": ("commands.focus", "_cmd_focus"),
    "_cmd_fonts": ("commands.fonts", "_cmd_fonts"),
    "_cmd_fx": ("commands.fx", "_cmd_fx"),
    "_cmd_g2p": ("commands.g2p", "_cmd_g2p"),
    "_cmd_game": ("commands.game", "_cmd_game"),
    "_cmd_goal": ("commands.goal", "_cmd_goal"),
    "_cmd_goals": ("commands.goals", "_cmd_goals"),
    "_cmd_godtier": ("commands.studios", "_cmd_godtier"),
    "_cmd_ladder": ("commands.studios", "_cmd_ladder"),
    "_cmd_wiki": ("commands.studios", "_cmd_wiki"),
    "_cmd_recruit": ("commands.studios", "_cmd_recruit"),
    "_cmd_golden": ("commands.golden", "_cmd_golden"),
    "_cmd_graph": ("commands.graph", "_cmd_graph"),
    "_cmd_groups": ("commands.groups", "_cmd_groups"),
    "_cmd_hardware": ("commands.hardware", "_cmd_hardware"),
    "_cmd_heal": ("commands.heal", "_cmd_heal"),
    "_cmd_health": ("commands.health", "_cmd_health"),
    "_cmd_personal_health": ("commands.personal", "_cmd_personal_health"),
    "_cmd_personal_finance": ("commands.personal", "_cmd_personal_finance"),
    "_cmd_help": ("commands.meta", "_cmd_help"),
    "_cmd_host": ("commands.host", "_cmd_host"),
    "_cmd_household": ("commands.household", "_cmd_household"),
    "_cmd_hub": ("commands.hub", "_cmd_hub"),
    "_cmd_hubserver": ("commands.hubserver", "_cmd_hubserver"),
    "_cmd_i18n": ("commands.i18n", "_cmd_i18n"),
    "_cmd_iddocs": ("commands.iddocs", "_cmd_iddocs"),
    "_cmd_idea": ("commands.idea", "_cmd_idea"),
    "_cmd_immune": ("commands.immune", "_cmd_immune"),
    "_cmd_impossible": ("commands.impossible", "_cmd_impossible"),
    "_cmd_improve": ("commands.improve", "_cmd_improve"),
    "_cmd_inbox": ("commands.inbox", "_cmd_inbox"),
    "_cmd_installed": ("commands.installed", "_cmd_installed"),
    "_cmd_integrations": ("commands.meta", "_cmd_integrations"),
    "_cmd_kg": ("commands.research", "_cmd_kg"),
    "_cmd_kinect": ("commands.kinect", "_cmd_kinect"),
    "_cmd_learn": ("commands.learn", "_cmd_learn"),
    "_cmd_ledger": ("commands.finance_commerce", "_cmd_ledger"),
    "_cmd_legacy": ("commands.legacy", "_cmd_legacy"),
    "_cmd_legal": ("commands.legal", "_cmd_legal"),
    "_cmd_life": ("commands.life", "_cmd_life"),
    "_cmd_location": ("commands.location", "_cmd_location"),
    "_cmd_maps": ("commands.maps", "_cmd_maps"),
    "_cmd_marketing": ("commands.finance_commerce", "_cmd_marketing"),
    "_cmd_markets": ("commands.markets", "_cmd_markets"),
    "_cmd_matching": ("commands.matching", "_cmd_matching"),
    "_cmd_mcp": ("commands.mcp", "_cmd_mcp"),
    "_cmd_media": ("commands.media", "_cmd_media"),
    "_cmd_memory": ("commands.memory", "_cmd_memory"),
    "_cmd_menu": ("commands.menu", "_cmd_menu"),
    "_cmd_mesh": ("commands.mesh", "_cmd_mesh"),
    "_cmd_mind": ("commands.mind", "_cmd_mind"),
    "_cmd_mission": ("commands.mission", "_cmd_mission"),
    "_cmd_missions": ("commands.missions", "_cmd_missions"),
    "_cmd_mocap": ("commands.mocap", "_cmd_mocap"),
    "_cmd_model_broker": ("commands.models", "_cmd_model_broker"),
    "_cmd_models": ("commands.doctor", "_cmd_models"),
    "_cmd_models_doctor": ("commands.doctor", "_cmd_models_doctor"),
    "_cmd_money": ("commands.money", "_cmd_money"),
    "_cmd_monitor": ("commands.security", "_cmd_monitor"),
    "_cmd_museum": ("commands.museum", "_cmd_museum"),
    "_cmd_music": ("commands.music", "_cmd_music"),
    "_cmd_native": ("commands.native", "_cmd_native"),
    "_cmd_notify": ("commands.notify", "_cmd_notify"),
    "_cmd_offline": ("commands.offline", "_cmd_offline"),
    "_cmd_organs": ("commands.organs", "_cmd_organs"),
    "_cmd_os": ("commands.os", "_cmd_os"),
    "_cmd_osint": ("commands.security", "_cmd_osint"),
    "_cmd_outcomes": ("commands.outcomes", "_cmd_outcomes"),
    "_cmd_owner": ("commands.owner", "_cmd_owner"),
    "_cmd_paper_graph": ("commands.paper_graph", "_cmd_paper_graph"),
    "_cmd_partner": ("commands.partner", "_cmd_partner"),
    "_cmd_pattern": ("commands.pattern", "_cmd_pattern"),
    "_cmd_people": ("commands.people", "_cmd_people"),
    "_cmd_places": ("commands.places", "_cmd_places"),
    "_cmd_plan": ("commands.plan", "_cmd_plan"),
    "_cmd_planning": ("commands.planning", "_cmd_planning"),
    "_cmd_plugin": ("commands.plugin", "_cmd_plugin"),
    "_cmd_power": ("commands.power", "_cmd_power"),
    "_cmd_prefs": ("commands.prefs", "_cmd_prefs"),
    "_cmd_profile": ("commands.profile", "_cmd_profile"),
    "_cmd_project": ("commands.project", "_cmd_project"),
    "_cmd_prompt": ("commands.prompt", "_cmd_prompt"),
    "_cmd_property": ("commands.finance_commerce", "_cmd_property"),
    "_cmd_proxy": ("commands.proxy", "_cmd_proxy"),
    "_cmd_publicface": ("commands.publicface", "_cmd_publicface"),
    "_cmd_pulse": ("commands.pulse", "_cmd_pulse"),
    "_cmd_pulses": ("commands.pulses", "_cmd_pulses"),
    "_cmd_pump": ("commands.pump", "_cmd_pump"),
    "_cmd_queue": ("commands.queue", "_cmd_queue"),
    "_cmd_re": ("commands.re", "_cmd_re"),
    "_cmd_readpaper": ("commands.paper_reader", "_cmd_readpaper"),
    "_cmd_reason": ("commands.partner", "_cmd_reason"),
    "_cmd_recover": ("commands.recover", "_cmd_recover"),
    "_cmd_redteam": ("commands.redteam", "_cmd_redteam"),
    "_cmd_regex": ("commands.regex", "_cmd_regex"),
    "_cmd_render": ("commands.render", "_cmd_render"),
    "_cmd_repair": ("commands.repair", "_cmd_repair"),
    "_cmd_repo": ("commands.repo", "_cmd_repo"),
    "_cmd_research_loop": ("commands.research", "_cmd_research_loop"),
    "_cmd_robot": ("commands.robot", "_cmd_robot"),
    "_cmd_room": ("commands.room", "_cmd_room"),
    "_cmd_run": ("commands.agent", "_cmd_run"),
    "_cmd_sandbox": ("commands.sandbox", "_cmd_sandbox"),
    "_cmd_scam": ("commands.scam", "_cmd_scam"),
    "_cmd_sceneproject": ("commands.sceneproject", "_cmd_sceneproject"),
    "_cmd_schedule": ("commands.schedule", "_cmd_schedule"),
    "_cmd_scholar": ("commands.scholar", "_cmd_scholar"),
    "_cmd_search": ("commands.search", "_cmd_search"),
    "_cmd_sec": ("commands.security", "_cmd_sec"),
    "_cmd_security": ("commands.security", "_cmd_security"),
    "_cmd_sent": ("commands.sent", "_cmd_sent"),
    "_cmd_sentence": ("commands.sentence", "_cmd_sentence"),
    "_cmd_serve": ("commands.serve", "_cmd_serve"),
    "_cmd_session": ("commands.session", "_cmd_session"),
    "_cmd_setup": ("commands.doctor", "_cmd_setup"),
    "_cmd_show": ("commands.show", "_cmd_show"),
    "_cmd_shows": ("commands.shows", "_cmd_shows"),
    "_cmd_simulate": ("commands.games", "_cmd_simulate"),
    "_cmd_skill": ("commands.games", "_cmd_skill"),
    "_cmd_skill_pkg": ("commands.skills", "_cmd_skill_pkg"),
    "_cmd_smarthome": ("commands.smarthome", "_cmd_smarthome"),
    "_cmd_snapshot": ("commands.snapshot", "_cmd_snapshot"),
    "_cmd_soundscape": ("commands.soundscape", "_cmd_soundscape"),
    "_cmd_soundtrack": ("commands.soundtrack", "_cmd_soundtrack"),
    "_cmd_sources": ("commands.sources", "_cmd_sources"),
    "_cmd_status": ("commands.status", "_cmd_status"),
    "_cmd_storage": ("commands.storage", "_cmd_storage"),
    "_cmd_stream": ("commands.stream", "_cmd_stream"),
    "_cmd_structure": ("commands.research", "_cmd_structure"),
    "_cmd_studio": ("commands.media", "_cmd_studio"),
    "_cmd_swarm": ("commands.swarm", "_cmd_swarm"),
    "_cmd_sync": ("commands.sync", "_cmd_sync"),
    "_cmd_sysprofile": ("commands.sysprofile", "_cmd_sysprofile"),
    "_cmd_ticket": ("commands.ticket", "_cmd_ticket"),
    "_cmd_timeline": ("commands.timeline", "_cmd_timeline"),
    "_cmd_tools": ("commands.tools", "_cmd_tools"),
    "_cmd_trace": ("commands.trace", "_cmd_trace"),
    "_cmd_trade": ("commands.trade", "_cmd_trade"),
    "_cmd_train": ("commands.train", "_cmd_train"),
    "_cmd_travel": ("commands.travel", "_cmd_travel"),
    "_cmd_trendops": ("commands.media", "_cmd_trendops"),
    "_cmd_trial": ("commands.games", "_cmd_trial"),
    "_cmd_trigger": ("commands.trigger", "_cmd_trigger"),
    "_cmd_tui": ("commands.tui", "_cmd_tui"),
    "_cmd_update": ("commands.update", "_cmd_update"),
    "_cmd_verify_matrix": ("commands.studios", "_cmd_verify_matrix"),
    "_cmd_tier0_rollback": ("commands.studios", "_cmd_tier0_rollback"),
    "_cmd_museum_failures": ("commands.studios", "_cmd_museum_failures"),
    "_cmd_archives": ("commands.studios", "_cmd_archives"),
    "_cmd_verification": ("commands.studios", "_cmd_verification"),
    "_cmd_console": ("commands.studios", "_cmd_console"),
    "_cmd_careers": ("commands.studios", "_cmd_careers"),
    "_cmd_assets": ("commands.studios", "_cmd_assets"),
    "_cmd_retrieval": ("commands.studios", "_cmd_retrieval"),
    "_cmd_hijack_guard": ("commands.studios", "_cmd_hijack_guard"),
    "_cmd_vision": ("commands.vision", "_cmd_vision"),
    "_cmd_visuals": ("commands.visuals", "_cmd_visuals"),
    "_cmd_voice": ("commands.voice", "_cmd_voice"),
    "_cmd_vtuber": ("commands.vtuber", "_cmd_vtuber"),
    "_cmd_watch": ("commands.security", "_cmd_watch"),
    "_cmd_weather": ("commands.weather", "_cmd_weather"),
    "_cmd_webgame": ("commands.webgame", "_cmd_webgame"),
    "_cmd_why": ("commands.why", "_cmd_why"),
    "_cmd_wisdom": ("commands.wisdom", "_cmd_wisdom"),
    "_cmd_workflow": ("commands.workflow", "_cmd_workflow"),
    "_cmd_workspace": ("commands.workspace", "_cmd_workspace"),
    "_cmd_workspace_home": ("commands.partner", "_cmd_workspace_home"),
    "_cmd_zip": ("commands.meta", "_cmd_zip"),
    "cmd_animato": ("commands.animato", "cmd_animato"),
    "cmd_board": ("commands.board", "cmd_board"),
    "cmd_director": ("commands.director", "cmd_director"),
    "cmd_download": ("commands.video", "cmd_download"),
    "cmd_imggen": ("commands.imggen", "cmd_imggen"),
    "cmd_scene": ("commands.scene", "cmd_scene"),
    "cmd_shorts": ("commands.shorts", "cmd_shorts"),
    "cmd_video": ("commands.video", "cmd_video"),
}


def _resolve(name: str) -> Any:
    """Import (once) and return the lazy command handler ``name``."""
    cached = globals().get(name)
    if cached is not None:
        return cached
    module_name, attr = _LAZY_HANDLERS[name]
    import importlib

    module = importlib.import_module(f".{module_name}", __package__)
    obj = getattr(module, attr)
    globals()[name] = obj
    return obj


# Names that used to import eagerly at dispatch import; they now
# resolve lazily (PEP 562) and cache as the identical objects.
_LAZY_MODULE_ATTRS: dict[str, tuple[str, str]] = {
    "_parser": (".parser", "_parser"),
    "CLI_ALIASES": (".parser", "CLI_ALIASES"),
    "_emit": (".emit", "_emit"),
    "_style": (".style", None),  # type: ignore[dict-item]
    "setup_logging": ("..core.logging_setup", "setup_logging"),
    "RedactionFilter": ("..core.logging_setup", "RedactionFilter"),
    "get_logger": ("..core.logging_setup", "get_logger"),
}


def __getattr__(name: str) -> Any:
    # PEP 562: ``from .dispatch import _cmd_x`` resolves lazily and
    # returns the identical cached object.
    if name in _LAZY_HANDLERS:
        return _resolve(name)
    entry = _LAZY_MODULE_ATTRS.get(name)
    if entry is not None:
        import importlib

        module = importlib.import_module(entry[0], __package__)
        obj = module if entry[1] is None else getattr(module, entry[1])
        globals()[name] = obj
        return obj
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_HANDLERS)
                  | set(_LAZY_MODULE_ATTRS))


def _ensure_console_utf8() -> None:
    """Reconfigure stdout/stderr to UTF-8 (errors='replace') when possible.

    Python on Windows defaults console stdout to the console code page
    (usually cp1252). CLI output contains characters cp1252 cannot encode
    (e.g. the rightwards arrow U+2192 in ``--help``), and argparse's
    ``print_help`` then raises ``UnicodeEncodeError`` — the ``--help``
    traceback seen on EC2. Reconfiguring up front makes every CLI write
    safe regardless of console encoding; ``errors='replace'`` means an
    unencodable char degrades to ``?`` instead of crashing the command.
    Best-effort: any failure here is swallowed — a console we cannot
    reconfigure must never break the CLI itself.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            reconfigure = getattr(stream, "reconfigure", None)
            if callable(reconfigure):
                reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - console setup must never break CLI
            pass


def main(argv: Sequence[str] | None = None) -> int:
    """The ``nm`` entry point.

    Exit-code contract (stable, scriptable):

    * ``0`` — the command ran and succeeded.
    * ``1`` — the command ran and failed (exception or handler error).
    * ``2`` — usage error: bad arguments, unknown command.
    * ``130`` — interrupted (Ctrl-C / SIGTERM).
    """
    # BEFORE parsing: argparse prints --help during parse_args, and that
    # print crashes on a cp1252 console if help contains non-cp1252 chars.
    _ensure_console_utf8()
    try:
        args = _parse_args(argv)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 2
        if code == 2:
            # Slice 18: argparse rejects an unknown top-level verb
            # before _dispatch() runs, so the "did you mean" branch
            # in _dispatch() was unreachable for typos — `nm statuss`
            # dumped the whole 350-choice usage and nothing else.
            # Append the suggestion here, after argparse's own error.
            raw = list(sys.argv[1:] if argv is None else argv)
            words = []
            skip_next = False
            for token in raw:
                if skip_next:
                    skip_next = False
                    continue
                if str(token) in ("--config", "--log-level"):
                    skip_next = True
                    continue
                if not str(token).startswith("-"):
                    words.append(str(token))
            if words:
                suggestions = _suggest_command(words[0])
                if suggestions:
                    did = ", ".join(suggestions)
                    print(f"did you mean: {did}?", file=sys.stderr)
        return code
    if getattr(args, "no_color", False):
        from . import style as _style

        _style.set_no_color(True)
    _setup_logging(args.log_level or "INFO")
    # SIGTERM (supervisor stop, `kill`, Termux session end) must shut the
    # bot down the same way Ctrl-C does: context teardown, bus drain,
    # gateway stop, final status beacon. Without this the process died
    # instantly and `nm status` later reported a stale death as "went stale"
    # instead of a clean stop.
    from ..core.shutdown import install_sigterm_as_interrupt

    install_sigterm_as_interrupt()
    try:
        return _dispatch(args)
    except KeyboardInterrupt:  # pragma: no cover  # noqa: E106 - deliberate top-level shutdown; exit 130
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI is the last line of defence
        _log.exception(
            "command dispatch failed: %s", getattr(args, "command", "?")
        )
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


# Commands that must never run inside the GodConsole: they take over the
# terminal, block the console loop, or restart the bot process. The
# refusal names the command and the reason (see _terminal_refusal).
TERMINAL_COMMANDS = ("run", "serve", "tui")


def _terminal_refusal(argv: list[str]) -> str | None:
    """Why ``argv`` must not run inside the GodConsole, or None if safe.

    ``run`` starts an orchestrator goal and blocks until it finishes;
    ``serve`` starts the HTTP server and blocks forever; ``stream``
    defaults to ``serve``; ``tui`` nests a curses screen inside the
    console's raw-mode screen; ``update`` prompts on stdin (which the
    console owns) and then pulls + restarts the bot. The safe siblings
    (``stream status``, ``update --check-only``) are allowed through.
    """
    if not argv:
        return None
    # Skip global options (and their values) and resolve aliases:
    # `nm --json serve`, `srv`, `ui`, `r`, `strm` used to bypass the
    # refusal and block/nest inside the GodConsole.
    words = [str(a) for a in argv]
    i = 0
    while i < len(words):
        token = words[i].lower()
        if token in ("--config", "--log-level") and i + 1 < len(words):
            i += 2
            continue
        if token.startswith("--"):
            i += 1
            continue
        break
    if i >= len(words):
        return None
    argv = words[i:]
    first = _canonical_command(argv[0].lower())
    if first in TERMINAL_COMMANDS:
        reasons = {
            "run": "it runs an agent goal to completion and blocks the console",
            "serve": "it starts the HTTP server and blocks forever",
            "tui": "it launches the curses TUI nested inside the console",
        }
        return (
            f"'{first}' cannot be run inside the console: "
            f"{reasons[first]}. Run it from a real terminal instead."
        )
    if first == "stream" and (len(argv) < 2
                              or argv[1].lower() not in (
                                  "status", "dashboard", "events")):
        return (
            "'stream' cannot be run inside the console: it starts the "
            "streaming server and blocks forever. 'stream status', "
            "'stream dashboard' and 'stream events' are fine, "
            "and 'stream serve' belongs in a real terminal."
        )
    if first == "update" and "--check-only" not in argv:
        return (
            "'update' cannot be run inside the console: it asks for "
            "confirmation on stdin and then pulls and restarts the bot. "
            "'update --check-only' is fine."
        )
    return None


def run_command_string(cmd: str) -> str:
    """Run one ``nm ...`` command line and return its output as text.

    The GodConsole renders a string, so this is the string->string
    adapter over the print-based cmdline dispatch: shlex-split, parse
    with the real parser, run ``_dispatch`` with stdout/stderr
    captured, and return the captured text (plus an exit-code line
    when the command failed). Deliberately does NOT call ``main()``:
    ``main()`` reconfigures logging (``force=True``) and installs a
    SIGTERM handler, both wrong inside the already-running bot
    process. Never raises: parse failures, handler exceptions and
    interrupts all come back as text.
    """
    if not isinstance(cmd, str) or not cmd.strip():
        return ""
    try:
        argv = shlex.split(cmd.strip())
    except ValueError as exc:
        return f"could not parse command: {exc}"
    if argv and argv[0].lower() == "nm":
        argv = argv[1:]
    refusal = _terminal_refusal(argv)
    if refusal is not None:
        return refusal
    if not argv:
        return ""
    out = io.StringIO()
    err = io.StringIO()
    # Parallel dispatch (dispatch_many) installs thread-routed
    # streams: this thread's writes land in its own buffers via
    # _capture_local, because redirect_stdout is process-global and
    # parallel commands would interleave into each other's output.
    routed = getattr(_capture_local, "active", False)
    if routed:
        _capture_local.out = out
        _capture_local.err = err
    try:
        if routed:
            args = _parse_args(argv)
            rc = _dispatch(args)
        else:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                args = _parse_args(argv)
                rc = _dispatch(args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        text = (out.getvalue() + err.getvalue()).strip()
        if code == 0:
            return text
        return f"{text}\n(exit code: {code})".strip() if text else f"(exit code: {code})"
    except KeyboardInterrupt:
        return "interrupted"
    except Exception as exc:  # noqa: BLE001 - adapter must never raise into the console
        return f"error: {type(exc).__name__}: {exc}"
    text = (out.getvalue() + err.getvalue()).strip()
    if rc != 0:
        text = f"{text}\n(exit code: {rc})".strip() if text else f"(exit code: {rc})"
    return text


# ── command lanes for the CLI surface (wave-3) ─────────────────────
# A single `nm` process runs one command; the queue that made CLI
# commands slow was in-process: the GodConsole / run_command bridge
# ran commands serially, and every needs-context command booted the
# full context before answering.  dispatch_many runs independent
# commands in parallel on the command departments (deterministic =
# settings-only / derived-standalone handlers on the fast lane,
# brain-needing on the fair brain lane, owner on the reserve),
# keyed per command name so two runs of the same command — the
# state-conflict shape — stay serial while different commands fly.

_capture_local = threading.local()
# Routed streams are refcounted, not batch-locked: capture buffers
# are thread-local, so concurrent batches (two consoles, a console
# plus a chat bridge) run truly in parallel and an owner batch never
# queues behind a whole background batch.  The first batch installs
# the routed streams; the last one out restores the real ones.
_routed_lock = threading.Lock()
_routed_refs = 0
_routed_saved: tuple[Any, Any] | None = None
_routed_streams: tuple[Any, Any] | None = None


class _CaptureBuffer:
    """Bytes view over a text capture buffer (stdout.buffer twin)."""

    def __init__(self, buf: io.StringIO) -> None:
        self._buf = buf

    def write(self, data: bytes) -> int:
        text = bytes(data).decode("utf-8", errors="replace")
        self._buf.write(text)
        return len(data)

    def flush(self) -> None:
        pass


class _ThreadRoutedStream(io.TextIOBase):
    """stdout/stderr proxy routing writes by calling thread.

    Threads with capture buffers in ``_capture_local`` write there;
    every other thread writes to the real stream untouched.
    """

    def __init__(self, real: Any, slot: str) -> None:
        self._real = real
        self._slot = slot

    def write(self, text: str) -> int:
        buf = getattr(_capture_local, self._slot, None)
        if buf is not None:
            return buf.write(text)
        return self._real.write(text)

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    @property
    def buffer(self) -> Any:
        # Handlers writing bytes (sys.stdout.buffer) must not crash
        # only under parallel dispatch; route to the capture buffer's
        # bytes view when captured, else the real buffer.
        buf = getattr(_capture_local, self._slot, None)
        if buf is not None:
            return _CaptureBuffer(buf)
        return getattr(self._real, "buffer", None)

    @property
    def errors(self) -> str:
        return getattr(self._real, "errors", "strict") or "strict"

    def fileno(self) -> int:
        return self._real.fileno()

    def flush(self) -> None:
        buf = getattr(_capture_local, self._slot, None)
        if buf is not None:
            buf.flush()
        else:
            self._real.flush()

    def isatty(self) -> bool:
        return bool(getattr(self._real, "isatty", lambda: False)())

    @property
    def encoding(self) -> str:
        return getattr(self._real, "encoding", "utf-8") or "utf-8"


_CLI_LANE_CACHE: dict[str, str] = {}


def cli_command_lane(name: str) -> str:
    """``"deterministic"`` or ``"brain"`` for an ``nm`` command.

    Settings-only commands (``needs_context=False``) never boot the
    brain/DB, so they are deterministic by construction.  The rest
    derive from the handler itself via the brain gate's
    classification — the same derivation slash commands use, so
    the two surfaces can never disagree.  Unknown commands fail
    closed to the brain lane (they still run, in full).
    """
    canonical = _canonical_command(str(name or "").strip().lower())
    cached = _CLI_LANE_CACHE.get(canonical)
    if cached is not None:
        return cached
    lane = "brain"
    spec = _COMMANDS.get(canonical)
    if spec is not None and not spec.needs_context:
        lane = "deterministic"
    elif spec is not None:
        try:
            from ..agents.partner.brain_dispatch import classify_handler
            decision = classify_handler(spec.handler)
            if decision.mode in ("standalone", "brain_admin"):
                lane = "deterministic"
        except Exception:  # noqa: BLE001 - classification never breaks CLI
            lane = "brain"
    _CLI_LANE_CACHE[canonical] = lane
    return lane


class _CoreLaneDispatcher:
    """CommandLaneDispatcher-shaped fallback on core.lanes only."""

    def __init__(self, settings: Any = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        from ..core.runtune import build_tune
        try:
            sizing = build_tune(settings).sizing
            fast_w = max(2, sizing.command_fast_lane_width)
            brain_w = max(2, sizing.lane_workers)
            reserve = max(1, sizing.owner_reserve)
        except Exception:  # noqa: BLE001 - base sizing
            fast_w, brain_w, reserve = 4, 8, 1
        self._fast = PriorityLaneExecutor(
            workers=fast_w, interactive_reserve=min(reserve, fast_w - 1),
            thread_name_prefix="nm-cmd-fast", work_kind="unknown")
        self._brain = PriorityLaneExecutor(
            workers=brain_w,
            interactive_reserve=min(reserve, brain_w - 1),
            thread_name_prefix="nm-cmd-brain", work_kind="unknown")

    def submit(self, fn: Any, *args: Any, lane: str = "brain",
               owner: bool = True, resource: str = "",
               **kwargs: Any) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE
        executor = self._fast if lane == "deterministic" else self._brain
        return executor.submit(
            fn, *args,
            priority=INTERACTIVE if owner else BACKGROUND,
            key=f"res:{resource}" if resource else None, **kwargs)

    def shutdown(self, wait: bool = True) -> None:
        self._fast.shutdown(wait=wait)
        self._brain.shutdown(wait=wait)


def dispatch_many(commands: Sequence[str], *, owner: bool = True,
                  dispatcher: Any = None) -> list[str]:
    """Run independent ``nm`` command strings in parallel.

    Results come back in input order.  Deterministic commands ride
    the fast department and never wait behind brain-needing ones;
    owner commands ride the reserve in either department; the same
    command name serialises (state conflicts), different commands
    run concurrently, and concurrent batches run concurrently too
    (refcounted routed streams; capture is thread-local).  Full
    command surface, full depth — only the
    queue changes.  Never raises: per-command failures come back
    as text, exactly like :func:`run_command_string`.
    """
    cmds = [str(c) for c in commands]
    if not cmds:
        return []
    if getattr(_capture_local, "active", False):
        # Nested dispatch_many from inside a parallel command would
        # deadlock on the same-command resource lane and clobber the
        # routed streams; run inline serially instead (still full
        # surface, no starvation of the outer batch).
        return [run_command_string(c) for c in cmds]
    _install_routed_streams()
    try:
        return _dispatch_many_batch(cmds, owner=owner,
                                     dispatcher=dispatcher)
    finally:
        _uninstall_routed_streams()


def _install_routed_streams() -> None:
    global _routed_refs, _routed_saved, _routed_streams
    with _routed_lock:
        if _routed_refs == 0:
            _routed_saved = (sys.stdout, sys.stderr)
            _routed_streams = (
                _ThreadRoutedStream(sys.stdout, "out"),
                _ThreadRoutedStream(sys.stderr, "err"))
            sys.stdout, sys.stderr = _routed_streams  # type: ignore[assignment]
        _routed_refs += 1


def _uninstall_routed_streams() -> None:
    global _routed_refs, _routed_saved, _routed_streams
    with _routed_lock:
        _routed_refs = max(0, _routed_refs - 1)
        if _routed_refs == 0 and _routed_saved is not None:
            # Restore only if our routed streams are still installed
            # (a host that swapped streams mid-batch keeps its own).
            if _routed_streams is not None \
                    and sys.stdout is _routed_streams[0]:
                sys.stdout = _routed_saved[0]
            if _routed_streams is not None \
                    and sys.stderr is _routed_streams[1]:
                sys.stderr = _routed_saved[1]
            _routed_saved = None
            _routed_streams = None


_shared_dispatcher: Any = None
_shared_dispatcher_lock = threading.Lock()


def _get_shared_dispatcher() -> Any:
    """Process-wide lane dispatcher, built once.

    Constructing a dispatcher per batch re-imported the agents
    command-lanes package and reloaded settings every time — the
    first batch paid seconds and every later batch paid again.
    The console/chat-bridge shape is repeated batches in one
    process, so the lanes are shared; sizing is read at first
    build (``reset_shared_dispatcher`` re-reads it).
    """
    global _shared_dispatcher
    with _shared_dispatcher_lock:
        if _shared_dispatcher is not None:
            return _shared_dispatcher
        from ..core.config import load_settings
        try:
            settings = load_settings(None)
        except Exception:  # noqa: BLE001 - sizing falls back to base
            settings = None
        try:
            from ..agents.partner.command_lanes import (
                CommandLaneDispatcher)
            _shared_dispatcher = CommandLaneDispatcher(
                settings=settings)
        except Exception:  # noqa: BLE001 - light fallback below
            # The partner command-lanes module drags the agents
            # package (and optional deps like PIL) into what should
            # be a light CLI surface.  Fall back to the same
            # two-department shape directly on core.lanes: fast
            # department for deterministic, brain department for
            # the rest, owner reserve in both, per-command FIFO.
            _shared_dispatcher = _CoreLaneDispatcher(
                settings=settings)
        return _shared_dispatcher


def reset_shared_dispatcher() -> None:
    """Drop the shared dispatcher (settings/profile changed)."""
    global _shared_dispatcher
    with _shared_dispatcher_lock:
        dispatcher, _shared_dispatcher = _shared_dispatcher, None
    if dispatcher is not None:
        try:
            dispatcher.shutdown(wait=False)
        except Exception:  # noqa: BLE001 - reset never raises
            pass


def _dispatch_many_batch(cmds: list[str], *, owner: bool,
                          dispatcher: Any) -> list[str]:
    if dispatcher is None:
        dispatcher = _get_shared_dispatcher()
    def _run(cmd: str) -> str:
        _capture_local.active = True
        try:
            return run_command_string(cmd)
        finally:
            _capture_local.active = False
            _capture_local.out = None
            _capture_local.err = None

    futures = []
    try:
        for cmd in cmds:
            words = cmd.strip().split()
            # Skip leading global flags when naming the command, so
            # `--json fx ...` lanes/resources as fx, not as --json.
            tokens = [w for w in words if not w.startswith("-")]
            if tokens and tokens[0].lower() == "nm":
                tokens = tokens[1:]
            name = tokens[0] if tokens else ""
            canonical = _canonical_command(name.lower().lstrip("/"))
            futures.append(dispatcher.submit(
                _run, cmd, lane=cli_command_lane(canonical),
                owner=owner, resource=f"cli:{canonical}"))
        return [f.result() for f in futures]
    finally:
        # Drain before releasing the routed streams: a submit
        # failure mid-batch must not leave workers writing into
        # restored real stdout.
        for future in futures:
            try:
                future.result()
            except Exception:  # noqa: BLE001 - already surfaced
                pass
        # Shared dispatcher stays warm for the next batch; an
        # injected dispatcher is the caller's to shut down.


def _attach_cli_session(context: Any) -> None:
    """Best-effort: create-or-reuse the CLI's os.Session and stash it.

    Delegates to :class:`nomorals.os.session_bridge.SessionBridge` so the
    CLI and chat surfaces share one session-resolution path. The session is
    stashed on ``context.extras["os_session"]`` for commands to use. Never
    raises and never changes any command's behavior — any failure here is
    logged at debug and skipped.
    """
    try:
        from ..os.session_bridge import SessionBridge

        db = getattr(context, "db", None)
        bridge = SessionBridge(db=db)
        session = bridge.session_for_cli(principal="owner")
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            extras["os_session"] = session
        else:  # exotic contexts without an extras dict
            context.os_session = session
    except Exception:  # noqa: BLE001 - session attach must never break the CLI
        _log.debug("CLI os.Session attach skipped", exc_info=True)


def _attach_timeline(context: Any) -> None:
    """Best-effort: persist bus events to the H2 event timeline for this run.

    Without this, ``nm timeline`` and ``nm mission replay`` only ever saw
    what tests persisted — the production serving path never called
    ``Timeline.attach()``. Attaching here (L7 entry point) keeps L5/L6
    decoupled: missions emit on ``global_bus`` and this persists them into
    the same database file ``nm timeline`` reads (``context.db.path``).

    Delivery is inline when the bus dispatcher isn't running (see
    ``EventBus.publish``), so no event is lost on quick CLI exit, and
    ``Timeline.record`` commits immediately, so a later ``nm timeline``
    process sees the events. Never raises and never changes any command's
    behavior — any failure here is logged at debug and skipped.
    """
    try:
        from ..core.events import global_bus
        from ..os.timeline import Timeline

        db = getattr(context, "db", None)
        db_path = getattr(db, "path", None)
        if not db_path:
            return  # exotic context without a database file: nothing to persist to
        tl = Timeline(db_path)
        tl.attach(global_bus)
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            extras["timeline"] = tl
        else:  # exotic contexts without an extras dict
            context.timeline = tl
    except Exception:  # noqa: BLE001 - timeline attach must never break the CLI
        _log.debug("CLI timeline attach skipped", exc_info=True)


_CANONICAL_MAP: dict[str, str] | None = None


def _canonical_command(name: str) -> str:
    """Resolve a CLI alias to its canonical command name (``st`` → ``status``).

    argparse leaves the typed alias in ``args.command``; dispatch works on
    canonical names only, so this runs first inside ``_dispatch``.
    Reverse map is built once (the linear alias scan ran per dispatch
    and per lane classification).
    """
    global _CANONICAL_MAP
    if _CANONICAL_MAP is None:
        from .parser import CLI_ALIASES

        _CANONICAL_MAP = {
            alias: canonical
            for canonical, aliases in CLI_ALIASES.items()
            for alias in (canonical, *aliases)}
    return _CANONICAL_MAP.get(name, name)


class _CommandSpec:
    """One registered ``nm`` command.

    ``handler`` takes ``(args, context)`` when ``needs_context`` is true,
    ``(args, settings)`` otherwise. Settings-only commands manage the live
    state itself (snapshots, recovery, self-update), so they must NOT hold
    the database open the way ``build_context`` would.

    The handler may be a callable or the name of a lazily-imported
    command handler (``"_cmd_doctor"``): the name resolves — importing
    exactly that command's module — on first access, so booting the
    CLI (``--help``, a settings-only command, a typo) never imports
    the other ~180 command modules.  Capability is unchanged: every
    command still runs its full handler; only the import is lazy.
    """

    __slots__ = ("_handler", "needs_context")

    def __init__(self, handler: Any, needs_context: bool = True) -> None:
        self._handler = handler
        self.needs_context = needs_context

    @property
    def handler(self) -> Callable[[Any, Any], int]:
        if isinstance(self._handler, str):
            self._handler = _resolve(self._handler)
        return self._handler

    def __repr__(self) -> str:  # never imports just to render
        return (f"_CommandSpec({self._handler!r}, "
                f"needs_context={self.needs_context!r})")


_PROVISIONING_MODEL_ACTIONS = {"provision", "status", "plan", "verify",
                               "repair", "purge", "update", "force"}


def _dispatch_models(args: argparse.Namespace, settings: Any) -> int:
    """``nm models`` — provisioning verbs are settings-only (they must
    not boot the whole brain/DB just to print a plan); broker/catalog/
    setup verbs build the full context as before."""
    action = str(getattr(args, "model_action", "") or
                 getattr(args, "action", "") or "")
    if action in _PROVISIONING_MODEL_ACTIONS:
        from types import SimpleNamespace
        light = SimpleNamespace(settings=settings, db=None, bus=None,
                                router=None, tools=None)
        return _resolve("_cmd_model_broker")(args, light)
    from ..agents.context import build_context
    with build_context(settings) as context:
        _attach_cli_session(context)
        _attach_timeline(context)
        # Provider override flags: the CLI twin of chat ``/model <provider>``.
        # These were documented in context.py/runtime_meta.py as
        # ``nm models --set-provider`` for a long time before the flag existed.
        if getattr(args, "clear_provider", False):
            from ..agents.context import clear_provider_override
            clear_provider_override(context.db)
            print("provider override cleared — .env defaults rule again")
            return 0
        provider = (getattr(args, "set_provider", "") or "").strip().lower()
        if provider:
            from ..agents.context import persist_provider_override
            from ..llm.providers import build_provider
            chain = [c.strip().lower() for c in
                     (getattr(args, "fallback_chain", "") or "").split(",")
                     if c.strip()]
            try:
                build_provider(provider, model="probe")  # validates the name
                for fallback in chain:
                    build_provider(fallback, model="probe")
            except Exception as exc:  # noqa: BLE001 — actionable refusal
                print(f"can't use provider {provider!r}: {exc}")
                return 1
            persist_provider_override(context.db, provider, chain or None)
            print(f"provider override persisted: {provider}"
                  + (f" (fallbacks: {', '.join(chain)})" if chain else "")
                  + " — applies at next boot / live /model switch")
            return 0
        if getattr(args, "model_action", "") == "doctor":
            return _resolve("_cmd_models_doctor")(args, context)
        if getattr(args, "model_action", ""):
            return _resolve("_cmd_model_broker")(args, context)
        return _resolve("_cmd_models")(args, context)


def _dispatch_commands(args: argparse.Namespace, settings: Any) -> int:
    """``nm commands`` — the catalog/helpdesk verbs are context-free
    (static catalog + parser); only ``--parity`` inspects the live
    registry, so only it boots the full context."""
    if getattr(args, "parity", False):
        from ..agents.context import build_context

        with build_context(settings) as context:
            _attach_cli_session(context)
            _attach_timeline(context)
            return _resolve("_cmd_commands")(args, context)
    return _resolve("_cmd_commands")(args, settings)


_PROFILE_LIGHT_ACTIONS = {"runtime", "env", "tune", "meanings",
                          "gaps", "doctor", "health", "capability"}


def _dispatch_profile(args: argparse.Namespace, settings: Any) -> int:
    """``nm profile`` — environment-profile verbs are settings-only
    (they must not boot the full brain/DB to print the tune);
    per-person verbs build the full context as before."""
    action = str(getattr(args, "profile_action", "") or "list").lower()
    if action in _PROFILE_LIGHT_ACTIONS:
        from types import SimpleNamespace
        light = SimpleNamespace(settings=settings, db=None, bus=None,
                                router=None, tools=None)
        return _resolve("_cmd_profile")(args, light)
    from ..agents.context import build_context
    with build_context(settings) as context:
        _attach_cli_session(context)
        _attach_timeline(context)
        return _resolve("_cmd_profile")(args, context)


_MESH_LIGHT_VERBS = {"shard", "department"}


def _dispatch_mesh(args: argparse.Namespace, settings: Any) -> int:
    """``nm mesh`` — shard/department proof verbs are standalone
    (in-process/loopback, no DB boot); node/task verbs use context."""
    words = list(getattr(args, "task", None) or [])
    if words and str(words[0]).lower() in _MESH_LIGHT_VERBS:
        from types import SimpleNamespace
        light = SimpleNamespace(settings=settings, db=None, bus=None,
                                router=None, tools=None)
        return _resolve("_cmd_mesh")(args, light)
    from ..agents.context import build_context
    with build_context(settings) as context:
        _attach_cli_session(context)
        _attach_timeline(context)
        return _resolve("_cmd_mesh")(args, context)


def _dispatch_workspace(args: argparse.Namespace, context: Any) -> int:
    """``nm workspace`` — farm verbs, plus home stores/disk truth."""
    action = (getattr(args, "workspace_action", "")
              or getattr(args, "action", "") or "status").lower()
    if action in ("stores", "disk"):
        args.action = action
        return _resolve("_cmd_workspace_home")(args, context)
    return _resolve("_cmd_workspace")(args, context)


def _dispatch_skill(args: argparse.Namespace, context: Any) -> int:
    """``nm skill`` — executable-skill verbs go to the skills package; the
    legacy knowledge-library verbs stay on the games handler."""
    if args.action in {"list", "install", "enable", "disable",
                       "run", "dry-run", "benchmark", "library",
                       "compile", "compiled", "retire-compiled",
                       "pin", "versions", "diff", "verify", "export",
                       "import", "uninstall", "search", "recommend",
                       "tickets", "resolve-ticket", "scaffold",
                       "validate", "status", "get"}:
        return _resolve("_cmd_skill_pkg")(args, context)
    return _resolve("_cmd_skill")(args, context)


def _cmd_config(args: argparse.Namespace, settings: Any) -> int:
    """``nm config`` — print the effective configuration (settings only)."""
    from .emit import _emit

    _emit(args, settings.to_dict(), _render_config(settings))
    return 0


# The dispatch registry: canonical command name → spec. This is the single
# source of truth for "what commands exist" — ``_dispatch`` looks handlers
# up here instead of walking a ~100-branch if-chain, so adding a command is
# one table entry, never a dispatcher edit. ``register_command()`` below is
# the plugin-facing way to extend it at runtime (explicit, not import magic).
_COMMANDS: dict[str, _CommandSpec] = {
    # settings-only: they manage live state, never hold the DB open.
    # (Audited 2026-12-22: every handler whose body never touches its
    # context parameter is needs_context=False — 33 commands flipped
    # from paying full build_context boot to settings-only; handlers
    # that delegate to standalone organs resolve their own home.)
    "doctor": _CommandSpec("_cmd_doctor", needs_context=False),
    "snapshot": _CommandSpec("_cmd_snapshot", needs_context=False),
    "recover": _CommandSpec("_cmd_recover", needs_context=False),
    "update": _CommandSpec("_cmd_update", needs_context=False),
    "repair": _CommandSpec("_cmd_repair", needs_context=False),
    "config": _CommandSpec(_cmd_config, needs_context=False),
    "completion": _CommandSpec("_cmd_completion", needs_context=False),
    "consent": _CommandSpec("_cmd_consent", needs_context=False),
    "bench": _CommandSpec("_cmd_bench", needs_context=False),
    "organs": _CommandSpec("_cmd_organs", needs_context=False),
    "core": _CommandSpec("_cmd_core", needs_context=False),
    "context": _CommandSpec("_cmd_context", needs_context=False),
    # everything else runs inside build_context()
    "setup": _CommandSpec("_cmd_setup"),
    "models": _CommandSpec(_dispatch_models, needs_context=False),
    "data": _CommandSpec("_cmd_data"),
    "brain": _CommandSpec("_cmd_brain"),
    "datasci": _CommandSpec("_cmd_datasci"),
    "tools": _CommandSpec("_cmd_tools"),
    "ci": _CommandSpec("_cmd_ci", needs_context=False),
    "memory": _CommandSpec("_cmd_memory"),
    "owner": _CommandSpec("_cmd_owner", needs_context=False),
    "power": _CommandSpec("_cmd_power"),
    "proxy": _CommandSpec("_cmd_proxy"),
    "sources": _CommandSpec("_cmd_sources"),
    "maps": _CommandSpec("_cmd_maps"),
    "pulse": _CommandSpec("_cmd_pulse"),
    "run": _CommandSpec("_cmd_run"),
    "ask": _CommandSpec("_cmd_ask"),
    "agent": _CommandSpec("_cmd_agent"),
    "backup": _CommandSpec("_cmd_backup"),
    "golden": _CommandSpec("_cmd_golden"),
    "missions": _CommandSpec("_cmd_missions"),
    "timeline": _CommandSpec("_cmd_timeline"),
    "tui": _CommandSpec("_cmd_tui"),
    "serve": _CommandSpec("_cmd_serve"),
    "stream": _CommandSpec("_cmd_stream"),
    "anime": _CommandSpec("_cmd_anime"),
    "characters": _CommandSpec("_cmd_characters"),
    "shows": _CommandSpec("_cmd_shows"),
    "extensions": _CommandSpec("_cmd_extensions"),
    "publicface": _CommandSpec("_cmd_publicface"),
    "pulses": _CommandSpec("_cmd_pulses"),
    "queue": _CommandSpec("_cmd_queue"),
    "sent": _CommandSpec("_cmd_sent"),
    "commands": _CommandSpec(_dispatch_commands, needs_context=False),
    "zip": _CommandSpec("_cmd_zip"),
    "deliver": _CommandSpec("_cmd_deliver"),
    "status": _CommandSpec("_cmd_status"),
    "sysprofile": _CommandSpec("_cmd_sysprofile", needs_context=False),
    "session": _CommandSpec("_cmd_session"),
    "chat": _CommandSpec("_cmd_chat"),
    "mind": _CommandSpec("_cmd_mind"),
    "book": _CommandSpec("_cmd_book"),
    "books": _CommandSpec("_cmd_books"),
    "hub": _CommandSpec("_cmd_hub"),
    "cipher": _CommandSpec("_cmd_cipher"),
    "osint": _CommandSpec("_cmd_osint"),
    "sec": _CommandSpec("_cmd_sec"),
    "security": _CommandSpec("_cmd_security", needs_context=False),
    "structure": _CommandSpec("_cmd_structure"),
    "money": _CommandSpec("_cmd_money"),
    "arena": _CommandSpec("_cmd_arena"),
    "trial": _CommandSpec("_cmd_trial"),
    "train": _CommandSpec("_cmd_train"),
    "render": _CommandSpec("_cmd_render"),
    "help": _CommandSpec("_cmd_help", needs_context=False),
    "cookies": _CommandSpec("_cmd_cookies"),
    "reason": _CommandSpec("_cmd_reason"),
    "workspace": _CommandSpec(_dispatch_workspace),
    "partner": _CommandSpec("_cmd_partner"),
    "monitor": _CommandSpec("_cmd_monitor"),
    "watch": _CommandSpec("_cmd_watch"),
    "crack": _CommandSpec("_cmd_crack"),
    "decode": _CommandSpec("_cmd_decode"),
    "music": _CommandSpec("_cmd_music"),
    "exec": _CommandSpec("_cmd_exec"),
    "apps": _CommandSpec("_cmd_apps"),
    "connectors": _CommandSpec("_cmd_connectors"),
    "integrations": _CommandSpec("_cmd_integrations", needs_context=False),
    "finance": _CommandSpec("_cmd_finance"),
    # Stateless conversion — no database, no vault; must not open the
    # DB (and its migrations) just to convert an amount.
    "fx": _CommandSpec("_cmd_fx", needs_context=False),
    "improve": _CommandSpec("_cmd_improve"),
    "trade": _CommandSpec("_cmd_trade"),
    "swarm": _CommandSpec("_cmd_swarm"),
    "native": _CommandSpec("_cmd_native", needs_context=False),
    "cards": _CommandSpec("_cmd_cards"),
    "autonomy": _CommandSpec("_cmd_autonomy"),
    "cognition": _CommandSpec("_cmd_cognition"),
    "goal": _CommandSpec("_cmd_goal"),
    "goals": _CommandSpec("_cmd_goals"),
    "idea": _CommandSpec("_cmd_idea"),
    "skill": _CommandSpec(_dispatch_skill),
    "control": _CommandSpec("_cmd_control"),
    "mcp": _CommandSpec("_cmd_mcp"),
    "project": _CommandSpec("_cmd_project"),
    "plugin": _CommandSpec("_cmd_plugin"),
    "mission": _CommandSpec("_cmd_mission"),
    "kg": _CommandSpec("_cmd_kg"),
    "simulate": _CommandSpec("_cmd_simulate"),
    "research-loop": _CommandSpec("_cmd_research_loop"),
    "arena-research": _CommandSpec("_cmd_arena_research"),
    "code": _CommandSpec("_cmd_code"),
    "graph": _CommandSpec("_cmd_graph", needs_context=False),
    "fleet": _CommandSpec("_cmd_fleet"),
    "trace": _CommandSpec("_cmd_trace"),
    "prompt": _CommandSpec("_cmd_prompt"),
    "doc": _CommandSpec("_cmd_doc", needs_context=False),
    "wisdom": _CommandSpec("_cmd_wisdom"),
    "mesh": _CommandSpec(_dispatch_mesh, needs_context=False),
    "kinect": _CommandSpec("_cmd_kinect", needs_context=False),
    "hardware": _CommandSpec("_cmd_hardware", needs_context=False),
    "hubserver": _CommandSpec("_cmd_hubserver"),
    "sync": _CommandSpec("_cmd_sync"),
    "ticket": _CommandSpec("_cmd_ticket"),
    "failures": _CommandSpec("_cmd_failures", needs_context=False),
    "menu": _CommandSpec("_cmd_menu"),
    "trigger": _CommandSpec("_cmd_trigger"),
    "schedule": _CommandSpec("_cmd_schedule"),
    "db": _CommandSpec("_cmd_db"),
    "storage": _CommandSpec("_cmd_storage"),
    "analytics": _CommandSpec("_cmd_analytics"),
    "search": _CommandSpec("_cmd_search"),
    "browse": _CommandSpec("_cmd_browse"),
    "repo": _CommandSpec("_cmd_repo"),
    "media": _CommandSpec("_cmd_media"),
    "artist": _CommandSpec("_cmd_artist"),
    "trendops": _CommandSpec("_cmd_trendops"),
    "studio": _CommandSpec("_cmd_studio"),
    "voice": _CommandSpec("_cmd_voice"),
    "mocap": _CommandSpec("_cmd_mocap"),
    "cloudcam": _CommandSpec("_cmd_cloudcam", needs_context=False),
    "facemcap": _CommandSpec("_cmd_facemcap", needs_context=False),
    "facemesh": _CommandSpec("_cmd_facemesh", needs_context=False),
    "g2p": _CommandSpec("_cmd_g2p", needs_context=False),
    "sentence": _CommandSpec("_cmd_sentence", needs_context=False),
    "show": _CommandSpec("_cmd_show", needs_context=False),
    "smarthome": _CommandSpec("_cmd_smarthome", needs_context=False),
    "host": _CommandSpec("_cmd_host", needs_context=False),
    "os": _CommandSpec("_cmd_os", needs_context=False),
    "computer": _CommandSpec("_cmd_computer"),
    "installed": _CommandSpec("_cmd_installed", needs_context=False),
    "camwall": _CommandSpec("_cmd_camwall", needs_context=False),
    "env": _CommandSpec("_cmd_env", needs_context=False),
    "robot": _CommandSpec("_cmd_robot", needs_context=False),
    "game": _CommandSpec("_cmd_game"),
    "vtuber": _CommandSpec("_cmd_vtuber", needs_context=False),
    "sceneproject": _CommandSpec("_cmd_sceneproject", needs_context=False),
    "captcha": _CommandSpec("_cmd_captcha"),
    "fonts": _CommandSpec("_cmd_fonts", needs_context=False),
    "account": _CommandSpec("_cmd_account"),
    "bet": _CommandSpec("_cmd_bet", needs_context=False),
    "braineval": _CommandSpec("_cmd_braineval"),
    # Wave-2 studios run standalone: no context boot, they read the
    # shared stores/repo directly and compose via registry tools.
    "godtier": _CommandSpec("_cmd_godtier", needs_context=False),
    "verify-matrix": _CommandSpec("_cmd_verify_matrix", needs_context=False),
    "deep-eval": _CommandSpec("_cmd_deep_eval", needs_context=False),
    "ladder": _CommandSpec("_cmd_ladder", needs_context=False),
    # Read-only personal doors: composition resolves its own
    # home from env (NM_HOME), like nm health — no context boot.
    "personal-health": _CommandSpec("_cmd_personal_health", needs_context=False),
    "personal-finance": _CommandSpec("_cmd_personal_finance", needs_context=False),
    "wiki": _CommandSpec("_cmd_wiki", needs_context=False),
    "recruit": _CommandSpec("_cmd_recruit", needs_context=False),
    # Wave-14 department commands run standalone like the studios.
    "tier0-rollback": _CommandSpec("_cmd_tier0_rollback", needs_context=False),
    "museum-failures": _CommandSpec("_cmd_museum_failures", needs_context=False),
    "archives": _CommandSpec("_cmd_archives", needs_context=False),
    "verification": _CommandSpec("_cmd_verification", needs_context=False),
    "console": _CommandSpec("_cmd_console", needs_context=False),
    "careers": _CommandSpec("_cmd_careers", needs_context=False),
    "assets": _CommandSpec("_cmd_assets", needs_context=False),
    "retrieval": _CommandSpec("_cmd_retrieval", needs_context=False),
    "hijack-guard": _CommandSpec("_cmd_hijack_guard", needs_context=False),
    "sandbox": _CommandSpec("_cmd_sandbox", needs_context=False),
    "apk": _CommandSpec("_cmd_apk"),
    "re": _CommandSpec("_cmd_re"),
    "desk": _CommandSpec("_cmd_desk"),
    "decisions": _CommandSpec("_cmd_decisions"),
    "commitments": _CommandSpec("_cmd_commitments"),
    "planning": _CommandSpec("_cmd_planning"),
    "health": _CommandSpec("_cmd_health", needs_context=False),
    "household": _CommandSpec("_cmd_household"),
    "family": _CommandSpec("_cmd_family"),
    "iddocs": _CommandSpec("_cmd_iddocs"),
    "life": _CommandSpec("_cmd_life"),
    "people": _CommandSpec("_cmd_people"),
    "prefs": _CommandSpec("_cmd_prefs", needs_context=False),
    "profile": _CommandSpec(_dispatch_profile, needs_context=False),
    "focus": _CommandSpec("_cmd_focus"),
    "workflow": _CommandSpec("_cmd_workflow"),
    "plan": _CommandSpec("_cmd_plan"),
    "museum": _CommandSpec("_cmd_museum"),
    "file": _CommandSpec("_cmd_file"),
    "community": _CommandSpec("_cmd_community"),
    "fed": _CommandSpec("_cmd_fed"),
    "fedban": _CommandSpec("_cmd_fedban"),
    "groups": _CommandSpec("_cmd_groups"),
    "digest": _CommandSpec("_cmd_digest"),
    "markets": _CommandSpec("_cmd_markets"),
    "pattern": _CommandSpec("_cmd_pattern"),
    "pump": _CommandSpec("_cmd_pump"),
    "build": _CommandSpec("_cmd_build"),
    "craft": _CommandSpec("_cmd_craft"),
    "webgame": _CommandSpec("_cmd_webgame"),
    "weather": _CommandSpec("_cmd_weather", needs_context=False),
    # Calendar needs context: the vault resolves from it
    # exactly as the service bridge / brain door resolve it.
    "calendar": _CommandSpec("_cmd_calendar"),
    # Places search needs no context boot: the composition reads
    # owner policy from the environment, like weather/health.
    "places": _CommandSpec("_cmd_places", needs_context=False),
    "why": _CommandSpec("_cmd_why"),
    "agency": _CommandSpec("_cmd_agency"),
    "vision": _CommandSpec("_cmd_vision"),
    "imggen": _CommandSpec("cmd_imggen"),
    "shorts": _CommandSpec("cmd_shorts"),
    "animato": _CommandSpec("cmd_animato"),
    "video": _CommandSpec("cmd_video"),
    "download": _CommandSpec("cmd_download"),
    "board": _CommandSpec("cmd_board"),
    "director": _CommandSpec("cmd_director"),
    "scene": _CommandSpec("cmd_scene", needs_context=False),
    "inbox": _CommandSpec("_cmd_inbox"),
    "learn": _CommandSpec("_cmd_learn"),
    "legal": _CommandSpec("_cmd_legal"),
    "matching": _CommandSpec("_cmd_matching"),
    "ledger": _CommandSpec("_cmd_ledger"),
    "commerce": _CommandSpec("_cmd_commerce", needs_context=False),
    "marketing": _CommandSpec("_cmd_marketing"),
    "property": _CommandSpec("_cmd_property"),
    "immune": _CommandSpec("_cmd_immune"),
    "impossible": _CommandSpec("_cmd_impossible"),
    "legacy": _CommandSpec("_cmd_legacy"),
    "audio": _CommandSpec("_cmd_audio"),
    "room": _CommandSpec("_cmd_room"),
    "briefing": _CommandSpec("_cmd_briefing"),
    "outcomes": _CommandSpec("_cmd_outcomes"),
    "notify": _CommandSpec("_cmd_notify"),
    "offline": _CommandSpec("_cmd_offline"),
    "av": _CommandSpec("_cmd_av"),
    "errors": _CommandSpec("_cmd_errors"),
    "heal": _CommandSpec("_cmd_heal"),
    "redteam": _CommandSpec("_cmd_redteam"),
    "airports": _CommandSpec("_cmd_airports"),
    "compute": _CommandSpec("_cmd_compute"),
    "evidence": _CommandSpec("_cmd_evidence"),
    "engage": _CommandSpec("_cmd_engage"),
    "devask": _CommandSpec("_cmd_devask"),
    "explain": _CommandSpec("_cmd_explain"),
    "regex": _CommandSpec("_cmd_regex"),
    "fmt": _CommandSpec("_cmd_fmt", needs_context=False),
    "consensus": _CommandSpec("_cmd_consensus"),
    "scholar": _CommandSpec("_cmd_scholar"),
    "papergraph": _CommandSpec("_cmd_paper_graph"),
    "visuals": _CommandSpec("_cmd_visuals"),
    "readpaper": _CommandSpec("_cmd_readpaper"),
    "soundtrack": _CommandSpec("_cmd_soundtrack"),
    "soundscape": _CommandSpec("_cmd_soundscape"),
    "flight": _CommandSpec("_cmd_flight"),
    "i18n": _CommandSpec("_cmd_i18n"),
    "location": _CommandSpec("_cmd_location"),
    "travel": _CommandSpec("_cmd_travel"),
    "breach": _CommandSpec("_cmd_breach"),
    "scam": _CommandSpec("_cmd_scam", needs_context=False),
    "burn": _CommandSpec("_cmd_burn"),
    "benchmark": _CommandSpec("_cmd_benchmark"),
}


def register_command(name: str, handler: Callable[[Any, Any], int] | None = None, *,
                     needs_context: bool = True) -> Callable[[Any, Any], int]:
    """Register a new ``nm`` command handler at runtime (plugin API).

    ``name`` must be the canonical command name (no aliases — those live in
    ``CLI_ALIASES`` in ``parser.py``). Raises :class:`ValueError` if the name
    is already registered or the handler is not callable. Works direct or as
    a decorator factory::

        register_command("mything", _cmd_mything)

        @register_command("mything")
        def _cmd_mything(args, context): ...
    """
    def _register(fn: Callable[[Any, Any], int]) -> Callable[[Any, Any], int]:
        if not name or not isinstance(name, str) or name != name.strip() \
                or name != name.lower() or " " in name:
            raise ValueError(
                "command name must be a lowercase single token")
        if not callable(fn):
            raise ValueError(f"handler for {name!r} is not callable")
        if name in _COMMANDS:
            raise ValueError(f"command {name!r} is already registered")
        if _canonical_command(name) != name:
            raise ValueError(
                f"command {name!r} collides with an existing alias")
        _COMMANDS[name] = _CommandSpec(fn, needs_context)
        _CLI_LANE_CACHE.pop(name, None)
        return fn

    if handler is None:
        return _register
    return _register(handler)


def _suggest_command(name: str) -> list[str]:
    """Closest command names to *name* (canonicals + aliases), for typos."""
    from difflib import get_close_matches

    from .parser import CLI_ALIASES

    candidates = list(dict.fromkeys(
        list(_COMMANDS) + list(CLI_ALIASES)
        + [a for aliases in CLI_ALIASES.values() for a in aliases]))
    return get_close_matches(name, candidates, n=3, cutoff=0.6)


def _record_cmdline(command: str, success: bool, *,
                    detail: str = "", status: str | None = None,
                    latency_ms: float | None = None) -> None:
    """Department learning, true labels, fail-open."""
    try:
        from ..core.department_learning import record_outcome
        record_outcome("cmdline", command or "unknown", success,
                       detail=detail, status=status,
                       latency_ms=latency_ms)
    except Exception:  # noqa: BLE001 - learning never breaks CLI
        pass


def _dispatch(args: argparse.Namespace) -> int:
    import time as _time

    from ..core.config import load_settings

    _started = _time.perf_counter()
    settings = load_settings(args.config)
    # The log.file / NM_LOG_FILE setting was silently ignored — the
    # RotatingFileHandler was never attached, so file logging never
    # happened despite being configured and documented.
    _configure_log_file(args, settings)
    args.command = _canonical_command(args.command)

    spec = _COMMANDS.get(args.command)
    if spec is None:
        suggestions = _suggest_command(args.command)
        lines = [f"unknown command: {args.command}"]
        if suggestions:
            from . import style as _style

            did = ", ".join(_style.accent(s) for s in suggestions)
            lines.append(f"did you mean: {did}?")
        lines.append("run `nm help cli` for the full command list.")
        print("\n".join(lines), file=sys.stderr)
        # Unknown command = access-path denial, never success and
        # never department incompetence.
        _record_cmdline(str(args.command), False,
                        detail="unknown command", status="denied")
        return 2

    try:
        if not spec.needs_context:
            result = spec.handler(args, settings)
        else:
            from ..agents.context import build_context

            with build_context(settings) as context:
                _attach_cli_session(context)
                _attach_timeline(context)
                result = spec.handler(args, context)
    except Exception as exc:
        _record_cmdline(str(args.command), False,
                        detail=f"{type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(_time.perf_counter() - _started)
                        * 1000)
        raise
    # Handlers returning None mean success (print-based handlers);
    # normalise so exit-code contract is always an int.
    rc = 0 if result is None else int(result)
    _record_cmdline(str(args.command), rc == 0,
                    detail="" if rc == 0 else f"exit {rc}",
                    latency_ms=(_time.perf_counter() - _started)
                    * 1000)
    return rc


def _render_config(settings: Any) -> str:
    data = settings.to_dict()
    lines: list[str] = []
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append(f"[{key}]")
            for sub_key, sub_value in value.items():
                lines.append(f"  {sub_key} = {sub_value!r}")
        else:
            lines.append(f"{key} = {value!r}")
    return "\n".join(lines)


def _configure_log_file(args: Any = None, settings: Any = None) -> None:
    """Configure file logging based on settings.

    Args:
        args: Namespace with log_level attribute (optional)
        settings: Settings object with log.file path (optional)
    """
    import logging
    from logging.handlers import RotatingFileHandler

    # CLI --log-level wins; otherwise the configured log.level.
    level = None
    if args is not None:
        level = getattr(args, "log_level", None)
    if not level and settings is not None:
        level = getattr(getattr(settings, "log", None), "level", None)
    level = level or "INFO"
    log_cfg = getattr(settings, "log", None) if settings is not None else None

    # Get log file path from settings
    log_file = ""
    if settings is not None:
        log_settings = getattr(settings, "log", None)
        if log_settings is not None:
            log_file = getattr(log_settings, "file", "")

    # If no log file configured, do nothing
    if not log_file:
        return

    # Resolve path against home if relative
    log_path = Path(log_file)
    if not log_path.is_absolute() and settings is not None:
        home = getattr(settings, "home", "~/.nomorals")
        log_path = Path(home).expanduser() / log_file

    # Create parent directories
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # Remove existing file handlers
    root_logger = logging.getLogger()
    for h in list(root_logger.handlers):
        if isinstance(h, RotatingFileHandler):
            root_logger.removeHandler(h)
            try:
                h.close()  # repeated dispatch must not leak fds
            except Exception:  # noqa: BLE001 - best effort
                pass

    # Add new rotating file handler
    handler = RotatingFileHandler(
        str(log_path),
        maxBytes=int(getattr(log_cfg, "max_bytes", 10*1024*1024) or 0),
        backupCount=int(getattr(log_cfg, "backup_count", 5) or 0),
    )
    if getattr(log_cfg, "redact", True):
        from ..core.logging_setup import RedactionFilter

        handler.addFilter(RedactionFilter())
    log_level = getattr(logging, level.upper(), logging.INFO)
    handler.setLevel(log_level)
    if getattr(log_cfg, "json", False):
        from ..core.logging_setup import JsonFormatter
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"
        ))
    root_logger.addHandler(handler)

    # Ensure root logger level allows messages through
    if root_logger.level > log_level or root_logger.level == logging.NOTSET:
        root_logger.setLevel(log_level)
