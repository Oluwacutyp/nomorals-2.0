"""Execbox parity query: one validated composition (wave 263).

Delegates to the execbox department: language registry/detection,
sandboxed runner (run/run_many/until_green), lanes, caps, metrics,
health, learning, QA and standalone proof. Catalog reads
(status/home/actions/help/specialists/capabilities) create nothing
and answer counts only. Code, stdin, argv, filters and every
write are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``file=``/``project=``/``env=``/egress stay
on the code/tool surface — a JSON path or environment would turn
this endpoint into a file-read/secret surface, so they are named
unknown fields here, never silently honoured.

Validation runs before any probe/run: garbage types, a bare
string where a list belongs (never char-split), ``"false"`` for a
boolean (never truthy) and falsy zero (timeout_s=0 asks for the
owner ceiling, workers=0 is unlimited, max_rounds=0 asks for the
owner ceiling — each named in the reply, never dropped) are all
named bad_input. A blank NM_HOME never means the working
directory. No code, stdin, argv value, path, binary path or
supplied tenant/owner id is echoed; run stdout/stderr are the
owner's own result and leave only on the scoped POST surface.

Controls audit (no moral/artificial limits): nothing gates or
moralises the owner's code; language, timeout, rounds, lane
width and output caps are the owner's (0 = ceiling/unlimited per
the department contract). What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping, sandbox
isolation, strict types, no path/env/secret surface.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "languages", "language", "detect",
         "version", "metrics", "learning", "health", "qa",
         "workers", "caps")
WRITES = ("run", "run_many", "until_green", "proof", "command")
EXECBOX_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "health", "demo": "proof",
            "batch": "run_many", "langs": "languages",
            "show": "language", "detect_language": "detect",
            "resolve_workers": "workers"}
_FIELDS = {"text", "args", "code", "stdin", "lang", "language",
           "filename", "contains", "status", "expected", "argv",
           "jobs", "refresh", "available_only", "timeout_s",
           "max_rounds", "workers", "proof_jobs", "sleep_s",
           "tenant_id", "owner_id", "actor_id", "limit",
           "offset", "root"}
_STR = {"text", "args", "code", "stdin", "lang", "language",
        "filename", "contains", "status", "expected",
        "tenant_id", "owner_id", "actor_id", "root"}
_INT = ("limit", "offset", "max_rounds", "workers", "proof_jobs")
_NUM = ("timeout_s", "sleep_s")
_BOOL = ("refresh", "available_only")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_JOB_FIELDS = {"code", "lang", "language", "stdin", "argv",
               "args", "timeout_s", "timeout"}
_HELP = ("Execbox: run code in the sandbox, 30+ languages. "
         "'execbox status' counts, 'execbox languages' lists, "
         "'execbox run' runs code (scoped POST), "
         "'execbox doctor' health.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def execbox_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "execbox",
            "error_kind": kind, "error": message,
            "provenance": "execbox organ", **extra}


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


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "workdir", "binary", "home", "root",
                       "store", "tenant_id", "owner_id",
                       "api_key", "secret", "token", "password",
                       "authorization", "env"):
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


def _validate_jobs(value: Any) -> list[dict[str, Any]] | dict:
    if isinstance(value, (str, bytes, dict)) or \
            not isinstance(value, (list, tuple)):
        return _err("bad_input",
                    "jobs must be a list of job objects, "
                    "not a bare string or object")
    jobs: list[dict[str, Any]] = []
    for job in value:
        if not isinstance(job, dict):
            return _err("bad_input", "each job must be an object")
        unknown = sorted(set(job) - _JOB_FIELDS)
        if unknown:
            return _err("bad_input",
                        f"unknown job field(s): {', '.join(unknown)}")
        code = job.get("code")
        if not isinstance(code, str) or not code.strip():
            return _err("bad_input", "each job needs code")
        for key in ("lang", "language", "stdin"):
            if job.get(key) is not None and \
                    not isinstance(job[key], str):
                return _err("bad_input", f"job {key} must be a string")
        argv = job.get("argv", job.get("args"))
        if argv is not None and (
                isinstance(argv, (str, bytes, dict))
                or not isinstance(argv, (list, tuple))
                or any(not isinstance(a, str) for a in argv)):
            return _err("bad_input",
                        "job argv must be a list of strings, "
                        "not a bare string")
        timeout = job.get("timeout_s", job.get("timeout"))
        if timeout is not None and (
                isinstance(timeout, bool)
                or not isinstance(timeout, (int, float))
                or not math.isfinite(float(timeout))
                or float(timeout) < 0):
            return _err("bad_input",
                        "job timeout_s must be a number at least 0")
        jobs.append({
            "code": code,
            "lang": (job.get("lang") or job.get("language") or ""),
            "stdin": job.get("stdin") or "",
            "args": list(argv or []),
            "timeout": 30.0 if timeout is None else float(timeout)})
    return jobs


def execbox_query(action: Any = "status", *, context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in EXECBOX_QUERY_ACTIONS:
        return _err("bad_input", "unknown execbox action")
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
    for key in _INT:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    numbers: dict[str, float | None] = {}
    for key in _NUM:
        value = kw.pop(key, None)
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or float(value) < 0):
            return _err("bad_input",
                        f"{key} must be a number at least 0")
        numbers[key] = None if value is None else float(value)
    argv = kw.pop("argv", None)
    if argv is not None and (
            isinstance(argv, (str, bytes, dict))
            or not isinstance(argv, (list, tuple))
            or any(not isinstance(a, str) for a in argv)):
        return _err("bad_input",
                    "argv must be a list of strings, "
                    "not a bare string")
    argv = list(argv or [])
    jobs_raw = kw.pop("jobs", None)
    jobs = None
    if jobs_raw is not None:
        jobs = _validate_jobs(jobs_raw)
        if isinstance(jobs, dict):
            return jobs
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    ints = {key: kw.pop(key, None)
            for key in ("max_rounds", "workers", "proof_jobs")}
    if ints["proof_jobs"] is not None and ints["proof_jobs"] < 1:
        return _err("bad_input", "proof_jobs must be at least 1")
    refresh = bool(kw.pop("refresh", None))
    available_only = bool(kw.pop("available_only", None))

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    code = kw.pop("code", None) or ""
    stdin = kw.pop("stdin", None) or ""
    lang = s("lang") or s("language")
    filename = s("filename")
    contains = s("contains")
    status_filter = s("status")
    expected = kw.pop("expected", None) or ""
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)
    if status_filter and status_filter not in ("available",
                                               "unavailable"):
        return _err("bad_input", "status is not a known status")

    if act == "command":
        lowered = text.strip()
        for prefix in ("/execbox ", "execbox ", "/exec-box ",
                       "exec-box "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "languages": "languages", "metrics": "metrics",
                  "health": "health", "doctor": "health",
                  "qa": "qa", "learning": "learning",
                  "workers": "workers", "caps": "caps",
                  "proof": "proof", "demo": "proof"}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb in ("language", "show", "version") and rest:
            act = "version" if verb == "version" else "language"
            lang = rest.split()[0]
        elif verb == "detect" and rest:
            act, filename = "detect", rest.split()[0]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not an execbox command")

    # Validate everything before any probe/run touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    needs = {
        "language": (lang, "lang"),
        "version": (lang, "lang"),
        "detect": (code.strip() or filename, "code or filename"),
        "run": (code.strip(), "code"),
        "until_green": (code.strip(), "code"),
        "run_many": (jobs, "jobs"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "execbox", "action": act,
            "provenance": "execbox organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in EXECBOX_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.execbox doctor",
                             "python -m nomorals.execbox languages",
                             "execbox status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    from .department import SPECIALISTS
    if act == "specialists":
        items = [{"specialist": key, **spec}
                 for key, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in (
            "30+ language registry, aliases, availability probing",
            "detection by extension, shebang and heuristic",
            "sandboxed run: stdin via pipe, argv quoted, "
            "output capped owner-side",
            "parallel batch lanes, per-key ordered, "
            "error-isolated, owner-unlimited width",
            "until-green repair loop with honest red",
            "owner caps: timeout/output/rounds/files, "
            "0 = ceiling or unlimited",
            "evidence journal, test-report parsers, "
            "artifact cache",
            "true-label department learning")]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS),
                "surfaces": ["endpoint", "cli", "plain command"]}
    if act in ("status", "home"):
        from .languages import probe_languages
        langs = probe_languages()
        available = sum(1 for i in langs.values() if i.available)
        return {**base, "stats": {
            "languages_registered": len(langs),
            "languages_available": available,
            "specialists": len(SPECIALISTS),
            "lanes": "owner-set, 0 = unlimited",
            "profile": "capability identical across profiles; "
                       "lane width adapts, a single run never "
                       "queues behind a batch",
            "verification": "catalog counts only; code and "
                            "results are a scoped POST"}}

    # Scoped surface: point the learning ledger at this home for
    # the call, restore after (no process binding — execbox has
    # no singleton store; metrics are process-global counts).
    prior_nm_home = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import CodeRunner, normalize_language
        from . import department as _d
        ctx = context or SimpleNamespace(
            settings=SimpleNamespace(home_path=str(home)),
            router=None)
        box = CodeRunner(ctx)
        if act == "languages":
            rows = [info.to_dict()
                    for info in box.languages(
                        refresh=refresh).values()]
            if available_only or status_filter == "available":
                rows = [r for r in rows if r["available"]]
            if status_filter == "unavailable":
                rows = [r for r in rows if not r["available"]]
            if contains:
                needle = contains.lower()
                rows = [r for r in rows
                        if needle in r["name"].lower()]
            rows.sort(key=lambda r: r["name"])
            return {**base, **_page(
                _sanitize(rows, home), limit, offset)}
        if act in ("language", "version"):
            canonical = normalize_language(lang)
            info = box.languages().get(canonical)
            if info is None:
                return _err("not_found",
                            "no language registered under "
                            "that name")
            row = _sanitize(info.to_dict(), home)
            if act == "version":
                row["version"] = box.language_version(canonical)
                if not info.available:
                    return {**base, "language": row,
                            "reply": f"{canonical} is not "
                                     "installed here."}
            return {**base, "language": row}
        if act == "detect":
            detected = box.detect_language(code, filename)
            return {**base, "language": detected or None,
                    "detected": bool(detected),
                    "reply": (f"Detected language: {detected}."
                              if detected else
                              "Could not detect a language; "
                              "pass lang explicitly.")}
        if act == "metrics":
            return {**base, "metrics": _sanitize(
                _d.metrics(), home)}
        if act == "learning":
            stats = _d.learning_stats()
            return {**base, "learning": _sanitize(stats, home)}
        if act == "health":
            health = _d.execbox_health(box)
            return {**base, "health": _sanitize(health, home),
                    "reply": f"Execbox health: {health['status']} "
                             f"({len(health['languages']['available'])}"
                             " languages available)."}
        if act == "qa":
            qa = _d.qa_self_check()
            return {**base, "qa": _sanitize(qa, home),
                    "reply": f"Execbox QA: "
                             f"{'ok' if qa['ok'] else 'FAILED'} "
                             f"({len(qa['checks'])} checks)."}
        if act == "workers":
            items_count = len(jobs) if jobs else None
            resolved = _d.resolve_workers(ints["workers"],
                                          items=items_count)
            return {**base, "workers": resolved,
                    "requested": ints["workers"],
                    "unlimited": bool(
                        ints["workers"] is not None
                        and ints["workers"] <= 0),
                    "reply": f"Execbox lanes: {resolved} worker(s)."}
        if act == "caps":
            from . import resolve_rounds, resolve_timeout
            timeout = (30.0 if numbers["timeout_s"] is None
                       else numbers["timeout_s"])
            effective, clamped = resolve_timeout(timeout)
            return {**base, "caps": {
                "timeout_requested_s": timeout,
                "timeout_effective_s": effective,
                "timeout_clamped": clamped,
                "timeout_zero_means": "owner ceiling",
                "rounds_requested": ints["max_rounds"],
                "rounds_effective": resolve_rounds(
                    4 if ints["max_rounds"] is None
                    else ints["max_rounds"]),
                "rounds_zero_means": "owner ceiling",
                "workers_requested": ints["workers"],
                "workers_zero_means": "unlimited, sized to work"}}
        if act == "run":
            canonical = normalize_language(lang) if lang else ""
            if canonical and canonical not in box.languages():
                return _err("not_found",
                            "no language registered under "
                            "that name")
            if canonical and not box.languages()[canonical].available:
                return _err("unavailable",
                            "that language is not installed here")
            result = box.run(
                code, lang=lang,
                timeout=(30.0 if numbers["timeout_s"] is None
                         else numbers["timeout_s"]),
                stdin=stdin, args=tuple(argv))
            return {**base, "result": _sanitize(result, home),
                    "reply": f"Ran {result['language']}: exit "
                             f"{result['exit_code']}"
                             + (" (timed out)."
                                if result["timed_out"] else ".")}
        if act == "run_many":
            for job in jobs or []:
                canonical = normalize_language(job["lang"]) \
                    if job["lang"] else ""
                if canonical and canonical not in box.languages():
                    return _err("not_found",
                                "a job names a language that "
                                "is not registered")
            batch = box.run_many(jobs or [],
                                 workers=ints["workers"])
            results = batch.pop("results")
            return {**base, "batch": _sanitize(batch, home),
                    **_page(_sanitize(results, home),
                            limit, offset),
                    "reply": f"Batch: {batch['ok']}/"
                             f"{batch['jobs']} ok on "
                             f"{batch['workers']} lane(s)."}
        if act == "until_green":
            canonical = normalize_language(lang) if lang else ""
            if canonical and canonical not in box.languages():
                return _err("not_found",
                            "no language registered under "
                            "that name")
            result = box.run_until_green(
                code, lang=lang,
                max_rounds=(4 if ints["max_rounds"] is None
                            else ints["max_rounds"]),
                timeout=(30.0 if numbers["timeout_s"] is None
                         else numbers["timeout_s"]),
                expected=expected)
            return {**base, "result": _sanitize(result, home),
                    "reply": "Until-green: "
                             + ("green." if result.get("green")
                                else "honest red.")}
        if act == "proof":
            proof = _d.self_proof(
                jobs=ints["proof_jobs"] or 4,
                sleep_s=(0.05 if numbers["sleep_s"] is None
                         else numbers["sleep_s"]))
            proof.pop("qa", None)
            proof.pop("metrics", None)
            return {**base, "proof": _sanitize(proof, home),
                    "reply": "Standalone proof: "
                             f"{'ok' if proof['ok'] else 'FAILED'} "
                             "(real sandboxed runs, serial vs "
                             "parallel)."}
    except OSError:
        return _err("unavailable", "execbox store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"execbox organ failed ({type(exc).__name__})")
    finally:
        if prior_nm_home is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior_nm_home
    return _err("bad_input", "unknown execbox action")


def format_execbox_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Execbox: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Execbox {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("specialist")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("language") or "item")
                extra = ""
                if "available" in item:
                    extra = (" [available]" if item["available"]
                             else " [not installed]")
                elif item.get("exit_code") is not None:
                    extra = f" [exit {item['exit_code']}]"
                lines.append(f"- {label}{extra}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Execbox: {stats['languages_available']}/"
                f"{stats['languages_registered']} languages "
                "available")
    return f"Execbox {act}: ok"


__all__ = ["EXECBOX_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "execbox_is_write", "execbox_query",
           "format_execbox_query"]
