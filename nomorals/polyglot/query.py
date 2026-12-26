"""Polyglot parity query: one validated composition for every surface.

Delegates to the polyglot fitness department: the tool contract
(``contract.py``, nomorals.tool/1), toolchain detection +
provision plans (``toolchain.py``), the language-parity matrix +
fitness scoring (``matrix.py``), the content-addressed build
cache (``buildcache.py``) and the C hot path with its Python
reference (``hotpath.py`` + helpers/). Catalog reads
(status/home/actions/help/specialists/capabilities) create
nothing, probe no toolchain and build nothing — counts/names
only. Scanned content, contract payloads, helper argv and
every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id: what the owner runs, in which
language, never rides a query string and never leaves unscoped.
The standalone CLI is ``python -m nomorals.polyglot`` (legacy
doctor|matrix|bench|json shapes preserved there) plus the
plain-words ``command`` action; no registered command/tool
census moves.

The build cache is pre-read read-only: a corrupt manifest or
tampered artifact is named corrupt and never deleted, emptied
or rebuilt-over at this surface, a symlinked cache root/entry/
manifest is refused, and reads over a missing cache create
nothing on disk (``BuildCache`` itself mkdirs, so reads inspect
the directory directly). Blank NM_HOME / cache env never means
the working directory. Validation runs before any probe, build
or subprocess touch; no path, secret or supplied tenant/owner
id is echoed (toolchain paths and cache paths stay home).
Provisioning without an injected executor is a plan labelled
not_executed — never a fake install; executing one needs the
context's ``polyglot_executor`` seam, and success is claimed
only after re-detection proves the binary works.

Controls audit (no moral/artificial limits): don't force
Python — any language, any helper argv the owner names, any
workload weights. What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping,
symlink/corrupt-cache refusal, contract validation (no
anonymous helpers), and honest labels (python-fallback is
never dressed as native, speedup is None without a native run).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "toolchains", "toolchain", "matrix",
         "gaps", "recommend", "work_kinds", "traits", "contract",
         "schema", "helpers", "cache", "provision_plan",
         "make_request", "health", "qa")
WRITES = ("scan_text", "scan_jsonl", "benchmark", "build",
          "provision", "run_tool", "validate_request",
          "validate_response", "command")
POLYGLOT_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "health", "languages": "toolchains",
            "scan": "scan_text", "jsonl": "scan_jsonl",
            "bench": "benchmark", "run": "run_tool"}
_FIELDS = {"text", "args", "language", "work_kind", "status",
           "system", "tool", "argv", "payload", "weights",
           "deadline_ms", "timeout_s", "nbytes", "repeats",
           "prefer_native", "execute", "tenant_id", "owner_id",
           "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "language", "work_kind", "status",
        "system", "tool", "tenant_id", "owner_id", "actor_id",
        "root"}
_INT = ("limit", "offset", "deadline_ms", "nbytes", "repeats")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_SPECIALISTS = {
    "contract": {"module": "nomorals.polyglot.contract",
                 "responsibility": "nomorals.tool/1 wire format, "
                                   "validation, subprocess runner"},
    "toolchain": {"module": "nomorals.polyglot.toolchain",
                  "responsibility": "detect/provision honestly; "
                                    "installed means version "
                                    "probe passed"},
    "matrix": {"module": "nomorals.polyglot.matrix",
               "responsibility": "language-parity matrix, "
                                 "fitness scoring, gaps"},
    "buildcache": {"module": "nomorals.polyglot.buildcache",
                   "responsibility": "content-hash build cache, "
                                     "re-hash verified hits"},
    "hotpath": {"module": "nomorals.polyglot.hotpath",
                "responsibility": "C scan kernel + Python "
                                  "reference, exact parity, "
                                  "benchmark"},
    "helpers": {"module": "nomorals.polyglot.helpers",
                "responsibility": "Go/Rust/JS scan helpers "
                                  "speaking the contract"},
}
_HELP = ("Polyglot: right language per job, one contract. "
         "'polyglot status' counts, 'polyglot matrix' the parity "
         "matrix, 'polyglot recommend cpu' best-fit language, "
         "'polyglot toolchains' detected toolchains, "
         "'polyglot scan <text>' the hot-path scan.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def polyglot_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "polyglot",
            "error_kind": kind, "error": message,
            "provenance": "polyglot organ", **extra}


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


def _cache_dir(home: Path, root_given: bool) -> Path:
    """Build-cache dir: explicit root > cache env > NM home > tmp."""
    if root_given:
        return home / "polyglot-cache"
    env = (os.environ.get("NOMORALS_POLYGLOT_CACHE") or "").strip()
    if env:
        return Path(env).expanduser()
    if (os.environ.get("NM_HOME") or "").strip() or \
            (os.environ.get("NOMORALS_HOME") or "").strip():
        return home / "polyglot-cache"
    return Path(tempfile.gettempdir()) / "nomorals-polyglot-cache"


def _cache_entries(cache_dir: Path) -> list[dict[str, Any]] | dict:
    """Read-only cache census; creates nothing, deletes nothing."""
    if cache_dir.is_symlink():
        return _err("refused",
                    "polyglot build cache must not be a symlink")
    if not cache_dir.is_dir():
        return []
    entries = []
    for child in sorted(cache_dir.iterdir(), key=lambda p: p.name):
        if child.is_symlink():
            return _err("refused",
                        "polyglot build cache must not be a symlink")
        if not child.is_dir():
            continue
        manifest_p = child / "manifest.json"
        if manifest_p.is_symlink():
            return _err("refused",
                        "polyglot build cache must not be a symlink")
        entry: dict[str, Any] = {"key": child.name,
                                 "state": "corrupt",
                                 "artifact": "", "verified": False}
        try:
            manifest = json.loads(
                manifest_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries.append(entry)
            continue
        if not isinstance(manifest, dict) \
                or manifest.get("key") != child.name:
            entries.append(entry)
            continue
        artifacts = [p for p in child.iterdir()
                     if p.is_file() and p.name != "manifest.json"
                     and not p.name.endswith(".tmp")]
        entry["compiler"] = str(manifest.get("compiler") or "")
        entry["source"] = str(manifest.get("source") or "")
        if len(artifacts) == 1:
            artifact = artifacts[0]
            if artifact.is_symlink():
                return _err(
                    "refused",
                    "polyglot build cache must not be a symlink")
            entry["artifact"] = artifact.name
            digest = hashlib.sha256(
                artifact.read_bytes()).hexdigest()
            entry["verified"] = \
                digest == manifest.get("artifact_sha256")
            entry["state"] = "ready" if entry["verified"] \
                else "corrupt"
        entries.append(entry)
    return entries


def _toolchain_view(status: Any) -> dict[str, Any]:
    # Binary name + version only; the host path stays home.
    return {"language": status.language,
            "installed": bool(status.installed),
            "binary": status.binary or "",
            "version": status.version or ""}


def polyglot_query(action: Any = "status", *, context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in POLYGLOT_QUERY_ACTIONS:
        return _err("bad_input", "unknown polyglot action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("prefer_native", "execute"):
        if kw.get(key) is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in _INT:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    timeout_s = kw.pop("timeout_s", None)
    if timeout_s is not None and (
            isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not math.isfinite(float(timeout_s))):
        return _err("bad_input", "timeout_s must be a number")
    argv = kw.pop("argv", None)
    if argv is not None:
        if isinstance(argv, str):
            return _err("bad_input",
                        "argv must be a list of strings, "
                        "not a bare string")
        if not isinstance(argv, (list, tuple)) or any(
                not isinstance(item, str) for item in argv):
            return _err("bad_input",
                        "argv must be a list of strings")
        argv = [item for item in argv]
    payload = kw.pop("payload", None)
    if payload is not None and not isinstance(payload, dict):
        return _err("bad_input", "payload must be an object")
    weights = kw.pop("weights", None)
    if weights is not None:
        if not isinstance(weights, dict):
            return _err("bad_input",
                        "weights must be an object of trait weights")
        for trait, value in weights.items():
            if not isinstance(trait, str) or isinstance(value, bool) \
                    or not isinstance(value, (int, float)) \
                    or not math.isfinite(float(value)):
                return _err("bad_input",
                            "weights must map traits to numbers")
            if float(value) < 0:
                return _err("bad_input",
                            "weights must be at least 0")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    numbers = {key: kw.pop(key, None)
               for key in ("deadline_ms", "nbytes", "repeats")}
    for key, value in numbers.items():
        if value is not None and value < 1:
            # Zero is named, never silently dropped as falsy.
            return _err("bad_input", f"{key} must be at least 1")
    if timeout_s is not None and float(timeout_s) <= 0:
        return _err("bad_input", "timeout_s must be positive")
    prefer_native = kw.pop("prefer_native", None)
    execute = kw.pop("execute", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    language = s("language").lower()
    work_kind = s("work_kind").lower()
    status_filter = s("status").lower()
    system = s("system").lower()
    tool = s("tool")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/polyglot ", "polyglot "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "toolchains": "toolchains", "matrix": "matrix",
                  "gaps": "gaps", "traits": "traits",
                  "contract": "contract", "helpers": "helpers",
                  "cache": "cache", "health": "health",
                  "doctor": "health", "qa": "qa",
                  "bench": "benchmark", "benchmark": "benchmark",
                  "build": "build"}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb == "recommend" and rest:
            act, work_kind = "recommend", rest.split()[0].lower()
        elif verb == "toolchain" and rest:
            act, language = "toolchain", rest.split()[0].lower()
        elif verb == "provision" and rest:
            act, language = "provision_plan", rest.split()[0].lower()
        elif verb == "scan" and rest:
            act, text = "scan_text", rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a polyglot command")

    # Validate everything before any probe/build/subprocess touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .contract import WORK_KINDS, normalize_contract_work_kind
    from .matrix import TRAITS
    from .toolchain import TOOLCHAINS
    if language and language not in TOOLCHAINS:
        return _err("bad_input", "language is not valid")
    if status_filter and status_filter not in (
            "done", "partial", "planned", "keep"):
        return _err("bad_input", "status is not valid")
    if system and system not in ("linux", "darwin", "windows"):
        return _err("bad_input", "system is not valid")
    canonical_kind = ""
    if work_kind:
        try:
            canonical_kind = normalize_contract_work_kind(work_kind)
        except Exception:
            return _err("bad_input", "work_kind is not valid")
    if weights:
        bad_traits = sorted(set(weights) - set(TRAITS))
        if bad_traits:
            return _err("bad_input",
                        f"unknown trait(s): {', '.join(bad_traits)}")
    needs = {
        "toolchain": (language, "language"),
        "provision_plan": (language, "language"),
        "provision": (language, "language"),
        "recommend": (weights or canonical_kind,
                      "weights or work_kind"),
        "scan_text": (text, "text"),
        "scan_jsonl": (text, "text"),
        "run_tool": (argv and tool, "argv and tool"),
        "validate_request": (payload, "payload"),
        "validate_response": (payload, "payload"),
        "make_request": (tool or text, "tool"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")
    tool = tool or text
    executor = getattr(context, "polyglot_executor", None) \
        if context else None
    if executor is not None and not callable(executor):
        return _err("bad_input", "polyglot_executor must be callable")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    cache_dir = _cache_dir(home, root is not None)
    base = {"ok": True, "department": "polyglot", "action": act,
            "provenance": "polyglot organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in POLYGLOT_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.polyglot doctor",
                             "python -m nomorals.polyglot matrix",
                             "polyglot recommend cpu"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        items = [{"specialist": key, **spec}
                 for key, spec in _SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "tool contract nomorals.tool/1",
            "toolchain detection with version-probe honesty",
            "provision plans, executor-seamed installs",
            "language-parity matrix + fitness scoring",
            "content-addressed build cache",
            "C hot-path scan with Python reference parity",
            "Go/Rust/JS contract helpers",
            "benchmark with honest speedup")]
        return {**base, **_page(items, limit, offset),
                "specialists": len(_SPECIALISTS),
                "surfaces": ["endpoint", "cli", "plain command"]}
    try:
        if act in ("status", "home"):
            from .contract import CONTRACT
            from .matrix import AFFINITY, MATRIX, gaps
            entries = _cache_entries(cache_dir)
            if isinstance(entries, dict):
                return entries
            helpers_dir = Path(__file__).parent / "helpers"
            return {**base, "stats": {
                "contract": CONTRACT,
                "toolchains_known": len(TOOLCHAINS),
                "languages_scored": len(AFFINITY),
                "matrix_rows": len(MATRIX),
                "matrix_gaps": len(gaps()),
                "work_kinds": len(WORK_KINDS),
                "traits": len(TRAITS),
                "helpers_present": sum(
                    1 for name in ("scan.go", "scan.mjs", "scan.rs")
                    if (helpers_dir / name).is_file()),
                "cache_entries": len(entries),
                "cache_ready": sum(1 for e in entries
                                   if e["state"] == "ready"),
                "specialists": len(_SPECIALISTS),
                "profile": "capability identical across profiles; "
                           "language fitness follows the work, "
                           "never a forced Python",
                "verification": "catalog counts only; toolchain "
                                "probes and native build are not "
                                "claimed here"}}
        if act == "toolchains":
            from .toolchain import detect_all
            items = [_toolchain_view(st)
                     for st in detect_all().values()]
            if status_filter:
                want = status_filter == "done"
                items = [i for i in items
                         if i["installed"] == want]
            return {**base, **_page(items, limit, offset),
                    "installed": sum(1 for i in items
                                     if i["installed"])}
        if act == "toolchain":
            from .toolchain import detect
            return {**base, "toolchain": _toolchain_view(
                detect(language))}
        if act in ("matrix", "gaps"):
            from .matrix import gaps, matrix_as_dicts
            rows = matrix_as_dicts()
            if act == "gaps":
                gap_modules = {r.module for r in gaps()}
                rows = [r for r in rows
                        if r["module"] in gap_modules]
            if status_filter:
                rows = [r for r in rows
                        if r["status"] == status_filter]
            if canonical_kind:
                rows = [r for r in rows
                        if r["work_kind"] == canonical_kind]
            if language:
                rows = [r for r in rows
                        if language in (r["current"], r["best_fit"])]
            if text:
                needle = text.lower()
                rows = [r for r in rows if needle in
                        " ".join(str(v) for v in r.values()).lower()]
            return {**base, **_page(rows, limit, offset)}
        if act == "recommend":
            from .matrix import recommend, recommend_for_work_kind
            ranked = recommend(weights) if weights else \
                recommend_for_work_kind(canonical_kind)
            items = [{"language": lang, "score": score}
                     for lang, score in ranked]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Best fit: {items[0]['language']} "
                             f"(score {items[0]['score']:g}) — "
                             "fitness arithmetic, reviewable."}
        if act == "work_kinds":
            items = [{"work_kind": kind} for kind in WORK_KINDS]
            return {**base, **_page(items, limit, offset)}
        if act == "traits":
            from .matrix import AFFINITY
            items = [{"trait": trait,
                      "affinity": {lang: AFFINITY[lang][trait]
                                   for lang in sorted(AFFINITY)}}
                     for trait in TRAITS]
            return {**base, **_page(items, limit, offset)}
        if act == "contract":
            from .contract import CONTRACT, ERROR_CODES
            return {**base, "contract": {
                "name": CONTRACT,
                "error_codes": list(ERROR_CODES),
                "work_kinds": list(WORK_KINDS),
                "transport": "one JSON object per line, "
                             "stdin -> stdout",
                "rule": "no anonymous helpers; ok=false with a "
                        "named code, never garbled success"}}
        if act == "schema":
            from .contract import TOOL_CONTRACT_SCHEMA
            return {**base, "schema": TOOL_CONTRACT_SCHEMA}
        if act == "helpers":
            here = Path(__file__).parent
            items = []
            for name, lang, built in (
                    ("helpers/scan.go", "go",
                     "source present, NOT built until a Go "
                     "toolchain builds it"),
                    ("helpers/scan.rs", "rust",
                     "source present, NOT built until rustc "
                     "builds it"),
                    ("helpers/scan.mjs", "javascript",
                     "runnable with node"),
                    ("native/hotpath.c", "c",
                     "compiled on demand into the build cache")):
                path = here / name
                items.append({
                    "helper": name, "language": lang,
                    "present": path.is_file(),
                    "bytes": path.stat().st_size
                    if path.is_file() else 0,
                    "built": built})
            return {**base, **_page(items, limit, offset)}
        if act == "cache":
            entries = _cache_entries(cache_dir)
            if isinstance(entries, dict):
                return entries
            if status_filter:
                entries = [e for e in entries
                           if e["state"] == status_filter]
            return {**base, **_page(entries, limit, offset)}
        if act == "provision_plan":
            from .toolchain import provision_plan
            plan = provision_plan(language,
                                  system=system or None)
            return {**base, "plan": {
                "language": plan.language,
                "os_family": plan.os_family,
                "command": plan.command,
                "already_installed": plan.already_installed,
                "executed": False, "status": plan.status},
                "reply": f"Provision plan for {language}: "
                         f"{plan.status} (plan only, nothing run)."}
        if act == "make_request":
            from .contract import make_request
            request = make_request(
                tool, payload or {},
                deadline_ms=numbers["deadline_ms"],
                work_kind=canonical_kind)
            return {**base, "request": {
                "contract": request["contract"],
                "tool": request["tool"],
                "args": request["args"],
                "deadline_ms": request.get("deadline_ms"),
                "work_kind": request.get("work_kind", ""),
                "id_present": bool(request.get("id"))}}
        if act == "health":
            from .toolchain import detect_all
            statuses = detect_all()
            entries = _cache_entries(cache_dir)
            if isinstance(entries, dict):
                return entries
            installed = [lang for lang, st in statuses.items()
                         if st.installed]
            return {**base, "health": {
                "toolchains_known": len(statuses),
                "installed": sorted(installed),
                "missing": sorted(set(statuses) - set(installed)),
                "cache_entries": len(entries),
                "cache_corrupt": sum(
                    1 for e in entries if e["state"] == "corrupt"),
                "native": "built on demand; not probed here — "
                          "use build/benchmark for the verdict"}}
        if act == "qa":
            from .contract import make_request, validate_request
            from .hotpath import (scan_jsonl_python,
                                  scan_text_python)
            from .matrix import MATRIX, gaps, recommend
            corpus = b"Hello hello WORLD_1\nsecond line\n"
            scan = scan_text_python(corpus)
            jsonl = scan_jsonl_python(b'{"a":1}\n\n{"b":2}\n')
            checks = {
                "scan_tokens": scan.tokens == 5,
                "scan_unique": scan.unique_tokens == 4,
                "jsonl_objects": jsonl.object_lines == 2,
                "contract_roundtrip": bool(validate_request(
                    make_request("scan_text", {"text": "hi"}))),
                "recommend_web": recommend(
                    {"web": 3, "io": 2, "ecosystem": 2}
                )[0][0] == "typescript",
                "matrix_rows": len(MATRIX) >= 15,
                "gaps_honest": bool(gaps()),
            }
            return {**base, "qa": {
                "ok": all(checks.values()),
                "checks": len(checks),
                "failed": sorted(k for k, v in checks.items()
                                 if not v)}}
        if act in ("scan_text", "scan_jsonl"):
            from .hotpath import (scan_jsonl, scan_jsonl_python,
                                  scan_text, scan_text_python)
            data = text.encode("utf-8")
            prefer = True if prefer_native is None \
                else prefer_native
            if act == "scan_text":
                result = scan_text(data, prefer_native=prefer)
                reference = scan_text_python(data)
                view = {"tokens": result.tokens,
                        "unique_tokens": result.unique_tokens,
                        "checksum": result.checksum,
                        "lines": result.lines,
                        "nbytes": result.nbytes,
                        "max_token_len": result.max_token_len}
            else:
                result = scan_jsonl(data, prefer_native=prefer)
                reference = scan_jsonl_python(data)
                view = {"lines": result.lines,
                        "nonempty": result.nonempty,
                        "object_lines": result.object_lines,
                        "nbytes": result.nbytes,
                        "checksum": result.checksum,
                        "max_line_len": result.max_line_len}
            return {**base, "scan": view, "impl": result.impl,
                    "parity": result.core() == reference.core(),
                    "reply": f"Scan ({result.impl}): "
                             f"{view.get('tokens', view.get('lines'))} "
                             "token(s)/line(s), parity "
                             f"{result.core() == reference.core()}."}
        if act == "benchmark":
            from .hotpath import benchmark
            result = benchmark(
                nbytes=numbers["nbytes"] or 4_000_000,
                repeats=numbers["repeats"] or 3)
            return {**base, "benchmark": result,
                    "reply": "Benchmark: native "
                             f"{result['native_status']}, parity "
                             f"{result['parity']}, speedup "
                             f"{result['speedup']}."}
        if act == "build":
            from .buildcache import BuildCache
            from .hotpath import build_or_none
            if cache_dir.is_symlink():
                return _err(
                    "refused",
                    "polyglot build cache must not be a symlink")
            handle, build_status = build_or_none(
                BuildCache(cache_dir))
            if handle is None:
                return _err(
                    "unavailable",
                    f"native hot path not built: {build_status}",
                    build_status=build_status)
            return {**base, "build": {
                "status": build_status,
                "cache_hit": bool(handle.cache_hit),
                "key": handle.key[:16]},
                "reply": f"C hot path {build_status} "
                         "(cache path stays home)."}
        if act == "provision":
            from .toolchain import provision
            if execute and executor is None:
                return _err(
                    "unavailable",
                    "provision execution needs an injected "
                    "executor on this surface; plan only, "
                    "nothing installed")
            plan = provision(
                language,
                executor=executor if execute else None,
                system=system or None)
            return {**base, "plan": {
                "language": plan.language,
                "os_family": plan.os_family,
                "command": plan.command,
                "already_installed": plan.already_installed,
                "executed": plan.executed,
                "status": plan.status},
                "reply": f"Provision {language}: {plan.status}."}
        if act == "run_tool":
            from .contract import run_subprocess_tool
            result = run_subprocess_tool(
                argv, tool, payload or {},
                timeout_s=float(timeout_s or 10.0),
                work_kind=canonical_kind or "blocking_native")
            message = result.error_message or ""
            if argv and "/" in argv[0]:
                message = message.replace(argv[0], "[helper]")
            message = message.replace(str(home), "[home]")
            return {**base, "tool_result": {
                "ok": bool(result.ok),
                "result": result.result if result.ok else None,
                "error_code": result.error_code,
                "error_message": message[:400],
                "impl": result.impl,
                "elapsed_ms": round(result.elapsed_ms, 3),
                "work_kind": result.work_kind,
                "route": result.route},
                "reply": f"Helper {tool}: "
                         f"{'ok' if result.ok else result.error_code}"
                         f" via {result.route}."}
        if act in ("validate_request", "validate_response"):
            from .contract import (ContractError, validate_request,
                                   validate_response)
            candidate = dict(payload or {})
            try:
                if act == "validate_request":
                    validated = validate_request(candidate)
                    return {**base, "valid": True,
                            "tool": validated.get("tool", ""),
                            "work_kind": validated.get(
                                "work_kind", ""),
                            "reply": "Contract request is valid."}
                validated = validate_response(candidate)
                return {**base, "valid": True,
                        "response_ok": bool(validated.get("ok")),
                        "impl": validated.get("impl") or {},
                        "work_kind": validated.get("work_kind", ""),
                        "reply": "Contract response is valid."}
            except ContractError as exc:
                return _err("bad_input",
                            f"contract invalid: {exc}"[:300])
    except OSError:
        return _err("unavailable", "polyglot cache is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"polyglot organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown polyglot action")


def format_polyglot_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Polyglot: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Polyglot {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("language") or item.get("module")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("trait")
                         or item.get("work_kind")
                         or item.get("helper")
                         or item.get("action")
                         or item.get("key") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Polyglot: {stats['matrix_rows']} matrix row(s), "
                f"{stats['matrix_gaps']} gap(s), "
                f"{stats['toolchains_known']} toolchains known, "
                f"contract {stats['contract']}")
    return f"Polyglot {act}: ok"


__all__ = ["GET_READS", "POLYGLOT_QUERY_ACTIONS", "READS",
           "WRITES", "format_polyglot_query", "polyglot_is_write",
           "polyglot_query"]
