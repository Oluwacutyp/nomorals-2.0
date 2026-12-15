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
    "max_state_bytes",
    "max_theme_bytes",
    "max_tokens_per_app",
]


def _resolve(env_name: str, default: int, *, what: str) -> int | None:
    """Env int: unset/invalid -> ``default``; 0 -> unlimited (None).

    Every resolution also records the knob in the central cap
    registry (:func:`nomorals.core.limits.register_cap`) so the
    caps-status view (``/core caps``, ``nm core caps``) sees it.
    All Studio bounds are archive-validation protections (see the
    module docstring), so they register as protective with their
    shipped finite default — still settable to 0 = unlimited.
    """
    from ..core.limits import register_cap

    value = register_cap(env_name, default, area="studio", what=what,
                         protective=True)
    if value == 0:
        return None
    return max(1, int(value))


def max_manifest_bytes() -> int | None:
    """Largest ``craft-extension.json`` in bytes (default 64 KiB)."""
    return _resolve("NM_STUDIO_MAX_MANIFEST_BYTES", 64 * 1024,
                    what="largest craft-extension.json manifest, bytes")


def max_apps() -> int | None:
    """Most apps one manifest may target (default 32)."""
    return _resolve("NM_STUDIO_MAX_APPS", 32,
                    what="most apps one manifest may target")


def max_theme_bytes() -> int | None:
    """Largest ``theme.json`` in bytes (default 64 KiB)."""
    return _resolve("NM_STUDIO_MAX_THEME_BYTES", 64 * 1024,
                    what="largest theme.json, bytes")


def max_override_apps() -> int | None:
    """Most apps one theme may tune (default 32)."""
    return _resolve("NM_STUDIO_MAX_OVERRIDE_APPS", 32,
                    what="most apps one theme may tune")


def max_tokens_per_app() -> int | None:
    """Most colour tokens per app in a theme (default 64)."""
    return _resolve("NM_STUDIO_MAX_TOKENS_PER_APP", 64,
                    what="most colour tokens per app in a theme")


def max_panel_bytes() -> int | None:
    """Largest ``panel.json`` in bytes (default 64 KiB)."""
    return _resolve("NM_STUDIO_MAX_PANEL_BYTES", 64 * 1024,
                    what="largest panel.json, bytes")


def max_panel_blocks() -> int | None:
    """Most blocks in one panel file (default 32)."""
    return _resolve("NM_STUDIO_MAX_PANEL_BLOCKS", 32,
                    what="most blocks in one panel file")


def max_panel_text_chars() -> int | None:
    """Longest text block in a panel (default 2000 chars)."""
    return _resolve("NM_STUDIO_MAX_PANEL_TEXT_CHARS", 2000,
                    what="longest text block in a panel, chars")


def max_panel_label_chars() -> int | None:
    """Longest label/value in a panel (default 64 chars)."""
    return _resolve("NM_STUDIO_MAX_PANEL_LABEL_CHARS", 64,
                    what="longest label/value in a panel, chars")


def max_extension_id_len() -> int | None:
    """Longest extension id (default 64 chars)."""
    return _resolve("NM_STUDIO_MAX_EXTENSION_ID", 64,
                    what="longest extension id, chars")


def max_app_id_len() -> int | None:
    """Longest app id (default 32 chars)."""
    return _resolve("NM_STUDIO_MAX_APP_ID", 32,
                    what="longest app id, chars")


def max_path_bytes() -> int | None:
    """Longest file path in a package, UTF-8 bytes (default 200)."""
    return _resolve("NM_STUDIO_MAX_PATH_BYTES", 200,
                    what="longest file path in a package, UTF-8 bytes")


def max_segment_bytes() -> int | None:
    """Longest single path segment, UTF-8 bytes (default 64)."""
    return _resolve("NM_STUDIO_MAX_SEGMENT_BYTES", 64,
                    what="longest single path segment, UTF-8 bytes")


def max_depth() -> int | None:
    """Deepest folder nesting in a package (default 8)."""
    return _resolve("NM_STUDIO_MAX_DEPTH", 8,
                    what="deepest folder nesting in a package")


def max_state_bytes() -> int | None:
    """Largest installed-extensions state file, bytes (default 4 MiB)."""
    return _resolve("NM_STUDIO_MAX_STATE_BYTES", 4 * 1024 * 1024,
                    what="largest installed-extensions state file, bytes")


# ── registry population ────────────────────────────────────────────────
# Call every resolver once at import so the caps-status view
# (``/core caps``, ``nm core caps``) sees every knob without needing
# a call first. Each call is a cheap env read; later calls
# re-register idempotently. Keep this list in sync with the resolvers
# above — the slice-6 guard test fails if a resolver is missing here.
for _resolver in tuple(globals()[name] for name in __all__):
    _resolver()
del _resolver
