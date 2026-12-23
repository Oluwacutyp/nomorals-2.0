"""L7 — terminal UI.

``model.py`` holds the state and layout and is pure, so it is unit tested.
``app.py`` is a thin curses driver that reads keys, calls the model, and draws
the result.

    from nomorals.tui import run
    run(context)
"""

from __future__ import annotations

from .app import CURSES_AVAILABLE, TuiApp, run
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
]
