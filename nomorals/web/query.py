"""Web parity query: one validated composition.

Wave 273. Delegates to the web organ: the shared HTML page shell
(escaping + title/heading/body frame + freshness stamp) and the
department corporation (specialists, lanes, metrics, learning,
QA, standalone proof). Catalog reads (status/home/actions/help/
specialists/capabilities/catalog) create nothing and answer
counts/catalogue only; page content, filters and every write are
POST-only at the endpoint and fail closed without tenant_id +
owner_id. ``python -m nomorals.web`` (legacy demo/doctor/health/
json shapes preserved) and plain ``web <verb>`` delegation land
here. There is no ``nm web`` command and no web-department brain
tool today (``nm browse``/the ``web`` tool are web browsing, a
different organ) — named honestly, never faked as wired.

Honest provenance: rendering is stateless; outcomes land in the
shared department-learning ledger under
``<home>/department_learning/``. A missing ledger reads empty and
is labelled missing — reads never create it; writes create it.
A corrupt ledger file is named by scoped ``store``, blocks
writes, and is never emptied or overwritten by this surface; a
symlinked ledger/home is refused for actions that touch it.
A blank NM_HOME never means the working directory.
``updated_at`` 0 and ``latency_ms`` 0 are real values, never
dropped as falsy; ``workers`` 0 = sized to the work
(owner-unlimited width). Validation runs before any store touch;
no absolute path, tenant/owner id or filter text is echoed.
The shell body is already-escaped HTML by contract — this
surface escapes title/heading/manage_line via the shell and
never pretends the body was sanitized.

Controls audit (no moral/artificial limits): nothing gates what
pages the owner renders or escapes; lane width is
owner-unlimited. What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping,
symlink/corrupt-store refusal, strict types (a bare string is
never char-split, ``"false"`` is never a success verdict, bool
is never a timestamp).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "store", "doctor",
         "escape", "render")
WRITES = ("outcome_record", "proof", "command", "dispatch")
WEB_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "esc": "escape", "shell": "render",
            "page": "render", "list": "specialists"}
_FIELDS = {"text", "args", "contains", "query", "title",
           "heading", "body", "manage_line", "name", "detail",
           "success", "updated_at", "latency_ms", "workers",
           "home", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "query", "title", "heading",
        "body", "manage_line", "name", "detail", "tenant_id",
        "owner_id", "actor_id"}
_NUM = {"updated_at", "latency_ms"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
# Actions that read/write the learning ledger (or record into it).
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = ("Web: Devon's shared HTML page shell — escaping, the "
         "title/heading/body frame and a freshness stamp on "
         "every owner page, no scripts/styles by design. "
         "'python -m nomorals.web status' counts, "
         "'python -m nomorals.web render --title T --heading H "
         "--body <p>x</p>' frames a page.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def web_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "web",
            "error_kind": kind, "error": message,
            "provenance": "web organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, home_in: Any) -> Path | dict[str, Any]:
    if home_in is not None:
        if not isinstance(home_in, (str, os.PathLike)):
            return _err("bad_input", "home must be a path string")
        if not str(home_in).strip():
            return _err("bad_input", "home must not be blank")
        return Path(str(home_in).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    for attr in ("home_path", "home"):
        hp = getattr(settings, attr, None) if settings else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only ledger census; creates/empties nothing."""
    store_dir = home / "department_learning"
    journal = store_dir / "journal.jsonl"
    snapshot = store_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home",
        "journal_rows": 0, "snapshot_present": False}
    if any(p.is_symlink()
           for p in (home, store_dir, journal, snapshot)):
        probe["state"] = "symlink"
        return probe
    if not journal.is_file() and not snapshot.is_file():
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
        if journal.is_file():
            rows = 0
            for line in journal.read_text(
                    encoding="utf-8").splitlines():
                if line.strip():
                    json.loads(line)
                    rows += 1
            probe["journal_rows"] = rows
    except (OSError, ValueError, UnicodeDecodeError):
        probe["state"] = "corrupt"
        probe["corrupt"] = True
        return probe
    probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def web_query(action: Any = "status", *, context: Any = None,
              **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in WEB_QUERY_ACTIONS:
        return _err("bad_input", "unknown web action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    if kw.get("success") is not None \
            and not isinstance(kw["success"], bool):
        return _err("bad_input", "success must be a boolean")
    for key in ("limit", "offset", "workers"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _NUM & set(kw):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    nums = {key: kw.pop(key, None) for key in _NUM}
    if nums["latency_ms"] is not None and nums["latency_ms"] < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    def raw(key: str) -> str:
        value = kw.pop(key, None)
        return value if isinstance(value, str) else ""

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    title, heading = raw("title"), raw("heading")
    body, manage_line = raw("body"), raw("manage_line")
    name, detail = s("name"), s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/web ", "web "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in WEB_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "render",
                               "escape", "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb == "escape" and rest:
            act, text = verb, rest
        elif verb in ("specialists", "capabilities") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a web command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in WEB_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a web action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "escape" and not text:
        return _err("bad_input", "escape needs text")
    if act == "render" and not (title.strip() and heading.strip()):
        return _err("bad_input", "render needs title and heading")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "web learning ledger must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) and probe["corrupt"]:
        return _err("unavailable",
                    "web learning ledger is damaged; refusing "
                    "to write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "web", "action": act,
            "provenance": "web organ"}
    from .department import SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in WEB_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.web status",
                             "python -m nomorals.web render "
                             "--title T --heading H"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [{"specialist": n, **spec}
                 for n, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": spec["responsibility"],
                  "specialist": n}
                 for n, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "actions": len(WEB_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no ledger created on "
                                          "catalog reads"},
                "reply": f"Web: {len(SPECIALISTS)} specialists, "
                         f"store {probe['state']}."}
    if act == "escape":
        from .shell import esc
        return {**base, "escaped": esc(text),
                "reply": "Escaped for HTML text."}
    if act == "render":
        from .shell import page_shell
        html = page_shell(
            title=title, heading=heading, body=body,
            updated_at=nums["updated_at"],
            manage_line=manage_line)
        return {**base, "html": html, "bytes": len(html),
                "body_trusted": True,
                "reply": "Page framed in Devon's shell "
                         "(title/heading escaped; body is "
                         "already-escaped HTML by contract)."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Web store: {probe['state']}."}
        if act == "department":
            items = [{"specialist": n, **spec}
                     for n, spec in SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset),
                    "catalog": {"department": "web",
                                "specialists": SPECIALISTS},
                    "reply": "Web department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Web health: "
                             f"{payload.get('status', 'unknown')}, "
                             f"store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "doctor": payload,
                    "reply": "Web doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Web learning: success AND failure, "
                             "true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Web QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=nums["latency_ms"])
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Web standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic pages; proof of the "
                             "organ, not of a live page)."}
    except OSError:
        return _err("unavailable", "web ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"web organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown web action")


def format_web_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Web: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Web {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist") or item.get("name")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Web: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Web {act}: ok"


__all__ = ["WEB_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "web_is_write", "web_query", "format_web_query"]
