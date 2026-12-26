"""Native parity query: one validated composition.

Wave 287. Delegates to the native organ: kernel status
(vecsim/mlptrain/bpe/memextract + biometric, honest
verified/unverified), parallel batch lanes (top-k, dot,
normalize, BPE encode, memory extraction), parity verification,
benchmark, profile-aware sizing, and the department corporation
(specialists, metrics, learning, QA, standalone proof).
Catalog reads (status/home/actions/help/specialists/
capabilities/catalog) create nothing and answer counts/
catalogue only; vector/text content, filters and every write
are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.native`` (legacy
demo|doctor|health|json|verify verbs preserved) and plain
``native <verb>`` delegation land here; the brain
``native_department`` tool delegates parity verbs here too.
Building/provisioning kernels and quarantine/reset stay on
the build/recovery surfaces — this query never builds,
provisions, quarantines or resets anything, and says so
instead of faking it.

Honest provenance: dot/normalize/topk/bpe_encode/mem_extract
are stateless over caller-supplied rows (native kernel when
built, pure-Python reference otherwise — same answers, backend
named; a ``None`` BPE/mem leg is the honest fallback signal,
never flattered into a result). Outcomes land in the shared
department-learning ledger under ``<home>/department_learning/``
plus the durable metrics snapshot ``<home>/native/``. A
missing store reads empty and is labelled missing — reads
never create it; writes create it. A corrupt ledger/metrics
file is named by scoped ``store``, blocks writes, and is
never emptied or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
``k`` 0 (no hits asked, none returned), a zero vector
(normalize returns it unchanged) and ``workers`` 0 (sized to
the work, owner-unlimited width) are real values, never
dropped as falsy; benchmark ``n``/``dim`` 0 are named bad
input, never defaulted. Validation runs before any store
touch; no absolute path, tenant/owner id, filter text or
library/compiler path is echoed, and organ errors that quote
caller input are re-named generically here.

Controls audit (no moral/artificial limits): nothing filters
what vectors, words or texts the owner computes over; lane
width and batch size are owner-set without ceiling. What
remains is owner sovereignty / anti-hijack / reliability
only: tenant+owner scoping, symlink/corrupt-store refusal,
strict types (a bare string is never a vector/word/text row
and is never char-split, ``"false"`` is never a success
verdict, bool is never a number).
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
         "sizing", "kernels", "dot", "normalize", "topk",
         "bpe_encode", "mem_extract")
WRITES = ("outcome_record", "proof", "verify", "benchmark",
          "command", "dispatch")
NATIVE_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "kernel_status": "kernels", "status_kernels": "kernels",
            "mem": "mem_extract", "extract": "mem_extract",
            "bpe": "bpe_encode", "encode": "bpe_encode",
            "list": "specialists"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "slot", "vector", "vectors", "matrix", "queries",
           "pairs", "words", "merges", "texts", "k", "n", "dim",
           "success", "latency_ms", "workers", "home",
           "tenant_id", "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "slot", "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "kernels", "outcome_record", "proof",
                "verify", "benchmark"}
_HELP = ("Native: Devon's C++ accelerator corporation — "
         "vecsim/mlptrain/bpe/memextract kernels with honest "
         "verified/unverified labels and a pure-Python "
         "reference that always answers. "
         "'python -m nomorals.native status' counts, "
         "'python -m nomorals.native kernels' kernel state, "
         "'python -m nomorals.native dot --pairs "
         "'[[[1,2],[3,4]]]' computes. Building/quarantine "
         "stay on the build/recovery surfaces.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "store", "lib_dir", "library",
               "compiler", "checksum"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def native_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "native",
            "error_kind": kind, "error": message,
            "provenance": "native organ", **extra}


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
    native_dir = home / "native"
    metrics_file = native_dir / "department-metrics.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "plus native metrics snapshot under "
                         "the home; kernel libraries live "
                         "beside the package and are never "
                         "opened for writing here",
        "journal_rows": 0, "snapshot_present": False,
        "metrics_present": False}
    if any(p.is_symlink() for p in (
            home, ledger_dir, journal, snapshot, native_dir,
            metrics_file)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or snapshot.is_file()
            or metrics_file.is_file()):
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    probe["metrics_present"] = metrics_file.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
        if metrics_file.is_file():
            json.loads(metrics_file.read_text(encoding="utf-8"))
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


def _vector(row: Any) -> list[float] | None:
    """Strict vector row, or None (bare string never char-split)."""
    if isinstance(row, (str, bytes, dict)) \
            or not isinstance(row, (list, tuple)):
        return None
    out = []
    for value in row:
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(float(value)):
            return None
        out.append(float(value))
    return out


def _vectors(rows: Any) -> list[list[float]] | None:
    if isinstance(rows, (str, bytes, dict)) \
            or not isinstance(rows, (list, tuple)):
        return None
    out = []
    for row in rows:
        vec = _vector(row)
        if vec is None:
            return None
        out.append(vec)
    return out


def _strings(rows: Any) -> list[str] | None:
    if isinstance(rows, (str, bytes, dict)) \
            or not isinstance(rows, (list, tuple)) \
            or any(not isinstance(r, str) for r in rows):
        return None
    return list(rows)


def native_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in NATIVE_QUERY_ACTIONS:
        return _err("bad_input", "unknown native action")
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
    for key in ("limit", "offset", "workers", "k", "n", "dim"):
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
    k = kw.pop("k", None)
    if k is not None and k < 0:
        return _err("bad_input",
                    "k must be at least 0 (0 = no hits asked)")
    bench_n = kw.pop("n", None)
    bench_dim = kw.pop("dim", None)
    for label, val in (("n", bench_n), ("dim", bench_dim)):
        if val is not None and val < 1:
            return _err("bad_input",
                        f"{label} must be at least 1 (0 is "
                        "named, never defaulted)")
    success = kw.pop("success", None)
    raw_rows = {key: kw.pop(key, None) for key in (
        "vector", "vectors", "matrix", "queries", "pairs",
        "words", "merges", "texts")}

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name, detail, slot = s("name"), s("detail"), s("slot")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/native ", "native "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in NATIVE_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "dot",
                               "normalize", "topk", "bpe_encode",
                               "mem_extract", "outcome_record",
                               "benchmark")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities") and rest:
            act, contains = verb, rest
        elif verb == "mem_extract" and rest:
            act, raw_rows["texts"] = verb, [rest]
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a native command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in NATIVE_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a native action in text")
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
    pairs = matrix = queries = vectors = None
    words = texts = None
    merges: list[tuple[str, str]] | None = None
    if act == "dot":
        raw = raw_rows["pairs"]
        if isinstance(raw, (str, bytes, dict)) \
                or not isinstance(raw, (list, tuple)) or not raw:
            return _err("bad_input",
                        "dot needs pairs (a list of [a, b] "
                        "vector pairs; a bare string is never "
                        "char-split)")
        pairs = []
        for row in raw:
            if isinstance(row, (str, bytes, dict)) \
                    or not isinstance(row, (list, tuple)) \
                    or len(row) != 2:
                return _err("bad_input",
                            "each dot pair must be [a, b] vectors")
            left, right = _vector(row[0]), _vector(row[1])
            if left is None or right is None \
                    or len(left) != len(right):
                return _err("bad_input",
                            "dot pair vectors must be equal-"
                            "length number lists (bool is "
                            "never a number)")
            pairs.append((left, right))
    if act == "normalize":
        vectors = _vectors(raw_rows["vectors"]
                           if raw_rows["vectors"] is not None
                           else ([raw_rows["vector"]]
                                 if raw_rows["vector"] is not None
                                 else None))
        if not vectors:
            return _err("bad_input",
                        "normalize needs vectors (a list of "
                        "number lists; a bare string is "
                        "never a vector)")
    if act == "topk":
        matrix = _vectors(raw_rows["matrix"])
        queries = _vectors(raw_rows["queries"]
                           if raw_rows["queries"] is not None
                           else ([raw_rows["vector"]]
                                 if raw_rows["vector"] is not None
                                 else None))
        if not matrix or not queries:
            return _err("bad_input",
                        "topk needs matrix and queries "
                        "(lists of number lists)")
        dim0 = len(matrix[0])
        if dim0 == 0 or any(len(r) != dim0 for r in matrix) \
                or any(len(q) != dim0 for q in queries):
            return _err("bad_input",
                        "topk matrix/query rows must share "
                        "one non-zero dimension (ragged "
                        "named, never padded)")
    if act == "bpe_encode":
        words = _strings(raw_rows["words"])
        raw_merges = raw_rows["merges"]
        if not words:
            return _err("bad_input",
                        "bpe_encode needs words (a list of "
                        "strings; a bare string is never "
                        "char-split)")
        if raw_merges is None:
            merges = []
        elif isinstance(raw_merges, (str, bytes, dict)) \
                or not isinstance(raw_merges, (list, tuple)):
            return _err("bad_input",
                        "merges must be a list of [left, "
                        "right] string pairs")
        else:
            merges = []
            for row in raw_merges:
                if isinstance(row, (str, bytes, dict)) \
                        or not isinstance(row, (list, tuple)) \
                        or len(row) != 2 \
                        or not all(isinstance(x, str)
                                   for x in row):
                    return _err("bad_input",
                                "each merge must be a "
                                "[left, right] string pair")
                merges.append((row[0], row[1]))
    if act == "mem_extract":
        texts = _strings(raw_rows["texts"]
                         if raw_rows["texts"] is not None
                         else ([text] if text else None))
        if not texts:
            return _err("bad_input",
                        "mem_extract needs texts (a list of "
                        "strings; a bare string is never "
                        "char-split)")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "native store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "native store is damaged; refusing to "
                    "write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "native",
            "action": act, "provenance": "native organ"}
    from .department import CAPABILITIES, SPECIALISTS
    specialists = [{"name": key, **spec}
                   for key, spec in SPECIALISTS.items()]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in NATIVE_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.native status",
                             "python -m nomorals.native kernels"]}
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
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "actions": len(NATIVE_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads, no "
                                          "kernel built or "
                                          "probed"},
                "reply": f"Native: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller rows.
    if act in ("dot", "normalize", "topk", "bpe_encode",
               "mem_extract"):
        from . import department as dept
        try:
            if act == "dot":
                results = dept.dot_batch(pairs, workers=workers)
                items = [{"index": i, "dot": round(v, 6)}
                         for i, v in enumerate(results)]
                reply = f"Native dot: {len(items)} pair(s)."
            elif act == "normalize":
                results = dept.normalize_batch(
                    vectors, workers=workers)
                items = [{"index": i,
                          "vector": [round(v, 6) for v in row]}
                         for i, row in enumerate(results)]
                reply = (f"Native normalize: {len(items)} "
                         "vector(s) (zero vector unchanged).")
            elif act == "topk":
                hits = dept.topk_batch(
                    matrix, queries, k if k is not None else 10,
                    workers=workers)
                items = [{"query": i,
                          "hits": [{"score": round(score, 6),
                                    "index": index}
                                   for score, index in row]}
                         for i, row in enumerate(hits)]
                reply = (f"Native topk: {len(items)} "
                         f"quer{'y' if len(items) == 1 else 'ies'}"
                         f", k={k if k is not None else 10}.")
            elif act == "bpe_encode":
                import array as _array
                from . import bpe_pack_stream
                stream = bpe_pack_stream(merges or [])
                encoded = dept.bpe_encode_batch(
                    words, _array.array("i", stream),
                    workers=workers)
                items = [{"word": word, "symbols": symbols,
                          "fallback": symbols is None}
                         for word, symbols in zip(words, encoded)]
                reply = (f"Native bpe_encode: {len(items)} "
                         "word(s); null symbols = honest "
                         "fallback signal, run the reference.")
            else:
                extracted = dept.mem_batch(texts, workers=workers)
                items = []
                for i, row in enumerate(extracted):
                    items.append({
                        "index": i,
                        "memories": None if row is None else [
                            {"kind": kind,
                             "importance": importance,
                             "content": content, "tags": tags}
                            for kind, importance, content, tags
                            in row],
                        "fallback": row is None})
                reply = (f"Native mem_extract: {len(items)} "
                         "text(s); null = honest fallback "
                         "signal, run the reference.")
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"native organ failed "
                        f"({type(exc).__name__})")
        return {**base, **_page(_sanitize(items, home),
                                limit, offset),
                "reply": reply}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Native store: {probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "native",
                                "capabilities": list(CAPABILITIES)},
                    "reply": "Native department: "
                             f"{len(specialists)} specialists."}
        if act == "kernels":
            payload = _sanitize(
                dept.kernel_status(workers=workers), home)
            kernels = payload.get("kernels") or {}
            items = [{"name": key, **block}
                     for key, block in kernels.items()
                     if isinstance(block, dict)]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["name"].lower()]
            return {**base, **_page(items, limit, offset),
                    "kernels": payload,
                    "reply": "Native kernels: "
                             + ", ".join(
                                 f"{i['name']}="
                                 f"{i.get('backend', 'unknown')}/"
                                 f"{i.get('verification', 'unverified')}"
                                 for i in items)
                             + " (loaded is not verified)."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Native health: "
                             f"{payload.get('status', 'unknown')}"
                             f", store {probe['state']}."}
        if act == "doctor":
            qa = _sanitize(dept.qa_self_check(), home)
            payload = {"ok": bool(qa.get("ok")), "qa": qa,
                       "health": _sanitize(dept.health(), home)}
            return {**base, "doctor": payload,
                    "reply": "Native doctor: "
                             f"{'ok' if payload['ok'] else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            return {**base,
                    "sizing": {"workers": dept.resolve_workers(
                                   workers),
                               "owner_override_env":
                                   "NM_NATIVE_WORKERS",
                               "capability_invariant": True},
                    "reply": "Native sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Native learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Native QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                "native", name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "verify":
            payload = _sanitize(
                dept.verify_kernels(workers=workers), home)
            return {**base, "verification": payload,
                    "reply": "Native verify: "
                             f"{payload.get('status', 'unknown')} "
                             "(unverified is never success; "
                             "nothing built or quarantined "
                             "beyond a measured parity failure)."}
        if act == "benchmark":
            from . import benchmark as _benchmark
            payload = _sanitize(_benchmark(
                n=bench_n if bench_n is not None else 200,
                dim=bench_dim if bench_dim is not None else 32),
                home)
            return {**base, "benchmark": payload,
                    "reply": "Native benchmark: "
                             f"{payload.get('status', 'unknown')}"
                             f", backend "
                             f"{payload.get('backend', 'unknown')}"
                             " (fallback agreement is not "
                             "native verification)."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(full=False), home)
            return {**base, "proof": payload,
                    "reply": "Native standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (light proof: QA + batch lanes + "
                             "honest labels in an isolated home; "
                             "full build leg stays on "
                             "python -m nomorals.native demo)."}
    except OSError:
        return _err("unavailable", "native store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"native organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown native action")


def format_native_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Native: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Native {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("word")
                         or item.get("index", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Native: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Native {act}: ok"


__all__ = ["GET_READS", "NATIVE_QUERY_ACTIONS", "READS",
           "WRITES", "format_native_query", "native_is_write",
           "native_query"]
