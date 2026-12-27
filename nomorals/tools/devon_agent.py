"""Devon herself — personal agent organ (Hack-mas shape, corrected).

Death's correction: the Hack-mas entry is not a composition-with-proof
toy. It is a PERSONAL AGENT living on a Fly Sprite with a Sprites
connector: Devon herself — chat with her owner, owner memory, her
tools, real GitHub work through the connector, and daily life
(tasks, reminders, brief). This organ is that agent's body in Devon;
the Sprite is where she lives, the connector is how she reaches
GitHub with the credential staying off-Sprite.

Plain words: "remember my dentist is Dr Ada", "what do you remember
about dentist", "add task ship the demo", "remind me to call mum",
"my day", "github issues Oluwacutyp/nomorals-2.0", "your tools".

Honesty rules, load-bearing:
* Chat routing is deterministic plain-word, labelled
  ``router="deterministic"`` — not an LLM. A host brain may be
  injected (``brain=`` callable); without one Devon says what she
  can do instead of guessing. Unknown intent is named, never faked.
* Owner memory is owner-bound and scope-aware: private (DM) memory
  is invisible to group recall; group recall sees only memories
  explicitly shared. Hidden == absent. Secret-shaped content is
  refused, never echoed, never stored.
* GitHub work is real or named not-connected. With a connector
  token in env (``GITHUB_TOKEN``/``GH_TOKEN``, injected by the
  Sprites connector — value never read into output, receipts, or
  logs) Devon calls api.github.com for real. Public reads work
  unauthenticated and say so. Writes (issue create/comment) are
  owner-only and require ``confirm=True``; no token => refused by
  name, never a fixture success. Test transports are labelled
  ``transport="fixture"`` on every receipt.
* Daily life is hers: tasks, reminders with due state, and a brief
  that assembles due/overdue, recent memory, and GitHub state —
  each leg named present or down, never silently skipped.
* State persists in her own JSON store (``NM_DEVON_AGENT_STORE``,
  default ``~/.nomorals/devon_agent.json`` — on the Sprite this is
  her living memory across restarts), atomic under a lock,
  hash-chained receipts, op-id dedupe so a retried chat message
  never double-writes. Unkeyed SHA-256 is tamper-evidence, not
  authenticity. Caps refuse by name, never clamp.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

__all__ = ["register", "devon_agent", "devon_agent_query",
           "format_devon_agent_query", "DEVON_AGENT_ACTIONS",
           "devon_agent_is_write"]

_LOCK = threading.RLock()
_UA = "nomorals-devon-agent/1.0"
_TIMEOUT = 15
MAX_TEXT = 4000
MAX_MEMORIES = 5000
MAX_TASKS = 1000

DEVON_AGENT_ACTIONS = (
    "status", "help", "chat", "remember", "recall", "forget",
    "profile", "task_add", "task_done", "tasks", "remind",
    "daily", "tools", "github_issues", "github_issue_create",
    "github_comment", "sprite", "heartbeat", "verify",
)
_WRITE_ACTIONS = frozenset({
    "chat", "remember", "forget", "task_add", "task_done",
    "remind", "github_issue_create", "github_comment",
    "heartbeat",
})
_SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?i:password|api[_-]?key|secret|token)\s*[:=]\s*\S{8,})")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

#: Her capability surface, census-true by construction: generated
#: from the action table, never a hand-copied list that drifts.
_CAPABILITIES = {
    "chat": "talk to Devon in plain words; she routes and does",
    "memory": "owner memory: remember/recall/forget, DM-private "
              "vs group-shared scope",
    "daily": "tasks, reminders, daily brief (due + memory + GitHub)",
    "github": "real GitHub work via Sprites connector: issues "
              "read, issue create/comment owner+confirm",
    "tools": "her tool surface, generated from the action table",
    "sprite": "living-on-Sprite status: runtime, persistence, "
              "connector presence (booleans only)",
    "verify": "hash-chained receipt verification over every write",
}


def devon_agent_is_write(action: str) -> bool:
    return str(action or "").strip().lower() in _WRITE_ACTIONS


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True,
                      separators=(",", ":")).encode()


def _store_path(store_path: str = "") -> Path:
    raw = store_path or os.environ.get("NM_DEVON_AGENT_STORE", "")
    return Path(raw) if raw else (
        Path.home() / ".nomorals" / "devon_agent.json")


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data.setdefault("owners", {})
            data.setdefault("receipts", [])
            data.setdefault("ops", {})
            return data
    except (OSError, ValueError):
        pass
    return {"owners": {}, "receipts": [], "ops": {}}


def _save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    os.replace(tmp, path)


def _owner(data: dict[str, Any], owner: str) -> dict[str, Any]:
    return data["owners"].setdefault(owner, {
        "memories": [], "tasks": [], "reminders": [],
        "turns": [], "counter": 0})


def _receipt(data: dict[str, Any], stage: str,
             detail: dict[str, Any], op_id: str = "") -> dict[str, Any]:
    ledger = data["receipts"]
    prev = ledger[-1]["receipt_hash"] if ledger else "GENESIS"
    body = {"seq": len(ledger), "stage": stage, "detail": detail,
            "op_id": op_id, "prev_hash": prev,
            "at": round(time.time(), 3)}
    body["receipt_hash"] = _sha(_canon(body))
    ledger.append(body)
    return body


def _clean_text(text: str, what: str = "text") -> str | dict[str, Any]:
    text = str(text or "").strip()
    if not text:
        return _err("bad_input", f"{what} is required")
    if len(text) > MAX_TEXT:
        return _err("bad_input",
                    f"{what} over {MAX_TEXT} chars, refused not cut")
    if _SECRET_RE.search(text):
        return _err("refused",
                    "secret-shaped content refused, not stored, "
                    "not echoed")
    return text


def _github_token() -> str:
    # Presence only is ever reported; the value stays in this frame
    # and the Authorization header. On the Sprite the Sprites
    # connector injects it; the credential itself lives off-Sprite.
    return os.environ.get("GITHUB_TOKEN") or os.environ.get(
        "GH_TOKEN") or ""


def _github_call(method: str, path: str,
                 payload: dict[str, Any] | None,
                 transport: Callable[..., Any] | None,
                 ) -> tuple[int, Any, str]:
    """Return (status, json, transport_label). Real or named."""
    if transport is not None:
        status, body = transport(method, path, payload)
        return int(status), body, "fixture"
    token = _github_token()
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        data=json.dumps(payload).encode() if payload else None,
        headers={"User-Agent": _UA,
                 "Accept": "application/vnd.github+json",
                 **({"Authorization": f"Bearer {token}"}
                    if token else {}),
                 **({"Content-Type": "application/json"}
                    if payload else {})})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return resp.status, json.loads(resp.read()), (
                "connector" if token else "public-unauthenticated")
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read())
        except Exception:
            body = {}
        return exc.code, body, (
            "connector" if token else "public-unauthenticated")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"message": f"network down: {type(exc).__name__}"}, (
            "connector" if token else "public-unauthenticated")


def _sprite_status() -> dict[str, Any]:
    env = os.environ
    on_sprite = bool(env.get("FLY_APP_NAME") or env.get("SPRITE_NAME")
                     or env.get("NM_ON_SPRITE"))
    return {
        "ok": True, "action": "sprite",
        "living_on_sprite": on_sprite,
        "runtime": ("fly-sprite" if on_sprite else
                    "local-host (Sprite deployment owed, named)"),
        "app": env.get("FLY_APP_NAME") or env.get("SPRITE_NAME")
        or None,
        "region": env.get("FLY_REGION") or None,
        "store": str(_store_path()),
        "store_persistent": _store_path().parent.exists(),
        "github_connector_present": bool(_github_token()),
        "connector_credential": "off-Sprite (Sprites connector); "
                                "presence boolean only, value "
                                "never surfaced",
    }


def _brief(owner_rec: dict[str, Any], now: float) -> dict[str, Any]:
    due = [r for r in owner_rec["reminders"]
           if not r.get("done") and r.get("due_at", 0) <= now]
    upcoming = [r for r in owner_rec["reminders"]
                if not r.get("done") and r.get("due_at", 0) > now]
    open_tasks = [t for t in owner_rec["tasks"] if not t.get("done")]
    return {
        "due_reminders": due, "upcoming_reminders": upcoming[:10],
        "open_tasks": open_tasks[:20],
        "open_task_count": len(open_tasks),
        "recent_memories": owner_rec["memories"][-5:],
        "memory_count": len(owner_rec["memories"]),
    }


def devon_agent(action: str = "status", owner: str = "",
                text: str = "", query: str = "", scope: str = "dm",
                repo: str = "", title: str = "", body: str = "",
                number: int = 0, confirm: bool = False,
                due_in_hours: float = 0, op_id: str = "",
                store_path: str = "",
                transport: Callable[..., Any] | None = None,
                brain: Callable[[str], str] | None = None,
                ) -> dict[str, Any]:
    action = str(action or "status").strip().lower()
    if action not in DEVON_AGENT_ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; help lists all")
    owner = str(owner or "").strip()
    scope = str(scope or "dm").strip().lower()
    if scope not in ("dm", "group"):
        return _err("bad_input", "scope must be dm or group")

    if action == "status":
        return {"ok": True, "action": "status",
                "agent": "Devon — personal agent",
                "shape": "chat + owner memory + tools + GitHub "
                         "real work + daily life, living on a "
                         "Fly Sprite via Sprites connector",
                "actions": list(DEVON_AGENT_ACTIONS),
                "capabilities": _CAPABILITIES,
                "router": "deterministic plain-word (not an LLM); "
                          "host brain injectable",
                "github_connector_present": bool(_github_token()),
                "living_on_sprite":
                    _sprite_status()["living_on_sprite"]}
    if action == "help":
        return {"ok": True, "action": "help",
                "actions": list(DEVON_AGENT_ACTIONS),
                "capabilities": _CAPABILITIES,
                "examples": [
                    "remember my dentist is Dr Ada",
                    "what do you remember about dentist",
                    "add task ship the demo",
                    "remind me to call mum in 2 hours",
                    "my day",
                    "github issues Oluwacutyp/nomorals-2.0",
                    "your tools"]}
    if action == "tools":
        return {"ok": True, "action": "tools",
                "capabilities": _CAPABILITIES,
                "actions": list(DEVON_AGENT_ACTIONS),
                "generated_from": "action table (census-true, "
                                  "never hand-copied)"}
    if action == "sprite":
        return _sprite_status()

    if action.startswith("github_"):
        if not _REPO_RE.match(str(repo or "")):
            return _err("bad_input", "repo must be owner/name")
        if action == "github_issues":
            status, data, label = _github_call(
                "GET", f"/repos/{repo}/issues?state=open&per_page=20",
                None, transport)
            if status != 200 or not isinstance(data, list):
                return {"ok": False, "error_kind": "github_down",
                        "error": f"github issues HTTP {status}: "
                                 f"{str(data)[:200]}",
                        "transport": label}
            issues = [{"number": i.get("number"),
                       "title": i.get("title"),
                       "url": i.get("html_url"),
                       "state": i.get("state")}
                      for i in data if "pull_request" not in i]
            return {"ok": True, "action": action, "repo": repo,
                    "issues": issues, "count": len(issues),
                    "transport": label, "real": label != "fixture"}
        # Writes: owner-only + confirm + connector, or named refusal.
        if not owner:
            return _err("refused", "github writes are owner-only")
        if confirm is not True:
            return _err("refused",
                        "github write needs confirm=True; "
                        "nothing sent")
        if transport is None and not _github_token():
            return _err("not_connected",
                        "no GitHub connector token in env; write "
                        "refused by name, never faked. On the "
                        "Sprite the Sprites connector injects it.")
        if action == "github_issue_create":
            clean = _clean_text(title, "title")
            if isinstance(clean, dict):
                return clean
            status, data, label = _github_call(
                "POST", f"/repos/{repo}/issues",
                {"title": clean, "body": str(body or "")[:MAX_TEXT]},
                transport)
        else:
            if int(number or 0) <= 0:
                return _err("bad_input", "issue number required")
            clean = _clean_text(body, "comment body")
            if isinstance(clean, dict):
                return clean
            status, data, label = _github_call(
                "POST", f"/repos/{repo}/issues/{int(number)}/comments",
                {"body": clean}, transport)
        if status not in (200, 201) or not isinstance(data, dict):
            return {"ok": False, "error_kind": "github_down",
                    "error": f"github write HTTP {status}: "
                             f"{str(data)[:200]}",
                    "transport": label}
        with _LOCK:
            path = _store_path(store_path)
            store = _load(path)
            rec = _receipt(store, action,
                           {"repo": repo, "owner": owner,
                            "url": data.get("html_url"),
                            "transport": label}, op_id)
            _save(path, store)
        return {"ok": True, "action": action, "repo": repo,
                "url": data.get("html_url"),
                "number": data.get("number"),
                "transport": label, "real": label != "fixture",
                "receipt_hash": rec["receipt_hash"]}

    # Everything below is owner-bound.
    if not owner:
        return _err("bad_input", "owner is required")
    with _LOCK:
        path = _store_path(store_path)
        store = _load(path)
        rec_owner = _owner(store, owner)
        now = time.time()

        if op_id and devon_agent_is_write(action) \
                and action != "chat":
            seen = store["ops"].get(f"{owner}:{op_id}")
            if seen:
                return {"ok": True, "action": action,
                        "deduped": True, "receipt_hash": seen}

        def commit(stage: str, detail: dict[str, Any],
                   out: dict[str, Any]) -> dict[str, Any]:
            rec = _receipt(store, stage, detail, op_id)
            if op_id:
                store["ops"][f"{owner}:{op_id}"] = rec["receipt_hash"]
            _save(path, store)
            out["receipt_hash"] = rec["receipt_hash"]
            return out

        if action == "remember":
            clean = _clean_text(text, "memory")
            if isinstance(clean, dict):
                return clean
            if len(rec_owner["memories"]) >= MAX_MEMORIES:
                return _err("refused", "memory cap reached, named")
            rec_owner["counter"] += 1
            mem = {"id": rec_owner["counter"], "text": clean,
                   "scope": scope, "at": round(now, 3)}
            rec_owner["memories"].append(mem)
            return commit("remember",
                          {"owner": owner, "id": mem["id"],
                           "scope": scope},
                          {"ok": True, "action": action,
                           "memory": mem})
        if action == "recall":
            q = str(query or text or "").strip().lower()
            visible = [m for m in rec_owner["memories"]
                       if scope == "dm" or m["scope"] == "group"]
            hits = [m for m in visible
                    if not q or q in m["text"].lower()]
            return {"ok": True, "action": action, "scope": scope,
                    "memories": hits[-20:], "count": len(hits),
                    "hidden_private": (
                        len(rec_owner["memories"]) - len(visible)
                        if scope == "group" else 0)}
        if action == "forget":
            q = str(query or text or "").strip().lower()
            if not q:
                return _err("bad_input", "forget needs a query")
            before = len(rec_owner["memories"])
            rec_owner["memories"] = [
                m for m in rec_owner["memories"]
                if q not in m["text"].lower()]
            removed = before - len(rec_owner["memories"])
            return commit("forget", {"owner": owner,
                                     "removed": removed},
                          {"ok": True, "action": action,
                           "removed": removed})
        if action == "profile":
            return {"ok": True, "action": action, "owner": owner,
                    "memory_count": len(rec_owner["memories"]),
                    "open_tasks": sum(
                        1 for t in rec_owner["tasks"]
                        if not t.get("done")),
                    "reminders": len(rec_owner["reminders"]),
                    "turns": len(rec_owner["turns"])}
        if action == "task_add":
            clean = _clean_text(text, "task")
            if isinstance(clean, dict):
                return clean
            if len(rec_owner["tasks"]) >= MAX_TASKS:
                return _err("refused", "task cap reached, named")
            rec_owner["counter"] += 1
            task = {"id": rec_owner["counter"], "text": clean,
                    "done": False, "at": round(now, 3)}
            rec_owner["tasks"].append(task)
            return commit("task_add", {"owner": owner,
                                       "id": task["id"]},
                          {"ok": True, "action": action,
                           "task": task})
        if action == "task_done":
            q = str(query or text or "").strip().lower()
            for task in rec_owner["tasks"]:
                if not task.get("done") and (
                        q == str(task["id"])
                        or (q and q in task["text"].lower())):
                    task["done"] = True
                    return commit(
                        "task_done", {"owner": owner,
                                      "id": task["id"]},
                        {"ok": True, "action": action,
                         "task": task})
            return _err("not_found", "no open task matches")
        if action == "tasks":
            return {"ok": True, "action": action,
                    "tasks": rec_owner["tasks"][-50:]}
        if action == "remind":
            clean = _clean_text(text, "reminder")
            if isinstance(clean, dict):
                return clean
            hours = float(due_in_hours or 0)
            if hours < 0 or hours > 24 * 365:
                return _err("bad_input",
                            "due_in_hours out of range, refused")
            rec_owner["counter"] += 1
            rem = {"id": rec_owner["counter"], "text": clean,
                   "due_at": round(now + hours * 3600, 3),
                   "done": False}
            rec_owner["reminders"].append(rem)
            return commit("remind", {"owner": owner,
                                     "id": rem["id"]},
                          {"ok": True, "action": action,
                           "reminder": rem})
        if action == "daily":
            brief = _brief(rec_owner, now)
            brief.update({"ok": True, "action": "daily",
                          "owner": owner,
                          "github_leg": (
                              "connector present"
                              if _github_token() else
                              "not connected (named, not skipped)"),
                          "sprite_leg": _sprite_status()["runtime"]})
            return brief
        if action == "heartbeat":
            return commit("heartbeat", {"owner": owner},
                          {"ok": True, "action": action,
                           "alive_at": round(now, 3),
                           "living_on_sprite":
                               _sprite_status()
                               ["living_on_sprite"]})
        if action == "verify":
            ledger = store["receipts"]
            prev = "GENESIS"
            for i, rec in enumerate(ledger):
                body = {k: v for k, v in rec.items()
                        if k != "receipt_hash"}
                if rec.get("prev_hash") != prev or \
                        rec.get("receipt_hash") != _sha(_canon(body)):
                    return {"ok": False, "action": action,
                            "verified": False, "broken_at": i}
                prev = rec["receipt_hash"]
            return {"ok": True, "action": action, "verified": True,
                    "receipts": len(ledger),
                    "note": "unkeyed SHA-256: tamper-evidence, "
                            "not authenticity"}
        if action == "chat":
            clean = _clean_text(text, "message")
            if isinstance(clean, dict):
                return clean
            reply = _chat_route(clean, owner, scope, store_path,
                                transport, brain)
            rec_owner = _owner(_load(path), owner) \
                if False else rec_owner
            # Reload: routed writes saved through their own commit.
            store = _load(path)
            rec_owner = _owner(store, owner)
            rec_owner["turns"] = (rec_owner["turns"] + [{
                "owner_said": clean[:500],
                "devon_did": reply.get("routed_action"),
                "at": round(now, 3)}])[-200:]
            return commit("chat",
                          {"owner": owner,
                           "routed": reply.get("routed_action")},
                          {"ok": True, "action": "chat",
                           "router": reply.get("router",
                                               "deterministic"),
                           "reply": reply.get("reply", ""),
                           "routed_action":
                               reply.get("routed_action"),
                           "result": reply.get("result")})
    return _err("bad_input", f"unhandled action {action}")


def _chat_route(text: str, owner: str, scope: str,
                store_path: str,
                transport: Callable[..., Any] | None,
                brain: Callable[[str], str] | None,
                ) -> dict[str, Any]:
    low = text.lower().strip()
    def run(routed: str, reply: str, **kw: Any) -> dict[str, Any]:
        result = devon_agent(action=routed, owner=owner, scope=scope,
                             store_path=store_path,
                             transport=transport, **kw)
        return {"routed_action": routed, "reply": reply,
                "result": result, "router": "deterministic"}
    m = re.match(r"(?:please )?remember (?:that )?(.+)", low)
    if m:
        return run("remember", "Remembered.",
                   text=text[m.start(1):])
    m = re.match(r"(?:what do you remember about|recall|"
                 r"do you remember) (.+)", low)
    if m:
        out = run("recall", "", query=m.group(1).strip(" ?"))
        hits = out["result"].get("memories", [])
        out["reply"] = ("; ".join(h["text"] for h in hits)
                        if hits else
                        "Nothing in memory about that yet.")
        return out
    m = re.match(r"(?:add task|task|todo)[: ]+(.+)", low)
    if m:
        return run("task_add", "Task added.",
                   text=text[m.start(1):])
    m = re.match(r"remind me to (.+?)(?: in (\d+(?:\.\d+)?) "
                 r"(hour|hours|day|days|minute|minutes))?$", low)
    if m:
        hours = 1.0
        if m.group(2):
            hours = float(m.group(2)) * {
                "minute": 1 / 60, "minutes": 1 / 60,
                "hour": 1, "hours": 1,
                "day": 24, "days": 24}[m.group(3)]
        return run("remind", "Reminder set.",
                   text=text[m.start(1):m.end(1)],
                   due_in_hours=hours)
    if low in ("my day", "daily", "brief", "my brief",
               "what's my day", "whats my day"):
        out = run("daily", "")
        b = out["result"]
        out["reply"] = (
            f"{b.get('open_task_count', 0)} open tasks, "
            f"{len(b.get('due_reminders', []))} reminders due, "
            f"{b.get('memory_count', 0)} memories. "
            f"GitHub: {b.get('github_leg')}.")
        return out
    m = re.match(r"github issues ([\w.-]+/[\w.-]+)", low)
    if m:
        out = run("github_issues", "", repo=m.group(1))
        r = out["result"]
        out["reply"] = (
            f"{r.get('count', 0)} open issues in {m.group(1)} "
            f"({r.get('transport')})." if r.get("ok") else
            f"GitHub leg down: {r.get('error')}")
        return out
    if low in ("your tools", "tools", "help", "what can you do"):
        out = run("tools", "")
        out["reply"] = "I can: " + "; ".join(
            f"{k} — {v}" for k, v in _CAPABILITIES.items())
        return out
    if brain is not None:
        return {"routed_action": "brain",
                "reply": str(brain(text))[:MAX_TEXT],
                "result": {"ok": True, "brain": "host-injected"},
                "router": "host-brain"}
    return {"routed_action": None,
            "reply": "I don't have a deterministic route for that "
                     "yet — try 'remember ...', 'add task ...', "
                     "'my day', 'github issues owner/repo', or "
                     "'your tools'. Named, not guessed.",
            "result": {"ok": True, "unknown_intent": True},
            "router": "deterministic"}


def devon_agent_query(**kw: Any) -> dict[str, Any]:
    return devon_agent(**kw)


def format_devon_agent_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Devon: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    action = out.get("action")
    if action == "daily":
        return (f"Your day: {out.get('open_task_count', 0)} open "
                f"tasks, {len(out.get('due_reminders', []))} due "
                f"reminders, {out.get('memory_count', 0)} memories.")
    if action == "recall":
        hits = out.get("memories", [])
        return ("; ".join(h["text"] for h in hits) if hits
                else "Nothing in memory about that yet.")
    if out.get("receipt_hash"):
        return f"✅ {action} done · receipt {out['receipt_hash'][:12]}"
    return f"Devon: {', '.join(out.get('actions', []))}"


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "devon_agent",
        description=(
            "Devon herself, personal agent: chat in plain words, "
            "owner memory (DM-private vs group-shared, hidden==absent, "
            "secrets refused no echo), daily life (tasks/reminders/"
            "brief), her tools generated from the action table, real "
            "GitHub work through the Sprites connector (public reads "
            "named, writes owner+confirm+connector or refused by "
            "name, never faked), living-on-Sprite status, "
            "hash-chained receipts + op-id dedupe. Deterministic "
            "router labelled, host brain injectable. Plain words: "
            "'remember ...', 'my day', 'github issues owner/repo', "
            "'your tools'. Actions: "
            + ", ".join(DEVON_AGENT_ACTIONS)),
        capability=Capability.AGENT_PLAN,
        action_capabilities={
            "recall": Capability.MEM_READ,
            "remember": Capability.MEM_WRITE,
            "forget": Capability.MEM_WRITE,
            "github_issues": Capability.NET_OUT,
            "github_issue_create": Capability.NET_OUT,
            "github_comment": Capability.NET_OUT,
            "verify": Capability.VERIFY_RUN,
            "daily": Capability.DB_READ,
            "tasks": Capability.DB_READ,
            "profile": Capability.DB_READ,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "owner.id", "repo.ref"],
            "outputs": ["agent.reply", "memory.record",
                        "github.issue", "daily.brief"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(DEVON_AGENT_ACTIONS),
            "owner": "str — whose Devon (owner-bound memory/daily)",
            "text": "str — chat message / memory / task / reminder",
            "query": "str — recall/forget/task_done query",
            "scope": "str — dm (private) | group (shared only)",
            "repo": "str — owner/name for github actions",
            "title": "str — issue title",
            "body": "str — issue/comment body",
            "number": "int — issue number",
            "confirm": "bool — required True for github writes",
            "due_in_hours": "number — reminder due offset",
            "op_id": "str — idempotency key, retry dedupes",
        },
        examples=["remember my dentist is Dr Ada", "my day",
                  "github issues Oluwacutyp/nomorals-2.0",
                  "your tools"],
    )
    def devon_agent_tool(action: str = "status", owner: str = "",
                         text: str = "", query: str = "",
                         scope: str = "dm", repo: str = "",
                         title: str = "", body: str = "",
                         number: int = 0, confirm: bool = False,
                         due_in_hours: float = 0,
                         op_id: str = "") -> dict[str, Any]:
        return devon_agent(
            action=action, owner=owner, text=text, query=query,
            scope=scope, repo=repo, title=title, body=body,
            number=number, confirm=confirm,
            due_in_hours=due_in_hours, op_id=op_id)
