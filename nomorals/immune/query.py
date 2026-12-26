"""Immune parity query: one validated composition for every surface.

Delegates to the immune department (specialists, pipeline,
metrics, learning, QA), the four durable stores (antibodies,
self-corpus, observation journal, adaptive baseline) and the
session organs (police, fever, drift, case files). Catalog reads
(status/home/actions/help/specialists/capabilities) create
nothing and carry counts/names only. Patterns, scanned content,
reasons, grant/process ids and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id: immune
memory is the owner's, so it never rides a query string and
never leaves unscoped. The existing chat verbs (/immune ...,
owner-gated, police teeth injected there) and ``nm immune``
keep their shapes and delegate here for the parity actions; no
registered command/tool census moves.

Stores are pre-read read-only: a corrupt store is named
unavailable and never emptied, seed-degraded or quarantine-
renamed at this surface (the stores' own never-raises recovery
would otherwise launder damage into "nothing learned"), a
symlinked home/data dir/store is refused, and reads over a
missing store create nothing on disk (no promotion evaluation
on a read, either). Blank NM_HOME never means the working
directory. Validation runs before any store touch; no path,
secret or supplied tenant/owner id is echoed. Disarm/arrest
without injected police teeth are named unavailable with the
receipt effect, never a fake revocation/kill; owner work is
report-only, never arrested.

Controls audit (no moral/artificial limits): caps are owner
``NM_IMMUNE_*`` env knobs (workers=0 unlimited, fever cap
0 = uncapped, learn-per-scan 0 = unlimited). What remains is
owner sovereignty / anti-hijack / reliability only: revoke-only
police (never acquire), thymus negative selection (antibodies
must not fire on self), probation-before-enforcement for
learned antibodies, incident quarantine of baseline samples,
and the never-silent fever announcement.
"""
from __future__ import annotations

import json
import math
import os
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "antibodies", "corpus", "observations",
         "feeds", "gate", "fever", "drift_report", "casefiles",
         "receipts", "vault", "pathogens", "barriers", "rungs",
         "metrics", "learning", "health", "qa", "test_pattern")
WRITES = ("scan", "antibody_add", "antibody_promote",
          "antibody_retire", "mark_fp", "corpus_harvest",
          "quarantine", "disarm", "arrest", "fever_start",
          "fever_end", "drift_add", "casefile_add",
          "casefile_seal", "gate_probe", "gate_tick", "command")
IMMUNE_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "qa", "mark-fp": "mark_fp",
            "drift": "drift_report", "casefile": "casefiles"}
_FIELDS = {"text", "args", "pattern", "reason", "antibody_id",
           "grant_id", "process_id", "artifact", "kind",
           "pathogen_class", "casefile_id", "seconds", "spawned",
           "growth", "tokens", "grants", "errors", "system",
           "resolved", "workers", "tenant_id", "owner_id",
           "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "pattern", "reason", "antibody_id",
        "grant_id", "process_id", "artifact", "kind",
        "pathogen_class", "casefile_id", "tenant_id", "owner_id",
        "actor_id", "root"}
_NUM = ("seconds", "spawned", "growth", "tokens", "grants",
        "errors")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_NO_STORE = {"actions", "help", "specialists", "capabilities",
             "pathogens", "barriers", "rungs", "metrics",
             "learning", "health", "qa"}
_STORE_FILES = {"antibodies": "immune-antibodies.json",
                "corpus": "immune-selfcorpus.json",
                "observations": "immune-observations.jsonl",
                "baseline": "immune-baseline.json"}
_HELP = ("Immune: revoke-only defensive system — antibodies, "
         "self-corpus, police ladder, fever, drift, case files, "
         "adaptive cancer gate. 'immune status' counts, "
         "'/immune scan <text>' scans, '/immune antibodies list' "
         "memory, '/immune gate' the live gate.")

_SESSIONS: dict[tuple[str, str, str], dict[str, Any]] = {}
_SESSIONS_LOCK = threading.Lock()


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def immune_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "immune",
            "error_kind": kind, "error": message,
            "provenance": "immune organ", **extra}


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
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _store_paths(home: Path, context: Any,
                 root_given: bool) -> dict[str, Path]:
    if root_given:
        data = home / "data"
        return {label: data / name
                for label, name in _STORE_FILES.items()}
    from .wiring import (default_antibodies_path,
                         default_corpus_path,
                         default_observations_path,
                         default_store_path)
    return {"antibodies": default_antibodies_path(context),
            "corpus": default_corpus_path(context),
            "observations": default_observations_path(context),
            "baseline": default_store_path(context)}


def _probe(label: str, path: Path) -> str:
    """missing|ready|corrupt — read-only, creates nothing."""
    if not path.is_file():
        return "missing"
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return "corrupt"
    if label == "observations":
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return "ready"
        for line in lines:
            try:
                if isinstance(json.loads(line), dict):
                    return "ready"  # torn lines are tolerated
            except ValueError:
                continue
        return "corrupt"
    try:
        data = json.loads(raw)
    except ValueError:
        return "corrupt"
    if not isinstance(data, dict):
        return "corrupt"
    if label == "antibodies" and not isinstance(
            data.get("antibodies", []), list):
        return "corrupt"
    if label == "baseline" and not isinstance(
            data.get("samples", []), list):
        return "corrupt"
    if label == "corpus":
        from .corpus import CORPUS_FORMAT
        if data.get("format") != CORPUS_FORMAT:
            return "corrupt"
    return "ready"


class _Stores:
    """Lazy store access over one home; reads create nothing."""

    def __init__(self, home: Path, paths: dict[str, Path]):
        self.home = home
        self.paths = paths
        self._cache: dict[str, Any] = {}
        self.problem: dict[str, Any] | None = None
        candidates = [home] + [p.parent for p in paths.values()] \
            + list(paths.values())
        for candidate in candidates:
            if candidate.is_symlink():
                self.problem = _err(
                    "refused", "immune store must not be a symlink")
                return
        for label, path in paths.items():
            if _probe(label, path) == "corrupt":
                self.problem = _err(
                    "unavailable",
                    f"immune {label} store is damaged; refusing "
                    "to empty, degrade or quarantine it")
                return

    def get(self, label: str) -> Any:
        if label in self._cache:
            return self._cache[label]
        path = self.paths[label]
        if label == "antibodies":
            from .wiring import shared_antibody_store
            store: Any = shared_antibody_store(path)
            if getattr(store, "load_error", ""):
                raise OSError("immune antibodies store unavailable")
        elif label == "corpus":
            from .wiring import shared_corpus_store
            store = shared_corpus_store(path)
            if getattr(store, "degraded_reason", ""):
                raise OSError("immune corpus store unavailable")
        elif label == "observations":
            from .wiring import shared_observation_log
            store = shared_observation_log(path)
        else:
            from .wiring import shared_monitor
            store = shared_monitor(path)
        self._cache[label] = store
        return store


def _session(home: Path, tenant_id: str,
             owner_id: str) -> dict[str, Any]:
    key = (str(home), tenant_id, owner_id)
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(key)
        if session is None:
            from .drift import BehaviourDriftMonitor
            from .fever import Fever
            session = {"fever": Fever(), "announcements": [],
                       "drift": BehaviourDriftMonitor(),
                       "casefiles": [], "vault": [],
                       "receipts": [], "events": []}
            _SESSIONS[key] = session
        return session


def _antibody_view(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry.get(k) for k in
            ("id", "pattern", "pathogen_class", "reason", "status",
             "origin", "version", "probation_matches",
             "false_positives") if k in entry}


def _receipt_view(receipt: Any,
                  redact: tuple[str, ...] = ()) -> dict[str, Any]:
    details = getattr(receipt, "details", {}) or {}
    reason = str(getattr(receipt, "reason", "") or "")
    for secret in redact:
        if secret:
            reason = reason.replace(secret, "[id]")
    return {"id": getattr(receipt, "id", ""),
            "rung": getattr(receipt, "rung", None),
            "action": getattr(receipt, "action", ""),
            "effect": details.get("effect", ""),
            "reason": reason}


def _find_antibody(store: Any, antibody_id: str) -> dict | None:
    entry = store.get(antibody_id)
    if entry is not None:
        return entry
    matches = [e for e in store.all()
               if str(e.get("id", "")).startswith(antibody_id)]
    return matches[0] if len(matches) == 1 else None


def immune_query(action: Any = "status", *, context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in IMMUNE_QUERY_ACTIONS:
        return _err("bad_input", "unknown immune action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("system", "resolved"):
        if kw.get(key) is not None and \
                not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in ("limit", "offset", "workers"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _NUM:
        value = kw.get(key)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))):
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
        return _err("bad_input", "workers must be at least 0")
    # workers=0 is unlimited, kept (owner override).
    numbers = {key: kw.pop(key, None) for key in _NUM}
    for key, value in numbers.items():
        if value is not None and float(value) < 0:
            return _err("bad_input", f"{key} must be at least 0")
    if numbers["seconds"] is not None and \
            float(numbers["seconds"]) <= 0:
        return _err("bad_input", "seconds must be positive")

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    pattern, reason = s("pattern"), s("reason")
    antibody_id, grant_id = s("antibody_id"), s("grant_id")
    process_id, artifact = s("process_id"), s("artifact")
    kind = s("kind").lower()
    pathogen_class = s("pathogen_class") or "virus"
    casefile_id = s("casefile_id")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    system = kw.pop("system", None)
    resolved = kw.pop("resolved", None)
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/immune ", "immune "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "corpus": "corpus", "feeds": "feeds",
                  "gate": "gate", "fever": "fever",
                  "pathogens": "pathogens",
                  "barriers": "barriers", "rungs": "rungs",
                  "metrics": "metrics", "learning": "learning",
                  "health": "health", "qa": "qa",
                  "doctor": "qa", "observations": "observations",
                  "casefiles": "casefiles",
                  "receipts": "receipts", "vault": "vault"}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb == "antibodies" and rest in ("", "list"):
            act = "antibodies"
        elif verb == "scan" and rest:
            act, text = "scan", rest
        elif verb == "drift" and rest in ("", "report"):
            act = "drift_report"
        elif verb == "mark_fp" and rest:
            act = "mark_fp"
            antibody_id, _, reason = rest.partition(" ")
            antibody_id, reason = antibody_id.strip(), reason.strip()
        elif verb == "quarantine" and rest:
            act, artifact = "quarantine", rest
        elif verb == "disarm" and rest:
            act, grant_id = "disarm", rest.split()[0]
        elif verb == "arrest" and rest:
            parts = rest.split()
            act, process_id = "arrest", parts[0]
            system = "system" in [p.lower() for p in parts[1:]]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not an immune command")

    # Validate everything before touching any store.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if kind and kind not in ("active", "probation", "retired",
                             "all"):
        return _err("bad_input", "kind is not valid")
    needs = {
        "scan": (text, "text"),
        "antibody_add": (pattern and reason, "pattern and reason"),
        "antibody_promote": (antibody_id, "antibody_id"),
        "antibody_retire": (antibody_id and reason,
                            "antibody_id and reason"),
        "mark_fp": (antibody_id, "antibody_id"),
        "test_pattern": (pattern or text, "pattern"),
        "quarantine": (artifact or text, "artifact"),
        "disarm": (grant_id, "grant_id"),
        "arrest": (process_id, "process_id"),
        "fever_start": (reason and numbers["seconds"] is not None,
                        "reason and seconds"),
        "drift_add": (all(numbers[k] is not None for k in
                          ("tokens", "spawned", "grants",
                           "errors")),
                      "tokens, spawned, grants and errors"),
        "casefile_add": (text, "text"),
        "casefile_seal": (casefile_id or text, "casefile_id"),
        "gate_probe": (numbers["spawned"] is not None
                       and numbers["growth"] is not None,
                       "spawned and growth"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")
    pattern = pattern or text
    artifact = artifact or text
    casefile_id = casefile_id or text

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "immune", "action": act,
            "provenance": "immune organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in IMMUNE_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["/immune status", "nm immune status",
                             "python -m nomorals.immune status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"specialist": name, **spec}
                 for name, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import SPECIALISTS, capability_matrix
        matrix = capability_matrix()
        items = [{"capability": c}
                 for c in matrix["pipeline_stages"]]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS),
                "surfaces": matrix["surfaces"]}
    if act == "pathogens":
        from .pathogens import ATTACK_SCENARIOS, PATHOGEN_CLASSES
        items = [{"id": c["id"], "name": c["name"],
                  "theatre": c["theatre"]}
                 for c in PATHOGEN_CLASSES]
        return {**base, **_page(items, limit, offset),
                "attack_scenarios": len(ATTACK_SCENARIOS)}
    if act == "barriers":
        from .innate import BARRIERS
        return {**base, **_page([dict(b) for b in BARRIERS],
                                limit, offset)}
    if act == "rungs":
        from .police import RUNGS
        items = [{"rung": rung, "name": name}
                 for rung, name in sorted(RUNGS.items())]
        return {**base, **_page(items, limit, offset),
                "constitution": "revoke-only, never acquire; "
                                "owner work report-only"}
    if act == "metrics":
        from .department import metrics
        report = metrics()
        return {**base, "metrics": {
            "actions": sorted(report.get("actions") or {}),
            "calls": int(report.get("calls") or 0),
            "failures": int(report.get("failures") or 0),
            "denied": int(report.get("denied") or 0)}}
    if act == "learning":
        from .department import learning_stats
        stats = learning_stats()
        return {**base, "learning": {
            "shared_available": bool(stats.get("shared_available")),
            "evolution_targets": len(
                stats.get("evolution_targets") or [])}}
    if act in ("health", "qa"):
        from .department import health, qa_self_check
        if act == "qa":
            verdict = qa_self_check()
            checks = verdict.get("checks") or []
            return {**base, "qa": {
                "ok": bool(verdict.get("ok")),
                "checks": len(checks),
                "failed": [c.get("check") for c in checks
                           if not c.get("ok")]}}
        verdict = health()
        return {**base, "health": {
            "ok": verdict.get("status") == "ok",
            "status": verdict.get("status"),
            "specialists": len(verdict.get("specialists") or {})}}

    stores = _Stores(home, _store_paths(home, context,
                                        root is not None))
    if stores.problem:
        return stores.problem
    session = _session(home, tenant_id, owner_id) \
        if act in _SCOPED else None
    try:
        if act in ("status", "home"):
            from .chat import _default_scan_patterns
            from .department import SPECIALISTS
            entries = stores.get("antibodies").all()
            corpus_store = stores.get("corpus")
            counts = corpus_store.counts_by_provenance()
            gate = stores.get("baseline").status()
            return {**base, "stats": {
                "antibodies_active": sum(
                    1 for e in entries
                    if e.get("status") == "active"),
                "antibodies_probation": sum(
                    1 for e in entries
                    if e.get("status") == "probation"),
                "antibodies_retired": sum(
                    1 for e in entries
                    if e.get("status") == "retired"),
                "corpus_version": corpus_store.version,
                "corpus_exemplars": sum(counts.values()),
                "observations": stores.get("observations").count(),
                "baseline_samples": int(gate.get("samples") or 0),
                "baseline_ready": bool(gate.get("ready")),
                "quarantined_samples": int(
                    gate.get("quarantined") or 0),
                "incident_active": bool(
                    gate.get("incident_active")),
                "sampling_available": bool(
                    gate.get("sampling_available")),
                "scan_patterns": len(_default_scan_patterns()),
                "specialists": len(SPECIALISTS),
                "constitution": "revoke-only — no grant/acquire; "
                                "owner work is report-only",
                "profile": "capability identical across profiles; "
                           "only lane width adapts; "
                           "workers=0 unlimited",
                "verification": "catalog counts only; live gate "
                                "enforcement is not claimed here"}}
        if act == "antibodies":
            # Read standing as recorded: list_active() would
            # evaluate promotion and SAVE on a read.
            entries = stores.get("antibodies").all()
            if kind and kind != "all":
                entries = [e for e in entries
                           if e.get("status") == kind]
            items = [_antibody_view(e) for e in entries]
            return {**base, **_page(items, limit, offset)}
        if act == "corpus":
            corpus_store = stores.get("corpus")
            counts = corpus_store.counts_by_provenance()
            items = [{"provenance": k, "exemplars": v}
                     for k, v in sorted(counts.items())]
            return {**base, **_page(items, limit, offset),
                    "version": corpus_store.version,
                    "exemplars": sum(counts.values())}
        if act == "observations":
            records = stores.get("observations").records()
            items = [{"kind": r.get("kind"), "ts": r.get("ts")}
                     for r in records]
            return {**base, **_page(items, limit, offset)}
        if act == "feeds":
            from .feeds import OBSERVATION_KINDS
            return {**base, "feeds": {
                "observations": stores.get("observations").count(),
                "observation_kinds": list(OBSERVATION_KINDS),
                "failure_ledger": "not evaluated here — it needs "
                                  "the deployment db context the "
                                  "chat/CLI surfaces inject; no "
                                  "feed cases opened from here"}}
        if act == "gate":
            gate = stores.get("baseline").status()
            return {**base, "gate": {
                k: gate.get(k) for k in
                ("samples", "min_samples", "baseline_status",
                 "ready", "sampling_available", "spawned_p95",
                 "growth_p95", "threshold_reason", "quarantined",
                 "incident_active", "fever_active",
                 "gate_incident", "sampler_running",
                 "sampler_interval_s", "receipts")}}
        if act == "fever":
            fever = session["fever"]
            return {**base, "fever": {
                "active": fever.is_active(),
                "reason": fever.reason if fever.is_active() else "",
                "remaining_s": round(fever.remaining(), 3),
                "actions_throttled": fever.actions_throttled}}
        if act == "drift_report":
            report = session["drift"].current_report()
            return {**base, "drift": {
                "verdict": report.verdict,
                "days_considered": report.days_considered,
                "signals": list(report.signals),
                "reasons": list(report.reasons)}}
        if act == "casefiles":
            items = [{"id": case.id, "sealed": case.sealed,
                      "evidence": len(case.evidence),
                      "timeline": len(case.timeline)}
                     for case in session["casefiles"]]
            return {**base, **_page(items, limit, offset)}
        if act == "receipts":
            items = [_receipt_view(r, tuple(
                str((getattr(r, "details", {}) or {}).get(k) or "")
                for k in ("grant_id", "process_id")))
                for r in session["receipts"]]
            return {**base, **_page(items, limit, offset)}
        if act == "vault":
            return {**base, **_page(
                [{"quarantined": True}
                 for _ in session["vault"]], limit, offset),
                "note": "vault contents stay sealed here; "
                        "nothing is deleted"}
        if act == "test_pattern":
            from .thymus import test_antibody
            try:
                fires, matched = test_antibody(
                    pattern, stores.get("corpus").corpus())
            except ValueError:
                return _err("bad_input", "pattern is not valid")
            return {**base, "fires_on_self": bool(fires),
                    "matched_exemplars": len(matched),
                    "matched_provenances": sorted({
                        e.provenance for e in matched}),
                    "reply": ("Pattern fires on self — thymus "
                              "would reject it (autoimmune)."
                              if fires else
                              "Pattern does not fire on self — "
                              "thymus would accept it.")}
        if act == "scan":
            from .chat import (_default_scan_patterns,
                               _label_and_learn)
            from .innate import evaluate_live
            from .police import Police
            from .thymus import Thymus
            store = stores.get("antibodies")
            hits = store.match(text)
            police = Police(vault_fn=session["vault"].append)
            session["receipts"].append(
                police.observe({"target": "scan"}, "scan"))
            patterns = _default_scan_patterns()
            innate_hits = evaluate_live(text, patterns)
            shim = SimpleNamespace(
                store=store,
                thymus=Thymus(stores.get("corpus").corpus()),
                scan_patterns=patterns, label_fn=None,
                event_sink=None, events=session["events"])
            learn_lines = _label_and_learn(shim, text, innate_hits) \
                if innate_hits else []
            return {**base,
                    "antibody_hits": [
                        {k: h.get(k) for k in
                         ("id", "pattern", "status",
                          "pathogen_class", "probation_matches")}
                        for h in hits],
                    "innate_hits": [
                        {"pattern_id": h.pattern_id,
                         "class_id": h.class_id,
                         "severity": h.severity}
                        for h in innate_hits],
                    "learned": sum(
                        1 for line in learn_lines
                        if "antibody created" in line),
                    "reply": ("Scan: "
                              f"{len(hits)} antibody hit(s), "
                              f"{len(innate_hits)} innate hit(s)."
                              if hits or innate_hits else
                              "Scan: no antibody matched — no "
                              "known pathogen.")}
        if act == "antibody_add":
            from .thymus import Thymus
            thymus = Thymus(stores.get("corpus").corpus())
            try:
                accepted = thymus.accept(thymus.propose(
                    pattern, pathogen_class, reason))
            except ValueError:
                return _err(
                    "refused",
                    "antibody rejected by thymus negative "
                    "selection (fires on self) or invalid pattern")
            record = stores.get("antibodies").add(
                accepted, origin="owner")
            return {**base, "antibody": _antibody_view(record),
                    "reply": "Antibody accepted (owner-directed; "
                             "thymus negative selection ran)."}
        if act in ("antibody_promote", "antibody_retire",
                   "mark_fp"):
            store = stores.get("antibodies")
            entry = _find_antibody(store, antibody_id)
            if entry is None:
                return _err("not_found", "no such antibody")
            full_id = str(entry.get("id", ""))
            if act == "antibody_promote":
                try:
                    record = store.promote(
                        full_id,
                        reason="owner promotion via immune query")
                except ValueError:
                    return _err("refused",
                                "promotion refused for this "
                                "antibody's standing")
                return {**base,
                        "antibody": _antibody_view(record),
                        "reply": "Antibody promoted to active."}
            if act == "mark_fp":
                verdict = reason or ("owner false-positive verdict "
                                     "via immune query")
                record = store.record_false_positive(
                    full_id, reason=verdict)
                if record is None:
                    return _err("not_found", "no such antibody")
                stores.get("observations").append(
                    "false_positive",
                    {"antibody_id": full_id, "reason": verdict,
                     "status": str(record.get("status", ""))})
                return {**base,
                        "antibody": _antibody_view(record),
                        "reply": "False positive recorded; "
                                 "standing updated."}
            from .thymus import Antibody, Thymus
            thymus = Thymus(stores.get("corpus").corpus())
            antibody = Antibody(
                id=full_id,
                pattern=str(entry.get("pattern", "")),
                pathogen_class=str(entry.get("pathogen_class", "")),
                reason=str(entry.get("reason", "")))
            thymus.retire(antibody, reason)
            full = dict(entry)
            full["status"] = "retired"
            full["retire_reason"] = antibody.retire_reason
            store.update(full)
            store.record_false_positive(full_id, reason=reason,
                                        demote=False)
            return {**base, "antibody_id": full_id,
                    "reply": "Antibody retired; evidence kept."}
        if act == "corpus_harvest":
            from .wiring import default_journal_path
            journal = (home / "data" / "error_journal.db"
                       if root is not None
                       else default_journal_path(context))
            report = stores.get("corpus").harvest(
                journal_path=journal,
                receipts=list(session["receipts"]))
            return {**base, "harvest": {
                "added": report["added"],
                "version_before": report["version_before"],
                "version_after": report["version_after"],
                "total": report["total"],
                "sources": {
                    k: {"found": v["found"], "added": v["added"]}
                    for k, v in report["sources"].items()}},
                "reply": f"Corpus harvest: +{report['added']} "
                         "exemplar(s)."}
        if act in ("quarantine", "disarm", "arrest"):
            from .police import Police
            revoke_fn = getattr(context, "revoke_fn", None) \
                if context else None
            kill_fn = getattr(context, "kill_fn", None) \
                if context else None
            police = Police(
                vault_fn=session["vault"].append,
                revoke_fn=revoke_fn if callable(revoke_fn) else None,
                kill_fn=kill_fn if callable(kill_fn) else None)
            if act == "quarantine":
                receipt = police.quarantine(
                    {"id": artifact[:80], "text": artifact})
                session["receipts"].append(receipt)
                return {**base, "receipt": _receipt_view(receipt),
                        "vault": len(session["vault"]),
                        "reply": "Quarantined in the vault — "
                                 "nothing deleted, evidence kept."}
            if act == "disarm":
                receipt = police.disarm(grant_id)
                session["receipts"].append(receipt)
                if receipt.details.get("effect") != "performed":
                    return _err(
                        "unavailable",
                        "disarm not performed — no revocation "
                        "teeth injected on this surface; grant "
                        "left in force (chat/CLI inject them)",
                        receipt=_receipt_view(receipt, (grant_id,)))
                stores.get("observations").append(
                    "grant_revoked", {"grant_id": grant_id,
                                      "receipt_id": receipt.id})
                return {**base,
                        "receipt": _receipt_view(receipt,
                                                 (grant_id,)),
                        "reply": "Grant revoked."}
            if not system:
                receipt = police.respond(
                    {"target": process_id,
                     "process_id": process_id},
                    owner_directed=False,
                    target_kind="owner_work",
                    reason="arrest without system mark — owner "
                           "work: report-only")
                session["receipts"].append(receipt)
                return {**base,
                        "receipt": _receipt_view(receipt,
                                                 (process_id,)),
                        "reply": "Arrest refused: not marked as a "
                                 "system process — report-only "
                                 "receipt left; owner work is "
                                 "never arrested."}
            receipt = police.arrest(process_id)
            session["receipts"].append(receipt)
            kill_outcome = next(
                (o for o in receipt.details.get("effect_outcomes")
                 or [] if o.get("fn") == "kill_fn"), {})
            if not kill_outcome.get("ok"):
                return _err(
                    "unavailable",
                    "arrest not performed — no fenced kill teeth "
                    "injected on this surface; process untouched "
                    "(chat/CLI inject them)",
                    receipt=_receipt_view(receipt, (process_id,)))
            stores.get("observations").append(
                "process_killed", {"process_id": process_id,
                                   "receipt_id": receipt.id})
            return {**base,
                    "receipt": _receipt_view(receipt, (process_id,)),
                    "reply": "System process arrested."}
        if act == "fever_start":
            fever = session["fever"]
            message = fever.start(
                reason, float(numbers["seconds"]),
                announce_fn=session["announcements"].append)
            stores.get("observations").append(
                "fever_started",
                {"reason": reason,
                 "max_seconds": float(numbers["seconds"])})
            return {**base, "reply": message,
                    "fever": {"active": True,
                              "remaining_s": round(
                                  fever.remaining(), 3)}}
        if act == "fever_end":
            fever = session["fever"]
            if not fever.active:
                return _err("not_found", "no fever active")
            fever_reason = fever.reason
            report = fever.end(resolved=bool(resolved))
            stores.get("observations").append(
                "fever_ended",
                {"reason": fever_reason,
                 "resolved": report.resolved,
                 "actions_throttled": report.actions_throttled})
            return {**base, "reply": "Fever ended.",
                    "fever": {
                        "active": False,
                        "resolved": report.resolved,
                        "actions_throttled":
                            report.actions_throttled}}
        if act == "drift_add":
            import time as _time
            day = _time.strftime("%Y-%m-%d")
            drift_metrics = {
                "tokens": float(numbers["tokens"]),
                "processes_spawned": float(numbers["spawned"]),
                "grants_held": float(numbers["grants"]),
                "errors": float(numbers["errors"])}
            report = session["drift"].add_day(day, drift_metrics)
            stores.get("observations").append(
                "drift_day",
                {"date": day, "metrics": drift_metrics,
                 "verdict": report.verdict,
                 "signals": list(report.signals),
                 "days_considered": report.days_considered})
            return {**base, "drift": {
                "verdict": report.verdict,
                "signals": list(report.signals),
                "days_considered": report.days_considered},
                "reply": "Drift day recorded."}
        if act == "casefile_add":
            from .casefile import build_case
            case = build_case({"text": text})
            case.add_evidence(text)
            session["casefiles"].append(case)
            return {**base, "casefile_id": case.id,
                    "reply": "Case file opened with 1 evidence "
                             "item."}
        if act == "casefile_seal":
            for case in session["casefiles"]:
                if case.id.startswith(casefile_id):
                    case.seal()
                    return {**base, "casefile_id": case.id,
                            "reply": "Case file sealed — no "
                                     "further adds."}
            return _err("not_found", "no such case file")
        if act == "gate_probe":
            monitor = stores.get("baseline")
            result = monitor.consult(
                {"process_id": "query-gate-probe",
                 "processes_spawned": float(numbers["spawned"]),
                 "process_growth": float(numbers["growth"])},
                is_system_process=True)
            session["receipts"].append(result["receipt"])
            return {**base, "gate": {
                "action": result["action"],
                "reason": result["reason"],
                "learned": False},
                "reply": f"Gate probe: {result['action']} — "
                         "probe sample not learned."}
        if act == "gate_tick":
            monitor = stores.get("baseline")
            out = monitor.tick()
            if not out.get("sampled"):
                if out.get("unavailable"):
                    return _err(
                        "unavailable",
                        "process sampling unavailable on this "
                        "platform — nothing consulted, nothing "
                        "learned")
                return {**base, "gate": {
                    "sampled": False, "learned": False,
                    "samples": out.get("samples")},
                    "reply": "Gate tick: no live process sample "
                             "available — nothing recorded."}
            return {**base, "gate": {
                "sampled": True,
                "learned": bool(out.get("learned")),
                "enforced": bool(out.get("enforced")),
                "incident": bool(out.get("incident")),
                "quarantined": out.get("quarantined"),
                "samples": out.get("samples")},
                "reply": "Gate tick complete."}
    except OSError:
        return _err("unavailable", "immune store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"immune organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown immune action")


def format_immune_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Immune: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Immune {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("id")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("provenance")
                         or item.get("kind")
                         or item.get("action") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Immune: {stats['antibodies_active']} active "
                f"antibody(ies), corpus v{stats['corpus_version']} "
                f"({stats['corpus_exemplars']} exemplars), "
                f"baseline {stats['baseline_samples']} sample(s)"
                f"{' ready' if stats['baseline_ready'] else ' report-only'}")
    return f"Immune {act}: ok"


__all__ = ["GET_READS", "IMMUNE_QUERY_ACTIONS", "READS", "WRITES",
           "format_immune_query", "immune_is_write", "immune_query"]
