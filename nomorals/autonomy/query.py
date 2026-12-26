"""Autonomy parity query: one validated composition.

Wave 271. Delegates to the autonomy organ: the department
registry/sizing/health/QA, the why-log (every firing explained),
the preemption log + priority ladder, prep-usage tracking, owner
rhythm, budget governor evaluation, interruption assessment and
the power gate. Catalog reads (status/home/actions/help/
specialists/capabilities/ladder) create nothing and answer
counts/catalogue only; store content, filters, evaluations and
every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id. ``python -m nomorals.autonomy``,
``nm autonomy`` (new verbs; legacy status/tick/report/on/off/
budget/ledger shapes preserved) and the existing
``autonomy_department`` brain tool (reads only) delegate here.

Honest provenance: why/preemption/usage rows are the owner's own
durable records under ``<home>/autonomy/``; rhythm/budget/
interruption answers are evaluations of owner-supplied
parameters against the organ's rules, labelled as such, never a
claim about live state the surface did not read. A missing store
is empty, never invented; corrupt lines are counted and named by
scoped ``store``, block writes that would append over damage,
and are never emptied, quarantined or overwritten by this
surface; a symlinked store/home is refused for actions that
touch it. A blank NM_HOME never means the working directory.
Budget ceilings 0 = unlimited (owner sovereignty, named, never
dropped as falsy); ``now``/``ts`` 0 is a real instant; urgency/
importance/interruptibility 0 are real scores. Validation runs
before any store touch; no absolute path, tenant/owner id or
filter text is echoed.

Controls audit (no moral/artificial limits): nothing gates
recording, explaining, evaluating or marking prep used; quiet
hours/intensity/ceilings are owner choices and owner-direct/
safety/force always bypass rhythm and budget pacing. What
remains is owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, symlink/corrupt-store refusal, strict
types (a bare string is never char-split or read as evidence,
``"false"`` is never truthy, bool is never an int, unknown
priorities are named never laundered to scheduled).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "ladder", "why_last", "why", "why_list",
         "preemptions", "usage", "usage_rate", "rhythm",
         "should_fire", "should_preempt", "budget_check",
         "interruption", "power", "department", "health",
         "metrics", "learning", "sizing", "qa", "store")
WRITES = ("why_record", "preempt_log", "usage_record",
          "usage_used", "usage_unused", "command", "dispatch")
AUTONOMY_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "ladder")
_ALIASES = {"doctor": "health", "explain": "why_last",
            "why-last": "why_last", "list": "why_list",
            "prep": "usage", "usage-rate": "usage_rate"}
_FIELDS = {"text", "args", "contains", "query", "name", "id",
           "firing_id", "item_id", "what_fired", "evidence",
           "model", "did", "happened", "victim", "preempted_by",
           "reason", "victim_priority", "incoming_priority",
           "priority", "current", "incoming", "kind", "title",
           "detail", "note", "organ", "state", "intensity",
           "profile", "quiet_hours", "force", "busy",
           "quiet_start", "quiet_end", "now", "ts", "urgency",
           "importance", "interruptibility", "deadline_ts",
           "tz_offset", "ceiling_tokens", "ceiling_cost",
           "ceiling_seconds", "spent_tokens", "spent_cost",
           "spent_seconds", "home", "tenant_id", "owner_id",
           "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "id",
        "firing_id", "item_id", "what_fired", "model", "did",
        "happened", "victim", "preempted_by", "reason",
        "victim_priority", "incoming_priority", "priority",
        "current", "incoming", "kind", "title", "detail", "note",
        "organ", "state", "intensity", "profile", "quiet_hours",
        "tenant_id", "owner_id", "actor_id"}
_INT = {"limit", "offset", "quiet_start", "quiet_end"}
_NUM = {"now", "ts", "urgency", "importance",
        "interruptibility", "deadline_ts", "tz_offset",
        "ceiling_tokens", "ceiling_cost", "ceiling_seconds",
        "spent_tokens", "spent_cost", "spent_seconds"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_WHY_TOUCH = {"why_last", "why", "why_list", "why_record"}
_PREEMPT_TOUCH = {"preemptions", "preempt_log"}
_USAGE_TOUCH = {"usage", "usage_rate", "usage_record",
                "usage_used", "usage_unused"}
_STORE_TOUCH = _WHY_TOUCH | _PREEMPT_TOUCH | _USAGE_TOUCH | {"store"}
_PRIORITIES = {"safety", "owner-direct", "owner_direct", "owner",
               "user", "urgent", "critical", "scheduled", "normal",
               "ambient", "background", "low", "serendipity"}
_HELP = ("Autonomy: Devon's initiative organ — idle/weakness/"
         "patterns/presence, unified scheduling, budget/rhythm/"
         "preemption gates and the why-log explaining every "
         "firing. 'python -m nomorals.autonomy status' counts, "
         "'nm autonomy why' explains the last firing, "
         "'nm autonomy ladder' shows the priority ladder.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def autonomy_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "autonomy",
            "error_kind": kind, "error": message,
            "provenance": "autonomy organ", **extra}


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


def _jsonl_probe(path: Path) -> dict[str, Any]:
    probe: dict[str, Any] = {"present": False, "entries": 0,
                             "corrupt_lines": 0}
    if not path.is_file():
        return probe
    probe["present"] = True
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        probe["corrupt_lines"] = 1
        return probe
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not row.get("id"):
                raise ValueError("row not a record")
            probe["entries"] += 1
        except ValueError:
            probe["corrupt_lines"] += 1
    return probe


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties/quarantines nothing."""
    root = home / "autonomy"
    files = {"why": root / "why.jsonl",
             "preemptions": root / "preemptions.jsonl",
             "usage": root / "usage.json",
             "queue": root / "unified_queue.json"}
    probe: dict[str, Any] = {
        "state": "missing",
        "durable_store": "autonomy why/preemptions JSONL + "
                         "usage/queue JSON under the home"}
    if any(p.is_symlink() for p in (home, root, *files.values())):
        probe["state"] = "symlink"
        return probe
    corrupt = 0
    for key in ("why", "preemptions"):
        probe[key] = _jsonl_probe(files[key])
        corrupt += probe[key]["corrupt_lines"]
    for key in ("usage", "queue"):
        entry: dict[str, Any] = {"present": False, "entries": 0,
                                 "corrupt": False}
        if files[key].is_file():
            entry["present"] = True
            try:
                payload = json.loads(
                    files[key].read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("store not an object")
                items = payload.get("items")
                entry["entries"] = len(items) \
                    if isinstance(items, list) else 0
            except (OSError, UnicodeDecodeError, ValueError):
                entry["corrupt"] = True
                corrupt += 1
        probe[key] = entry
    probe["corrupt_lines"] = corrupt
    if corrupt:
        probe["state"] = "corrupt"
    elif any(probe[k]["present"]
             for k in ("why", "preemptions", "usage", "queue")):
        probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def autonomy_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in AUTONOMY_QUERY_ACTIONS:
        return _err("bad_input", "unknown autonomy action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("force", "busy"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in _INT & set(kw):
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
    if kw.get("evidence") is not None \
            and not isinstance(kw["evidence"], dict):
        return _err("bad_input",
                    "evidence must be an object, never a bare string")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    quiet_start = kw.pop("quiet_start", None)
    quiet_end = kw.pop("quiet_end", None)
    for label, val in (("quiet_start", quiet_start),
                       ("quiet_end", quiet_end)):
        if val is not None and not 0 <= val <= 23:
            return _err("bad_input", f"{label} must be an hour 0-23")
    nums = {key: kw.pop(key, None) for key in _NUM}
    for key in ("urgency", "importance", "interruptibility"):
        if nums[key] is not None and not 0 <= nums[key] <= 1:
            return _err("bad_input", f"{key} must be 0-1 (0 honoured)")
    for key in ("ceiling_tokens", "ceiling_cost",
                "ceiling_seconds", "spent_tokens", "spent_cost",
                "spent_seconds"):
        if nums[key] is not None and nums[key] < 0:
            return _err("bad_input",
                        f"{key} must be at least 0 "
                        "(ceiling 0 = unlimited)")
    force = kw.pop("force", None)
    busy = kw.pop("busy", None)
    evidence = kw.pop("evidence", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name = s("name")
    firing_id = s("firing_id") or s("id")
    item_id = s("item_id")
    fields = {key: s(key) for key in (
        "what_fired", "model", "did", "happened", "victim",
        "preempted_by", "reason", "victim_priority",
        "incoming_priority", "priority", "current", "incoming",
        "kind", "title", "detail", "note", "organ", "state",
        "intensity", "profile", "quiet_hours")}
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/autonomy ", "autonomy ", "/why ", "why "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                if prefix.strip().endswith("why") and not lowered:
                    lowered = "why_last"
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in AUTONOMY_QUERY_ACTIONS
                  if n not in ("command", "dispatch")}
        if verb in simple and not rest:
            act = verb
        elif verb == "why" and rest:
            act, firing_id = "why", rest.split()[0]
        elif verb in ("why_list", "preemptions", "usage") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not an autonomy command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in AUTONOMY_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs an autonomy action in text")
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
    for key in ("priority", "current", "incoming",
                "victim_priority", "incoming_priority"):
        if fields[key] and fields[key].lower() not in _PRIORITIES:
            return _err("bad_input",
                        f"{key} is not a known priority")
    if fields["intensity"] and fields["intensity"].lower() \
            not in ("low", "normal", "high"):
        return _err("bad_input", "intensity must be low|normal|high")
    if fields["state"] and fields["state"].lower() \
            not in ("pending", "used", "unused"):
        return _err("bad_input", "state must be pending|used|unused")
    if act == "why" and not firing_id:
        return _err("bad_input", "why needs a firing_id")
    if act == "why_record" and not fields["what_fired"]:
        return _err("bad_input", "why_record needs what_fired")
    if act == "preempt_log" and not (
            fields["victim"] and fields["preempted_by"]):
        return _err("bad_input",
                    "preempt_log needs victim and preempted_by")
    if act == "usage_record" and not fields["title"]:
        return _err("bad_input", "usage_record needs a title")
    if act in ("usage_used", "usage_unused") and not item_id:
        return _err("bad_input", f"{act} needs an item_id")
    if act == "should_preempt" and not (
            fields["current"] and fields["incoming"]):
        return _err("bad_input",
                    "should_preempt needs current and incoming")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "autonomy store must not be a symlink")
    damaged = (
        (act in _WHY_TOUCH and probe["why"]["corrupt_lines"])
        or (act in _PREEMPT_TOUCH
            and probe["preemptions"]["corrupt_lines"])
        or (act in _USAGE_TOUCH and probe["usage"]["corrupt"]))
    if damaged and act in WRITES:
        return _err("unavailable",
                    "autonomy store is damaged; refusing to write "
                    "over corruption or empty/overwrite it "
                    "(store names the damage)")
    base = {"ok": True, "department": "autonomy", "action": act,
            "provenance": "autonomy organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in AUTONOMY_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.autonomy status",
                             "python -m nomorals.autonomy why_last",
                             "nm autonomy why",
                             "nm autonomy ladder"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        items = [spec.to_dict() for spec in SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()
                     or needle in i["unit"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in CAPABILITIES]
        return {**base, **_page(items, limit, offset),
                "surfaces": ["endpoint", "cli", "nm autonomy",
                             "autonomy_department tool (reads)"]}
    if act == "ladder":
        from .preemption import PRIORITY_LADDER
        items = [{"priority": p, "rank": rank}
                 for rank, p in enumerate(PRIORITY_LADDER)]
        return {**base, **_page(items, limit, offset),
                "reply": "Priority ladder: "
                         + " > ".join(PRIORITY_LADDER)
                         + " (strictly higher preempts; equal "
                           "never does)."}
    if act in ("status", "home"):
        return {**base, "stats": {
            "specialists": len(SPECIALISTS),
            "capabilities": len(CAPABILITIES),
            "modules": len(MODULES),
            "store_state": probe["state"],
            "corrupt_lines": probe["corrupt_lines"],
            "actions": len(AUTONOMY_QUERY_ACTIONS),
            "ceilings": "owner-set, 0 = unlimited; owner-direct/"
                        "safety/force never paced",
            "verification": "catalog counts only; no store "
                            "write on catalog reads"}}

    root = home / "autonomy"
    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Autonomy store: {probe['state']} "
                             f"({probe['corrupt_lines']} corrupt "
                             "line(s)/file(s))."}
        if act in _WHY_TOUCH:
            from .why import WhyStore, format_why
            store = WhyStore(root / "why.jsonl")
            if act == "why_record":
                new_id = store.record(
                    fields["what_fired"], evidence=evidence or {},
                    model=fields["model"], did=fields["did"],
                    happened=fields["happened"],
                    ts=nums["ts"])
                if store.last_append_error:
                    return _err("unavailable",
                                "autonomy why store is unwritable")
                return {**base, "firing_id": new_id,
                        "reply": "Autonomy firing recorded; "
                                 "'why' can explain it."}
            if act == "why_list":
                items = [dict(r) for r in store._records]
                if contains:
                    needle = contains.lower()
                    items = [i for i in items if needle in
                             str(i.get("what_fired", "")).lower()]
                items = _sanitize(items, home)
                return {**base, **_page(items, limit, offset),
                        "corrupt_lines":
                            probe["why"]["corrupt_lines"],
                        "reply": f"Autonomy firings: "
                                 f"{len(items)} recorded."}
            record = store.why_for(firing_id) if act == "why" \
                else store.why_last()
            if not record.get("found"):
                return _err("not_found",
                            "no such firing recorded")
            return {**base, "why": _sanitize(record, home),
                    "corrupt_lines": probe["why"]["corrupt_lines"],
                    "reply": _sanitize(format_why(record), home)}
        if act in _PREEMPT_TOUCH:
            from .preemption import PreemptionLog
            log = PreemptionLog(root / "preemptions.jsonl")
            if act == "preempt_log":
                record = log.log_preempted(
                    fields["victim"], fields["preempted_by"],
                    reason=fields["reason"],
                    victim_priority=fields["victim_priority"],
                    incoming_priority=fields["incoming_priority"],
                    ts=nums["ts"])
                if log.last_append_error:
                    return _err("unavailable",
                                "autonomy preemption log is "
                                "unwritable")
                return {**base,
                        "preemption": _sanitize(record, home),
                        "reply": "Preemption recorded."}
            items = log.entries()
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in str(i.get("victim", "")).lower()
                         or needle in str(
                             i.get("preempted_by", "")).lower()]
            items = _sanitize(items, home)
            return {**base, **_page(items, limit, offset),
                    "corrupt_lines":
                        probe["preemptions"]["corrupt_lines"],
                    "reply": f"Preemptions: {len(items)} recorded."}
        if act in _USAGE_TOUCH:
            from .usage import UsageTracker
            tracker = UsageTracker(root / "usage.json")
            if act == "usage_record":
                new_id = tracker.record_prep(
                    fields["title"], kind=fields["kind"],
                    detail=fields["detail"])
                return {**base, "item_id": new_id,
                        "reply": "Prep recorded; mark it used or "
                                 "unused when the verdict lands."}
            if act in ("usage_used", "usage_unused"):
                existing = tracker.get(item_id)
                if existing is None:
                    return _err("not_found", "no such prep item")
                if existing.get("status") != "pending":
                    return _err("refused",
                                "prep item already decided; "
                                "history is not rewritten")
                decide = tracker.mark_used if act == "usage_used" \
                    else tracker.mark_unused
                if not decide(item_id, fields["note"]):
                    return _err("refused",
                                "prep item already decided")
                return {**base, "item": _sanitize(
                            tracker.get(item_id), home),
                        "usage_rate": tracker.usage_rate(),
                        "reply": f"Prep marked "
                                 f"{'used' if act == 'usage_used' else 'unused'}."}
            if act == "usage_rate":
                rate = tracker.usage_rate()
                return {**base, "usage_rate": rate,
                        "reply": "Prep usage: "
                                 + ("no verdicts yet (rate "
                                    "unknown, not zero)"
                                    if rate["rate"] is None else
                                    f"{rate['used']}/{rate['decided']} "
                                    "used") + "."}
            items = tracker.all()
            if fields["state"]:
                items = [i for i in items
                         if i.get("status")
                         == fields["state"].lower()]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in str(i.get("title", "")).lower()]
            items = _sanitize(items, home)
            return {**base, **_page(items, limit, offset),
                    "usage_rate": tracker.usage_rate(),
                    "reply": f"Prep items: {len(items)}."}
        if act in ("rhythm", "should_fire"):
            from .rhythm import OwnerRhythm
            rhythm = OwnerRhythm(
                quiet_start=22 if quiet_start is None else quiet_start,
                quiet_end=7 if quiet_end is None else quiet_end,
                intensity=(fields["intensity"].lower()
                           or "normal"),
                busy=bool(busy))
            status = rhythm.status(nums["now"])
            out = {**base, "rhythm": status,
                   "provenance": "autonomy organ (owner-supplied "
                                 "rhythm evaluation)",
                   "reply": "Rhythm: "
                            f"{'quiet' if status['quiet'] else 'open'}"
                            f", intensity {status['intensity']}"
                            f"{', busy' if status['busy'] else ''}."}
            if act == "should_fire":
                fire = rhythm.should_fire(
                    nums["now"],
                    priority=fields["priority"] or "ambient",
                    kind=fields["kind"], force=bool(force))
                out["should_fire"] = fire
                out["reply"] = (
                    "Should fire now." if fire else
                    "Held by owner rhythm (quiet/busy/low); "
                    "safety/owner-direct/force always pass.")
            return out
        if act == "should_preempt":
            from .preemption import normalize_priority, should_preempt
            verdict = should_preempt(fields["current"],
                                     fields["incoming"])
            return {**base, "should_preempt": verdict,
                    "current": normalize_priority(fields["current"]),
                    "incoming": normalize_priority(fields["incoming"]),
                    "reply": "Incoming strictly outranks current; "
                             "it may preempt." if verdict else
                             "No preemption: equal or lower "
                             "priority never displaces."}
        if act == "budget_check":
            from .budget import BudgetGovernor
            governor = BudgetGovernor(
                daily_token_ceiling=nums["ceiling_tokens"],
                daily_cost_ceiling=nums["ceiling_cost"],
                daily_seconds_ceiling=nums["ceiling_seconds"])
            organ = fields["organ"] or "autonomy"
            if any(nums[k] for k in ("spent_tokens", "spent_cost",
                                     "spent_seconds")):
                governor.track_spend(
                    organ, tokens=nums["spent_tokens"] or 0.0,
                    cost=nums["spent_cost"] or 0.0,
                    seconds=nums["spent_seconds"] or 0.0)
            verdict = governor.check(
                organ, priority=fields["priority"],
                force=bool(force))
            return {**base, "budget": _sanitize(verdict, home),
                    "provenance": "autonomy organ (owner-supplied "
                                  "ceiling evaluation; ceiling "
                                  "0 = unlimited)",
                    "reply": "Budget: "
                             + ("allowed" if verdict["allowed"]
                                else "deferred")
                             + f" — {verdict['reason']}."}
        if act == "interruption":
            from .interruption import assess_worth
            verdict = assess_worth(
                {"priority": fields["priority"] or "normal",
                 "kind": fields["kind"],
                 "title": fields["title"],
                 "urgency": 0.5 if nums["urgency"] is None
                 else nums["urgency"],
                 "importance": 0.5 if nums["importance"] is None
                 else nums["importance"],
                 "deadline_ts": nums["deadline_ts"],
                 "interruptibility": nums["interruptibility"]},
                {"now": nums["now"],
                 "quiet_hours": fields["quiet_hours"] or None,
                 "tz_offset": nums["tz_offset"] or 0.0})
            return {**base, "interruption": verdict,
                    "provenance": "autonomy organ (owner-supplied "
                                  "interruption evaluation)",
                    "reply": f"Interruption: {verdict['decision']} "
                             f"(score {verdict['score']})."}
        if act == "power":
            from .power_aware import PowerAwareGate
            gate = PowerAwareGate()
            status = gate.check_power()
            payload = status.to_dict() if hasattr(
                status, "to_dict") else vars(status)
            return {**base, "power": _sanitize(payload, home),
                    "shed_level": gate.shed_level(status),
                    "reply": "Power gate read; owner-direct work "
                             "is never shed."}
        from . import department as dept
        if act == "department":
            payload = _sanitize(dept.department_status(), home)
            items = payload["registry"]["specialists"]
            return {**base, **_page(items, limit, offset),
                    "department_status": payload,
                    "reply": "Autonomy department: "
                             f"{len(items)} specialists, "
                             "capability identical on every "
                             "profile."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Autonomy health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            payload = _sanitize(dept.learning_stats(), home)
            return {**base, "learning": payload,
                    "reply": "Autonomy learning: true labels, "
                             "failures included."}
        if act == "sizing":
            profile = fields["profile"].lower()
            if profile and profile not in dept.PROFILE_KINDS:
                return _err("bad_input", "unknown profile kind")
            payload = _sanitize(
                dept.autonomy_sizing(profile), home)
            return {**base, "sizing": payload,
                    "reply": "Autonomy sizing: widths adapt, "
                             "capability never does."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Autonomy QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
    except OSError:
        return _err("unavailable", "autonomy store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"autonomy organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown autonomy action")


def format_autonomy_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Autonomy: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Autonomy {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("what_fired") or item.get("title")
                         or item.get("victim") or item.get("name")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("priority")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Autonomy: {stats['specialists']} specialists, "
                f"{stats['capabilities']} capabilities, store "
                f"{stats['store_state']}")
    return f"Autonomy {act}: ok"


__all__ = ["AUTONOMY_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "autonomy_is_write", "autonomy_query",
           "format_autonomy_query"]
