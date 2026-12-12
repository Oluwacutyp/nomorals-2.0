"""Chat surface for triggers: ``/trigger`` (owner-only at dispatch).

Resolves the LIVE engine from ``context.extras[ENGINE_KEY]`` (boot
attaches it with send_message bound) and only falls back to a fresh
engine over ``context.db`` — the old CLI/API surfaces each built their
own engine and silently lost the message-action send path.

Return shape matches the other control handlers (runtime_schedule,
saved_search.control_watch): a plain ``str``, or an
``ActionableMessage`` when buttons attach.  Every command shown is its
own backticked line so it copies individually; buttons carry
``trigger <verb> <id-prefix>`` (ids resolve by unique prefix, which
also keeps callback payloads inside Telegram's budget) plus Home.
"""

from __future__ import annotations

import shlex
from typing import Any

from ..core.logging_setup import get_logger
from . import display
from .engine import resolve_engine
from .failures import format_failures, record_failure
from .models import TriggerError, public_condition
from .templates import list_templates

_log = get_logger(__name__)

__all__ = ["control_trigger", "resolve_trigger_ref", "public_trigger"]

_HEADER = "╭─ ⚡ 𝗧𝗥𝗜𝗚𝗚𝗘𝗥𝗦 ─────────────────╮"
_FOOTER = "╰──────────────────────────────────╯"


def public_trigger(trigger: Any) -> dict[str, Any]:
    """Trigger dict safe for any surface: webhook secret masked."""
    d = trigger.to_dict() if hasattr(trigger, "to_dict") else dict(trigger)
    d["condition"] = public_condition(d.get("condition"))
    return d


def resolve_trigger_ref(engine: Any, ref: str) -> Any:
    """Exact id, else unique id-prefix / exact name. Raises TriggerError
    with the candidates when ambiguous or unknown."""
    ref = (ref or "").strip()
    if not ref:
        raise TriggerError("which trigger? give an id (see /trigger list)")
    exact = engine.get(ref)
    if exact is not None:
        return exact
    triggers = engine.list()
    by_prefix = [t for t in triggers if t.id.startswith(ref)]
    if len(by_prefix) == 1:
        return by_prefix[0]
    by_name = [t for t in triggers if t.name.lower() == ref.lower()]
    if len(by_name) == 1:
        return by_name[0]
    candidates = by_prefix or by_name
    if candidates:
        raise TriggerError(
            f"{ref!r} is ambiguous: "
            + ", ".join(f"{t.id} ({t.name})" for t in candidates))
    raise TriggerError(f"no trigger {ref!r} — /trigger list")


def _chat_key(chat: Any) -> str:
    if chat is None:
        return ""
    if isinstance(chat, str):
        return chat
    return str(getattr(chat, "key", "") or getattr(chat, "id", "") or "")


def _short(trigger_id: str) -> str:
    return trigger_id[:16]


def _buttons(rows: list[list[tuple[str, str]]]) -> Any:
    """Attach buttons + Home; fall back to plain text if unavailable."""
    from ..social.chat.tgbot_buttons import HOME_BUTTON, actionable

    rows = [r for r in rows if r]
    rows.append([HOME_BUTTON])
    return rows, actionable


def _reply(text: str, rows: list[list[tuple[str, str]]] | None = None) -> Any:
    if not rows:
        return text
    try:
        full_rows, actionable = _buttons(rows)
        # Drop any payload over Telegram's callback budget rather than
        # losing the whole keyboard (command text stays copyable).
        full_rows = [[b for b in row if len(b[1].encode()) <= 47]
                     for row in full_rows]
        full_rows = [r for r in full_rows if r]
        return actionable(text, full_rows)
    except Exception as exc:  # noqa: BLE001 - buttons never break chat
        record_failure("triggers.chat.buttons", exc)
        return text


def _trigger_rows(t: Any) -> list[list[tuple[str, str]]]:
    sid = _short(t.id)
    toggle = ("🔴 Disable", f"trigger disable {sid}") if t.enabled \
        else ("🟢 Enable", f"trigger enable {sid}")
    return [[("👁 Show", f"trigger show {sid}"),
             ("▶️ Run", f"trigger run {sid}")],
            [toggle, ("🕘 History", f"trigger history {sid}")],
            [("🗑 Remove", f"trigger remove {sid}"),
             ("📋 All triggers", "trigger list")]]


def _commands_for(t: Any) -> list[str]:
    return [f"`/trigger show {t.id}`",
            f"`/trigger run {t.id}`",
            f"`/trigger {'disable' if t.enabled else 'enable'} {t.id}`",
            f"`/trigger history {t.id}`",
            f"`/trigger remove {t.id}`"]


def _help() -> Any:
    lines = [_HEADER,
             "│ when <source> fires → do <action> │",
             _FOOTER,
             "Copy any command on its own:",
             "`/trigger list`",
             "`/trigger status`",
             "`/trigger templates`",
             "`/trigger add template price_alert symbol=BTC value=60000`",
             "`/trigger add price BTC below 60000`",
             "`/trigger add daily 07:00 Morning briefing`",
             "`/trigger add interval 30m Check the thing`",
             "`/trigger add file /path/to/file.log`",
             "`/trigger add url https://example.com/page`",
             "`/trigger add message deploy finished`",
             "`/trigger add webhook`",
             "`/trigger add bus mission.*`",
             "`/trigger show <id>`",
             "`/trigger run <id>`",
             "`/trigger enable <id>`",
             "`/trigger disable <id>`",
             "`/trigger history <id>`",
             "`/trigger failures`",
             "`/trigger remove <id>`"]
    return _reply("\n".join(lines), [
        [("📋 List", "trigger list"), ("📊 Status", "trigger status")],
        [("🧩 Templates", "trigger templates"),
         ("⚠️ Failures", "trigger failures")]])


def _parse_kv(words: list[str]) -> tuple[dict[str, str], list[str]]:
    kv: dict[str, str] = {}
    rest: list[str] = []
    for w in words:
        if "=" in w and not w.startswith("http"):
            k, v = w.split("=", 1)
            kv[k.strip()] = v.strip()
        else:
            rest.append(w)
    return kv, rest


def _created(engine: Any, t: Any, extra: list[str] | None = None) -> Any:
    lines = [_HEADER, f"✅ created {display.format_trigger_line(t)}"]
    lines.extend(extra or [])
    lines.extend(_commands_for(t))
    return _reply("\n".join(lines), _trigger_rows(t))


def _add(engine: Any, words: list[str], chat_key: str) -> Any:
    if not words:
        return _reply("add what? `/trigger templates` or "
                      "`/trigger add price BTC below 60000`",
                      [[("🧩 Templates", "trigger templates")]])
    kind = words[0].lower()
    kv, rest = _parse_kv(words[1:])
    name = kv.pop("name", "")
    cooldown = float(kv.pop("cooldown", 0) or 0)

    if kind == "template":
        if not rest:
            return _reply("which template? `/trigger templates`",
                          [[("🧩 Templates", "trigger templates")]])
        template_name, params = rest[0], dict(kv)
        if template_name in ("file_watch", "webhook_relay",
                             "message_keyword") and "chat" not in params:
            if chat_key:
                params["chat"] = chat_key
        t = engine.add_from_template(
            template_name, params,
            **({"name": name} if name else {}))
        extra = []
        if t.source == "webhook":
            secret = t.condition.get("secret")
            if secret and "secret" not in kv:
                extra = [f"🔑 webhook secret (shown once): `{secret}`",
                         "Send it as the webhook secret / HMAC key."]
            elif not secret:
                extra = ["⚠️ OPEN webhook — anyone who can reach the "
                         "endpoint can fire it (allow_open was set)."]
        return _created(engine, t, extra)

    if kind == "price":
        if len(rest) < 3 or rest[1].lower() not in ("below", "above"):
            return _reply("usage:\n`/trigger add price BTC below 60000`")
        symbol, direction, value = rest[0].upper(), rest[1].lower(), rest[2]
        t = engine.add_from_template(
            "price_alert",
            {"symbol": symbol, "direction": direction, "value": value,
             **kv},
            **({"name": name} if name else {}))
        return _created(engine, t)

    if kind in ("daily", "interval"):
        if len(rest) < 2:
            return _reply(f"usage:\n`/trigger add {kind} "
                          f"{'07:00' if kind == 'daily' else '30m'} "
                          "<text to notify>`")
        when, text = rest[0], " ".join(rest[1:])
        t = engine.add(
            name or f"{kind} {when}: {text}",
            "schedule", {kind: when}, "notify",
            {"title": text, "body": "{{evidence}}"},
            cooldown_s=cooldown)
        return _created(engine, t)

    if kind == "file":
        if not rest:
            return _reply("usage:\n`/trigger add file /path/to/file`")
        t = engine.add(name or f"File changed: {rest[0]}", "file",
                       {"path": rest[0], "on": kv.get("on", "change")},
                       "notify", {"title": f"📝 {rest[0]} changed",
                                  "body": "{{event}}"},
                       cooldown_s=cooldown)
        return _created(engine, t)

    if kind == "url":
        if not rest:
            return _reply("usage:\n`/trigger add url https://example.com`")
        t = engine.add(name or f"Page changed: {rest[0]}", "url",
                       {"url": rest[0], "text_only": True},
                       "notify", {"title": "Page changed",
                                  "body": "{{url}} changed — {{snippet}}"},
                       cooldown_s=cooldown,
                       poll_s=float(kv.get("poll_s", 0) or 0))
        return _created(engine, t)

    if kind == "message":
        if not rest:
            return _reply("usage:\n`/trigger add message <pattern>`")
        pattern = " ".join(rest)
        cond: dict[str, Any] = {"pattern": pattern}
        if kv.get("chat") or chat_key:
            cond["chat"] = kv.get("chat") or chat_key
        t = engine.add(name or f"Keyword: {pattern}", "message", cond,
                       "notify",
                       {"title": "Keyword hit",
                        "body": "{{sender}} in {{chat}}: {{matched}}"},
                       cooldown_s=cooldown)
        return _created(engine, t)

    if kind == "webhook":
        params = dict(kv)
        params.setdefault("chat", chat_key or "owner")
        t = engine.add_from_template(
            "webhook_relay", params,
            **({"name": name} if name else {}))
        extra = []
        secret = t.condition.get("secret")
        if secret and "secret" not in kv:
            extra = [f"🔑 webhook secret (shown once): `{secret}`"]
        elif not secret:
            extra = ["⚠️ OPEN webhook — anyone who can reach the "
                     "endpoint can fire it (allow_open was set)."]
        return _created(engine, t, extra)

    if kind == "bus":
        if not rest:
            return _reply("usage:\n`/trigger add bus mission.*`")
        t = engine.add(name or f"Bus: {rest[0]}", "bus",
                       {"topic": rest[0]}, "notify",
                       {"title": f"🔀 {rest[0]}", "body": "{{data}}"},
                       cooldown_s=cooldown)
        return _created(engine, t)

    return _reply(f"unknown add form {kind!r} — try:\n"
                  "`/trigger add template <name> k=v`\n"
                  "`/trigger help`",
                  [[("🧩 Templates", "trigger templates"),
                    ("❓ Help", "trigger help")]])


def control_trigger(tail: str, *, context: Any = None,
                    chat: Any = None, engine: Any = None) -> Any:
    """Chat entry: /trigger. Owner-only (enforced at dispatch)."""
    try:
        eng = resolve_engine(context, engine)
        if eng is None:
            return ("⚡ triggers unavailable — no live engine and no "
                    "context db to build one from.")
        chat_key = _chat_key(chat)
        try:
            words = shlex.split(tail or "")
        except ValueError:
            words = (tail or "").split()
        verb = words[0].lower() if words else "list"
        args = words[1:]

        if verb in ("help", "?", "menu"):
            return _help()

        if verb == "list":
            source = args[0] if args else None
            triggers = eng.list(source=source)
            next_runs = {t.id: eng.next_run(t.id) for t in triggers
                         if t.source == "schedule"}
            lines = [_HEADER,
                     display.format_status_table(triggers,
                                                 next_runs=next_runs),
                     _FOOTER]
            for t in triggers:
                lines.append(f"`/trigger show {t.id}`")
            lines.append("`/trigger add price BTC below 60000`")
            rows = [[(f"👁 {t.name}"[:32],
                      f"trigger show {_short(t.id)}"),
                     ("▶️ Run", f"trigger run {_short(t.id)}")]
                    for t in triggers]
            rows.append([("🧩 Templates", "trigger templates"),
                         ("📊 Status", "trigger status")])
            return _reply("\n".join(lines), rows)

        if verb == "add":
            return _add(eng, args, chat_key)

        if verb == "templates":
            templates = list_templates()
            if args:
                match = [t for t in templates if t["name"] == args[0]]
                if not match:
                    return _reply(
                        f"no template {args[0]!r}.\n`/trigger templates`",
                        [[("🧩 Templates", "trigger templates")]])
                t = match[0]
                example = " ".join(
                    f"{i.split()[0]}=<{i.split()[0]}>"
                    for i in t["inputs"])
                return _reply("\n".join([
                    _HEADER, f"🧩 {t['name']} — {t['description']}",
                    f"inputs: {', '.join(t['inputs']) or 'none'}",
                    f"defaults: {t['defaults']}",
                    f"`/trigger add template {t['name']} {example}`".rstrip(),
                    "`/trigger templates`"]),
                    [[("🧩 All templates", "trigger templates")]])
            lines = [_HEADER, "🧩 trigger templates:"]
            for t in templates:
                lines.append(f"• {t['name']} — {t['description']}")
                lines.append(f"`/trigger templates {t['name']}`")
            return _reply("\n".join(lines),
                          [[(f"🧩 {t['name']}",
                             f"trigger templates {t['name']}")]
                           for t in templates])

        if verb == "failures":
            limit = int(args[0]) if args and args[0].isdigit() else 20
            return _reply("\n".join([_HEADER, format_failures(limit),
                                     "`/trigger failures`",
                                     "`/trigger status`"]),
                          [[("📊 Status", "trigger status"),
                            ("📋 List", "trigger list")]])

        if verb == "status" and not args:
            from . import config as _cfg
            from .failures import failure_count

            triggers = eng.list()
            on = sum(1 for t in triggers if t.enabled)
            caps = _cfg.all_caps()
            lines = [_HEADER,
                     f"📊 {len(triggers)} trigger(s), {on} enabled",
                     f"⚠️ failures recorded: {failure_count()}",
                     "caps (0 = unlimited): "
                     + ", ".join(f"{k}={v}" for k, v in caps.items()),
                     display.format_status_table(triggers),
                     "`/trigger list`", "`/trigger failures`",
                     "`/trigger templates`"]
            return _reply("\n".join(lines), [
                [("📋 List", "trigger list"),
                 ("⚠️ Failures", "trigger failures")],
                [("🧩 Templates", "trigger templates")]])

        if verb in ("show", "status"):
            t = resolve_trigger_ref(eng, " ".join(args))
            status = eng.status(t.id)
            status["condition"] = public_condition(status.get("condition"))
            history = eng.history(t.id, limit=1)
            if history:
                detail = history[0].get("detail") or {}
                if isinstance(detail, dict):
                    status["last_evidence"] = detail.get("evidence", detail)
            lines = [_HEADER, display.format_trigger_detail(status),
                     f"condition: {status['condition']}",
                     f"action_params: {status.get('action_params')}"]
            lines.extend(_commands_for(t))
            return _reply("\n".join(lines), _trigger_rows(t))

        if verb in ("remove", "rm", "delete"):
            t = resolve_trigger_ref(eng, " ".join(args))
            eng.remove(t.id)
            return _reply(f"🗑 removed trigger {t.name} (`{t.id}`).\n"
                          "`/trigger list`",
                          [[("📋 All triggers", "trigger list")]])

        if verb in ("enable", "disable"):
            t = resolve_trigger_ref(eng, " ".join(args))
            updated = eng.set_enabled(t.id, verb == "enable")
            return _reply(
                f"{'🟢 enabled' if updated.enabled else '🔴 disabled'} "
                f"{display.format_trigger_line(updated)}\n"
                + "\n".join(_commands_for(updated)),
                _trigger_rows(updated))

        if verb == "run":
            t = resolve_trigger_ref(eng, " ".join(args))
            if not t.enabled:
                return _reply(
                    f"🔴 {t.name} is disabled — enable it first:\n"
                    f"`/trigger enable {t.id}`",
                    [[("🟢 Enable", f"trigger enable {_short(t.id)}"),
                      ("👁 Show", f"trigger show {_short(t.id)}")]])
            result = eng.manual_fire(t.id)
            mark = "✅" if result.get("fired") else "❌"
            return _reply(
                f"{mark} ran {t.name}: {result.get('outcome')}"
                + (f" — {result['error']}" if result.get("error") else "")
                + "\n" + "\n".join(_commands_for(t)),
                _trigger_rows(t))

        if verb == "history":
            limit = 20
            ref_words = []
            for w in args:
                if w.isdigit():
                    limit = int(w)
                else:
                    ref_words.append(w)
            tid = None
            if ref_words:
                tid = resolve_trigger_ref(eng, " ".join(ref_words)).id
            rows = eng.history(tid, limit=limit)
            lines = [_HEADER, "🕘 trigger history:"]
            lines.extend(display.format_history_row(r) for r in rows)
            if not rows:
                lines.append("no history yet")
            lines.append("`/trigger history`")
            lines.append("`/trigger list`")
            return _reply("\n".join(lines),
                          [[("📋 List", "trigger list"),
                            ("📊 Status", "trigger status")]])

        return _reply(f"unknown /trigger verb {verb!r}.\n"
                      "`/trigger help`",
                      [[("❓ Help", "trigger help"),
                        ("📋 List", "trigger list")]])
    except TriggerError as exc:
        return _reply(f"⚡ {exc}\n`/trigger help`\n`/trigger list`",
                      [[("❓ Help", "trigger help"),
                        ("📋 List", "trigger list")]])
    except Exception as exc:  # noqa: BLE001 - chat never raises
        record_failure("triggers.chat.control_trigger", exc)
        _log.warning("control_trigger failed", exc_info=True)
        return "trigger command failed — `/trigger failures`"
