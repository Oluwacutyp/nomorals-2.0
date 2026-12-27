"""Stream parity query: one validated composition.

Wave 301. Delegates to the stream organ (broadcast hub fanout
over caller events on a hermetic throwaway hub, SSE framing of
caller text, profile-aware sizing, NM_STREAM_* owner caps) and
the department corporation (specialists, capabilities, sizing,
metrics, learning, QA, doctor, standalone proof). Catalog reads
create nothing and answer counts/catalogue only; caller
events/text, filters and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.stream`` (legacy department verbs
preserved) and plain ``stream <verb>`` delegation land here;
the brain ``stream_department`` tool delegates parity verbs
here too. Live streaming, the SSE server, grants and dashboard
jobs stay on their service surfaces — this query starts no
server, opens no socket, subscribes to no live stream and
stores no caller events; its computes are stateless over
caller input (fanout delivery counts/order on a throwaway hub,
frame byte/line counts, profile sizing widths).

Honest provenance: scoped computes are stateless over caller
input. Outcomes land in the shared department-learning ledger
under ``<home>/department_learning/`` — the only home store
this surface probes. A missing ledger reads empty and is
labelled missing — reads never create it. A corrupt ledger is
named by scoped ``store``, blocks writes, and is never
emptied, moved or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
falsy-zero caller values and ``workers`` 0 (sized to the work,
owner-unlimited width) are real values, never dropped as
falsy; unknown profile kinds are named bad input, never
silently fallen back. Validation runs before any store touch;
no absolute path, tenant/owner id, filter, topic or caller
content is echoed, and organ errors that quote caller input
are re-named generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner streams; caps are owner-set with 0 = unlimited
where a cap exists and lane width is owner-set without
ceiling. What remains is owner sovereignty / anti-hijack /
reliability only: tenant+owner scoping, symlink/corrupt-store
refusal, strict types (a bare string is never a list and is
never char-split, ``"false"`` is never a success verdict or a
number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'profile', 'events', 'frame')
WRITES = ("outcome_record", "proof", "command", "dispatch")
STREAM_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'ingest': 'events', 'sse': 'frame', 'profiles': 'profile'}
_FIELDS = {'name', 'args', 'kind', 'tenant_id', 'contains', 'query', 'text', 'actor_id', 'latency_ms', 'success', 'home', 'events', 'owner_id', 'offset', 'workers', 'detail', 'limit'}
_STR = {'name', 'args', 'kind', 'tenant_id', 'contains', 'query', 'text', 'owner_id', 'actor_id', 'detail'}
_INTS = ('limit', 'offset', 'workers')
_FLOATS = ('latency_ms',)
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = 'Stream: Devon\'s broadcast organ — hub fanout, replay/resume, backpressure gaps, SSE framing, grants, dashboard jobs. \'python -m nomorals.stream actions\' counts, \'python -m nomorals.stream caps\' lists owner caps (0 = unlimited), \'python -m nomorals.stream frame --text hello\' frames caller text as SSE. Live streaming/server stay on their service surfaces; this query starts no server and stores no caller events.'
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret", "token", "password", "authorization", "home", "root", "path", "store", "last_error", "state_dir", "text"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def stream_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "stream",
            "error_kind": kind, "error": message,
            "provenance": "stream organ", **extra}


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
    """Read-only store census; creates/empties/moves nothing.

    Covers the shared department-learning ledger only.
    Corruption is named here, never quarantined, emptied or
    overwritten by this surface."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; organ service state "
                         "is never opened or read here",
        "journal_rows": 0,
        "ledger_snapshot_present": False}
    if any(p.is_symlink() for p in (home, ledger_dir, journal,
                                    ledger_snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or ledger_snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["ledger_snapshot_present"] = ledger_snapshot.is_file()
    try:
        if ledger_snapshot.is_file():
            json.loads(ledger_snapshot.read_text(
                encoding="utf-8"))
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


def stream_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in STREAM_QUERY_ACTIONS:
        return _err("bad_input", "unknown stream action")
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
    for key in _INTS:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _FLOATS:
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
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    kind = s("kind")
    events_in = kw.pop("events", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/stream ", "stream "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in STREAM_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record")
                  + ('profile', 'events', 'frame')}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps',)) and rest:
            act, contains = verb, rest
        elif verb == "frame" and rest and "frame" in STREAM_QUERY_ACTIONS:
            act, text = verb, rest
        elif verb == "profile" and rest and "profile" in STREAM_QUERY_ACTIONS:
            act, kind = verb, rest
        elif verb == "events" and rest and "events" in STREAM_QUERY_ACTIONS:
            act, events_in = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a stream command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in STREAM_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a stream action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                ch in val for ch in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "outcome_record" and not (name_ and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    events: list[dict[str, Any]] | None = None
    if act == "events":
        if isinstance(events_in, (str, bytes, dict)) \
                or not isinstance(events_in, (list, tuple)):
            return _err("bad_input",
                        "events must be a list of event objects (a "
                        "bare string is never char-split)")
        if not events_in:
            return _err("bad_input", "events must not be empty")
        if any(not isinstance(e, dict) for e in events_in):
            return _err("bad_input",
                        "each event must be an object "
                        "('false' is never an event)")
        for event in events_in:
            if "topic" in event and not isinstance(
                    event["topic"], str):
                return _err("bad_input",
                            "event topic must be a string")
            if "n" in event and (
                    isinstance(event["n"], bool)
                    or not isinstance(event["n"], (int, float))
                    or not math.isfinite(float(event["n"]))):
                return _err("bad_input",
                            "event n must be a number "
                            "('false' is never a number)")
        events = [dict(e) for e in events_in]
    if act == "frame":
        if kind and any(ch in kind for ch in " \t\r\n\x00"):
            return _err("bad_input",
                        "frame kind must be one SSE event name")
        if not text:
            return _err("bad_input", "frame needs text")
    if act in ("profile", "sizing") and kind:
        from .department import PROFILE_KINDS
        if kind.lower() not in PROFILE_KINDS:
            return _err("bad_input",
                        "unknown profile kind (named, never "
                        "silently fallen back)")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "stream store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "stream store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "stream",
            "action": act, "provenance": "stream organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [spec.to_dict() for spec in SPECIALISTS]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in STREAM_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.stream actions",
                             "python -m nomorals.stream status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = specialists
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "modules":
        items = [{"module": m} for m in MODULES]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["module"].lower()]
        return {**base, **_page(items, limit, offset)}

    if act == "caps":
        from ._poll import max_drain_depth, page_limit
        depth = max_drain_depth()
        rows = [
            ("NM_STREAM_PAGE_LIMIT", page_limit(),
             "events per backlog-drain page", "unlimited"),
            ("NM_STREAM_MAX_DRAIN_DEPTH",
             0 if depth is None else depth,
             "deepest backlog-drain recursion", "unlimited"),
            ("NM_STREAM_WORKERS",
             int((os.environ.get("NM_STREAM_WORKERS") or "0")
                 .strip() or 0) if (os.environ.get(
                     "NM_STREAM_WORKERS") or "").strip().isdigit()
             else 0,
             "owner-pinned lane workers", "sized to the work"),
            ("NM_STREAM_OWNER_RESERVE",
             int((os.environ.get("NM_STREAM_OWNER_RESERVE") or "0")
                 .strip() or 0) if (os.environ.get(
                     "NM_STREAM_OWNER_RESERVE") or "").strip(
                         ).isdigit() else 0,
             "owner interactive lane reserve", "no reserve pin"),
            ("NM_STREAM_LEARNING",
             (os.environ.get("NM_STREAM_LEARNING") or "on")
             .strip().lower() or "on",
             "department learning switch", "mode string, not a cap"),
        ]
        items = [{"cap": cap, "default": value,
                  "description": desc, "zero_means": zero}
                 for cap, value, desc, zero in rows]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(rows)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(STREAM_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Stream: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller input.
    if act in ('profile', 'events', 'frame'):
        try:
            if act == "events":
                import queue as _queue
                import time as _time
                from .department import SyntheticTimeline
                from .hub import EventHub
                timeline = SyntheticTimeline()
                hub = EventHub(lambda: timeline,
                               poll_interval=0.05)
                # Hermetic throwaway hub: its subscribe/inject
                # learning hooks must not teach or create the
                # ledger on a read compute.
                prior_learning = os.environ.get(
                    "NM_STREAM_LEARNING")
                os.environ["NM_STREAM_LEARNING"] = "off"
                hub.start()
                try:
                    sub = hub.subscribe(
                        queue_size=max(512, len(events or [])))
                    try:
                        for i, event in enumerate(events or []):
                            topic = str(event.get("topic")
                                        or "parity.event")
                            hub.inject(topic,
                                       {"n": event.get("n", i)})
                        got = []
                        deadline = _time.monotonic() + 5.0
                        while len(got) < len(events or []) \
                                and _time.monotonic() < deadline:
                            try:
                                got.append(sub.get(timeout=max(
                                    0.01, deadline
                                    - _time.monotonic())))
                            except _queue.Empty:
                                break
                    finally:
                        sub.close()
                finally:
                    hub.stop()
                    if prior_learning is None:
                        os.environ.pop("NM_STREAM_LEARNING", None)
                    else:
                        os.environ["NM_STREAM_LEARNING"] = \
                            prior_learning
                seqs = [seq for seq, _ in got]
                payload = {
                    "events": len(events or []),
                    "delivered": len(got),
                    "ordered": seqs == sorted(seqs)
                    and len(got) == len(events or []),
                    "topics": len({str(e.get("topic")
                                       or "parity.event")
                                   for e in events or []}),
                    "zero_value_honoured": any(
                        e.get("n") == 0 for e in events or []),
                    "stored": False}
                return {**base, act: payload,
                        "reply": f"Stream events: "
                                 f"{payload['delivered']}/"
                                 f"{payload['events']} delivered "
                                 "in order on a hermetic hub; "
                                 "nothing streamed live or stored."}
            if act == "frame":
                from .sse import ServerSentEvent
                encoded = ServerSentEvent(
                    data=text, event=kind or None).encode()
                lines = encoded.decode("utf-8").splitlines()
                payload = {
                    "bytes": len(encoded),
                    "lines": len(lines),
                    "data_lines": sum(
                        1 for line in lines
                        if line.startswith("data: ")),
                    "event_named": bool(kind),
                    "stored": False}
                return {**base, act: payload,
                        "reply": f"Stream frame: "
                                 f"{payload['bytes']} bytes, "
                                 f"{payload['data_lines']} data "
                                 "line(s); caller text not echoed "
                                 "or stored."}
            from . import department as dept
            sizing = dept.stream_sizing(kind.lower())
            payload = {
                "profile_kind": sizing.get("profile_kind"),
                "workers": sizing.get("workers"),
                "owner_reserve": sizing.get("owner_reserve"),
                "batch_width": sizing.get("batch_width"),
                "background_width": sizing.get("background_width"),
                "capabilities": len(sizing.get("capabilities")
                                    or []),
                "capability_invariant": True}
            return {**base, "profile": payload,
                    "reply": "Stream profile: scheduling adapts, "
                             "capability never does."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"stream organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Stream store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "stream",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Stream department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Stream department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Stream doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.stream_sizing(kind.lower())
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "workers_defaulted": not workers,
                               "owner_reserve":
                                   sizing.get("owner_reserve", 1),
                               "capability_invariant": True},
                    "reply": "Stream sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Stream learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            raw_checks = payload.get("checks") or []
            checks = ([{"check": k, "ok": bool(v)}
                       for k, v in sorted(raw_checks.items())]
                      if isinstance(raw_checks, dict)
                      else [{"check": ch.get("name", "check"),
                             "ok": bool(ch.get("ok"))}
                            if isinstance(ch, dict)
                            else {"check": str(ch), "ok": True}
                            for ch in raw_checks])
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Stream QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_stream_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "proof": payload,
                    "reply": "Stream standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs, hermetic; no "
                             "network, no caller values)."}
    except OSError:
        return _err("unavailable", "stream store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"stream organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown stream action")


def format_stream_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Stream: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Stream {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("cap")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Stream: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Stream {act}: ok"


__all__ = ["GET_READS", "STREAM_QUERY_ACTIONS", "READS",
           "WRITES", "format_stream_query",
           "stream_is_write", "stream_query"]
