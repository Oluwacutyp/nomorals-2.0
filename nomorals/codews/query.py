"""Codews parity query: one validated composition.

Wave 289. Delegates to the codews organ: the computational
ladder (exact stdlib arithmetic/units/dates, sympy, keyed
Wolfram rung named absent without an AppID — never faked),
the text-format core (beautify/minify/validate/convert/fix/
detect over json/jsonl/yaml/toml/xml/csv/sql/css/html/js),
shell-command parsing into fragments, patch review/split
(preview only — applying a patch, committing, running tests
or builds, and touching a repo stay on the workspace/runner
surfaces and are never done here), the builtin man-doc
catalogue, and the department corporation (specialists,
capabilities, sizing, metrics, learning, QA, doctor,
standalone proof). Catalog reads (status/home/actions/help/
specialists/capabilities/catalog/formats/man_docs) create
nothing and answer counts/catalogue only; caller content
(compute text, transform text, shell command, diff), filters
and every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id. ``python -m nomorals.codews``
(legacy doctor|capabilities|compute|batch|snapshot|stats|
self-test|demo|speed-proof|status|qa verbs preserved) and
plain ``codews <verb>`` delegation land here; the brain
``codews_department`` tool delegates parity verbs here too.

Honest provenance: compute/transform/explain_parse/
patch_review/patch_split are stateless over caller-supplied
text (no repo opened, no command executed, no patch applied,
no network rung used — the Wolfram AppID is never read from
the request). Compute and transform record their outcome
into department learning under its true label, exactly as
the organ's own surfaces do; that is the one write a scoped
read can make, and it is named here rather than hidden.
Outcomes land in the shared department-learning ledger under
``<home>/department_learning/``; explanations and the man
corpus live under ``<home>/data/`` and are only probed
(counts/presence), never opened for writing here. A missing
store reads empty and is labelled missing — reads never
create it. A corrupt ledger/explanations/man-corpus file is
named by scoped ``store``, blocks writes, and is never
emptied or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
a compute answer of ``0``, ``workers`` 0 (sized to the work,
owner-unlimited width) and an empty-but-valid transform
result are real values, never dropped as falsy. Validation
runs before any store touch; no absolute path, tenant/owner
id, filter text or repo root is echoed, and organ errors
that quote caller input are re-named generically here.

Controls audit (no moral/artificial limits): nothing filters
what the owner computes, transforms, explains or reviews;
lane width and batch size are owner-set without ceiling.
What remains is owner sovereignty / anti-hijack / reliability
only: tenant+owner scoping, symlink/corrupt-store refusal,
strict types (a bare string is never a job/row list and is
never char-split, ``"false"`` is never a success verdict,
bool is never a number), and preview-only patch handling on
this surface because applying needs a named repo root the
caller chooses on the workspace surface — not a content
gate.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "formats", "man_docs",
         "department", "health", "metrics", "learning", "qa",
         "store", "doctor", "sizing", "compute", "transform",
         "detect", "explain_parse", "patch_review",
         "patch_split")
WRITES = ("outcome_record", "proof", "command", "dispatch")
CODEWS_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog", "formats", "man_docs")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "list": "specialists",
            "review": "patch_review", "split": "patch_split",
            "explain": "explain_parse", "fmt": "transform",
            "detect_format": "detect"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "operation", "format_in", "format_out", "diff",
           "command_text", "profile_kind", "success",
           "latency_ms", "workers", "home", "tenant_id",
           "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "operation", "format_in", "format_out", "diff",
        "command_text", "profile_kind", "tenant_id",
        "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "compute", "transform",
                "outcome_record", "proof"}
_OPERATIONS = ("beautify", "minify", "validate", "convert",
               "fix", "detect")
_HELP = ("Codews: Devon's code-workspace corporation — git "
         "workspace, patch review, test/build runners, exact "
         "compute ladder, shell explainer + man corpus, "
         "text-format core. "
         "'python -m nomorals.codews status' counts, "
         "'python -m nomorals.codews compute \"0.1 + 0.2\"' "
         "computes exactly, 'python -m nomorals.codews "
         "transform --operation beautify --format-in json "
         "--text '{\"a\":1}'' formats. Patch apply/commit/"
         "test/build stay on the workspace/runner surfaces.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "appid", "app_id"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def codews_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "codews",
            "error_kind": kind, "error": message,
            "provenance": "codews organ", **extra}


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
    """Read-only store census; creates/empties nothing."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    snapshot = ledger_dir / "snapshot.json"
    data_dir = home / "data"
    explanations = data_dir / "explanations.json"
    man_corpus = data_dir / "man_corpus.sqlite"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "plus explanations/man-corpus under "
                         "the home data dir; repos are never "
                         "opened by this surface",
        "journal_rows": 0, "snapshot_present": False,
        "explanations_present": False,
        "explanations_count": 0,
        "man_corpus_present": False}
    if any(p.is_symlink() for p in (
            home, ledger_dir, journal, snapshot, data_dir,
            explanations, man_corpus)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or snapshot.is_file()
            or explanations.is_file() or man_corpus.is_file()):
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    probe["explanations_present"] = explanations.is_file()
    probe["man_corpus_present"] = man_corpus.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
        if explanations.is_file():
            data = json.loads(
                explanations.read_text(encoding="utf-8"))
            rows = data.get("explanations") \
                if isinstance(data, dict) else None
            if not isinstance(rows, dict):
                raise ValueError("explanations shape")
            probe["explanations_count"] = len(rows)
        if man_corpus.is_file():
            with man_corpus.open("rb") as fh:
                if fh.read(16) != b"SQLite format 3\x00":
                    raise ValueError("man corpus header")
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


def codews_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in CODEWS_QUERY_ACTIONS:
        return _err("bad_input", "unknown codews action")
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
    if kw.get("latency_ms") is not None and (
            isinstance(kw["latency_ms"], bool)
            or not isinstance(kw["latency_ms"], (int, float))
            or not math.isfinite(float(kw["latency_ms"]))):
        return _err("bad_input", "latency_ms must be a number")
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
    name, detail = s("name"), s("detail")
    operation = s("operation").lower().replace("-", "_")
    format_in = s("format_in").lower()
    format_out = s("format_out").lower()
    diff = kw.pop("diff", None) or ""
    command_text = kw.pop("command_text", None) or ""
    profile_kind = s("profile_kind").lower()
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/codews ", "codews "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in CODEWS_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "compute",
                               "transform", "detect",
                               "explain_parse", "patch_review",
                               "patch_split", "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities",
                      "man_docs", "formats") and rest:
            act, contains = verb, rest
        elif verb == "compute" and rest:
            act, text = verb, rest
        elif verb == "explain_parse" and rest:
            act, command_text = verb, rest
        elif verb == "detect" and rest:
            act, text = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a codews command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in CODEWS_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a codews action in text")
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
    if act == "compute" and not (text or contains):
        return _err("bad_input",
                    "compute needs text (the question; a bare "
                    "number like 0 is a real question)")
    if act == "transform":
        if not text:
            return _err("bad_input", "transform needs text")
        if operation and operation not in _OPERATIONS:
            return _err("bad_input",
                        "operation must be beautify, minify, "
                        "validate, convert, fix or detect")
        if operation == "convert" and not format_out:
            return _err("bad_input",
                        "convert needs format_out")
    if act == "detect" and not text:
        return _err("bad_input", "detect needs text")
    if act == "explain_parse" and not (command_text or text):
        return _err("bad_input",
                    "explain_parse needs command_text")
    if act in ("patch_review", "patch_split") \
            and not (diff or text):
        return _err("bad_input",
                    f"{act} needs diff (unified diff text; "
                    "preview only, nothing is applied)")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "codews store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor", "compute",
                                 "transform")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "codews store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "codews",
            "action": act, "provenance": "codews organ"}
    from .department import CAPABILITIES, SPECIALISTS
    specialists = [spec.to_dict() for spec in SPECIALISTS]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in CODEWS_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.codews status",
                             "python -m nomorals.codews compute "
                             "\"0.1 + 0.2\""]}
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
    if act == "formats":
        from .textfmt import CODE_TARGETS, DATA_FORMATS, FORMATS
        items = [{"format": fmt,
                  "data_format": fmt in DATA_FORMATS}
                 for fmt in FORMATS]
        items += [{"format": fmt, "code_target": True}
                  for fmt in CODE_TARGETS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["format"].lower()]
        return {**base, **_page(items, limit, offset),
                "operations": list(_OPERATIONS)}
    if act == "man_docs":
        from .man_corpus import BUILTIN_DOCS
        items = [{"name": key} for key in sorted(BUILTIN_DOCS)]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(items, limit, offset),
                "reply": "Codews builtin man docs: names only "
                         "on the catalog surface."}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "actions": len(CODEWS_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads, no "
                                          "repo opened, nothing "
                                          "executed"},
                "reply": f"Codews: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless work over caller-supplied text.
    if act in ("compute", "transform", "detect",
               "explain_parse", "patch_review", "patch_split"):
        prior = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = str(home)
        try:
            if act == "compute":
                from .compute import compute_answer
                comp = compute_answer(text or contains)
                payload = {"ok": bool(comp.ok),
                           "result": comp.result,
                           "rung": comp.rung,
                           "steps": list(comp.steps or []),
                           "source": comp.source,
                           "error": comp.error}
                reply = (f"Codews compute: {comp.result} "
                         f"(rung {comp.rung})." if comp.ok else
                         "Codews compute: no rung could "
                         "compute that (named, never faked; "
                         "the Wolfram rung needs an AppID on "
                         "the organ surface).")
                return {**base,
                        "computation": _sanitize(payload, home),
                        "reply": reply}
            if act in ("transform", "detect"):
                from .textfmt import transform
                op = "detect" if act == "detect" \
                    else (operation or "beautify")
                result = transform(
                    text, operation=op,
                    format_in=format_in or "auto",
                    format_out=format_out or None)
                payload = {
                    "ok": bool(result.ok), "text": result.text,
                    "format_in": result.format_in,
                    "format_out": result.format_out,
                    "diagnostics": [
                        {"line": d.line, "col": d.col,
                         "message": d.message, "kind": d.kind}
                        for d in result.diagnostics],
                    "error": result.error}
                return {**base,
                        "transform": _sanitize(payload, home),
                        "reply": f"Codews {op}: "
                                 f"{result.format_in} -> "
                                 f"{result.format_out}, "
                                 f"{'ok' if result.ok else 'failed'}"
                                 " (diagnostics located, "
                                 "never guessed)."}
            if act == "explain_parse":
                from .explain import parse_bash
                fragments = parse_bash(command_text or text)
                items = [{"token": frag.token,
                          "role": frag.role,
                          "detail": frag.detail,
                          "unknown": bool(frag.unknown)}
                         for frag in fragments]
                return {**base,
                        **_page(_sanitize(items, home),
                                limit, offset),
                        "reply": f"Codews explain_parse: "
                                 f"{len(items)} fragment(s), "
                                 "parsed only — nothing "
                                 "executed."}
            from .patch import review_patch, split_patch
            if act == "patch_review":
                review = review_patch(diff or text)
                files = review.get("files") or []
                if not files:
                    return _err("bad_input",
                                "diff has no file sections")
                return {**base,
                        **_page(_sanitize(files, home),
                                limit, offset),
                        "totals": review.get("totals") or {},
                        "reply": "Codews patch_review: "
                                 f"{len(files)} file(s), "
                                 "preview only — nothing "
                                 "applied."}
            parts = split_patch(diff or text)
            if not parts:
                return _err("bad_input",
                            "diff has no file sections")
            items = [{"name": key, "chars": len(value)}
                     for key, value in sorted(parts.items())]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Codews patch_split: "
                             f"{len(items)} file section(s), "
                             "counts only — diff text is "
                             "never echoed back."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"codews organ failed "
                        f"({type(exc).__name__})")
        finally:
            if prior is None:
                os.environ.pop("NM_HOME", None)
            else:
                os.environ["NM_HOME"] = prior

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Codews store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "codews",
                                "capabilities": list(CAPABILITIES)},
                    "reply": "Codews department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Codews health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Codews doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = _sanitize(
                dept.codews_sizing(profile_kind), home)
            return {**base,
                    "sizing": {**sizing,
                               "requested_workers": workers,
                               "workers_zero": "sized to the "
                                               "work, owner-"
                                               "unlimited width"},
                    "reply": "Codews sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Codews learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Codews QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_codews_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_test(), home)
            return {**base, "proof": payload,
                    "reply": "Codews standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic jobs + lanes + "
                             "learning in the scoped home; "
                             "no repo, network or key)."}
    except OSError:
        return _err("unavailable", "codews store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"codews organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown codews action")


def format_codews_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Codews: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Codews {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("format")
                         or item.get("token", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Codews: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Codews {act}: ok"


__all__ = ["CODEWS_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "codews_is_write", "codews_query",
           "format_codews_query"]
