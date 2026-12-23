"""``nm reason`` / ``workspace`` / partner ask surfaces."""

from __future__ import annotations

__all__ = [
    "_cmd_reason",
    "_cmd_workspace_home",
    "_cmd_partner",
    "_cmd_partner_ask",
]

import sys
from ...llm.brain import brain_for
from ..emit import _emit

from ...core.logging_setup import get_logger

_log = get_logger(__name__)



def _cmd_reason(args, context):
    """``nm reason <goal>`` — the reasoning engine, trace rendered.

    Was a 2-line stub returning ok regardless of input while
    agents/reasoning.py promised traces "rendered by nm reason".
    """
    goal = " ".join(getattr(args, "goal", []) or []).strip()
    from ...agents.reasoning import ReasoningEngine, reasoning_eval, trace_text
    from ...core.errors import ToolError

    if goal.lower() == "eval":
        report = reasoning_eval(context)
        _emit(args, report,
              f"reasoning eval: score {report.get('score')} "
              f"({report.get('passed')}/{report.get('total')} tasks)")
        return 0
    if not goal:
        print('usage: nm reason "<question>" [--strategy cot|decompose|'
              'hypothesize|critique|tree|self_consistency|auto] '
              '[--depth N] [--json]  |  nm reason eval', file=sys.stderr)
        return 2
    engine = ReasoningEngine(
        context,
        max_llm_calls=int(getattr(args, "max_calls", 0) or 16),
        max_seconds=float(getattr(args, "max_seconds", 0) or 180.0))
    try:
        result = engine.reason(
            goal, strategy=getattr(args, "strategy", "auto") or "auto",
            depth=max(0, int(getattr(args, "depth", 1) or 1)),
            extra_context=getattr(args, "context", "") or "")
    except ToolError as exc:
        print(f"reason: {exc}", file=sys.stderr)
        return 1
    payload = result.as_dict()
    payload["trace_text"] = trace_text(result)
    if getattr(args, "no_trace", False):
        text = str(payload.get("answer") or "")
    else:
        text = (f"{payload.get('answer')}\n\n"
                f"— trace ({payload.get('strategy')}, "
                f"confidence {payload.get('confidence')}) —\n"
                f"{payload['trace_text']}")
    _emit(args, payload, text)
    return 0


def _cmd_workspace_home(args, context):
    """``nm workspace [status|stores|disk]`` — home, stores, disk truth.

    Was a 2-line stub returning ok. Reports the real NM_HOME layout:
    database (path, size, tables, integrity), top-level store dirs
    with sizes, and free disk — measured, never invented.
    """
    import shutil
    from pathlib import Path

    settings = getattr(context, "settings", None)
    home = Path(getattr(settings, "home", "") or Path.home() / ".nomorals")
    action = (getattr(args, "action", "status") or "status").lower()

    def _size(path: Path) -> int:
        try:
            if path.is_file():
                return path.stat().st_size
            return sum(f.stat().st_size for f in path.rglob("*")
                       if f.is_file())
        except OSError:
            return 0

    stores = []
    if home.is_dir():
        for child in sorted(home.iterdir()):
            stores.append({"name": child.name,
                           "kind": "dir" if child.is_dir() else "file",
                           "bytes": _size(child)})
    stores.sort(key=lambda s: -s["bytes"])
    db_info: dict = {}
    db = getattr(context, "db", None)
    if db is not None:
        try:
            db_info = {"path": str(getattr(settings, "db_path", "") or ""),
                       "tables": len(db.tables()),
                       "integrity": db.integrity_check()}
        except Exception as exc:  # noqa: BLE001 — report, don't crash
            db_info = {"error": f"{type(exc).__name__}: {exc}"}
    usage = shutil.disk_usage(home if home.exists() else Path.home())
    payload = {
        "home": str(home), "exists": home.is_dir(),
        "database": db_info, "stores": stores,
        "total_bytes": sum(s["bytes"] for s in stores),
        "disk": {"total": usage.total, "used": usage.used,
                 "free": usage.free},
    }
    if action == "disk":
        text = (f"workspace {home}\n"
                f"  stored: {payload['total_bytes'] / 1e6:.1f} MB\n"
                f"  disk free: {usage.free / 1e9:.1f} GB of "
                f"{usage.total / 1e9:.1f} GB")
    elif action == "stores":
        lines = [f"stores under {home}:"]
        lines += [f"  {s['name']:<28} {s['bytes'] / 1e6:>9.1f} MB  {s['kind']}"
                  for s in stores] or ["  (empty)"]
        text = "\n".join(lines)
    else:
        lines = [f"workspace: {home} ({'exists' if home.is_dir() else 'MISSING'})",
                 f"  stored: {payload['total_bytes'] / 1e6:.1f} MB across "
                 f"{len(stores)} store(s)",
                 f"  disk free: {usage.free / 1e9:.1f} GB"]
        if db_info:
            lines.append(f"  database: {db_info.get('path')} "
                         f"tables={db_info.get('tables')} "
                         f"integrity={db_info.get('integrity')}")
        text = "\n".join(lines)
    _emit(args, payload, text)
    return 0


# Back-compat name (branch-era importers); dispatch routes
# stores/disk here, farm verbs to commands.workspace.
_cmd_workspace = _cmd_workspace_home

def _cmd_partner(args, context) -> int:
    """``nm partner`` — ask / proposals / approve / deny / mode / status.

    The verb the docs always promised (``nm partner ask``,
    ``nm partner --approve <id>``, ``nm partner --mode``) and the
    handler that existed with no way to reach it.
    """
    action = (getattr(args, "partner_action", "status") or "status").lower()
    rest = list(getattr(args, "partner_args", []) or [])
    if action == "ask":
        args.ask = " ".join(rest).strip()
        return _cmd_partner_ask(args, context)
    if action == "proposals":
        try:
            rows = context.db.query(
                "SELECT id, kind, platform, chat_id, content, status "
                "FROM proactive_log WHERE status = 'pending' "
                "ORDER BY decided_at")
        except Exception as exc:  # noqa: BLE001
            print(f"partner proposals: {exc}", file=sys.stderr)
            return 1
        payload = {"pending": [dict(r) for r in rows]}
        lines = [f"{len(rows)} pending proposal(s):"]
        lines += [f"  {r['id']}  {r['platform']}:{r['chat_id']}  "
                  f"{str(r['content'])[:80]}" for r in rows]
        lines.append("approve: `nm partner approve <id>` · "
                     "deny: `nm partner deny <id>`")
        _emit(args, payload, "\n".join(lines))
        return 0
    if action in ("approve", "deny"):
        if not rest:
            print(f"usage: nm partner {action} <proposal-id>",
                  file=sys.stderr)
            return 2
        if action == "deny":
            from ...agents.partner.approvals import _direct_deny
            result = _direct_deny(context, rest[0])
        else:
            gateway = getattr(context, "gateway", None)
            if gateway is None:
                print("partner approve: no gateway in this context — "
                      "approve from the running bot instead",
                      file=sys.stderr)
                return 1
            from ...agents.partner.approvals import _direct_approve
            result = _direct_approve(context, gateway, rest[0])
        _emit(args, result,
              f"proposal {rest[0]}: {result.get('status') or result.get('error')}")
        return 0 if result.get("ok") else 1
    if action == "mode":
        from ...storage.kv import KVStore
        if not rest:
            data = KVStore(context.db).get("partner.autonomy_mode",
                                           default={}) or {}
            current = data.get("mode") or getattr(
                getattr(context.settings, "partner", None),
                "autonomy_mode", "auto")
            _emit(args, {"mode": current},
                  f"autonomy mode: {current} "
                  "(set: `nm partner mode off|suggest|auto`)")
            return 0
        mode = rest[0].strip().lower()
        if mode not in {"off", "suggest", "auto"}:
            print("usage: nm partner mode off|suggest|auto", file=sys.stderr)
            return 2
        KVStore(context.db).set("partner.autonomy_mode", {"mode": mode})
        _emit(args, {"mode": mode},
              f"autonomy mode persisted: {mode} (applies on boot / live "
              "/mode switch)")
        return 0
    # status
    from ...storage.kv import KVStore
    data = KVStore(context.db).get("partner.autonomy_mode", default={}) or {}
    try:
        pending = context.db.query_one(
            "SELECT COUNT(*) AS n FROM proactive_log "
            "WHERE status = 'pending'")["n"]
    except Exception:  # noqa: BLE001
        pending = None
    payload = {"mode": data.get("mode") or "auto (default)",
               "pending_proposals": pending}
    _emit(args, payload,
          f"partner: autonomy mode {payload['mode']}, "
          f"{pending} pending proposal(s)\n"
          "ask: `nm partner ask \"<message>\"` · "
          "proposals: `nm partner proposals`")
    return 0


def _cmd_partner_ask(args, context) -> int:
    """One-shot partner question straight from the terminal.

    No gateway, no adapters, no platforms started: just her brain answering
    once. The exchange is journalled like any other DM so the memory and
    training pipelines see it too.
    """
    import time as _time

    from ...core.ids import ulid_now
    from ...llm.base import Message

    ask = (getattr(args, "ask", "") or "").strip()
    if not ask:
        print('usage: nm partner ask "<message>"', file=sys.stderr)
        return 2
    chat_key = getattr(args, "chat", "") or "local:console"
    try:
        from ...partner.persona import default_persona

        persona = default_persona()
        override = getattr(getattr(context.settings, "partner", None),
                           "persona_name", "") or ""
        name = override or persona.name
        pronouns = persona.pronouns
    except Exception:  # noqa: BLE001 — the CLI works without the persona pack
        name, pronouns = "partner", "she/her"

    reply, model = "", ""
    router = getattr(context, "router", None)
    if router is not None:
        response = brain_for(context).chat([
            Message.system(f"You are {name} ({pronouns}), answering your "
                           "person directly. Warm, brief, honest."),
            Message.user(ask),
        ], task_kind="chat")
        if not response.ok:
            print(f"partner: {response.error}", file=sys.stderr)
            return 1
        reply, model = response.text, response.model or ""

    db = context.db
    try:
        from ...storage.conversations import ConversationLog
        log = ConversationLog(db)
        with log.transaction():
            log.ensure_conversation(
                chat_key, title="you", agent="partner", channel="local",
                now=_time.time(), bump_title=False)
            log.append_message(
                row_id=ulid_now(), conversation_id=chat_key, role="user",
                content=ask, name="you", model="", created_at=_time.time())
            log.append_message(
                row_id=ulid_now(), conversation_id=chat_key,
                role="assistant", content=reply, name=name, model=model,
                created_at=_time.time())
    except Exception as exc:  # noqa: BLE001 — journalling must not swallow the reply
        _log.warning("partner ask journal failed: %s", exc)

    _emit(args, {"reply": reply, "model": model, "chat": chat_key},
          f"{name} — {pronouns} [{model}]\n{reply}")
    return 0
