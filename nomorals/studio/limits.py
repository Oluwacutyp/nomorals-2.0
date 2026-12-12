"""Studio extension limits — every hard cap in the package, resolved.

The Studio store is a port of the upstream ``craft-extensions``
contract, so its bounds shipped as module constants (64 KiB
manifests, 32 apps, 64-char ids, 8-deep paths). Those bounds are
real protections against hostile archives — but a hard-coded
constant is not a policy. Each limit below resolves, in order:

1. an explicit argument where the call site takes one (none do today);
2. its ``NM_STUDIO_*`` env var;
3. the shipped default (the upstream constant).

``0`` in the env means unlimited for that limit. Defaults are
unchanged from the port, so an unconfigured box behaves exactly
as before; the owner turns a dial only when a legitimate package
outgrows it.
"""

from __future__ import annotations

import os

__all__ = [
    "max_app_id_len",
    "max_apps",
    "max_depth",
    "max_extension_id_len",
    "max_manifest_bytes",
    "max_override_apps",
    "max_panel_blocks",
    "max_panel_bytes",
    "max_panel_label_chars",
    "max_panel_text_chars",
    "max_path_bytes",
    "max_segment_bytes",
    "max_theme_bytes",
    "max_tokens_per_app",
]


def _resolve(env_name: str, default: int) -> int | None:
    """Env int: unset/invalid -> ``default``; 0 -> unlimited (None)."""
    raw = (os.environ.get(env_name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return None if value == 0 else max(1, value)


def max_manifest_bytes() -> int | None:
    """Largest ``craft-extension.json`` in bytes (default 64 KiB)."""
    return _resolve("NM_STUDIO_MAX_MANIFEST_BYTES", 64 * 1024)


def max_apps() -> int | None:
    """Most apps one manifest may target (default 32)."""
    return _resolve("NM_STUDIO_MAX_APPS", 32)


def max_theme_bytes() -> int | None:
    """Largest ``theme.json`` in bytes (default 64 KiB)."""
    return _resolve("NM_STUDIO_MAX_THEME_BYTES", 64 * 1024)


def max_override_apps() -> int | None:
    """Most apps one theme may tune (default 32)."""
    return _resolve("NM_STUDIO_MAX_OVERRIDE_APPS", 32)


def max_tokens_per_app() -> int | None:
    """Most colour tokens per app in a theme (default 64)."""
    return _resolve("NM_STUDIO_MAX_TOKENS_PER_APP", 64)


def max_panel_bytes() -> int | None:
    """Largest ``panel.json`` in bytes (default 64 KiB)."""
    return _resolve("NM_STUDIO_MAX_PANEL_BYTES", 64 * 1024)


def max_panel_blocks() -> int | None:
    """Most blocks in one panel file (default 32)."""
    return _resolve("NM_STUDIO_MAX_PANEL_BLOCKS", 32)


def max_panel_text_chars() -> int | None:
    """Longest text block in a panel (default 2000 chars)."""
    return _resolve("NM_STUDIO_MAX_PANEL_TEXT_CHARS", 2000)


def max_panel_label_chars() -> int | None:
    """Longest label/value in a panel (default 64 chars)."""
    return _resolve("NM_STUDIO_MAX_PANEL_LABEL_CHARS", 64)


def max_extension_id_len() -> int | None:
    """Longest extension id (default 64 chars)."""
    return _resolve("NM_STUDIO_MAX_EXTENSION_ID", 64)


def max_app_id_len() -> int | None:
    """Longest app id (default 32 chars)."""
    return _resolve("NM_STUDIO_MAX_APP_ID", 32)


def max_path_bytes() -> int | None:
    """Longest file path in a package, UTF-8 bytes (default 200)."""
    return _resolve("NM_STUDIO_MAX_PATH_BYTES", 200)


def max_segment_bytes() -> int | None:
    """Longest single path segment, UTF-8 bytes (default 64)."""
    return _resolve("NM_STUDIO_MAX_SEGMENT_BYTES", 64)


def max_depth() -> int | None:
    """Deepest folder nesting in a package (default 8)."""
    return _resolve("NM_STUDIO_MAX_DEPTH", 8)
