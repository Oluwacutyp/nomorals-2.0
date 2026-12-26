"""Files parity query: one validated composition.

Wave 276. Delegates to the files organ: the File class (refs,
hashing, cards), the open kind/shelf taxonomy, the shelved
FileStore with its durable index (parallel scan/hash/search/
dedupe/verify), manifest packs, the Museum exhibitor, the one
chat/tool/CLI dispatcher and the department corporation
(specialists, lanes, metrics, learning, QA, standalone proof).
Catalog reads (status/home/actions/help/specialists/
capabilities/catalog) create nothing and answer counts/
catalogue only; file refs, filters and every write are
POST-only at the endpoint and fail closed without tenant_id +
owner_id. ``python -m nomorals.files`` (legacy demo/doctor/
health/json shapes preserved), ``nm file <action>`` (legacy
verbs preserved), chat ``/files`` and the existing ``file``
brain tool (new parity verbs; legacy verb shapes preserved)
delegate here. ``/v1/devon/files`` is the file-class organ,
not ``/v1/devon/filesystem`` (raw workspace paths).

Honest provenance: the parity store is ``<home>/data/files``
(shelves are real directories; the durable index is
``.files-index.json`` inside it) and outcomes land in the
shared department-learning ledger. A missing store reads
empty and is labelled missing — reads never create it (the
organ's FileStore constructor mkdirs, so this surface probes
first and only constructs it when present or writing);
``shelve``/``index`` create it. Search scans in memory
(``persist=False``) so a read never persists an index. A
corrupt index is named by scoped ``store``, blocks scoped
reads/writes, and is never emptied, overwritten or
quarantined away by this surface; a symlinked store/index/
home is refused for actions that touch it, and refs escaping
the file roots are refused by the organ. A blank NM_HOME
never means the working directory. ``latency_ms`` 0 is real,
``workers`` 0 = sized to the work (owner-unlimited width).
Validation runs before any store touch; no absolute path,
tenant/owner id or filter text is echoed in errors or
catalog reads. Kind registration is process-local taxonomy
state, named as such — never faked as persisted. ``send``
needs a live tool caller and is refused in words without
one, never faked.

Controls audit (no moral/artificial limits): nothing gates
the owner's files, kinds, shelves or pack size; the taxonomy
is open and owner-extensible. What remains is owner
sovereignty / anti-hijack / reliability only: tenant+owner
scoping, root containment, symlink/corrupt-index refusal,
strict types (a bare string is never char-split into
refs/extensions, ``"false"`` is never a success verdict,
bool is never a count).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "store", "doctor",
         "kinds", "shelves", "list", "downloads", "info",
         "packinfo", "search", "exhibit")
WRITES = ("shelve", "unshelve", "pack", "unpack", "send",
          "ingest", "index", "dedupe", "verify",
          "kind_register", "kind_unregister",
          "outcome_record", "proof", "command", "dispatch")
FILES_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "duplicates": "dedupe", "pack_info": "packinfo",
            "stats": "store"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "ref", "refs", "dest", "shelf", "title", "container",
           "platform", "chat_id", "caption", "kind",
           "extensions", "success", "latency_ms", "workers",
           "home", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "ref", "dest", "shelf", "title", "container",
        "platform", "chat_id", "caption", "kind", "tenant_id",
        "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "doctor", "shelves", "list",
                "downloads", "search", "exhibit", "shelve",
                "unshelve", "pack", "unpack", "index",
                "dedupe", "verify", "health", "metrics",
                "learning", "qa", "outcome_record", "proof"}
_HELP = ("Files: Devon's file class — one addressable file "
         "across the system, shelved by kind under the home, "
         "with a durable index, packs and Museum exhibit. "
         "'python -m nomorals.files status' counts, 'nm file "
         "list' lists shelves, '/files search <words>' "
         "searches the store.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def files_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "files",
            "error_kind": kind, "error": message,
            "provenance": "files organ", **extra}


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


def _root(home: Path) -> Path:
    return home / "data" / "files"


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties nothing."""
    root = _root(home)
    index = root / ".files-index.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "file shelves under the home data root",
        "shelves": 0, "files": 0, "bytes": 0,
        "index_state": "missing", "index_entries": 0}
    if any(p.is_symlink() for p in
           (home, home / "data", root, index)):
        probe["state"] = "symlink"
        return probe
    if not root.is_dir():
        return probe
    probe["present"] = True
    try:
        for shelf_dir in sorted(root.iterdir()):
            if not shelf_dir.is_dir() or shelf_dir.is_symlink():
                continue
            rows = [f for f in shelf_dir.iterdir()
                    if f.is_file() and not f.is_symlink()
                    and f.name != ".files-index.json"]
            if rows:
                probe["shelves"] += 1
            probe["files"] += len(rows)
            for row in rows:
                try:
                    probe["bytes"] += row.stat().st_size
                except OSError:
                    continue
    except OSError:
        probe["state"] = "unreadable"
        probe["corrupt"] = True
        return probe
    if index.is_file():
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(
                    data.get("entries"), dict):
                probe["index_entries"] = len(data["entries"])
                probe["index_state"] = "ready"
            elif isinstance(data, dict) and isinstance(
                    data.get("files"), list):
                probe["index_entries"] = len(data["files"])
                probe["index_state"] = "legacy"
            else:
                raise ValueError("index shape unrecognised")
        except (OSError, ValueError, UnicodeDecodeError):
            probe["index_state"] = "corrupt"
            probe["corrupt"] = True
            probe["state"] = "corrupt"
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


def _context(context: Any, home: Path) -> Any:
    """Owner context rooted at home; live tools preserved."""
    settings = SimpleNamespace(
        home_path=home, home=home, workspace_dir=home,
        resolve=lambda rel: home / rel)
    return SimpleNamespace(
        settings=settings,
        tools=getattr(context, "tools", None) if context else None,
        db=getattr(context, "db", None) if context else None,
        actor="owner")


def files_query(action: Any = "status", *, context: Any = None,
                **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in FILES_QUERY_ACTIONS:
        return _err("bad_input", "unknown files action")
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
    lists: dict[str, list[str] | None] = {}
    for key in ("refs", "extensions"):
        value = kw.pop(key, None)
        if value is not None:
            if isinstance(value, str) or not isinstance(
                    value, (list, tuple)) or any(
                    not isinstance(v, str) for v in value):
                return _err("bad_input",
                            f"{key} must be a list of strings, "
                            "never a bare string")
            value = list(value)
        lists[key] = value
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
    query_text = s("query") or text
    contains = s("contains")
    name, detail = s("name"), s("detail")
    ref, dest, shelf = s("ref"), s("dest"), s("shelf")
    title, container = s("title"), s("container") or "zip"
    platform, chat_id, caption = s("platform"), s("chat_id"), \
        kw.pop("caption", None) or ""
    kind = s("kind")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    if container not in ("zip", "tar.gz"):
        return _err("bad_input", "container must be zip or tar.gz")

    if act == "command":
        lowered = text.strip()
        for prefix in ("/files ", "files ", "/file ", "file "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in FILES_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "search",
                               "info", "packinfo", "shelve",
                               "unshelve", "pack", "unpack",
                               "send", "ingest", "kind_register",
                               "kind_unregister",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb == "search" and rest:
            act, query_text = verb, rest
        elif verb in ("info", "packinfo", "ingest") and rest:
            act, ref = verb, rest.split()[0]
        elif verb in ("list", "exhibit") and rest:
            act, shelf = verb, rest.split()[0]
        elif verb in ("specialists", "capabilities", "kinds") \
                and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a files command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in FILES_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a files action in text")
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
    if shelf and ("/" in shelf or "\\" in shelf
                  or shelf in (".", "..")):
        return _err("bad_input", "shelf must be a plain shelf name")
    if act in ("info", "packinfo", "shelve", "unshelve",
               "unpack", "ingest") and not ref:
        return _err("bad_input", f"{act} needs a file ref")
    if act == "pack" and not (lists["refs"] or ref):
        return _err("bad_input", "pack needs file refs")
    if act == "send" and not (ref and platform and chat_id):
        return _err("bad_input",
                    "send needs ref, platform and chat_id")
    if act == "kind_register" and not (
            (kind or name) and shelf and lists["extensions"]):
        return _err("bad_input",
                    "kind_register needs kind, shelf and "
                    "extensions")
    if act == "kind_unregister" and not (kind or name):
        return _err("bad_input", "kind_unregister needs a kind")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "file store must not be a symlink")
    if probe["corrupt"] and act in _STORE_TOUCH \
            and act not in ("store", "health", "metrics",
                            "learning"):
        return _err("unavailable",
                    "files index is damaged; refusing to read "
                    "or write over corruption or empty/"
                    "overwrite it (store names the damage)")
    base = {"ok": True, "department": "files", "action": act,
            "provenance": "files organ"}
    from .department import SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in FILES_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.files status",
                             "nm file list",
                             "/files search <words>"]}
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
        items = [{"capability": spec["responsibility"],
                  "specialist": n}
                 for n, spec in SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "actions": len(FILES_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "shelves": probe["shelves"],
                          "files": probe["files"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Files: {len(SPECIALISTS)} specialists, "
                         f"{probe['files']} file(s) on "
                         f"{probe['shelves']} shelf/shelves, "
                         f"store {probe['state']}."}
    if act == "kinds":
        from .kinds import KINDS
        items = [{"kind": k, **v} for k, v in KINDS().items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["kind"].lower()]
        return {**base, **_page(items, limit, offset),
                "reply": f"Kinds: {len(items)} registered."}
    if act == "kind_register":
        from .kinds import register_kind
        try:
            register_kind(kind or name, shelf, lists["extensions"])
        except ValueError:
            return _err("bad_input", "kind registration refused")
        return {**base, "registered": kind or name,
                "persisted": False,
                "reply": "Kind registered in the process "
                         "taxonomy (not persisted)."}
    if act == "kind_unregister":
        from .kinds import unregister_kind
        removed = unregister_kind(kind or name)
        return {**base, "removed": removed, "persisted": False,
                "reply": "Kind unregistered." if removed
                         else "Kind kept (absent)."}

    ctx = _context(context, home)
    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Files store: {probe['state']}, "
                             f"{probe['files']} file(s), index "
                             f"{probe['index_state']}."}
        if act == "department":
            items = [{"specialist": n, **spec}
                     for n, spec in SPECIALISTS.items()]
            return {**base, **_page(items, limit, offset),
                    "catalog": {"department": "files",
                                "specialists": SPECIALISTS},
                    "reply": "Files department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.files_health(), home)
            return {**base, "health": payload,
                    "store_state": probe["state"],
                    "reply": "Files health: "
                             f"{payload.get('status', 'unknown')}, "
                             f"store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "doctor": payload,
                    "store_state": probe["state"],
                    "reply": "Files doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Files learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Files QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Files standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (isolated temp home; proof of the "
                             "organ, not of a live store)."}

        from .chat import file_action
        from .file import FileError, resolve
        from .store import FileStore

        def card(f: Any) -> dict[str, Any]:
            row = f.to_card()
            row["sendable"] = f.sendable
            return _sanitize(row, home)

        if act in ("info", "packinfo"):
            try:
                found = resolve(ctx, ref)
            except FileError:
                return _err("not_found",
                            "no such file for that ref")
            if act == "info":
                return {**base, "file": card(found),
                        "reply": f"File: {found.name}, "
                                 f"{found.kind}, "
                                 f"{found.size():,} B."}
            from .packs import pack_info
            try:
                info = pack_info(found.path)
            except FileError:
                return _err("bad_input", "not a readable pack")
            return {**base, "pack": _sanitize(info, home),
                    "reply": "Pack manifest read."}
        if act in ("send", "ingest"):
            out = file_action(
                ctx, act, ref=ref, platform=platform,
                chat_id=chat_id, caption=caption)
            if not out.get("ok"):
                if out.get("learning_status") == "denied" \
                        or act == "ingest":
                    return _err("refused",
                                "send needs a live tool caller"
                                if act == "send" else
                                "ingest refused for that file")
                return _err("upstream", f"{act} failed")
            return {**base,
                    "result": _sanitize(
                        {k: v for k, v in out.items()
                         if k not in ("text", "latency_ms")},
                        home),
                    "reply": f"{act} done."}

        # Store actions. A missing store reads empty and creates
        # nothing; writes construct it (the organ mkdirs).
        if probe["state"] == "missing" and act in (
                "shelves", "list", "downloads", "search",
                "exhibit"):
            return {**base, **_page([], limit, offset),
                    "store_state": "missing",
                    "reply": "File store is missing; reads "
                             "empty, nothing created."}
        store = FileStore(ctx, root=_root(home))
        if act == "shelves":
            items = _sanitize(store.shelves(workers=workers), home)
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Shelves: {len(items)}."}
        if act in ("list", "downloads"):
            wanted = "downloads" if act == "downloads" \
                else shelf.lower()
            try:
                if wanted == "downloads":
                    rows = store.downloads()
                elif wanted:
                    rows = store.shelf(wanted)
                else:
                    items = _sanitize(
                        store.shelves(workers=workers), home)
                    return {**base, **_page(items, limit, offset),
                            "reply": f"Shelves: {len(items)}."}
            except FileError:
                return _err("not_found", "no such shelf")
            items = [card(f) for f in rows]
            if contains:
                needle = contains.lower()
                items = [i for i in items if needle in str(
                    i.get("title", "")).lower()]
            return {**base, **_page(items, limit, offset),
                    "shelf": wanted,
                    "reply": f"{wanted}: {len(items)} file(s)."}
        if act == "search":
            index = store.scan_index(workers=workers,
                                     persist=False)
            needle = query_text.strip().casefold()
            hits = []
            for rel, entry in sorted(
                    (index.get("entries") or {}).items()):
                if kind and entry.get("kind") != kind:
                    continue
                if shelf and entry.get("shelf") != shelf:
                    continue
                hay = " ".join(str(entry.get(k, "")) for k in
                               ("name", "kind", "shelf",
                                "path")).casefold()
                if needle and needle not in hay and not str(
                        entry.get("sha256", "")).startswith(needle):
                    continue
                hits.append(_sanitize(entry, home))
            return {**base, **_page(hits, limit, offset),
                    "source": "in-memory-scan",
                    "reply": f"Search: {len(hits)} file(s) "
                             "match."}
        if act == "exhibit":
            from .exhibit import files_exhibitor
            items = _sanitize(files_exhibitor(store), home)
            if shelf:
                items = [i for i in items
                         if i.get("shelf") == shelf]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Exhibit: {len(items)} card(s)."}
        if act == "shelve":
            try:
                shelved = store.shelve(ref, shelf)
            except FileError:
                return _err("refused",
                            "shelve refused for that ref")
            return {**base, "file": card(shelved),
                    "reply": f"Shelved {shelved.name} onto "
                             f"{shelved.shelf}."}
        if act == "unshelve":
            try:
                moved = store.unshelve(ref, dest)
            except FileError:
                return _err("refused",
                            "unshelve refused for that ref")
            return {**base, "file": card(moved),
                    "reply": f"Unshelved {moved.name}."}
        if act == "pack":
            from .packs import pack_files
            try:
                manifest = pack_files(
                    ctx, lists["refs"] or [ref], dest,
                    title=title, container=container,
                    store=store)
            except FileError:
                return _err("refused",
                            "pack refused for those refs")
            return {**base,
                    "pack": _sanitize(manifest, home),
                    "reply": "Packed "
                             f"{len(manifest.get('files') or [])} "
                             "file(s)."}
        if act == "unpack":
            from .packs import unpack_pack
            try:
                out = unpack_pack(ctx, ref, dest, shelf=shelf,
                                  store=store)
            except FileError:
                return _err("refused",
                            "unpack refused for that pack")
            return {**base, "unpack": _sanitize(out, home),
                    "reply": "Unpacked "
                             f"{out.get('extracted', 0)} file(s)."}
        if act == "index":
            index = store.scan_index(workers=workers)
            return {**base, "indexed": len(index["entries"]),
                    "errors": _sanitize(index["errors"], home),
                    "persisted": index["persisted"],
                    "reply": f"Indexed {len(index['entries'])} "
                             "file(s)."}
        if act == "dedupe":
            dupes = store.duplicates(workers=workers)
            return {**base,
                    "duplicates": _sanitize(dupes, home),
                    "reply": f"{dupes['group_count']} duplicate "
                             "group(s), "
                             f"{dupes['reclaimable_bytes']:,} B "
                             "reclaimable."}
        if act == "verify":
            verdict = store.verify(workers=workers)
            return {**base, "verified": verdict["ok"],
                    "verify": _sanitize(verdict, home),
                    "reply": "Verify "
                             f"{'ok' if verdict['ok'] else 'FAILED'}"
                             f" — {verdict['checked']} checked."}
    except OSError:
        return _err("unavailable", "file store is unwritable")
    except ValueError:
        return _err("bad_input",
                    "files organ refused the input")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"files organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown files action")


def format_files_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Files: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Files {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist") or item.get("shelf")
                         or item.get("title") or item.get("name")
                         or item.get("kind") or item.get("action")
                         or item.get("capability")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Files: {stats['specialists']} specialists, "
                f"{stats['files']} file(s), "
                f"store {stats['store_state']}")
    return f"Files {act}: ok"


__all__ = ["FILES_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "files_is_write", "files_query",
           "format_files_query"]
