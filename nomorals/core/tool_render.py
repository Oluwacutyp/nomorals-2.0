"""Human-readable rendering for tool outputs and tool errors.

The rule this module enforces at the chat boundary:

* **No raw dicts / reprs to chat.** A tool that returns ``{"a": 1}`` must
  reach the user as ``a: 1`` lines, never ``{'a': 1}`` or a JSON blob.
* **No truncated JSON.** Values are rendered structurally and capped by
  *lines/items*, with an explicit ``… (N more)`` tail — never a mid-blob
  ``[:2500]`` cut that leaves dangling ``{"a": …``.
* **No empty errors.** ``f"failed ({exc})"`` renders ``failed ()`` when
  the exception carries no message (``Exception()``, bare ``OSError``,
  …). :func:`describe_exc` always yields a non-empty cause: the message,
  else the exception type name, else ``"unknown error"``.
* **No bare generic errors.** :func:`format_tool_error` always carries
  the real cause (status + message, like the STT fix), never just
  ``"failed"`` / ``"something went wrong"``.

Devon-only shared helper: the partner tool loop has its own renderer and
is untouched. This module never raises — worst case it returns a plain
fallback string.
"""

from __future__ import annotations

from typing import Any, Callable

from .limits import env_limit

__all__ = [
    "describe_exc",
    "outcome_message",
    "render_tool_value",
    "format_tool_error",
    "render_mapping",
]

#: Default cap on rendered lines for one tool value (structured cap,
#: not a cut). Display bound: finite by default, configurable via
#: param or NM_CORE_TOOL_RENDER_MAX_LINES; 0 = unlimited.
_MAX_LINES = 60
#: Default cap on list items rendered before the "… (N more)" tail.
#: NM_CORE_TOOL_RENDER_MAX_ITEMS; 0 = unlimited.
_MAX_ITEMS = 40
#: Default cap on a single rendered scalar line (clip + marker).
#: NM_CORE_TOOL_RENDER_MAX_LINE_CHARS; 0 = unlimited.
_MAX_LINE_CHARS = 500
#: Default cap on nested depth — deeper values collapse to "…".
#: NM_CORE_TOOL_RENDER_MAX_DEPTH; 0 = unlimited (cyclic values then
#: fall through to the fallback renderer instead of recursing).
_MAX_DEPTH = 4
#: Default cap on the never-raises fallback string (clip + marker).
#: NM_CORE_TOOL_RENDER_MAX_FALLBACK_CHARS; 0 = unlimited.
_MAX_FALLBACK_CHARS = 1000


def _resolve(param: int | None, env_name: str, default: int) -> int:
    if param is not None:
        return max(0, int(param))
    return env_limit(env_name, default)


def describe_exc(exc: BaseException | Any) -> str:
    """Non-empty human cause for an exception or error value.

    Prefers ``.message`` (framework errors), then ``str(exc)``; when both
    are blank, falls back to the type name so the caller never renders
    ``()``. Single-line, so it is safe inside ``f"… ({describe_exc(e)})"``.
    """
    if exc is None:
        return "unknown error"
    msg = ""
    if isinstance(exc, BaseException):
        msg = str(getattr(exc, "message", "") or "") or str(exc)
    else:
        msg = str(getattr(exc, "message", "") or "") or str(exc)
    msg = " ".join(str(msg).split())
    if msg:
        return msg
    name = type(exc).__name__
    return name if name and name != "Exception" else "unknown error"


def outcome_message(error: Any) -> str:
    """Non-empty message out of a registry ``Outcome.error``.

    Handles framework errors (``.message``), plain exceptions, and plain
    strings — all of which flow through ``getattr(err, 'message', err)``
    call sites today, where an empty message silently became ``""``.
    """
    if error is None:
        return "unknown error"
    if isinstance(error, str):
        return error.strip() or "unknown error"
    return describe_exc(error)


def format_tool_error(tool: str, exc_or_msg: BaseException | Any) -> str:
    """``"<tool> failed: <real cause>"`` — never bare, never empty."""
    cause = outcome_message(exc_or_msg) if isinstance(exc_or_msg, str) \
        else describe_exc(exc_or_msg)
    return f"{tool} failed: {cause}"


def _scalar(value: Any, max_line_chars: int = _MAX_LINE_CHARS) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        # Never collapse a nonzero number to zero: values outside the
        # "human" band keep their full repr (1e-06, not 0.00 → "0").
        # NaN/inf also survive via repr instead of a format crash.
        if value == 0.0:
            return "0"
        if abs(value) < 0.01 or abs(value) >= 1e15 or value != value \
                or value in (float("inf"), float("-inf")):
            return repr(value)
        return f"{value:.2f}".rstrip("0").rstrip(".")
    text = str(value)
    text = " ".join(text.split())
    if max_line_chars > 0 and len(text) > max_line_chars:
        return text[:max_line_chars] + \
            f"… (+{len(text) - max_line_chars} more chars)"
    return text or "—"


def _render(value: Any, *, depth: int, lines: list[str], indent: str,
            max_lines: int = _MAX_LINES, max_items: int = _MAX_ITEMS,
            max_line_chars: int = _MAX_LINE_CHARS,
            max_depth: int = _MAX_DEPTH) -> None:
    """Append rendered lines for ``value`` (bounded, never raises).
    Every bound treats 0 as unlimited."""
    if max_lines > 0 and len(lines) >= max_lines:
        return
    if max_depth > 0 and depth > max_depth:
        lines.append(f"{indent}…")
        return
    if isinstance(value, dict):
        if not value:
            lines.append(f"{indent}(empty)")
            return
        shown = 0
        for key, item in value.items():
            if max_lines > 0 and len(lines) >= max_lines:
                lines.append(f"{indent}… ({len(value) - shown} more fields)")
                return
            if isinstance(item, (dict, list, tuple)) and item:
                lines.append(f"{indent}{key}:")
                _render(item, depth=depth + 1, lines=lines,
                        indent=indent + "  ", max_lines=max_lines,
                        max_items=max_items,
                        max_line_chars=max_line_chars,
                        max_depth=max_depth)
            else:
                lines.append(f"{indent}{key}: {_scalar(item, max_line_chars)}")
            shown += 1
        return
    if isinstance(value, (list, tuple)):
        if not value:
            lines.append(f"{indent}(none)")
            return
        for i, item in enumerate(value):
            if max_items > 0 and i >= max_items:
                lines.append(f"{indent}… ({len(value) - max_items} more)")
                return
            if max_lines > 0 and len(lines) >= max_lines:
                lines.append(f"{indent}… ({len(value) - i} more)")
                return
            if isinstance(item, (dict, list, tuple)) and item:
                lines.append(f"{indent}•")
                _render(item, depth=depth + 1, lines=lines,
                        indent=indent + "  ", max_lines=max_lines,
                        max_items=max_items,
                        max_line_chars=max_line_chars,
                        max_depth=max_depth)
            else:
                lines.append(f"{indent}• {_scalar(item, max_line_chars)}")
        return
    lines.append(f"{indent}{_scalar(value, max_line_chars)}")


def render_tool_value(value: Any, *, max_lines: int | None = None,
                      max_items: int | None = None,
                      max_line_chars: int | None = None,
                      max_depth: int | None = None,
                      max_fallback_chars: int | None = None) -> str:
    """Render a tool result for chat: ``key: value`` lines, never JSON.

    * ``str`` → the string itself, clipped at a whole line with an
      explicit ``… (+N more lines)`` tail (never a mid-JSON cut).
    * ``dict`` → one ``key: value`` line per field, nested indented.
    * ``list`` → one ``• item`` line per entry.
    * ``None`` → ``"(no output)"``; other scalars → ``str(value)``.
    Never raises; never returns a raw ``{'a': 1}`` / ``{"a": 1}`` dump.

    Every bound: explicit param wins, else the
    ``NM_CORE_TOOL_RENDER_*`` env knob, else the finite display
    default; ``0`` at any layer = unlimited. ``max_lines`` bounds
    structured rendering too, not just plain strings.
    """
    lines_cap = _resolve(max_lines, "NM_CORE_TOOL_RENDER_MAX_LINES",
                         _MAX_LINES)
    items_cap = _resolve(max_items, "NM_CORE_TOOL_RENDER_MAX_ITEMS",
                         _MAX_ITEMS)
    chars_cap = _resolve(max_line_chars,
                         "NM_CORE_TOOL_RENDER_MAX_LINE_CHARS",
                         _MAX_LINE_CHARS)
    depth_cap = _resolve(max_depth, "NM_CORE_TOOL_RENDER_MAX_DEPTH",
                         _MAX_DEPTH)
    fallback_cap = _resolve(max_fallback_chars,
                            "NM_CORE_TOOL_RENDER_MAX_FALLBACK_CHARS",
                            _MAX_FALLBACK_CHARS)
    try:
        if value is None:
            return "(no output)"
        if isinstance(value, str):
            if not value.strip():
                return "(empty)"
            parts = value.splitlines()
            if lines_cap > 0 and len(parts) > lines_cap:
                kept = parts[:lines_cap]
                return "\n".join(kept) + \
                    f"\n… (+{len(parts) - lines_cap} more lines)"
            return value
        lines: list[str] = []
        _render(value, depth=0, lines=lines, indent="",
                max_lines=lines_cap, max_items=items_cap,
                max_line_chars=chars_cap, max_depth=depth_cap)
        return "\n".join(lines) if lines else "(no output)"
    except Exception:  # noqa: BLE001 - renderer never breaks the chat
        try:
            text = str(value)
            if fallback_cap > 0 and len(text) > fallback_cap:
                text = text[:fallback_cap] + \
                    f"… (+{len(text) - fallback_cap} more chars)"
            return text or "(no output)"
        except Exception:  # noqa: BLE001
            return "(unprintable result)"


def render_mapping(mapping: dict[str, Any], *, title: str = "",
                   **bounds: Any) -> str:
    """``render_tool_value`` for a flat mapping, with an optional title.
    ``bounds`` forwards the render bounds (max_lines etc.)."""
    body = render_tool_value(mapping, **bounds)
    return f"{title}\n{body}" if title else body


#: Progress callback type for long Devon runs:
#: ``(step_index_1_based, total_steps, tool_name, status)`` where status is
#: "start" | "parked" | "done" | "failed". "parked" means the step's tool
#: is running as a background job with heartbeats — the run moved on and
#: will collect (or already collected) the result. Callbacks must never
#: raise — Devon swallows callback errors so progress can never break
#: the run.
ProgressCallback = Callable[[int, int, str, str], None]


def emit_progress(cb: ProgressCallback | None, step: int, total: int,
                  tool: str, status: str) -> None:
    """Invoke a progress callback, swallowing callback errors."""
    if cb is None:
        return
    try:
        cb(int(step), int(total), str(tool), str(status))
    except Exception:  # noqa: BLE001 - progress never breaks the run
        pass
