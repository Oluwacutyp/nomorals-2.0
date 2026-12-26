"""Capability-ladder parity query: one validated composition.

Wave 269. Delegates to the capability_ladder organ: the 24
vertical missions with independent verifiers and held-out variants,
provider/deployment/live-proof gates, the append-only evolution
ledger and velocity verdict, daily schedule spec/install plan and
daily run. Catalog reads (status/home/actions/help/specialists/
capabilities) create nothing, run no mission and answer counts
only; mission/gate/ledger content, filters, supplied probe records
and every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id. The ``nm ladder`` CLI and
``python -m nomorals.capability_ladder`` delegate here for the
parity actions (legacy run/gates/live-proof/velocity/history/
daily-run/schedule-spec/schedule-install shapes preserved there).
No chat/brain tool surface exists for this organ, so none is
invented here.

Honest provenance: a local mission score is a local slice, never
live capability. The claim ceiling rises only on fresh live
provider+deployment+surface probe records validated by the
live-proof harness (records only: no traffic, no credentials are
read here); department scores ride with weight 0. Velocity
measures movement, never raises the ceiling, and unknown history
is ``insufficient_history``, not a pass. Seed 0, hour/minute 0,
stale_assumptions 0, a 0 adoption lag and department_score 0 are
honoured, never dropped as falsy; ``window_days`` must be
positive (0 is named, not unlimited). The evolution ledger lives
at ``<home>/state/capability_ladder/
capability_ladder_history.jsonl`` (an explicit in-home
``state_dir``/``path`` overrides); corrupt lines are named by
scoped ``store``/``history``/``velocity``, block every recording
write, and are never emptied, quarantined or overwritten by this
surface; a symlinked ledger/home/state dir is refused for the
actions that touch it. A blank NM_HOME never means the working
directory. Validation runs before any store/mission touch; no
absolute filesystem path, supplied tenant/owner id, filter text,
provider/model/environment/surface/account label or evidence
hash is echoed.

Controls audit (no moral/artificial limits): nothing gates which
missions run, the seed, the schedule hour or recording history;
those are owner choices. What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping,
symlink/traversal/corrupt-ledger refusal, strict types (a bare
string is never char-split into missions/records, ``"false"`` is
never truthy, bool is never an int, zero is named never dropped).
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "missions", "mission", "gates",
         "provider_gate", "live_proof", "claim_tiers",
         "verdicts", "velocity", "history", "store",
         "schedule_spec", "tech_radar", "health", "stats")
WRITES = ("run", "run_mission", "record", "daily_run",
          "schedule_install", "qa", "proof", "command",
          "dispatch")
CAPABILITY_LADDER_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"demo": "proof", "doctor": "health",
            "live-proof": "live_proof", "daily-run": "daily_run",
            "schedule-spec": "schedule_spec",
            "schedule-install": "schedule_install",
            "list": "missions", "catalog": "missions",
            "catalogue": "missions", "record_history": "record"}
_FIELDS = {"text", "args", "contains", "query", "name", "mission",
           "missions", "seed", "hour", "minute", "window_days",
           "stale_assumptions", "adoption_lags_days",
           "department_score", "provider_probe",
           "live_proof_records", "record_history", "full",
           "apply", "now", "root", "path", "state_dir",
           "target_dir", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "mission",
        "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
# Actions whose delegation reads/writes the evolution ledger or
# state dir. Catalog reads and pure mission/gate listings never
# touch it (gates smoke runs in a disposable temp dir).
_LEDGER_TOUCHING = {"velocity", "history", "store", "health",
                    "stats", "tech_radar", "schedule_spec",
                    "schedule_install", "record", "daily_run"}
_SPECIALISTS = (
    ("missions", "24 vertical end-to-end missions, seeded "
     "variants, producer strategies with failure->changed-"
     "strategy reruns"),
    ("verifiers", "independent acceptance verifiers; the "
     "producer never sees held-out acceptance data"),
    ("gates", "provider probe + deployment smoke gates capping "
     "every claim at what evidence supports"),
    ("live_proof", "provider+deployment+surface probe-record "
     "validation; records only, no traffic, no credentials"),
    ("evolution", "append-only hash-chained run-history ledger "
     "and velocity verdict; static is a named regression"),
    ("schedule", "daily job spec, dry-run installer plan and "
     "daily run with velocity alert; installs no real schedule"),
    ("daily", "canonical-scheduler daily tick wiring with "
     "failure-learning records on regression"),
    ("runner", "baseline -> failure record -> changed strategy "
     "-> same-variant and held-out reruns, claim validation"),
)
_HELP = ("Capability ladder: vertical mission proof, not score "
         "theatre — 24 unsupervised missions verified "
         "independently on held-out variants, honest live gates, "
         "evolution velocity over a hash-chained ledger. Local "
         "scores are local slices until fresh live provider+"
         "deployment+surface proof says otherwise. "
         "'python -m nomorals.capability_ladder status' counts, "
         "'nm ladder velocity' judges movement.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "path",
               "root", "state_dir", "target_dir", "ledger_path",
               "work_root", "alert_file", "source", "searched",
               "provider", "model", "environment", "version",
               "surface", "account_label", "evidence_sha256",
               "prev_sha256", "entry_sha256", "argv", "command",
               "working_directory", "tech_radar_json",
               "crontab_line", "systemd_units", "operator_steps"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def capability_ladder_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "capability_ladder",
            "error_kind": kind, "error": message,
            "provenance": "capability_ladder organ", **extra}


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


def _inside_home(home: Path, value: Any,
                 label: str) -> Path | dict[str, Any]:
    if not isinstance(value, (str, os.PathLike)):
        return _err("bad_input", f"{label} must be a path string")
    raw = str(value).strip()
    if not raw:
        return _err("bad_input", f"{label} must not be blank")
    if ".." in Path(raw).parts:
        return _err("refused", f"{label} must not traverse upward")
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = home / target
    try:
        target.resolve().relative_to(home.resolve())
    except ValueError:
        return _err("refused", f"{label} must stay inside the home")
    return target


def _state_target(home: Path, state_dir: Any,
                  path: Any) -> Path | dict[str, Any]:
    """Resolve (state_dir, ledger file) inside the home."""
    from .evolution import LEDGER_FILENAME
    if path is not None:
        ledger = _inside_home(home, path, "path")
        if isinstance(ledger, dict):
            return ledger
        return ledger.parent
    if state_dir is not None:
        target = _inside_home(home, state_dir, "state_dir")
        if isinstance(target, dict):
            return target
        if target.suffix == ".jsonl":
            return target.parent
        return target
    return home / "state" / "capability_ladder"


def _valid_entry(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    recorded = payload.get("recorded_at")
    if isinstance(recorded, bool) \
            or not isinstance(recorded, (int, float)) \
            or not math.isfinite(float(recorded)):
        return False
    scores = payload.get("mission_scores")
    if not isinstance(scores, dict):
        return False
    for value in scores.values():
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(float(value)):
            return False
    return True


def _store_probe(home: Path, state: Path) -> dict[str, Any]:
    """Read-only ledger census; creates/empties/quarantines nothing."""
    from .evolution import LEDGER_FILENAME
    ledger = state / LEDGER_FILENAME
    probe: dict[str, Any] = {
        "state": "missing", "ledger": False, "entries": None,
        "corrupt_lines": 0, "quarantined_files": 0}
    if any(c.is_symlink() for c in (home, state, ledger)):
        probe["state"] = "symlink"
        return probe
    try:
        probe["quarantined_files"] = len(list(
            state.glob(LEDGER_FILENAME + ".corrupt-*"))) \
            if state.is_dir() else 0
    except OSError:
        probe["quarantined_files"] = 0
    if not ledger.is_file():
        return probe
    probe["ledger"] = True
    entries = corrupt = 0
    try:
        lines = ledger.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        probe["state"] = "corrupt"
        probe["corrupt_lines"] = 1
        probe["entries"] = 0
        return probe
    for line in lines:
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            corrupt += 1
            continue
        if _valid_entry(payload):
            entries += 1
        else:
            corrupt += 1
    probe["entries"] = entries
    probe["corrupt_lines"] = corrupt
    probe["state"] = "corrupt" if corrupt else "ready"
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


def _mission_rows(contains: str) -> list[dict[str, Any]]:
    from .missions import STRATEGIES
    from .variants import HARDER_MISSIONS, MISSIONS
    rows = []
    for name in MISSIONS:
        strategies = STRATEGIES.get(name) or ()
        rows.append({
            "mission": name, "harder": name in HARDER_MISSIONS,
            "strategies": list(strategies),
            "acceptance": "independent verifier, held-out "
                          "seeded variant"})
    if contains:
        needle = contains.lower()
        rows = [r for r in rows if needle in r["mission"].lower()]
    return rows


def _run_summary(report: dict[str, Any], home: Path,
                 full: bool, limit: int,
                 offset: int) -> dict[str, Any]:
    items = [{
        "mission": m.get("mission"),
        "passed_heldout": m.get("passed_heldout"),
        "before_score": (m.get("before") or {}).get("score"),
        "after_heldout_score":
            (m.get("after_heldout_variant") or {}).get("score"),
        "learning_delta": m.get("learning_delta"),
        "generalization_gap": m.get("generalization_gap"),
        "unsupervised": m.get("unsupervised"),
    } for m in report.get("missions") or []]
    out: dict[str, Any] = {
        **_page(items, limit, offset),
        "baseline": _sanitize(report.get("baseline"), home),
        "totals": _sanitize(report.get("totals"), home),
        "gates": _sanitize(report.get("gates"), home),
        "owed_live_gates": _sanitize(
            report.get("owed_live_gates"), home),
        "substrate_context": _sanitize(
            report.get("substrate_context"), home),
        "claim_level": (report.get("baseline") or {}).get(
            "claim_level", "local_slice_only"),
    }
    if "evolution" in report:
        out["evolution"] = _sanitize(report["evolution"], home)
    if full:
        out["report"] = _sanitize(report, home)
    return out


def capability_ladder_query(action: Any = "status", *,
                            context: Any = None,
                            **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in CAPABILITY_LADDER_QUERY_ACTIONS:
        return _err("bad_input", "unknown capability_ladder action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("record_history", "full", "apply"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "seed", "hour", "minute",
                "stale_assumptions"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in ("window_days", "department_score", "now"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    missions_in = kw.pop("missions", None)
    if missions_in is not None:
        if isinstance(missions_in, (str, bytes)) \
                or not isinstance(missions_in, (list, tuple)):
            return _err("bad_input",
                        "missions must be a list of mission names "
                        "(a bare string is never char-split)")
        if any(not isinstance(m, str) or not m.strip()
               for m in missions_in):
            return _err("bad_input",
                        "missions must be non-empty strings")
        missions_in = [m.strip() for m in missions_in]
        if not missions_in:
            return _err("bad_input", "missions must not be empty")
    lags_in = kw.pop("adoption_lags_days", None)
    if lags_in is not None:
        if isinstance(lags_in, (str, bytes)) \
                or not isinstance(lags_in, (list, tuple)):
            return _err("bad_input",
                        "adoption_lags_days must be a list of "
                        "numbers (a bare string is never "
                        "char-split)")
        if any(isinstance(x, bool)
               or not isinstance(x, (int, float))
               or not math.isfinite(float(x)) or x < 0
               for x in lags_in):
            return _err("bad_input",
                        "adoption_lags_days must be numbers >= 0 "
                        "(0 = adopted same day, honoured)")
        lags_in = [float(x) for x in lags_in]
    probe_in = kw.pop("provider_probe", None)
    if probe_in is not None and not isinstance(probe_in, dict):
        return _err("bad_input", "provider_probe must be an object")
    records_in = kw.pop("live_proof_records", None)
    if records_in is not None and not isinstance(
            records_in, (dict, list)):
        return _err("bad_input",
                    "live_proof_records must be an object or a "
                    "list of records (a bare string is never "
                    "char-split)")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    seed = kw.pop("seed", None)
    seed = 17 if seed is None else seed
    hour = kw.pop("hour", None)
    minute = kw.pop("minute", None)
    if hour is not None and not 0 <= hour <= 23:
        return _err("bad_input", "hour must be 0-23 (0 honoured)")
    if minute is not None and not 0 <= minute <= 59:
        return _err("bad_input", "minute must be 0-59 (0 honoured)")
    window_days = kw.pop("window_days", None)
    if window_days is not None and window_days <= 0:
        return _err("bad_input",
                    "window_days must be positive "
                    "(0 is not unlimited here)")
    stale = kw.pop("stale_assumptions", None)
    if stale is not None and stale < 0:
        return _err("bad_input",
                    "stale_assumptions must be at least 0 "
                    "(0 honoured)")
    department_score = kw.pop("department_score", None)
    now = kw.pop("now", None)
    record_history = kw.pop("record_history", None)
    full = kw.pop("full", None)
    apply_flag = kw.pop("apply", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name = s("name") or s("mission")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)
    path = kw.pop("path", None)
    state_dir = kw.pop("state_dir", None)
    target_dir = kw.pop("target_dir", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/ladder ", "ladder ",
                       "/capability-ladder ", "capability-ladder ",
                       "/capability_ladder ", "capability_ladder "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n: n for n in CAPABILITY_LADDER_QUERY_ACTIONS
                  if n not in ("command", "dispatch")}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb in ("mission", "run_mission", "proof") and rest:
            act, name = verb, rest.split()[0]
        elif verb == "missions" and rest:
            act, contains = "missions", rest
        elif verb == "run" and rest:
            act = "run"
            missions_in = [m.strip() for m in
                           rest.replace(",", " ").split()
                           if m.strip()]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input",
                        "not a capability_ladder command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in CAPABILITY_LADDER_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a capability_ladder "
                        "action in text")
        act = inner

    # Validate everything before any store/mission touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if missions_in is not None:
        from .variants import MISSIONS
        bad = [m for m in missions_in if m not in MISSIONS]
        if bad:
            return _err("bad_input",
                        "unknown mission name(s) supplied")
    if act in ("mission", "run_mission") and not name:
        return _err("bad_input", f"{act} needs a mission name")
    if name and act in ("mission", "run_mission", "proof"):
        from .variants import MISSIONS
        if name not in MISSIONS:
            return _err("not_found", "no such mission")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    state = _state_target(home, state_dir, path)
    if isinstance(state, dict):
        return state
    target = None
    if target_dir is not None:
        target = _inside_home(home, target_dir, "target_dir")
        if isinstance(target, dict):
            return target
    probe = _store_probe(home, state)
    recording = act in ("record", "daily_run") or (
        act in ("run", "run_mission", "proof")
        and bool(record_history))
    if act in _LEDGER_TOUCHING or recording:
        if probe["state"] == "symlink":
            return _err("refused",
                        "capability_ladder ledger must not be "
                        "a symlink")
    if recording and probe["state"] == "corrupt":
        return _err("unavailable",
                    "capability_ladder ledger is damaged; "
                    "refusing to record over corruption or "
                    "empty/overwrite it (store names the damage)")
    base = {"ok": True, "department": "capability_ladder",
            "action": act, "provenance": "capability_ladder organ",
            "claim_ceiling_note": "local scores are local "
            "slices; live capability needs fresh live "
            "provider+deployment+surface proof"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in CAPABILITY_LADDER_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m "
                             "nomorals.capability_ladder status",
                             "python -m "
                             "nomorals.capability_ladder missions "
                             "--limit 5",
                             "nm ladder velocity",
                             "nm ladder run --seed 17"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        items = [{"specialist": n, "mandate": mandate}
                 for n, mandate in _SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "24 vertical missions end-to-end with independent "
            "verifiers and held-out seeded variants; failure "
            "must change strategy before learning is claimed",
            "honest claim ceiling: local_slice_only until fresh "
            "live provider+deployment+surface probe records "
            "verify; department scores carry weight 0",
            "evolution velocity over an append-only hash-chained "
            "ledger; static is a named static_regression, "
            "unknown history is insufficient_history",
            "daily schedule readiness: job spec, dry-run "
            "installer plan, daily run with velocity alert; "
            "no real schedule is installed from here",
            "tech-radar stale-assumption and adoption-lag "
            "inputs recorded as absent when absent, never "
            "invented",
            "time/cost/intervention accounting; unsupervised "
            "means zero human interventions",
            "corrupt ledger lines named and recording refused "
            "over them; history is never rewritten to move "
            "the number")]
        return {**base, **_page(items, limit, offset),
                "surfaces": ["endpoint", "cli", "nm ladder"]}
    if act in ("status", "home"):
        from .variants import HARDER_MISSIONS, MISSIONS
        return {**base, "stats": {
            "missions": len(MISSIONS),
            "harder_missions": len(HARDER_MISSIONS),
            "specialists": len(_SPECIALISTS),
            "store_state": probe["state"],
            "ledger_entries": probe["entries"],
            "ledger_corrupt_lines": probe["corrupt_lines"],
            "actions": len(CAPABILITY_LADDER_QUERY_ACTIONS),
            "claim_level": "local_slice_only without fresh "
                           "live proof records",
            "verification": "catalog counts only; no mission "
                            "run or ledger write on catalog "
                            "reads"}}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        if act == "missions":
            items = _mission_rows(contains)
            return {**base, **_page(items, limit, offset),
                    "reply": f"Capability ladder missions: "
                             f"{len(items)} mission(s)."}
        if act == "mission":
            row = next(r for r in _mission_rows("")
                       if r["mission"] == name)
            from .missions import STRATEGY_CHANGES
            return {**base, "mission_detail": {
                **row, "strategy_change":
                STRATEGY_CHANGES.get(name)},
                "reply": f"Mission {name}: independent "
                         "verifier, held-out variant."}
        if act == "claim_tiers":
            from .live_proof import CLAIM_TIERS, FRESH_SECONDS
            items = [{"claim_tier": tier,
                      "rank": rank}
                     for rank, tier in enumerate(CLAIM_TIERS)]
            return {**base, **_page(items, limit, offset),
                    "fresh_windows_s": dict(FRESH_SECONDS),
                    "reply": "Claim tiers: local_slice_only "
                             "until live proof verifies."}
        if act == "verdicts":
            from .evolution import VERDICTS
            items = [{"verdict": v} for v in VERDICTS]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Velocity verdicts: "
                             f"{len(items)} named outcome(s)."}
        if act == "provider_gate":
            from .core import provider_gate
            gate = provider_gate(probe_in, now=now)
            return {**base, "provider_gate":
                    _sanitize(gate, home),
                    "reply": f"Provider gate: {gate['status']} "
                             f"(ceiling "
                             f"{gate['claim_ceiling']})."}
        if act == "live_proof":
            from .live_proof import validate_live_proof
            proof = validate_live_proof(records_in, now=now)
            return {**base, "live_proof":
                    _sanitize(proof, home),
                    "claim_ceiling": proof["claim_ceiling"],
                    "reply": "Live proof ceiling: "
                             f"{proof['claim_ceiling']} "
                             "(missing: "
                             + (", ".join(proof["missing_kinds"])
                                or "none") + ")."}
        if act == "gates":
            from .core import (deployment_smoke_gate,
                               provider_gate)
            from .live_proof import validate_live_proof
            with tempfile.TemporaryDirectory(
                    prefix="ladder-gates-") as tmp:
                smoke = deployment_smoke_gate(Path(tmp))
            gates = {
                "provider": _sanitize(
                    provider_gate(probe_in, now=now), home),
                "deployment_smoke": _sanitize(smoke, home),
                "live_proof": _sanitize(
                    validate_live_proof(records_in, now=now),
                    home)}
            return {**base, "gates": gates,
                    "reply": "Gates: provider "
                             f"{gates['provider']['status']}, "
                             "smoke "
                             f"{gates['deployment_smoke']['status']}"
                             ", live ceiling "
                             f"{gates['live_proof']['claim_ceiling']}"
                             "."}
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Evolution ledger store: "
                             f"{probe['state']} "
                             f"({probe['corrupt_lines']} corrupt "
                             "line(s))."}
        if act == "history":
            from .evolution import load_history
            history = load_history(state)
            entries = history["entries"]
            items = [{
                "recorded_at": e.get("recorded_at"),
                "seed": e.get("seed"),
                "capability_score": e.get("capability_score"),
                "before_mean_score": e.get("before_mean_score"),
                "missions_total": e.get("missions_total"),
                "missions_passed_heldout":
                    e.get("missions_passed_heldout"),
                "claim_level": e.get("claim_level",
                                     "local_slice_only"),
                "stale_assumptions": e.get("stale_assumptions"),
                "adoption_lag_days_mean":
                    e.get("adoption_lag_days_mean"),
            } for e in reversed(entries)]
            return {**base, **_page(items, limit, offset),
                    "corrupt_lines": len(history["corrupt"]),
                    "reply": f"Recorded ladder runs: "
                             f"{len(items)} entr(ies), "
                             f"{len(history['corrupt'])} corrupt "
                             "line(s) named, never dropped."}
        if act in ("velocity", "health", "stats"):
            from .evolution import (DEFAULT_WINDOW_DAYS,
                                    velocity_report)
            velocity = velocity_report(
                state, now=now,
                window_days=(DEFAULT_WINDOW_DAYS
                             if window_days is None
                             else float(window_days)),
                stale_assumptions=stale,
                adoption_lags_days=lags_in)
            clean = _sanitize(velocity, home)
            if act == "velocity":
                return {**base, "velocity": clean,
                        "verdict": velocity["verdict"],
                        "reply": f"Evolution velocity: "
                                 f"{velocity['verdict']} "
                                 f"({velocity['entries']} "
                                 "recorded run(s); velocity "
                                 "never raises the claim "
                                 "ceiling)."}
            from .variants import MISSIONS
            stats = {
                "missions": len(MISSIONS),
                "ledger_entries": probe["entries"],
                "ledger_corrupt_lines": probe["corrupt_lines"],
                "store_state": probe["state"],
                "velocity_verdict": velocity["verdict"],
                "claim_level": velocity.get(
                    "claim_level", "local_slice_only"),
                "integrity_trustworthy":
                    (velocity.get("integrity") or {}).get(
                        "trustworthy")}
            if act == "stats":
                return {**base, "stats": stats,
                        "velocity": clean}
            return {**base, "health": {
                        "status": ("degraded"
                                   if probe["state"] == "corrupt"
                                   else "ok"),
                        **stats},
                    "reply": f"Capability ladder health: "
                             f"{stats['velocity_verdict']} "
                             f"velocity, ledger "
                             f"{probe['state']}."}
        if act == "schedule_spec":
            from .schedule import (DEFAULT_HOUR, DEFAULT_MINUTE,
                                   build_daily_job_spec)
            from .evolution import DEFAULT_WINDOW_DAYS
            spec = build_daily_job_spec(
                seed=seed,
                hour=DEFAULT_HOUR if hour is None else hour,
                minute=(DEFAULT_MINUTE if minute is None
                        else minute),
                state_dir=state,
                window_days=(DEFAULT_WINDOW_DAYS
                             if window_days is None
                             else float(window_days)))
            return {**base, "schedule_spec":
                    _sanitize(spec, home),
                    "reply": "Daily ladder job spec built; "
                             "nothing installed."}
        if act == "tech_radar":
            from .schedule import load_tech_radar_inputs
            inputs = load_tech_radar_inputs(state_dir=state,
                                            nm_home=home)
            return {**base, "tech_radar":
                    _sanitize(inputs, home),
                    "reply": "Tech-radar inputs: "
                             + ("present." if inputs.get("present")
                                else "absent, recorded as absent "
                                     "— never invented.")}
        if act in ("run", "run_mission", "record", "proof"):
            from .runner import run_ladder
            from .variants import MISSIONS
            chosen = missions_in
            if act == "run_mission":
                chosen = [name]
            elif act == "proof" and chosen is None:
                chosen = [name or MISSIONS[0]]
            report = run_ladder(
                seed=seed,
                missions=tuple(chosen) if chosen else MISSIONS,
                department_score=department_score,
                provider_probe=probe_in,
                live_proof_records=records_in,
                history_state_dir=(state if recording else None),
                stale_assumptions=stale,
                adoption_lags_days=lags_in,
                evolution_window_days=(
                    14.0 if window_days is None
                    else float(window_days)))
            summary = _run_summary(report, home, bool(full),
                                   limit, offset)
            baseline = report["baseline"]
            return {**base, **summary,
                    "recorded": bool(recording),
                    "reply": f"Ladder {act}: "
                             f"{baseline['missions_passed_heldout']}"
                             f"/{baseline['missions_total']} "
                             "missions passed held-out; claim "
                             f"{baseline['claim_level']} "
                             "(local slice unless live gates "
                             "verified)."}
        if act == "daily_run":
            from .evolution import DEFAULT_WINDOW_DAYS
            from .schedule import daily_run
            payload, code = daily_run(
                seed=seed, state_dir=state,
                window_days=(DEFAULT_WINDOW_DAYS
                             if window_days is None
                             else float(window_days)),
                missions=missions_in)
            clean = _sanitize(payload, home)
            return {**base, "daily_run": clean,
                    "exit_code": code, "alert": payload["alert"],
                    "reply": f"Daily ladder run: exit {code}, "
                             f"alert={payload['alert']}, claim "
                             f"{payload['claim_level']}."}
        if act == "schedule_install":
            from .evolution import DEFAULT_WINDOW_DAYS
            from .schedule import (DEFAULT_HOUR, DEFAULT_MINUTE,
                                   build_daily_job_spec,
                                   install_schedule)
            spec = build_daily_job_spec(
                seed=seed,
                hour=DEFAULT_HOUR if hour is None else hour,
                minute=(DEFAULT_MINUTE if minute is None
                        else minute),
                state_dir=state,
                window_days=(DEFAULT_WINDOW_DAYS
                             if window_days is None
                             else float(window_days)))
            dest = target or (state / "schedule_units")
            if dest.is_symlink():
                return _err("refused",
                            "schedule target must not be a "
                            "symlink")
            plan = install_schedule(
                spec, target_dir=dest,
                apply=bool(apply_flag))
            clean = _sanitize(plan, home)
            clean["written"] = [Path(p).name
                                for p in plan.get("written") or []]
            return {**base, "schedule_install": clean,
                    "reply": "Schedule installer: "
                             + ("unit files written inside the "
                                "home; no real schedule "
                                "installed."
                                if apply_flag else
                                "dry-run plan only; nothing "
                                "written, nothing installed.")}
        if act == "qa":
            from .core import validate_claims
            from .live_proof import validate_live_proof
            checks = []
            try:
                validate_claims({
                    "baseline": {"claim_level":
                                 "local_slice_only"},
                    "gates": {"provider": {"status":
                                           "unverified"},
                              "live_proof":
                              validate_live_proof(None)},
                    "substrate_context":
                    {"weight_in_capability": 0},
                    "missions": [], "totals": {}})
                checks.append({"check": "honest_local_claim",
                               "ok": True})
            except Exception:  # noqa: BLE001
                checks.append({"check": "honest_local_claim",
                               "ok": False})
            try:
                validate_claims({
                    "baseline": {"claim_level":
                                 "live_capability"},
                    "gates": {"provider": {"status":
                                           "unverified"}},
                    "missions": [], "totals": {}})
                checks.append({"check": "overclaim_refused",
                               "ok": False})
            except Exception:  # noqa: BLE001
                checks.append({"check": "overclaim_refused",
                               "ok": True})
            ceiling = validate_live_proof(
                None)["claim_ceiling"]
            checks.append({
                "check": "empty_live_proof_caps_local",
                "ok": ceiling == "local_slice_only"})
            checks.append({
                "check": "ledger_not_corrupt",
                "ok": probe["state"] != "corrupt"})
            qa_ok = all(c["ok"] for c in checks)
            return {**base, **_page(checks, limit, offset),
                    "qa_ok": qa_ok,
                    "reply": f"Capability ladder QA: "
                             f"{'ok' if qa_ok else 'FAILED'} "
                             f"({sum(c['ok'] for c in checks)}/"
                             f"{len(checks)} checks; no live "
                             "claim minted)."}
    except OSError:
        return _err("unavailable",
                    "capability_ladder ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"capability_ladder organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown capability_ladder action")


def format_capability_ladder_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Capability ladder: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Capability ladder {act}: "
                 f"{out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("mission")
                         or item.get("specialist")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("verdict")
                         or item.get("claim_tier")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Capability ladder: {stats['missions']} "
                f"missions, {stats['specialists']} specialists, "
                f"ledger store {stats['store_state']}")
    return f"Capability ladder {act}: ok"


__all__ = ["CAPABILITY_LADDER_QUERY_ACTIONS", "GET_READS",
           "READS", "WRITES", "capability_ladder_is_write",
           "capability_ladder_query",
           "format_capability_ladder_query"]
