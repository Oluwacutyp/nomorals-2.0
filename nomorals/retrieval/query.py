"""Retrieval parity query: one validated composition.

Wave 275. Delegates to the retrieval organ: the one spine
(tokenize/embed/keyword+semantic/RRF fuse/MMR rerank), ingestion
chunking, the durable index, qrels evaluation, registered caps
and the department corporation (specialists, lanes, metrics,
learning, QA, standalone proof). Catalog reads (status/home/
actions/help/specialists/capabilities/catalog) create nothing
and answer counts/catalogue only; document content, queries,
filters and every write are POST-only at the endpoint and fail
closed without tenant_id + owner_id. ``python -m
nomorals.retrieval`` (legacy demo/doctor/health/json shapes
preserved), ``nm retrieval <action>`` and the existing
``retrieval``/``retrieval_department`` brain tools (new parity
verbs; legacy verb shapes preserved) delegate here.

Honest provenance: the parity index store is
``<home>/retrieval/index.json`` (the organ's schema-versioned
atomic index; the legacy ``NM_RETRIEVAL_INDEX`` tool override is
not honoured on this surface, named rather than silently
diverging across tenants) and outcomes land in the shared
department-learning ledger. A missing index reads empty and is
labelled missing — reads never create it; ``upsert`` creates
it. A corrupt index is named by scoped ``store``, blocks
scoped reads/writes, and is never emptied, overwritten or
quarantined away by this surface (a valid backup is named as
recovery_available, never silently restored over the bytes);
a symlinked index/home is refused for actions that touch it.
A blank NM_HOME never means the working directory. ``top`` 0
= all candidates, ``chunk_chars`` 0 = unbounded,
``chunk_overlap``/``min_score``/``latency_ms`` 0 are real,
``workers`` 0 = sized to the work (owner-unlimited width).
Validation runs before any store touch; no absolute path,
tenant/owner id, document id or query/filter text is echoed
in errors or catalog reads.

Controls audit (no moral/artificial limits): nothing gates the
owner's documents, queries or corpus size; caps stay
owner-registered with 0 = unlimited. What remains is owner
sovereignty / anti-hijack / reliability only: tenant+owner
scoping, symlink/corrupt-store refusal, strict types (a bare
string is never char-split into queries/docs/texts/rankings,
``"false"`` is never a success/diversify/replace verdict, bool
is never a count).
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
         "backends", "caps", "documents", "document", "search",
         "batch_search", "tokenize", "chunk", "embed", "fuse",
         "rerank", "evaluate", "export")
WRITES = ("upsert", "upsert_many", "remove", "clear", "import",
          "outcome_record", "proof", "command", "dispatch")
RETRIEVAL_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "list": "documents", "index_list": "documents",
            "get": "document", "show": "document",
            "index_get": "document", "stats": "store",
            "index_stats": "store", "index_doctor": "doctor",
            "index_upsert": "upsert",
            "index_upsert_many": "upsert_many",
            "index_remove": "remove", "delete": "remove",
            "index_clear": "clear", "index_export": "export",
            "index_import": "import"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "doc_id", "id", "doc", "docs", "queries", "texts",
           "qrels", "rankings", "weights", "items", "payload",
           "mode", "success", "diversify", "replace", "chunk",
           "latency_ms", "min_score", "mmr_lambda", "top", "k",
           "chunk_chars", "chunk_overlap", "workers", "home",
           "tenant_id", "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "doc_id", "id", "mode", "tenant_id", "owner_id",
        "actor_id"}
_BOOL = {"success", "diversify", "replace", "chunk"}
_INT = {"limit", "offset", "workers", "top", "k", "chunk_chars",
        "chunk_overlap"}
_NUM = {"latency_ms", "min_score", "mmr_lambda"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "doctor", "documents", "document",
                "search", "batch_search", "evaluate", "export",
                "upsert", "upsert_many", "remove", "clear",
                "import", "health", "metrics", "learning",
                "qa", "outcome_record", "proof"}
# Pure-caller-corpus actions never need the durable index.
_CALLER = {"tokenize", "chunk", "embed", "fuse", "rerank"}
_HELP = ("Retrieval: Devon's one search spine — tokenize, "
         "embed, hybrid keyword+semantic search, RRF fusion, "
         "MMR rerank, chunking and a durable index. 'python "
         "-m nomorals.retrieval status' counts, 'nm retrieval "
         "documents' lists indexed documents, 'nm retrieval "
         "search <words>' searches the index.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def retrieval_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "retrieval",
            "error_kind": kind, "error": message,
            "provenance": "retrieval organ", **extra}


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


def _index_path(home: Path) -> Path:
    return home / "retrieval" / "index.json"


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only index census; creates/empties nothing."""
    path = _index_path(home)
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "retrieval index under the home",
        "documents": 0, "backup_present": False,
        "recovery_available": False}
    if any(p.is_symlink()
           for p in (home, home / "retrieval", path)):
        probe["state"] = "symlink"
        return probe
    backup = path.with_suffix(path.suffix + ".bak")
    probe["backup_present"] = backup.is_file() \
        and not backup.is_symlink()
    if not path.is_file():
        return probe
    probe["present"] = True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(
                data.get("documents"), dict):
            docs = data["documents"]
            if any(not isinstance(v, dict) for v in docs.values()):
                raise ValueError("index documents must be objects")
            probe["documents"] = len(docs)
        elif isinstance(data, dict) and isinstance(
                data.get("documents"), list):
            if any(not isinstance(v, dict)
                   for v in data["documents"]):
                raise ValueError("index documents must be objects")
            probe["documents"] = len(data["documents"])
        elif isinstance(data, list):
            if any(not isinstance(v, dict) for v in data):
                raise ValueError("index documents must be objects")
            probe["documents"] = len(data)
        elif isinstance(data, dict):
            if any(not isinstance(v, dict) for v in data.values()):
                raise ValueError("index documents must be objects")
            probe["documents"] = len(data)
        else:
            raise ValueError("index is not an object or list")
    except (OSError, ValueError, UnicodeDecodeError):
        probe["state"] = "corrupt"
        probe["corrupt"] = True
        if probe["backup_present"]:
            try:
                json.loads(backup.read_text(encoding="utf-8"))
                probe["recovery_available"] = True
            except (OSError, ValueError, UnicodeDecodeError):
                pass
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


def _str_list(value: Any, key: str) -> list[str] | dict[str, Any]:
    if isinstance(value, str) or not isinstance(
            value, (list, tuple)) or any(
            not isinstance(v, str) for v in value):
        return _err("bad_input",
                    f"{key} must be a list of strings, "
                    "never a bare string")
    return list(value)


def _doc_list(value: Any, key: str) -> list | dict[str, Any]:
    if isinstance(value, (str, dict)) or not isinstance(
            value, (list, tuple)):
        return _err("bad_input",
                    f"{key} must be a list of documents, "
                    "never a bare string")
    for row in value:
        if not isinstance(row, dict):
            return _err("bad_input",
                        f"{key} entries must be documents")
        for field in ("id", "text"):
            if field in row and row[field] is not None \
                    and not isinstance(row[field], str):
                return _err("bad_input",
                            f"document {field} must be a string")
    return [dict(row) for row in value]


def retrieval_query(action: Any = "status", *,
                    context: Any = None,
                    **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in RETRIEVAL_QUERY_ACTIONS:
        return _err("bad_input", "unknown retrieval action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _BOOL & set(kw):
        if kw[key] is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in _INT & set(kw):
        if kw[key] is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _NUM & set(kw):
        if kw[key] is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    lists: dict[str, Any] = {}
    for key in ("queries", "texts"):
        value = kw.pop(key, None)
        if value is not None:
            value = _str_list(value, key)
            if isinstance(value, dict):
                return value
        lists[key] = value
    docs_in = kw.pop("docs", None)
    if docs_in is not None:
        docs_in = _doc_list(docs_in, "docs")
        if isinstance(docs_in, dict):
            return docs_in
    doc_in = kw.pop("doc", None)
    if doc_in is not None:
        checked = _doc_list([doc_in], "doc")
        if isinstance(checked, dict):
            return checked
        doc_in = checked[0]
    qrels = kw.pop("qrels", None)
    if qrels is not None:
        if not isinstance(qrels, dict):
            return _err("bad_input",
                        "qrels must map query to document ids")
        clean_qrels: dict[str, list[str]] = {}
        for q, ids in qrels.items():
            if not isinstance(q, str):
                return _err("bad_input", "qrels keys must be strings")
            checked_ids = _str_list(ids, "qrels values")
            if isinstance(checked_ids, dict):
                return checked_ids
            clean_qrels[q] = checked_ids
        qrels = clean_qrels
    rankings = kw.pop("rankings", None)
    if rankings is not None:
        if isinstance(rankings, str) or not isinstance(
                rankings, (list, tuple)):
            return _err("bad_input",
                        "rankings must be a list of rankings, "
                        "never a bare string")
        clean_rankings = []
        for row in rankings:
            checked_row = _str_list(row, "rankings entries")
            if isinstance(checked_row, dict):
                return checked_row
            clean_rankings.append(checked_row)
        rankings = clean_rankings
    weights = kw.pop("weights", None)
    if weights is not None:
        if isinstance(weights, (str, bool)) or not isinstance(
                weights, (list, tuple)) or any(
                isinstance(w, bool)
                or not isinstance(w, (int, float))
                or not math.isfinite(float(w)) for w in weights):
            return _err("bad_input",
                        "weights must be a list of numbers")
        weights = [float(w) for w in weights]
    items_in = kw.pop("items", None)
    if items_in is not None:
        checked_items = _doc_list(items_in, "items")
        if isinstance(checked_items, dict):
            return checked_items
        for row in checked_items:
            if "score" in row and row["score"] is not None and (
                    isinstance(row["score"], bool)
                    or not isinstance(row["score"], (int, float))
                    or not math.isfinite(float(row["score"]))):
                return _err("bad_input",
                            "item score must be a number")
            if "key" in row and row["key"] is not None \
                    and not isinstance(row["key"], str):
                return _err("bad_input", "item key must be a string")
        items_in = checked_items
    payload = kw.pop("payload", None)
    if payload is not None and not isinstance(payload, (dict, list)):
        return _err("bad_input",
                    "payload must be an object or a list")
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
    top = kw.pop("top", None)
    if top is not None and top < 0:
        return _err("bad_input",
                    "top must be at least 0 (0 = all candidates)")
    k_val = kw.pop("k", None)
    if k_val is not None and k_val < 1:
        return _err("bad_input", "k must be at least 1")
    chunk_chars = kw.pop("chunk_chars", None)
    if chunk_chars is not None and chunk_chars < 0:
        return _err("bad_input",
                    "chunk_chars must be at least 0 "
                    "(0 = unbounded)")
    chunk_overlap = kw.pop("chunk_overlap", None)
    if chunk_overlap is not None and chunk_overlap < 0:
        return _err("bad_input", "chunk_overlap must be at least 0")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    min_score = kw.pop("min_score", None)
    mmr_lambda = kw.pop("mmr_lambda", None)
    success = kw.pop("success", None)
    diversify = kw.pop("diversify", None) or False
    replace = kw.pop("replace", None) or False
    chunk_flag = kw.pop("chunk", None) or False

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    query_text = s("query") or text
    contains = s("contains")
    name, detail = s("name"), s("detail")
    doc_id = s("doc_id") or s("id")
    mode = s("mode") or "hybrid"
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    if mode not in ("hybrid", "keyword", "semantic"):
        return _err("bad_input",
                    "mode must be hybrid, keyword or semantic")

    if act == "command":
        lowered = text.strip()
        for prefix in ("/retrieval ", "retrieval "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in RETRIEVAL_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "search",
                               "tokenize", "chunk", "embed",
                               "document", "remove", "upsert",
                               "upsert_many", "clear", "import",
                               "outcome_record", "batch_search",
                               "evaluate", "fuse", "rerank")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("search", "tokenize", "chunk", "embed") \
                and rest:
            act, text, query_text = verb, rest, rest
        elif verb in ("document", "remove") and rest:
            act, doc_id = verb, rest.split()[0]
        elif verb in ("specialists", "capabilities", "documents") \
                and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a retrieval command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in RETRIEVAL_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a retrieval action in text")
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
    if act in ("search",) and not query_text:
        return _err("bad_input", "search needs a query")
    if act == "batch_search" and not lists["queries"]:
        return _err("bad_input", "batch_search needs queries")
    if act in ("tokenize", "chunk") and not text \
            and docs_in is None:
        return _err("bad_input", f"{act} needs text or docs")
    if act == "embed" and not text and not lists["texts"]:
        return _err("bad_input", "embed needs text or texts")
    if act == "fuse" and not rankings:
        return _err("bad_input", "fuse needs rankings")
    if act == "rerank" and not items_in:
        return _err("bad_input", "rerank needs items")
    if act == "evaluate" and not qrels:
        return _err("bad_input", "evaluate needs qrels")
    if act in ("document", "remove") and not doc_id:
        return _err("bad_input", f"{act} needs a document id")
    if act == "upsert" and doc_in is None and not (doc_id and text):
        return _err("bad_input",
                    "upsert needs a document or id and text")
    if act == "upsert_many" and docs_in is None:
        return _err("bad_input", "upsert_many needs docs")
    if act == "import" and payload is None:
        return _err("bad_input", "import needs a payload")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    _caller_search = act == "search" and docs_in is not None
    if act in _STORE_TOUCH and not _caller_search \
            and probe["state"] == "symlink":
        return _err("refused",
                    "retrieval index must not be a symlink")
    if probe["corrupt"] and act in _STORE_TOUCH \
            and not _caller_search \
            and act not in ("store", "health", "metrics",
                            "learning"):
        return _err("unavailable",
                    "retrieval index is damaged; refusing to "
                    "read or write over corruption or empty/"
                    "overwrite it (store names the damage)")
    base = {"ok": True, "department": "retrieval", "action": act,
            "provenance": "retrieval organ"}
    from .department import SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in RETRIEVAL_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.retrieval status",
                             "nm retrieval documents",
                             "nm retrieval search <words>"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [{"specialist": n, **spec}
                 for n, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import CAPABILITIES
        items = [{"capability": c} for c in CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "actions": len(RETRIEVAL_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "documents": probe["documents"],
                          "verification": "catalog counts only; "
                                          "no index created on "
                                          "catalog reads"},
                "reply": f"Retrieval: {len(SPECIALISTS)} "
                         f"specialists, {probe['documents']} "
                         f"document(s), store {probe['state']}."}
    if act == "caps":
        from .caps import RETRIEVAL_CAPS
        items = [{"cap": env, "default": default,
                  "description": what, "protective": protective,
                  "zero": "unlimited"}
                 for env, default, what, protective
                 in RETRIEVAL_CAPS]
        return {**base, **_page(items, limit, offset),
                "reply": "Retrieval caps: owner-registered, "
                         "0 = unlimited."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Retrieval store: {probe['state']}, "
                             f"{probe['documents']} document(s)."}
        if act == "department":
            items = [{"specialist": n, **spec}
                     for n, spec in SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset),
                    "catalog": {"department": "retrieval",
                                "specialists": SPECIALISTS},
                    "reply": "Retrieval department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload_h = _sanitize(dept.health(), home)
            return {**base, "health": payload_h,
                    "reply": "Retrieval health: "
                             f"{payload_h.get('status', 'unknown')}, "
                             f"store {probe['state']}."}
        if act == "doctor":
            payload_d = _sanitize(dept.qa_self_check(), home)
            return {**base, "doctor": payload_d,
                    "store_state": probe["state"],
                    "reply": "Retrieval doctor: "
                             f"{'ok' if payload_d.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "backends":
            payload_b = _sanitize(dept.backend_status(), home)
            return {**base, "backends": payload_b,
                    "reply": "Retrieval backends: hash embedder "
                             "floor, model embedder unprobed."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Retrieval learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload_q = _sanitize(dept.qa_self_check(), home)
            checks = payload_q.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload_q,
                    "reply": "Retrieval QA: "
                             f"{'ok' if payload_q.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "tokenize":
            from .spine import tokenize
            tokens = tokenize(text)
            items = [{"token": t} for t in tokens]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Tokenized: {len(tokens)} token(s)."}
        if act == "chunk":
            from .chunking import chunk_documents, chunk_text
            max_chars = 1200 if chunk_chars is None else chunk_chars
            overlap = 150 if chunk_overlap is None else chunk_overlap
            if docs_in is not None:
                result = chunk_documents(
                    docs_in, max_chars=max_chars,
                    overlap_chars=overlap, workers=workers)
                items = _sanitize(result["documents"], home)
                return {**base, **_page(items, limit, offset),
                        "errors": result["errors"],
                        "reply": f"Chunked: {len(items)} "
                                 "passage(s)."}
            chunks = chunk_text(text, max_chars=max_chars,
                                overlap_chars=overlap,
                                parent_id=doc_id)
            items = [c.to_dict() for c in chunks]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Chunked: {len(items)} passage(s)."}
        if act == "embed":
            from .spine import RetrievalSpine
            texts = lists["texts"] or [text]
            vecs = RetrievalSpine().embed_docs(texts)
            return {**base, "dimensions": len(vecs[0]) if vecs else 0,
                    "vectors": vecs,
                    "reply": f"Embedded {len(texts)} text(s)."}
        if act == "fuse":
            from .spine import rrf_fuse
            fused = rrf_fuse(rankings, k=k_val or 60,
                             weights=weights)
            items = [{"key": key, "score": round(score, 6)}
                     for key, score in sorted(
                         fused.items(),
                         key=lambda kv: (-kv[1], kv[0]))]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Fused: {len(items)} key(s)."}
        if act == "rerank":
            from .spine import Hit, mmr_rerank
            hits_in = [Hit(key=str(d.get("key") or d.get("id") or ""),
                           text=str(d.get("text") or ""),
                           score=float(d.get("score") or 0.0))
                       for d in items_in]
            out_hits = mmr_rerank(
                hits_in, top=5 if top is None else top,
                lambda_=0.6 if mmr_lambda is None else mmr_lambda)
            items = [h.to_dict() for h in out_hits]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Reranked: {len(items)} hit(s)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload_p = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload_p,
                    "reply": "Retrieval standalone proof: "
                             f"{'ok' if payload_p.get('ok') else 'FAILED'}"
                             " (synthetic corpus; proof of the "
                             "organ, not of a live index)."}

        # Durable-index actions. A missing index reads empty and
        # creates nothing; caller-corpus search never touches it.
        from .index import RetrievalIndex
        if act == "search" and docs_in is not None:
            from .spine import RetrievalSpine
            hits = RetrievalSpine().search(
                query_text, docs_in,
                top=5 if top is None else top, mode=mode,
                min_score=min_score, diversify=diversify)
            items = _sanitize([h.to_dict() for h in hits], home)
            return {**base, **_page(items, limit, offset),
                    "mode": mode, "corpus": "caller",
                    "reply": f"Search: {len(items)} hit(s)."}
        if probe["state"] == "missing" and act in (
                "documents", "document", "search",
                "batch_search", "evaluate", "export"):
            if act == "document":
                return _err("not_found", "no such document",
                            store_state="missing")
            empty: dict[str, Any] = {**base, "store_state": "missing"}
            if act in ("documents", "search"):
                empty.update(_page([], limit, offset))
            elif act == "batch_search":
                empty["results"] = [
                    {"ok": True, "hits": []}
                    for _ in lists["queries"]]
            elif act == "evaluate":
                empty["evaluation"] = {
                    "queries": len(qrels), "scored_queries": 0,
                    "recall_at_k": None, "mrr": None,
                    "ndcg_at_k": None}
            elif act == "export":
                empty["export"] = {"version": 1, "documents": []}
            empty["reply"] = ("Retrieval index is missing; "
                              "reads empty, nothing created.")
            return empty
        index = RetrievalIndex(_index_path(home))
        if act == "documents":
            rows = index.list()
            if contains:
                needle = contains.lower()
                rows = [r for r in rows
                        if needle in str(r.get("id", "")).lower()]
            items = _sanitize(rows, home)
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Documents: {len(items)} indexed."}
        if act == "document":
            row = index.get(doc_id)
            if row is None:
                return _err("not_found", "no such document")
            return {**base, "document": _sanitize(row, home),
                    "reply": "Document found."}
        if act == "search":
            hits = index.search(
                query_text, top=5 if top is None else top,
                mode=mode, min_score=min_score,
                diversify=diversify)
            items = _sanitize(hits, home)
            return {**base, **_page(items, limit, offset),
                    "mode": mode, "corpus": "index",
                    "reply": f"Search: {len(items)} hit(s)."}
        if act == "batch_search":
            results = index.batch_search(
                lists["queries"], top=5 if top is None else top,
                mode=mode, workers=workers)
            clean = [{"ok": r.get("ok", False),
                      "hits": _sanitize(r.get("hits") or [], home)}
                     for r in results]
            return {**base, "results": clean,
                    "reply": f"Batch search: {len(clean)} "
                             "quer(ies), order preserved."}
        if act == "evaluate":
            report = index.evaluate(
                qrels, k=k_val or 5, mode=mode, workers=workers)
            return {**base,
                    "evaluation": _sanitize(report, home),
                    "reply": "Evaluation: recall@k/MRR/nDCG "
                             "over judged queries."}
        if act == "export":
            return {**base,
                    "export": _sanitize(index.export(), home),
                    "reply": "Index exported."}
        if act == "upsert":
            doc = doc_in or {"id": doc_id, "text": text}
            saved = index.upsert(doc)
            return {**base, "document": _sanitize(saved, home),
                    "reply": "Document indexed."}
        if act == "upsert_many":
            result = index.upsert_many(
                docs_in, workers=workers, chunk=chunk_flag,
                chunk_chars=1200 if chunk_chars is None
                else chunk_chars,
                chunk_overlap=150 if chunk_overlap is None
                else chunk_overlap)
            return {**base, "upserted": result["upserted"],
                    "errors": result["errors"],
                    "chunked": result["chunked"],
                    "reply": f"Indexed {result['upserted']} "
                             "document(s)."}
        if act == "remove":
            removed = index.remove(doc_id)
            if not removed:
                return _err("not_found", "no such document")
            return {**base, "removed": True,
                    "reply": "Document removed."}
        if act == "clear":
            removed_n = index.clear()
            return {**base, "removed": removed_n,
                    "reply": f"Index cleared: {removed_n} "
                             "document(s)."}
        if act == "import":
            result = index.import_(payload, replace=replace,
                                   workers=workers)
            return {**base, "upserted": result["upserted"],
                    "errors": result["errors"],
                    "reply": f"Imported {result['upserted']} "
                             "document(s)."}
    except OSError:
        return _err("unavailable", "retrieval index is unwritable")
    except ValueError:
        return _err("bad_input",
                    "retrieval organ refused the input")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"retrieval organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown retrieval action")


def format_retrieval_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Retrieval: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Retrieval {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist") or item.get("id")
                         or item.get("key") or item.get("action")
                         or item.get("capability")
                         or item.get("check")
                         or item.get("token") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Retrieval: {stats['specialists']} specialists, "
                f"{stats['documents']} document(s), "
                f"store {stats['store_state']}")
    return f"Retrieval {act}: ok"


__all__ = ["RETRIEVAL_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "retrieval_is_write", "retrieval_query",
           "format_retrieval_query"]
