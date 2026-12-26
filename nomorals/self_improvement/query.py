"""Self-improvement parity query: one validated composition.

Wave 264. Delegates to the self_improvement department:
specialists/pipeline catalog, evolution brief (failure digest +
department learning + deep-eval consumed in parallel), evolution
targets, honest deep-eval evidence (no responder from JSON is
UNVERIFIED, never dressed as verification), verification
summary, experiments schemas, metrics, learning, health, QA,
lanes, outcome recording, deterministic search/regression demo
and standalone proof. Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and answer counts from
a read-only metrics-store pre-read. Filters, outcome detail and
every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id.

The metrics snapshot lives at
``<home>/self_improvement/department-metrics.json``. It is
pre-read before any touch: a symlinked home/dir/store is
refused; a corrupt or garbage-typed snapshot (boolean/negative/
non-finite counters a loader would launder) is named
unavailable and never emptied or persisted over (scoped
``store`` still names the damage, read-only). A blank NM_HOME
never means the working directory. Validation runs before any
store/brief touch; no path, supplied tenant/owner id or outcome
detail is echoed.

Controls audit (no moral/artificial limits): nothing gates
evolution or promotion here; owner force stays the owner's and
is recorded as force, never relabelled verified. Lane width
(0 = unlimited), brief timeout (0 = unlimited) and proof depth
are the owner's. What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping,
symlink/corrupt-store refusal, strict types (a bare string is
never char-split, ``"false"`` is never truthy, zero is named
never dropped as falsy).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "pipeline", "brief", "targets",
         "deep_eval", "verification", "experiments", "store",
         "metrics", "learning", "health", "qa", "workers")
WRITES = ("proof", "command", "record", "search_demo")
SELF_IMPROVEMENT_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "health", "demo": "proof",
            "evolution_brief": "brief",
            "evolution_targets": "targets",
            "deep-eval": "deep_eval",
            "record_outcome": "record",
            "resolve_workers": "workers"}
_FIELDS = {"text", "args", "contains", "status", "department",
           "outcome_action", "detail", "success", "gate_passed",
           "promoted", "forced", "measurable", "threshold",
           "timeout_s", "workers", "full", "tenant_id",
           "owner_id", "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "contains", "status", "department",
        "outcome_action", "detail", "tenant_id", "owner_id",
        "actor_id", "root"}
_BOOL = ("success", "promoted", "forced", "measurable", "full")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_HELP = ("Self-improvement: Devon evolves from what she learns. "
         "'self improvement status' counts, 'self improvement "
         "brief' evolution targets, 'self improvement doctor' "
         "health, 'self improvement proof' standalone proof.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def self_improvement_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "self_improvement",
            "error_kind": kind, "error": message,
            "provenance": "self_improvement organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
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
    """Read-only metrics-snapshot census; creates/empties nothing."""
    probe: dict[str, Any] = {"state": "missing", "actions": 0,
                             "calls": 0, "corrupt_rows": 0}
    store = home / "self_improvement" / "department-metrics.json"
    if any(c.is_symlink() for c in (home, store.parent, store)):
        probe["state"] = "symlink"
        return probe
    if not store.is_file():
        return probe
    try:
        data = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        probe.update(state="corrupt", corrupt_rows=1)
        return probe
    actions = data.get("actions") if isinstance(data, dict) else None
    if not isinstance(actions, dict):
        probe.update(state="corrupt", corrupt_rows=1)
        return probe
    for row in actions.values():
        if not isinstance(row, dict):
            probe["corrupt_rows"] += 1
            continue
        bad = False
        for key in ("calls", "success", "failure", "other"):
            value = row.get(key, 0)
            if isinstance(value, bool) or \
                    not isinstance(value, int) or value < 0:
                bad = True
        for key in ("latency_ms_total", "latency_ms_max"):
            value = row.get(key, 0.0)
            if isinstance(value, bool) or \
                    not isinstance(value, (int, float)) or \
                    not math.isfinite(float(value)) or value < 0:
                bad = True
        if not isinstance(row.get("last_error", ""), str):
            bad = True
        if bad:
            probe["corrupt_rows"] += 1
        else:
            probe["actions"] += 1
            probe["calls"] += int(row.get("calls") or 0)
    probe["state"] = "corrupt" if probe["corrupt_rows"] else "ready"
    return probe


def _probe_error(probe: dict[str, Any]) -> dict[str, Any] | None:
    if probe["state"] == "symlink":
        return _err("refused",
                    "self_improvement metrics store must not "
                    "be a symlink")
    if probe["state"] == "corrupt":
        return _err("unavailable",
                    "self_improvement metrics store is damaged; "
                    "refusing to empty or persist over it "
                    "(store names the damage)")
    return None


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store", "home", "root", "detail",
                       "tenant_id", "owner_id", "api_key",
                       "secret", "token", "password",
                       "authorization"):
                continue
            out[key] = _sanitize(item, home)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str) and str(home) in value:
        return value.replace(str(home), "[home]")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def self_improvement_query(action: Any = "status", *,
                           context: Any = None,
                           **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in SELF_IMPROVEMENT_QUERY_ACTIONS:
        return _err("bad_input",
                    "unknown self_improvement action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _BOOL:
        if kw.get(key) is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    if kw.get("gate_passed") is not None and \
            not isinstance(kw["gate_passed"], bool):
        return _err("bad_input",
                    "gate_passed must be a boolean or null")
    for key in ("limit", "offset", "workers"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    numbers: dict[str, float | None] = {}
    for key in ("timeout_s", "threshold"):
        value = kw.pop(key, None)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or float(value) < 0):
            return _err("bad_input",
                        f"{key} must be a number at least 0")
        numbers[key] = None if value is None else float(value)
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    bools = {key: kw.pop(key, None) for key in _BOOL}
    gate_passed = kw.pop("gate_passed", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains")
    status_filter = s("status")
    department = s("department") or "self_improvement"
    outcome_action = s("outcome_action")
    detail = kw.pop("detail", None) or ""
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/self-improvement ", "self-improvement ",
                       "/self_improvement ", "self_improvement ",
                       "self improvement "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "pipeline": "pipeline", "brief": "brief",
                  "targets": "targets", "metrics": "metrics",
                  "health": "health", "doctor": "health",
                  "qa": "qa", "learning": "learning",
                  "workers": "workers", "store": "store",
                  "experiments": "experiments",
                  "proof": "proof", "demo": "proof"}
        if verb in simple and not rest:
            act = simple[verb]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input",
                        "not a self_improvement command")

    # Validate everything before any store/brief touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "record" and not outcome_action:
        return _err("bad_input", "record needs outcome_action")
    if act == "record" and bools["success"] is None:
        return _err("bad_input", "record needs success")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    problem = _probe_error(probe)
    if problem is not None and act not in ("store",):
        return problem
    if probe["state"] == "symlink":
        return _probe_error(probe)
    base = {"ok": True, "department": "self_improvement",
            "action": act, "provenance": "self_improvement organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in SELF_IMPROVEMENT_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": [
                    "python -m nomorals.self_improvement doctor",
                    "python -m nomorals.self_improvement health",
                    "self improvement brief"]}
    if act == "help":
        return {**base, "reply": _HELP}
    from .department import PIPELINE, SPECIALISTS
    if act == "specialists":
        items = [{"specialist": key, **spec}
                 for key, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "collect/curate/train/evaluate/promote pipeline, "
            "crash-resumable",
            "evolution brief: failure digest + department "
            "learning + deep-eval in parallel lanes",
            "honest verified/unverified promotion evidence; "
            "owner force recorded as force",
            "experiment registry, hyperparameter search, "
            "golden-case regression guard",
            "true-label learning: success, failure, pending "
            "and denied never conflated",
            "profile-aware lanes, owner-unlimited width",
            "standalone proof incl. full native pipeline")]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS),
                "surfaces": ["endpoint", "cli", "plain command"]}
    if act in ("status", "home"):
        return {**base, "stats": {
            "store_state": probe["state"],
            "store_actions": probe["actions"],
            "store_calls": probe["calls"],
            "specialists": len(SPECIALISTS),
            "pipeline_stages": len(PIPELINE),
            "lanes": "owner-set, 0 = unlimited",
            "profile": "capability identical across profiles; "
                       "lane width adapts",
            "verification": "catalog counts only; brief and "
                            "targets are a scoped POST"}}

    prior_nm_home = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as _d
        if act == "pipeline":
            items = [dict(stage) for stage in PIPELINE]
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in
                         str(i.get("department", "")).lower()]
            return {**base, **_page(items, limit, offset)}
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Metrics store: {probe['state']} "
                             f"({probe['actions']} action(s), "
                             f"{probe['calls']} call(s), "
                             f"{probe['corrupt_rows']} corrupt "
                             "row(s))."}
        if act == "brief":
            brief = _d.evolution_brief(
                limit=limit + offset, workers=workers,
                timeout_s=numbers["timeout_s"])
            targets = brief.pop("targets")
            sources = brief.pop("sources")
            brief["sources"] = {
                name: {"ok": bool(src.get("ok")),
                       "targets": len(src.get("targets") or [])}
                for name, src in sources.items()}
            return {**base, "brief": _sanitize(brief, home),
                    **_page(_sanitize(targets, home),
                            limit, offset),
                    "reply": f"Evolution brief: "
                             f"{brief['target_count']} target(s) "
                             f"on {brief['workers']} lane(s)."}
        if act == "targets":
            rows = _d.evolution_targets(limit + offset)
            if contains:
                needle = contains.lower()
                rows = [r for r in rows if needle in
                        json.dumps(r, default=str).lower()]
            return {**base, **_page(
                _sanitize(rows, home), limit, offset)}
        if act == "deep_eval":
            evidence = _d.deep_eval_evidence(
                None,
                measurable=(True if bools["measurable"] is None
                            else bools["measurable"]),
                threshold=numbers["threshold"])
            return {**base, "deep_eval": _sanitize(evidence, home),
                    "reply": "Deep-eval: UNVERIFIED without a "
                             "responder (never dressed as "
                             "verification, never blocking)."}
        if act == "verification":
            summary = _d.verification_summary(
                gate_passed=gate_passed, deep_eval=None,
                promoted=bool(bools["promoted"]),
                forced=bool(bools["forced"]))
            return {**base, "verification": summary,
                    "reply": f"Verification: {summary['status']}."}
        if act == "experiments":
            from .experiments import REGISTRY_SCHEMA, SUITE_SCHEMA
            items = [
                {"specialist": "experiments",
                 "schema": REGISTRY_SCHEMA,
                 "responsibility": "durable experiment/run "
                                   "lineage, champion/challenger"},
                {"specialist": "search",
                 "responsibility": "grid/random/refine/"
                                   "successive-halving, seeded"},
                {"specialist": "regression",
                 "schema": SUITE_SCHEMA,
                 "responsibility": "golden-case forgetting "
                                   "guard, canary promote/hold/"
                                   "rollback, owner force"}]
            return {**base, **_page(items, limit, offset)}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                _d.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                _d.learning_stats(), home)}
        if act == "health":
            health = _d.health()
            return {**base, "health": _sanitize(health, home),
                    "reply": f"Self-improvement health: "
                             f"{health['status']}."}
        if act == "qa":
            qa = _d.qa_self_check()
            return {**base, "qa": _sanitize(qa, home),
                    "reply": f"Self-improvement QA: "
                             f"{'ok' if qa['ok'] else 'FAILED'} "
                             f"({len(qa['checks'])} checks)."}
        if act == "workers":
            resolved = _d.resolve_workers(workers)
            return {**base, "workers": resolved,
                    "requested": workers,
                    "unlimited": bool(
                        workers is not None and workers <= 0),
                    "reply": f"Self-improvement lanes: "
                             f"{resolved} worker(s)."}
        if act == "record":
            recorded = _d.record_outcome(
                department, outcome_action, bool(bools["success"]),
                detail=detail)
            return {**base,
                    "recorded": _sanitize(recorded, home),
                    "detail_chars": len(detail),
                    "reply": f"Recorded {outcome_action} as "
                             f"{'success' if bools['success'] else 'failure'} "
                             "(true label)."}
        if act == "search_demo":
            from .experiments import (
                GoldenCase, ParameterSpace, RegressionSuite,
                run_search)
            space = ParameterSpace(
                {"lr": {"loguniform": [1e-4, 1e-1]},
                 "epochs": {"int": [1, 8]}})
            result = run_search(
                space,
                lambda params, budget: -abs(params["lr"] - 0.01)
                + params["epochs"] * 0.001,
                strategy="random", max_trials=8, seed=7)
            suite = RegressionSuite(
                [GoldenCase("golden", baseline=0.9)])
            return {**base,
                    "search": _sanitize(result.to_dict(), home),
                    "regression": _sanitize(
                        suite.evaluate({"golden": 0.91}).to_dict(),
                        home),
                    "reply": "Search demo: deterministic seeded "
                             "search + regression guard ran."}
        if act == "proof":
            proof = _d.self_proof(full=bool(bools["full"]))
            proof.pop("qa", None)
            return {**base, "proof": _sanitize(proof, home),
                    "reply": "Standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             f"({'full pipeline' if bools['full'] else 'light'}; "
                             "isolated temp home)."}
    except OSError:
        return _err("unavailable",
                    "self_improvement store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    "self_improvement organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior_nm_home is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior_nm_home
    return _err("bad_input",
                "unknown self_improvement action")


def format_self_improvement_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Self-improvement: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Self-improvement {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("department") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Self-improvement: store {stats['store_state']} "
                f"({stats['store_calls']} call(s)), "
                f"{stats['specialists']} specialists, "
                f"{stats['pipeline_stages']} pipeline stages")
    return f"Self-improvement {act}: ok"


__all__ = ["GET_READS", "READS",
           "SELF_IMPROVEMENT_QUERY_ACTIONS", "WRITES",
           "format_self_improvement_query",
           "self_improvement_is_write", "self_improvement_query"]
