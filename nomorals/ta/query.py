"""TA parity query: one validated composition.

Wave 296. Delegates to the TA organ (indicators/math, strategy
committee and signal fusion, regime, patterns, structure/SMC,
risk sizing, backtests, meta-labeling, adaptive control,
sessions, macro bias, evidence decay, lessons, analyst, feeds)
and the department corporation (specialists, capabilities,
sizing, metrics, learning, QA, doctor, standalone proof).
Catalog reads (status/home/actions/help/specialists/
capabilities/catalog/modules/caps) create nothing and answer
counts/catalogue only; caller closes, filters and every write
are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.ta`` (legacy
department verbs preserved) and plain ``ta <verb>`` delegation
land here; the brain ``ta_department`` tool delegates parity
verbs here too. Real feeds/evidence/lessons stay on their
service surfaces — this query computes over caller-supplied
closes, fetches nothing and stores no caller closes.

Honest provenance: scoped computes are stateless over
caller-supplied closes (sma/ema/rsi/returns/volatility on the
organ's own math). Outcomes land in the shared
department-learning ledger under ``<home>/department_learning/``
beside the TA department snapshot under
``<home>/ta_department/``; a missing store reads empty and is
labelled missing — reads never create it. A corrupt snapshot
or ledger is named by scoped ``store``, blocks writes, and is
never emptied, moved or overwritten by this surface; a
symlinked store/home is refused for actions that touch it. A
blank NM_HOME never means the working directory.
``latency_ms`` 0, a 0 close (sma/ema/rsi) and ``workers`` 0
(sized to the work, owner-unlimited width) are real values,
never dropped as falsy; a 0 the organ cannot honour
(period/window 0, a 0 close in log math) is named bad input,
never clamped or dropped silently. Validation runs before any
store touch; no absolute path, tenant/owner id, filter text or
caller closes are echoed (derived series/last are the compute
result), and organ errors that quote caller input are re-named
generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner directs; caps are owner-set with 0 = unlimited
and lane width is owner-set without ceiling. What remains is
owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, symlink/corrupt-store refusal, strict
types (a bare string is never a closes list and is never
char-split, ``"false"`` is never a success verdict or a
number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'sma', 'ema', 'rsi', 'returns', 'volatility')
WRITES = ("outcome_record", "proof", "command", "dispatch")
TA_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'log_returns': 'returns', 'vol': 'volatility'}
_FIELDS = {'args', 'contains', 'owner_id', 'detail', 'name', 'success', 'tenant_id', 'latency_ms', 'workers', 'query', 'offset', 'actor_id', 'text', 'limit', 'home', 'closes', 'values', 'period', 'window'}
_STR = {'args', 'contains', 'owner_id', 'detail', 'name', 'tenant_id', 'query', 'actor_id', 'text'}
_INTS = ('limit', 'offset', 'workers', 'period', 'window')
_FLOATS = ('latency_ms',)
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = "TA: Devon's technical-analysis corporation — indicators and math, strategy committee and signal fusion, regime, patterns, structure/SMC, risk sizing, backtests, feeds. 'python -m nomorals.ta actions' counts, 'python -m nomorals.ta caps' lists owner caps (0 = unlimited), 'python -m nomorals.ta rsi 100,101,102,103 --period 14' computes over caller-supplied closes. Feeds, evidence and lessons stay on their service surfaces; this query fetches nothing and stores no caller closes."
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "last_error", "state_dir"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def ta_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "ta",
            "error_kind": kind, "error": message,
            "provenance": "ta organ", **extra}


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

    Covers the TA department snapshot
    (``<home>/ta_department/snapshot.json``) and the shared
    department-learning ledger. A corrupt snapshot is named
    here, never quarantined, emptied or overwritten by this
    surface (``load_snapshot`` recovery stays an explicit
    department call)."""
    state_dir = home / "ta_department"
    snapshot = state_dir / "snapshot.json"
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "TA department snapshot plus shared "
                         "department-learning ledger under "
                         "the home; feed cache, evidence and "
                         "lessons are never opened or read here",
        "journal_rows": 0, "snapshot_present": False,
        "ledger_snapshot_present": False}
    if any(p.is_symlink() for p in (home, state_dir, snapshot,
                                    ledger_dir, journal,
                                    ledger_snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (snapshot.is_file() or journal.is_file()
            or ledger_snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    probe["ledger_snapshot_present"] = ledger_snapshot.is_file()
    try:
        if snapshot.is_file():
            payload = json.loads(
                snapshot.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or \
                    payload.get("department") != "ta":
                raise ValueError("snapshot department mismatch")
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


def ta_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in TA_QUERY_ACTIONS:
        return _err("bad_input", "unknown ta action")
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
    period = kw.pop("period", None)
    window = kw.pop("window", None)
    for label, val in (("period", period), ("window", window)):
        if val is not None and val < 1:
            return _err("bad_input",
                        f"{label} must be at least 1 (0 is "
                        "named, never defaulted or clamped)")
    closes_in = kw.pop("closes", None)
    values_in = kw.pop("values", None)
    if closes_in is not None and values_in is not None:
        return _err("bad_input",
                    "closes and values are aliases; send one")
    closes = closes_in if closes_in is not None else values_in
    if closes is not None:
        if isinstance(closes, (str, bytes, dict)) \
                or not isinstance(closes, (list, tuple)):
            return _err("bad_input",
                        "closes must be a list of numbers (a "
                        "bare string is never char-split)")
        if any(isinstance(v, bool)
               or not isinstance(v, (int, float))
               or not math.isfinite(float(v)) for v in closes):
            return _err("bad_input",
                        "closes must be a list of numbers "
                        "('false' is never a number)")
        closes = [float(v) for v in closes]

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/ta ", "ta "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in TA_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record", "sma", "ema",
                               "rsi", "returns", "volatility")}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps',)) and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a ta command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in TA_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a ta action in text")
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

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "ta store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "ta store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "ta",
            "action": act, "provenance": "ta organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [spec.to_dict() for spec in SPECIALISTS]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in TA_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.ta actions",
                             "python -m nomorals.ta status"]}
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
        from .caps import TA_CAPS
        items = [{"cap": key, "default": default,
                  "description": what,
                  "zero_means": "unlimited"}
                 for key, default, what, _p in TA_CAPS]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(TA_CAPS)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(TA_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"TA: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller-supplied closes.
    if act in ("sma", "ema", "rsi", "returns", "volatility"):
        if not closes:
            return _err("bad_input",
                        f"{act} needs closes (a list of numbers)")
        if act in ("returns", "volatility") and len(closes) < 2:
            return _err("bad_input",
                        f"{act} needs at least 2 closes")
        if act == "volatility" and len(closes) < 3:
            return _err("bad_input",
                        "volatility needs at least 3 closes "
                        "(2 log returns to disperse)")
        if act in ("returns", "volatility") and any(
                v <= 0 for v in closes):
            return _err("bad_input",
                        f"{act} log math needs closes > 0; a "
                        "0 or negative close is named, never "
                        "dropped")
        span = window if window is not None else period
        try:
            import pandas as pd

            from .math import ema, log_returns, rsi, sma
            series = pd.Series(closes, dtype=float)
            if act == "sma":
                span = 20 if span is None else span
                out_series = sma(series, span)
            elif act == "ema":
                span = 20 if span is None else span
                out_series = ema(series, span)
            elif act == "rsi":
                span = 14 if span is None else span
                out_series = rsi(series, span)
            elif act == "returns":
                out_series = log_returns(series).iloc[1:]
            else:
                span = 252 if span is None else span
                rets = log_returns(series).iloc[1:]
                per_bar = float(rets.std(ddof=1))
                payload = {
                    "count": len(closes),
                    "periods_per_year": span,
                    "per_bar": per_bar,
                    "annualised": per_bar * math.sqrt(span),
                    "zero_close_honoured": False}
                return {**base, act: _sanitize(payload, home),
                        "reply": "TA volatility: "
                                 f"{payload['annualised']:.6g} "
                                 "annualised over "
                                 f"{len(closes)} close(s), "
                                 "nothing fetched or stored."}
            values = [float(v) for v in out_series.tolist()]
            payload = {"count": len(closes),
                       "span": span,
                       "last": values[-1] if values else None,
                       "series": values,
                       "zero_close_honoured":
                           any(v == 0 for v in closes)}
            return {**base, act: _sanitize(payload, home),
                    "reply": f"TA {act}: last "
                             f"{payload['last']:.6g} over "
                             f"{len(closes)} close(s), nothing "
                             "fetched or stored."}
        except ImportError:
            return _err("unavailable",
                        "ta compute needs pandas/numpy "
                        "(pip install nomorals[ta])")
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"ta organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"TA store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "ta",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"TA department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "TA department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "TA doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.ta_sizing()
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "owner_reserve":
                                   sizing["owner_reserve"],
                               "owner_override_env": "NM_TA_WORKERS",
                               "capability_invariant": True},
                    "reply": "TA sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "TA learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            raw_checks = payload.get("checks") or []
            checks = ([{"check": k, "ok": bool(v)}
                       for k, v in sorted(raw_checks.items())]
                      if isinstance(raw_checks, dict)
                      else [ch if isinstance(ch, dict)
                            else {"check": str(ch), "ok": True}
                            for ch in raw_checks])
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "TA QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_ta_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_test(), home)
            return {**base, "proof": payload,
                    "reply": "TA standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs on synthetic bars; no "
                             "network, no caller closes)."}
    except OSError:
        return _err("unavailable", "ta store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"ta organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown ta action")


def format_ta_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"TA: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"TA {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("band") or item.get("lesson")
                         or item.get("case") or item.get("cap")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"TA: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"TA {act}: ok"


__all__ = ["GET_READS", "TA_QUERY_ACTIONS", "READS",
           "WRITES", "format_ta_query", "ta_is_write",
           "ta_query"]
