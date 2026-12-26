"""TUI keybindings department: notation, merging, conflicts.

Owner keybindings in human notation (``ctrl-p``, ``F1``, ``up``,
``alt-x``, ``enter``) parse to the raw key strings the model
expects, merge over the defaults (an explicitly empty owner map
is respected — no bindings, not defaults), and report conflicts
(two notations landing on one raw key) instead of silently
shadowing. Help export keeps the overlay honest about the
bindings actually in force.
"""

from __future__ import annotations

from typing import Any

from .model import DEFAULT_BINDINGS, KeyAction

__all__ = [
    "bindings_from_notation", "bindings_help", "find_conflicts",
    "merge_bindings", "parse_notation",
]

_NAMED = {
    "enter": "\n", "return": "\n", "tab": "\t", "esc": "\x1b",
    "escape": "\x1b", "backspace": "\x7f", "space": " ",
    "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C",
    "left": "\x1b[D", "home": "\x01", "end": "\x05",
    "delete": "\x1b[3~", "del": "\x1b[3~",
    "pageup": "u", "pagedown": "d", "pgup": "u", "pgdn": "d",
    "f1": "?",
}


def parse_notation(notation: str) -> str:
    """Parse human key notation to the raw key string.

    ``ctrl-p`` / ``c-p`` / ``^P`` -> Ctrl-P; ``alt-x`` / ``meta-x``
    -> ESC x; named keys (enter, up, f1, ...) map to their model
    sequences; a single character is itself. Unknown notation is
    a named error, never a silent no-op binding.
    """
    if not isinstance(notation, str):
        raise ValueError("key notation must be a string")
    text = notation.strip()
    if not text:
        raise ValueError("empty key notation")
    lower = text.lower()
    if lower in _NAMED:
        return _NAMED[lower]
    if lower.startswith(("ctrl-", "c-", "control-")):
        rest = lower.split("-", 1)[1]
        if len(rest) == 1 and rest.isalpha():
            return chr(ord(rest) - ord("a") + 1)
        raise ValueError(f"bad ctrl notation {notation!r}")
    if lower.startswith(("alt-", "meta-", "m-")):
        rest = text.split("-", 1)[1]
        if len(rest) == 1:
            return "\x1b" + rest
        raise ValueError(f"bad alt notation {notation!r}")
    if text.startswith("^") and len(text) == 2 and text[1].isalpha():
        return chr(ord(text[1].lower()) - ord("a") + 1)
    if len(text) == 1:
        return text
    raise ValueError(f"unknown key notation {notation!r}")


def _action(value: Any) -> KeyAction:
    """KeyAction from an enum or its name/value string."""
    if isinstance(value, KeyAction):
        return value
    text = str(value).strip().lower()
    for action in KeyAction:
        if text in (action.name.lower(), action.value):
            return action
    raise ValueError(f"unknown key action {value!r}")


def bindings_from_notation(
        mapping: dict[str, Any]) -> dict[str, KeyAction]:
    """``{"ctrl-p": "palette"}`` -> raw-key binding table."""
    return {parse_notation(notation): _action(action)
            for notation, action in mapping.items()}


def find_conflicts(mapping: dict[str, Any]) -> list[dict[str, Any]]:
    """Notations that land on the same raw key with different
    actions (the later one would silently shadow the earlier)."""
    seen: dict[str, tuple[str, KeyAction]] = {}
    conflicts: list[dict[str, Any]] = []
    for notation, action in mapping.items():
        raw = parse_notation(notation)
        resolved = _action(action)
        if raw in seen and seen[raw][1] is not resolved:
            conflicts.append({
                "key": repr(raw),
                "notations": [seen[raw][0], notation],
                "actions": [seen[raw][1].value, resolved.value]})
        seen[raw] = (notation, resolved)
    return conflicts


def merge_bindings(
        owner: dict[str, KeyAction] | None = None,
        *, base: dict[str, KeyAction] | None = None,
        ) -> dict[str, KeyAction]:
    """Owner bindings over the defaults.

    ``owner=None`` keeps the defaults; ``owner={}`` is an explicit
    owner choice of no bindings and is respected exactly.
    """
    if owner is not None:
        if base is None:
            return dict(owner)
        merged = dict(base)
        merged.update(owner)
        return merged
    return dict(base if base is not None else DEFAULT_BINDINGS)


def bindings_help(
        bindings: dict[str, KeyAction] | None = None,
        ) -> list[tuple[str, str]]:
    """(key, action) rows for the bindings actually in force."""
    table = DEFAULT_BINDINGS if bindings is None else bindings
    rows = []
    for key, action in sorted(table.items(),
                              key=lambda kv: kv[1].value):
        if len(key) == 1 and ord(key) < 32:
            label = f"Ctrl-{chr(ord(key) + ord('a') - 1).upper()}"
        elif key.startswith("\x1b["):
            label = {"\x1b[A": "Up", "\x1b[B": "Down",
                     "\x1b[C": "Right", "\x1b[D": "Left",
                     "\x1b[3~": "Del"}.get(key, repr(key))
        else:
            label = repr(key) if not key.isprintable() else key
        rows.append((label, action.value))
    return rows
