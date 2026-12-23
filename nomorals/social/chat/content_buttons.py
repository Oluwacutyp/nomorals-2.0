"""Content-derived buttons — the final derivation rung, every surface.

Owner rule (2026-12-07): buttons everywhere, no surface without
them, dynamic and content-correlated — the strip reflects what the
message shows and what the player can do next. Owner live report
(2026-12-08): the userbot still has no buttons, WhatsApp has none
either.

Measured on 4f0beb81: the personal table + bespoke branches +
adaptive kind strips covered ~53 of 721 commands; 668 commands
shipped buttonless on a plain reply, on every surface. Authoring
668 more strips by hand is the per-command patch shape the owner
rejected — the registry already knows each command's next actions:

* ``COMMAND_DETAILS[cmd]["usage"]`` names the command's own verbs;
  a verb that runs bare (no required ``<arg>``) is a real next
  action on THIS command's output.
* ``COMMAND_DETAILS[cmd]["related"]`` names its sibling views.
* The reply text itself names exact next commands (``/drafts
  post 3``) — those win first, with their exact arguments.

So the strip derives, in order: commands the reply names, the
origin command's bare-runnable usage verbs, its related commands,
and Home. One mechanism, every command, every surface — the
adapters render the same keyboard shape in their own honest form
(native inline keyboard, Discord view, WhatsApp interactive/list,
tappable action lines where no keyboard renders).

No filler law preserved: plain chat (no origin command, no named
command) returns None and ships plain. A verb needing an argument
never rides — a tap that lands on usage text is a dead end, not an
action. Placeholders never ride. Over-budget payloads are omitted,
never truncated. This module never raises.

Wave-17 law (owner live report: bare /search earned truncated
buttons mined from its own error sentence — "Search Needs 1
Argument(s)", "Help Search Shows The Usa…"): buttons are NEVER
derived from error prose, and never truncated. A rendered usage
error short-circuits to its DECLARED actions
(``control.usage_error_from_text`` → registry verbs/choices/help).
A plain-prose command mention rides only when every argument word
matches the command's declared shape (usage vocabulary, a command
name, or an id-like token) and the invocation satisfies arity —
"/status errors 2 please" is a sentence, not a button; an authored
exact command belongs in a code span, which is a declaration.
"""

from __future__ import annotations

import re
from typing import Any

from ...core.limits import register_cap, take
from .failures import record_failure
from .tgbot_buttons import HOME_BUTTON, check_callback_data, grid_layout

__all__ = ["content_buttons_for", "owner_buttons_for"]

Button = tuple[str, str]
Keyboard = list[list[Button]]

#: Content-strip bounds (slice 25: the AST scan misses these
#: infix ``*_MAX_*`` names). 0 = no bound at each site.
_MAX_ACTIONS = register_cap(
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_ACTIONS", 6, area="social",
    what="most action buttons on one content strip (0 = unlimited)",
)
_MAX_MENTIONED = register_cap(
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_MENTIONED", 4, area="social",
    what="most mentioned commands kept on one content strip (0 = unlimited)",
)
_MAX_VERBS = register_cap(
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_VERBS", 3, area="social",
    what="most usage verbs kept on one content strip (0 = unlimited)",
)
_MAX_RELATED = register_cap(
    "NM_SOCIAL_CONTENT_BUTTONS_MAX_RELATED", 2, area="social",
    what="most related commands kept on one content strip (0 = unlimited)",
)

_CODE_SPAN = re.compile(r"`(/[^`\n]+)`|<code>(/[^<\n]+)</code>")
_CMD_HEAD = re.compile(r"^/([a-z0-9][a-z0-9_-]*)(?:\s+(.*))?$", re.S)
_PLACEHOLDER = re.compile(r"[<>{}\[\]…]|\.\.\.")


#: Cached registry snapshot + its invalidation key. The declared-
#: shape check consults the registry per mentioned token; rebuilding
#: 786-name frozensets per token made surface-matrix derivations
#: quadratic. The key tracks the registry's own mutation surface:
#: dynamic registration grows CONTROL_COMMANDS/COMMAND_DETAILS in
#: place and rebinds PUBLIC_COMMANDS, so (sizes, public identity)
#: changes exactly when the snapshot would.
_REGISTRY_CACHE: tuple | None = None


def _registry() -> tuple[dict[str, Any], frozenset[str],
                         frozenset[str]]:
    """(COMMAND_DETAILS, known names, public names), lazy —
    control is a big module and importing it at load would drag
    the command surface into every consumer. Empty on failure:
    derivation degrades to None, never a crash, never a guessed
    registry."""
    global _REGISTRY_CACHE
    try:
        from . import control as _control

        key = (len(_control.CONTROL_COMMANDS),
               len(_control.COMMAND_DETAILS),
               id(_control.PUBLIC_COMMANDS))
        if _REGISTRY_CACHE is not None and _REGISTRY_CACHE[0] == key:
            return _REGISTRY_CACHE[1]
        # Catalog navigation is public scope (audience-filtered
        # render); document continuations are admitted by exact
        # payload scope in _mentioned_commands.
        public = frozenset(
            {str(k).lower() for k in _control.PUBLIC_COMMANDS}
            | {str(k).lower() for k in _control.CATALOG_COMMANDS})
        known = frozenset(
            {str(k).lower() for k in _control.CONTROL_COMMANDS}
            | public)
        snapshot = (_control.COMMAND_DETAILS, known, public)
        _REGISTRY_CACHE = (key, snapshot)
        return snapshot
    except Exception as exc:  # noqa: BLE001 - derivation never breaks a send
        record_failure("content_buttons._registry", exc)
        return {}, frozenset(), frozenset()


#: Longest button label this layer ships. A longer label is
#: OMITTED, never truncated — a cut-off label ("…Shows The Usa")
#: is the wave-17 nonsense-button bug in miniature.
_MAX_BUTTON_LABEL = 40


def _btn(label: str, data: str) -> Button | None:
    if len(label) > _MAX_BUTTON_LABEL:
        return None
    try:
        check_callback_data(data)
    except ValueError:
        return None
    return (label, data)


def _label_for(data: str) -> str:
    """Verb+object label from the command itself: ``drafts post 3``
    → ``Drafts Post 3``; a bare command → its own name."""
    words = [w for w in re.split(r"[\s_-]+", data.strip()) if w]
    return " ".join(w[:1].upper() + w[1:] for w in words) or data


def _declared_shape_ok(kind: str, tail: str,
                       known: frozenset[str]) -> bool:
    """Does a plain-prose mention match the command's declared
    shape? Every argument word must be declared vocabulary (a
    word of the usage string — verb, choice, or placeholder name),
    a registered command name (``/help search``), or an id-like
    token (digits / ``=`` / ``:`` / ``.`` / ``-`` …). A prose word
    ("needs", "shows", "please") fails the WHOLE mention: trimming
    the sentence to fit would still be a prose-derived button."""
    details_by_cmd, _known, _public = _registry()
    details = details_by_cmd.get(kind) or {}
    vocab = set(re.findall(r"[a-z][a-z0-9_-]*",
                           str(details.get("usage") or "").lower()))
    vocab |= {t.lower() for t in re.findall(
        r"/?([a-z0-9][a-z0-9_-]*)",
        str(details.get("related") or ""))}
    for token in str(tail or "").split():
        word = token.strip(".,;:!?()[]{}\"'").lower()
        if not word:
            return False
        if word in vocab or word in known:
            continue
        if any(ch.isdigit() for ch in word) or any(
                ch in word for ch in "=:/.@#_+-"):
            continue  # id-like: page, key=value, slug, path…
        return False
    return True


def _mentioned_commands(text: str, known: frozenset[str],
                        origin_data: str) -> list[str]:
    """Exact commands the reply names as next actions, in order.

    Code spans are authored exact commands — a declaration, taken
    verbatim. Plain mentions ride the copyable-command scanner's
    tuned contexts but must ALSO match the command's declared
    shape (:func:`_declared_shape_ok`): the scanner cannot tell
    "/search status" (a declared action) from "/search needs 1
    argument(s)" (a sentence), so the registry decides. Both
    forms must satisfy the command's arity — a tap never lands on
    a usage error. Registry-validated, placeholder-free, never
    the origin re-run."""
    found: list[str] = []
    seen: set[str] = set()

    def _take(raw: str, *, authored: bool) -> None:
        cmd = " ".join(str(raw or "").strip().split())
        m = _CMD_HEAD.match(cmd)
        if not m:
            return
        kind = m.group(1).lower()
        tail = m.group(2) or ""
        if kind not in known:
            # Chat-bound continuation payloads (read go/get <token>
            # …) are public scope by verb form, though the /read
            # desk itself is personal.
            try:
                from .control import command_scope
                if command_scope(kind, tail) != "continuation":
                    return
            except Exception:  # noqa: BLE001
                return
        if _PLACEHOLDER.search(cmd):
            return
        # Arity: a mentioned invocation that would itself earn a
        # usage error is not an action. Kinds outside the real
        # catalog (the caller's own known set) are trusted as
        # declared by that caller.
        try:
            from .control import CONTROL_COMMANDS
            spec = CONTROL_COMMANDS.get(kind)
        except Exception:  # noqa: BLE001
            spec = None
        if spec is not None:
            n = len(tail.split()) if tail else 0
            min_args, max_args = spec
            if n < min_args or (max_args is not None
                                and n > max_args):
                return
            if not authored and not _declared_shape_ok(
                    kind, tail, known):
                return
        data = cmd[1:]
        if data == origin_data or data in seen:
            return
        seen.add(data)
        found.append(data)

    body = str(text or "")
    for m in _CODE_SPAN.finditer(body):
        _take(m.group(1) or m.group(2) or "", authored=True)
    try:
        from .output_style import find_copyable_commands

        for _start, _end, cmd in find_copyable_commands(body):
            _take(cmd, authored=False)
    except Exception as exc:  # noqa: BLE001
        record_failure("content_buttons._mentioned_commands", exc)
    return take(found, _MAX_MENTIONED)


def _usage_verbs(cmd: str, usage: str) -> list[str]:
    """The command's bare-runnable verbs from its usage string —
    delegated to the registry's one derivation
    (:func:`control.declared_bare_verbs_from_usage`) so the
    content strip and the usage-error strip agree on what is
    declared; this layer only applies its strip bound."""
    from .control import declared_bare_verbs_from_usage

    return take(declared_bare_verbs_from_usage(cmd, usage),
                _MAX_VERBS)


def _related_commands(details: dict[str, Any],
                      known: frozenset[str]) -> list[str]:
    """Sibling commands from the registry's related field
    (``/status /platforms``) — registry-validated only."""
    out: list[str] = []
    # Related rides both shapes in the registry: "/status
    # /platforms" and bare "equip, unequip, repair" — either way
    # only registry-validated names ride.
    for token in re.findall(r"/?([a-z0-9][a-z0-9_-]*)",
                            str(details.get("related") or "")):
        name = token.lower()
        if name in known and name not in out:
            out.append(name)
    return take(out, _MAX_RELATED)


def content_buttons_for(text: str = "",
                        origin_command: str = "",
                        public_only: bool = False) -> Keyboard | None:
    """The content strip for a reply, or None for plain chat.

    ``origin_command`` is the command this reply answers (with or
    without the slash, args included). Mentioned commands win,
    then the origin's usage verbs, then its related commands;
    Home closes every strip. None only when nothing is relevant:
    no named command and no known origin — a chat reply never
    inherits filler.

    ``public_only`` is the public-audience form (a group room, a
    stranger): only public-scope commands may ride — a personal
    command's verbs/related never leak onto a room reply, and the
    closing button is Help. The owner's DM gets the full form on
    every surface."""
    try:
        # Wave 17: a usage error carries its DECLARED actions —
        # never mine its prose for buttons (the "/search needs 1
        # argument(s)" nonsense-button bug). Scope rides along:
        # public_only collapses a personal command's strip.
        from .control import usage_error_from_text

        usage_error = usage_error_from_text(text)
        if usage_error is not None:
            rows = usage_error.buttons(public_only=public_only)
            if not public_only and rows and not any(
                    data == HOME_BUTTON[1]
                    for _label, data in
                    (btn for row in rows for btn in row)):
                rows = rows + [[HOME_BUTTON]]
            return rows or None
        details_by_cmd, known, public = _registry()
        if not known:
            return None
        allowed = public if public_only else known
        origin = str(origin_command or "").strip().lstrip("/")
        origin_kind = origin.split(None, 1)[0].lower() if origin else ""

        datas: list[str] = []
        seen: set[str] = set()

        def _add(data: str) -> None:
            data = " ".join(str(data or "").strip().split())
            if data and data not in seen and (
                    not _MAX_ACTIONS or len(datas) < _MAX_ACTIONS):
                seen.add(data)
                datas.append(data)

        for data in _mentioned_commands(text, allowed, origin):
            _add(data)

        details = (details_by_cmd.get(origin_kind) or {}
                   if origin_kind in allowed else {})
        if details:
            for verb in _usage_verbs(origin_kind,
                                     str(details.get("usage") or "")):
                _add(f"{origin_kind} {verb}")
            for name in _related_commands(details, allowed):
                if name != origin_kind:
                    _add(name)

        if not datas:
            return None
        buttons = [b for b in (_btn(_label_for(d), d) for d in datas)
                   if b is not None]
        if not buttons:
            return None
        rows = grid_layout([[b] for b in buttons]) or []
        home = ("❓ Help", "help") if public_only else HOME_BUTTON
        if not any(data == home[1] for _label, data in buttons):
            rows.append([home])
        return rows
    except Exception as exc:  # noqa: BLE001 - derivation never breaks a send
        record_failure("content_buttons.content_buttons_for", exc)
        return None


def owner_buttons_for(text: str = "", origin_command: str = "",
                      output_kind: str | None = None,
                      output_meta: dict[str, Any] | None = None
                      ) -> Keyboard | None:
    """The full owner-surface derivation chain in one call:
    personal strip, adaptive kind/content patterns, then the
    content strip. The Telegram/WhatsApp adapters inline the
    same chain (their derivation predates this module); the
    text-only owner surfaces (SMS, web, local console) call this
    so no surface derives by a different rule. Never raises."""
    try:
        from .adaptive_buttons import adaptive_buttons_for
        from .tgbot_buttons import personal_buttons_for

        return (personal_buttons_for(text, origin_command)
                or adaptive_buttons_for(
                    output_kind=output_kind, payload=output_meta,
                    origin_command=origin_command, text=text)
                or content_buttons_for(text, origin_command))
    except Exception as exc:  # noqa: BLE001
        record_failure("content_buttons.owner_buttons_for", exc)
        return None
