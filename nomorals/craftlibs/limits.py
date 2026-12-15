"""Craftlibs caps — every hard cap in the package, resolved.

Each resolver returns the live value of its ``NM_CRAFTLIBS_*`` env
knob (read at call time, so a knob takes effect without a restart);
``0`` means unlimited. Defaults reproduce today's behaviour, except
where today's behaviour silently truncates user-visible data — those
default to unlimited (see :func:`max_prompt_chars`).

Most of these bounds guard a parser/reader against a hostile or
oversized input, so they register as protective with their shipped
finite default — still configurable, still settable to 0 = unlimited.
The registry lives in :mod:`nomorals.core.limits`; the caps-status
view (``/core caps``, ``nm core caps``) lists every knob here.
"""

from __future__ import annotations

__all__ = [
    "max_catalog_bytes",
    "max_custom_tools",
    "max_dirs_per_kind",
    "max_endpoint_bytes",
    "max_endpoint_len",
    "max_folders",
    "max_id_len",
    "max_inline_bytes",
    "max_json_depth",
    "max_json_elements",
    "max_key_bytes",
    "max_label_chars",
    "max_line_bytes",
    "max_models",
    "max_name_chars",
    "max_package_bytes",
    "max_params_bytes",
    "max_part_bytes",
    "max_path_bytes",
    "max_pointer_depth",
    "max_polls",
    "max_points",
    "max_prompt_chars",
    "max_rendered_bytes",
    "max_spec_bytes",
    "max_states",
    "max_store_bytes",
    "max_template_bytes",
    "max_text_bytes",
    "max_uri_len",
    "max_input_bytes",
    "max_default_bytes",
]


def _resolve(env_name: str, default: int, *, what: str,
             protective: bool = True) -> int:
    """Env int: unset/invalid -> ``default``; 0 -> unlimited (0)."""
    from ..core.limits import register_cap

    return int(register_cap(env_name, default, area="craftlibs", what=what,
                            protective=protective))


# ── codec (package format bounds) ─────────────────────────────────────

def max_package_bytes() -> int:
    """Largest craft package, bytes (default 64 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_PACKAGE_BYTES", 64 * 1024 * 1024,
                    what="largest craft package, bytes")


def max_part_bytes() -> int:
    """Largest single part in a package, bytes (default 32 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_PART_BYTES", 32 * 1024 * 1024,
                    what="largest single part in a package, bytes")


def max_json_depth() -> int:
    """Deepest JSON nesting in a package (default 100)."""
    return _resolve("NM_CRAFTLIBS_MAX_JSON_DEPTH", 100,
                    what="deepest JSON nesting in a package")


def max_json_elements() -> int:
    """Most JSON elements in a package (default 500,000)."""
    return _resolve("NM_CRAFTLIBS_MAX_JSON_ELEMENTS", 500_000,
                    what="most JSON elements in a package")


# ── spec (ai-core spec.rs port) ────────────────────────────────────────

def max_spec_bytes() -> int:
    """Largest spec text, bytes (default 32 KiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_SPEC_BYTES", 32 * 1024,
                    what="largest spec text, bytes")


def max_models() -> int:
    """Most models in a spec (default 16)."""
    return _resolve("NM_CRAFTLIBS_MAX_MODELS", 16,
                    what="most models in a spec")


def max_template_bytes() -> int:
    """Largest body template, bytes (default 4 KiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_TEMPLATE_BYTES", 4 * 1024,
                    what="largest body template, bytes")


def max_rendered_bytes() -> int:
    """Largest rendered template output, bytes (default 4 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_RENDERED_BYTES", 4 * 1024 * 1024,
                    what="largest rendered template output, bytes")


def max_pointer_depth() -> int:
    """Deepest JSON pointer in a spec (default 8 levels)."""
    return _resolve("NM_CRAFTLIBS_MAX_POINTER_DEPTH", 8,
                    what="deepest JSON pointer in a spec, levels")


def max_states() -> int:
    """Most states in a spec (default 16)."""
    return _resolve("NM_CRAFTLIBS_MAX_STATES", 16,
                    what="most states in a spec")


def max_path_bytes() -> int:
    """Longest path in a spec, bytes (default 256)."""
    return _resolve("NM_CRAFTLIBS_MAX_PATH_BYTES", 256,
                    what="longest path in a spec, bytes")


# ── ai helpers ─────────────────────────────────────────────────────────

def max_label_chars() -> int:
    """Longest label/name, chars (default 80)."""
    return _resolve("NM_CRAFTLIBS_MAX_LABEL_CHARS", 80,
                    what="longest label/name, chars")


def max_endpoint_bytes() -> int:
    """Longest endpoint address, bytes (default 2048)."""
    return _resolve("NM_CRAFTLIBS_MAX_ENDPOINT_BYTES", 2048,
                    what="longest endpoint address, bytes")


def max_key_bytes() -> int:
    """Longest key text, bytes (default 4096)."""
    return _resolve("NM_CRAFTLIBS_MAX_KEY_BYTES", 4096,
                    what="longest key text, bytes")


def max_endpoint_len() -> int:
    """Longest endpoint text, bytes (default 2048)."""
    return _resolve("NM_CRAFTLIBS_MAX_ENDPOINT_LEN", 2048,
                    what="longest endpoint text, bytes")


def max_prompt_chars() -> int:
    """Longest stored prompt, chars.

    The old behaviour clipped a stored prompt silently at 2000 chars
    — silent truncation of user-visible data — so the default here is
    unlimited (0); set the knob to opt back into a clip.
    """
    return _resolve("NM_CRAFTLIBS_MAX_PROMPT_CHARS", 0,
                    what="longest stored prompt, chars",
                    protective=False)


def max_id_len() -> int:
    """Longest id, bytes (default 128)."""
    return _resolve("NM_CRAFTLIBS_MAX_ID_LEN", 128,
                    what="longest id, bytes")


def max_folders() -> int:
    """Most model folders (default 32)."""
    return _resolve("NM_CRAFTLIBS_MAX_FOLDERS", 32,
                    what="most model folders")


def max_dirs_per_kind() -> int:
    """Most directories per model kind (default 64)."""
    return _resolve("NM_CRAFTLIBS_MAX_DIRS_PER_KIND", 64,
                    what="most directories per model kind")


def max_inline_bytes() -> int:
    """Largest inline payload, bytes (default 32 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_INLINE_BYTES", 32 * 1024 * 1024,
                    what="largest inline payload, bytes")


def max_text_bytes() -> int:
    """Largest text payload, bytes (default 4 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_TEXT_BYTES", 4 * 1024 * 1024,
                    what="largest text payload, bytes")


def max_uri_len() -> int:
    """Longest URI, chars (default 4096)."""
    return _resolve("NM_CRAFTLIBS_MAX_URI_LEN", 4096,
                    what="longest URI, chars")


def max_catalog_bytes() -> int:
    """Largest catalog text, bytes (default 256 KiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_CATALOG_BYTES", 256 * 1024,
                    what="largest catalog text, bytes")


def max_params_bytes() -> int:
    """Largest request params, bytes (default 64 KiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_PARAMS_BYTES", 64 * 1024,
                    what="largest request params, bytes")


def max_points() -> int:
    """Most points in a segment (default 32)."""
    return _resolve("NM_CRAFTLIBS_MAX_POINTS", 32,
                    what="most points in a segment")


def max_name_chars() -> int:
    """Longest segment name, chars.

    The old behaviour silently dropped an over-long result name
    (``found.name = None``) — silent truncation of user-visible
    data — so the default here is unlimited (0); set the knob to
    opt back into a cap.
    """
    return _resolve("NM_CRAFTLIBS_MAX_NAME_CHARS", 0,
                    what="longest segment name, chars",
                    protective=False)


def max_default_bytes() -> int:
    """Default largest read, bytes (default 1 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_DEFAULT_BYTES", 1024 * 1024,
                    what="default largest read, bytes")


def max_line_bytes() -> int:
    """Longest line read, bytes (default 64 KiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_LINE_BYTES", 64 * 1024,
                    what="longest line read, bytes")


def max_store_bytes() -> int:
    """Largest store file, bytes (default 1 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_STORE_BYTES", 1024 * 1024,
                    what="largest store file, bytes")


def max_custom_tools() -> int:
    """Most custom tools in a store (default 64)."""
    return _resolve("NM_CRAFTLIBS_MAX_CUSTOM_TOOLS", 64,
                    what="most custom tools in a store")


def max_polls() -> int:
    """Most conformance polls before a job is declared stuck (default 1000)."""
    return _resolve("NM_CRAFTLIBS_MAX_POLLS", 1000,
                    what="most conformance polls before a job is declared stuck")


def max_input_bytes() -> int:
    """Largest PDF input, bytes (default 512 MiB)."""
    return _resolve("NM_CRAFTLIBS_MAX_INPUT_BYTES", 512 * 1024 * 1024,
                    what="largest PDF input, bytes")


# ── registry population ────────────────────────────────────────────────
# Call every resolver once at import so the caps-status view
# (``/core caps``, ``nm core caps``) sees every knob without needing
# a call first. Each call is a cheap env read; later calls
# re-register idempotently. Keep this list in sync with the resolvers
# above — the slice-6 guard test fails if a resolver is missing here.
for _resolver in tuple(globals()[name] for name in __all__):
    _resolver()
del _resolver
