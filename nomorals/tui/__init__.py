"""The terminal UI department — one complete corporation.

``model.py`` holds the state and layout and is pure, so it is unit
tested. Specialist bench: ``textwidth`` (cell measurement),
``session`` (durable snapshot/transcript), ``themes``,
``keybindings``, ``recovery`` (retry/watchdog/frame budget).
``app.py`` is a thin curses driver; ``department.py`` is the
corporation (specialists, lanes, metrics, learning, QA, proof).

    from nomorals.tui import run
    run(context)
"""

from __future__ import annotations

from .app import CURSES_AVAILABLE, TuiApp, run
from .department import (
    SPECIALISTS,
    health,
    learning_stats,
    main,
    metrics,
    parallel_map,
    qa_self_check,
    record_outcome,
    resolve_workers,
    self_proof,
)
from .keybindings import (
    bindings_from_notation,
    bindings_help,
    find_conflicts,
    merge_bindings,
    parse_notation,
)
from .model import (
    KEY_HELP,
    SLASH_COMMANDS,
    SLASH_HELP,
    SPINNER_FRAMES,
    SPINNER_FRAMES_ASCII,
    KeyAction,
    Line,
    PaletteItem,
    PaletteState,
    Panel,
    Rendered,
    SearchState,
    TuiState,
    action_for,
    clear_render_cache,
    display_width,
    fuzzy_match,
    help_overlay,
    palette_overlay,
    render,
    render_cache_stats,
    truncate_display,
)
from .recovery import FrameBudget, SubmitWatchdog, with_retry
from .session import (
    SESSION_SCHEMA,
    export_transcript,
    load_session,
    save_session,
    search_transcript,
    session_snapshot,
    state_from_snapshot,
)
from .textwidth import char_width, strip_ansi, wrap_paragraph
from .themes import (
    available_themes,
    register_theme,
    resolve_theme,
    theme_colors,
    unregister_theme,
    validate_theme,
)

__all__ = [
    "KEY_HELP", "SLASH_COMMANDS", "SLASH_HELP", "SPINNER_FRAMES",
    "SPINNER_FRAMES_ASCII", "KeyAction", "Line", "PaletteItem", "PaletteState",
    "Panel", "Rendered", "SearchState", "TuiState", "action_for",
    "fuzzy_match", "help_overlay", "palette_overlay", "render", "run",
    "TuiApp", "CURSES_AVAILABLE", "display_width", "truncate_display",
    "render_cache_stats", "clear_render_cache",
    # corporation surface (department organ)
    "SPECIALISTS", "health", "learning_stats", "main", "metrics",
    "parallel_map", "qa_self_check", "record_outcome",
    "resolve_workers", "self_proof",
    "SESSION_SCHEMA", "export_transcript", "load_session",
    "save_session", "search_transcript", "session_snapshot",
    "state_from_snapshot", "available_themes", "register_theme",
    "resolve_theme", "theme_colors", "unregister_theme",
    "validate_theme", "bindings_from_notation", "bindings_help",
    "find_conflicts", "merge_bindings", "parse_notation",
    "FrameBudget", "SubmitWatchdog", "with_retry", "char_width",
    "strip_ansi", "wrap_paragraph",
]
