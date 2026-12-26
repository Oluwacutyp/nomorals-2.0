"""Archives parity query: one validated composition.

Wave 280. Delegates to the archives organ: the department
corporation (specialists, formats/engines, health, QA,
standalone proof), magic-byte identification, member-safety
audit, digest + manifest compare, the one bundle seam
(create/list/verify/read/extract), and the durable archive
index (refresh/search/duplicates/prune with stat cache).
Catalog reads (status/home/actions/help/specialists/
capabilities) create nothing and answer counts/catalogue
only; bundle content, filters and every write are POST-only
at the endpoint and fail closed without tenant_id +
owner_id. ``python -m nomorals.archives`` (legacy
demo/doctor/health/json/metrics/learning/specialists shapes
preserved), the ``archives_department`` brain tool (legacy
health/metrics/learning/qa shapes preserved) and the
plain-words ``command`` action (``archives status``,
``/archives bundles``) delegate here. The legacy
``/v1/devon/archive`` path-inspect endpoint and chat
``/archive`` (archive a chat) keep their shapes; this is
the confined bundle/index surface, never an arbitrary host
path.

Honest provenance: durable state is the parity store under
``<home>/data/archives`` — bundles by confined name,
extractions under ``extracted/<name>``, and the index at
``index.json`` (the organ's ArchiveIndex store). Members
arrive as ``{name, text}`` / ``{name, content_b64}``;
member names pass the organ's traversal gate and a hostile
member refuses the whole bundle, named. Missing store reads
empty and is labelled missing — reads create nothing;
bundle_create/extract/index_refresh/outcome_record create
theirs. A corrupt index is named by scoped ``store``,
blocks its reads/writes, and is never emptied, quarantined
away or overwritten by this surface (the organ's index
would quarantine + rebuild it, so this surface probes
first); a symlinked store/home/bundle is refused for
actions that touch it. Outcomes land in the shared
department-learning ledger. A blank NM_HOME never means
the working directory. Falsy-zero semantics are named per
field: ``latency_ms`` 0 is real, ``workers`` 0 = sized to
the work, ``size_kib`` 0 is a real empty-payload proof,
``count`` 0 is bad input (not a default), empty member
text is a real empty file, ``owner`` false is real.
Validation runs before any store touch; no absolute path,
tenant/owner id or member content is echoed in errors or
catalog reads.

Controls audit (no moral/artificial limits): nothing gates
the owner's bundles, members, containers or workers; the
traversal/bomb guards are the organ's hostile-archive
safety, owner-tunable via its registered caps. What remains
is owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, confined bundle names, symlink/
corrupt-store refusal, strict types (a bare string is
never char-split into members/names, ``"false"`` is never
a boolean, bool is never a count, garbage base64 is named).
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "department", "health", "metrics",
         "learning", "qa", "doctor", "store", "formats",
         "bundles", "bundle_list", "bundle_verify",
         "bundle_read", "index_search", "duplicates",
         "identify", "digest", "manifest_compare", "audit")
WRITES = ("bundle_create", "extract", "index_refresh",
          "index_prune", "outcome_record", "proof",
          "command", "dispatch")
ARCHIVES_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help",
             "specialists", "capabilities")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "stats": "store",
            "list": "bundles", "create": "bundle_create",
            "verify": "bundle_verify", "read": "bundle_read",
            "search": "index_search", "refresh": "index_refresh",
            "prune": "index_prune", "compare": "manifest_compare"}
_FIELDS = {"text", "contains", "query", "name", "detail",
           "mode", "kind", "container", "format", "member",
           "data_b64", "members", "member_names", "before",
           "after", "success", "owner", "workers", "count",
           "size_kib", "latency_ms", "home", "tenant_id",
           "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "contains", "query", "name", "detail", "mode",
        "kind", "container", "format", "member", "data_b64",
        "tenant_id", "owner_id", "actor_id"}
_BOOL = {"success", "owner"}
_INT = {"limit", "offset", "workers", "count", "size_kib"}
_NUM = {"latency_ms"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_CONTAINERS = ("zip", "tar", "tar.gz", "tar.bz2", "tar.xz")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_HELP = ("Archives: Devon's bundle corporation — create/list/"
         "verify/read/extract bundles, index search, identify, "
         "digest. 'python -m nomorals.archives status' counts, "
         "'python -m nomorals.archives bundles' lists, "
         "'archives status' plain words.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "dest", "_handler"}
_STORE_TOUCHES = {"store", "bundles", "bundle_list",
                  "bundle_verify", "bundle_read",
                  "index_search", "duplicates",
                  "bundle_create", "extract",
                  "index_refresh", "index_prune"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def archives_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "archives",
            "error_kind": kind, "error": message,
            "provenance": "archives organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit,
            "offset": offset,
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
    return home / "data" / "archives"


def _bundles_dir(home: Path) -> Path:
    return _root(home) / "bundles"


def _index_file(home: Path) -> Path:
    return _root(home) / "index.json"


def _bundle_files(home: Path) -> list[Path]:
    root = _bundles_dir(home)
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_file()
                  or p.is_symlink())


def _bundle_name_of(path: Path) -> tuple[str, str]:
    for container in sorted(_CONTAINERS, key=len, reverse=True):
        suffix = f".{container}"
        if path.name.endswith(suffix):
            return path.name[:-len(suffix)], container
    return path.name, ""


def _find_bundle(home: Path, name: str) -> Path | None:
    for container in _CONTAINERS:
        candidate = _bundles_dir(home) / f"{name}.{container}"
        if candidate.is_symlink() or candidate.is_file():
            return candidate
    return None


def _probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties nothing."""
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "archives bundles + extractions + "
                         "index.json under the home data root",
        "bundles": 0, "index_entries": 0, "extractions": 0,
        "corrupt_files": 0}
    chain = (home, home / "data", _root(home),
             _bundles_dir(home), _root(home) / "extracted",
             _index_file(home))
    if any(p.is_symlink() for p in chain):
        probe["state"] = "symlink"
        return probe
    files = _bundle_files(home)
    if any(p.is_symlink() for p in files):
        probe["state"] = "symlink"
        return probe
    present = _root(home).is_dir()
    probe["bundles"] = len(files)
    extracted = _root(home) / "extracted"
    if extracted.is_dir():
        probe["extractions"] = sum(
            1 for p in extracted.iterdir() if p.is_dir())
    index = _index_file(home)
    if index.is_file():
        present = True
        try:
            doc = json.loads(index.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("index is not an object")
            if "entries" in doc:
                if int(doc.get("schema", 0)) > 1:
                    raise ValueError("index schema newer")
                entries = doc.get("entries")
                if not isinstance(entries, dict):
                    raise ValueError("entries not an object")
                probe["index_entries"] = len(entries)
            else:
                probe["index_entries"] = len(doc)
        except (OSError, ValueError, UnicodeDecodeError):
            probe["corrupt_files"] = 1
            probe["corrupt"] = True
            probe["state"] = "corrupt"
            probe["present"] = True
            return probe
    probe["present"] = present
    if present:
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


def _jsonish(value: Any, depth: int = 0) -> bool:
    if depth > 12:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_jsonish(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str)
                   and _jsonish(v, depth + 1)
                   for k, v in value.items())
    return False


def _decode_b64(value: Any, label: str) -> bytes | dict[str, Any]:
    if not isinstance(value, str) or not value.strip():
        return _err("bad_input",
                    f"{label} must be a non-empty base64 string")
    try:
        return base64.b64decode(value.strip(), validate=True)
    except (binascii.Error, ValueError):
        return _err("bad_input", f"{label} is not valid base64")


def _str_list(value: Any, label: str) -> list[str] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(
            value, (list, tuple)) or any(
            not isinstance(v, str) for v in value):
        return _err("bad_input",
                    f"{label} must be a list of strings, "
                    "never a bare string")
    return list(value)


def _members(value: Any) -> list[tuple[str, bytes]] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(
            value, (list, tuple)):
        return _err("bad_input",
                    "members must be a list of objects, "
                    "never a bare string")
    from .safety import is_safe_member_name

    out: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for row in value:
        if not isinstance(row, dict) or set(row) - {
                "name", "text", "content_b64"}:
            return _err("bad_input",
                        "each member must be an object with "
                        "name and text or content_b64")
        name = row.get("name")
        if not isinstance(name, str) or not name:
            return _err("bad_input",
                        "each member needs a name")
        safe, _reason = is_safe_member_name(name)
        if not safe:
            return _err("refused",
                        "a member name is unsafe (traversal/"
                        "absolute/drive); refusing the whole "
                        "bundle, nothing written")
        if name in seen:
            return _err("bad_input",
                        "duplicate member name in bundle")
        seen.add(name)
        has_text = "text" in row
        has_b64 = "content_b64" in row
        if has_text == has_b64:
            return _err("bad_input",
                        "each member needs exactly one of "
                        "text or content_b64")
        if has_text:
            if not isinstance(row["text"], str):
                return _err("bad_input",
                            "member text must be a string")
            out.append((name, row["text"].encode("utf-8")))
        else:
            decoded = _decode_b64(row["content_b64"],
                                  "member content_b64")
            if isinstance(decoded, dict):
                # Empty member via b64 is impossible; empty
                # text is the real empty file.
                return decoded
            out.append((name, decoded))
    return out


def _confined_name(name: str) -> bool:
    return bool(_NAME_RE.match(name)) and ".." not in name


def archives_query(action: Any = "status", *,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input",
                    "action must be a non-empty string")
    act = _canon(action)
    if act not in ARCHIVES_QUERY_ACTIONS:
        return _err("bad_input", "unknown archives action")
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
    member_names = _str_list(kw.pop("member_names", None),
                             "member_names")
    if isinstance(member_names, dict):
        return member_names
    members_in = _members(kw.pop("members", None))
    if isinstance(members_in, dict):
        return members_in
    before_in = kw.pop("before", None)
    after_in = kw.pop("after", None)
    for label, val in (("before", before_in),
                       ("after", after_in)):
        if val is not None and not _jsonish(val):
            return _err("bad_input",
                        f"{label} must be a JSON manifest "
                        "object or member list")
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
    count = kw.pop("count", None)
    if count is not None and count < 1:
        return _err("bad_input",
                    "count must be at least 1 (0 is not a "
                    "default)")
    size_kib = kw.pop("size_kib", None)
    if size_kib is not None and size_kib < 0:
        return _err("bad_input",
                    "size_kib must be at least 0 (0 is a real "
                    "empty payload)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    success = kw.pop("success", None)
    owner = bool(kw.pop("owner", None))

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text_raw = kw.pop("text", None)
    text = (text_raw or "").strip()
    contains, query_text = s("contains"), s("query")
    name, detail = s("name"), s("detail")
    mode, kind = s("mode").lower(), s("kind")
    container = s("container").lower().lstrip(".") or "tar.gz"
    if container == "tgz":
        container = "tar.gz"
    fmt, member = s("format").lower(), s("member")
    data_b64 = kw.pop("data_b64", None)
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/archives ", "archives "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in ARCHIVES_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "specialists", "capabilities",
                               "bundles", "bundle_list",
                               "bundle_verify", "bundle_read",
                               "extract", "index_search",
                               "bundle_create",
                               "outcome_record", "audit",
                               "identify", "digest",
                               "manifest_compare")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities",
                      "bundles"):
            act = verb
            if rest:
                contains = rest
        elif verb in ("bundle_list", "bundle_verify",
                      "bundle_read", "extract") and rest:
            act, name = verb, rest.split()[0]
        elif verb == "index_search" and rest:
            act, query_text = verb, rest
        elif not text.strip():
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not an archives command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in ARCHIVES_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs an archives action "
                        "in text")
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
    if container not in _CONTAINERS:
        return _err("bad_input",
                    "container must be zip, tar, tar.gz, "
                    "tar.bz2 or tar.xz")
    if act in ("bundle_create", "bundle_list", "bundle_verify",
               "bundle_read", "extract") and not name:
        return _err("bad_input", f"{act} needs a name")
    if act in ("bundle_create", "bundle_list", "bundle_verify",
               "bundle_read", "extract") \
            and not _confined_name(name):
        return _err("bad_input",
                    "name must be a plain confined name, "
                    "never a path")
    if act == "bundle_create" and not members_in:
        return _err("bad_input",
                    "bundle_create needs members")
    if act == "outcome_record" and not (
            name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    if act == "audit" and not member_names:
        return _err("bad_input", "audit needs member_names")
    if act == "manifest_compare" and (
            before_in is None or after_in is None):
        return _err("bad_input",
                    "manifest_compare needs before and after")
    data: bytes | None = None
    if data_b64 is not None:
        decoded = _decode_b64(data_b64, "data_b64")
        if isinstance(decoded, dict):
            return decoded
        data = decoded
    if act in ("identify", "digest") and data is None \
            and text_raw is None:
        return _err("bad_input",
                    f"{act} needs data_b64 or text")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _probe(home)
    if act in _STORE_TOUCHES and probe["state"] == "symlink":
        return _err("refused",
                    "archives store must not be a symlink")
    if probe["corrupt"] and act in _STORE_TOUCHES \
            and act != "store":
        return _err("unavailable",
                    "the archives index is damaged; refusing "
                    "to read or write over corruption or "
                    "empty/quarantine/overwrite it (store "
                    "names the damage)")
    base = {"ok": True, "department": "archives",
            "action": act, "provenance": "archives organ"}
    from . import department as dept

    def specialists_items() -> list[dict[str, Any]]:
        items = [{"specialist": key, **val}
                 for key, val in dept.SPECIALISTS.items()]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["specialist"].lower()]
        return items

    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in ARCHIVES_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.archives "
                             "status",
                             "python -m nomorals.archives "
                             "bundles",
                             "archives status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        return {**base,
                **_page(specialists_items(), limit, offset)}
    if act == "capabilities":
        caps = sorted(set(dept.SPECIALISTS)
                      | set(ARCHIVES_QUERY_ACTIONS)
                      | set(_CONTAINERS))
        items = [{"capability": cap} for cap in caps]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(dept.SPECIALISTS),
                          "actions":
                              len(ARCHIVES_QUERY_ACTIONS),
                          "containers": len(_CONTAINERS),
                          "store_state": probe["state"],
                          "bundles": probe["bundles"],
                          "index_entries":
                              probe["index_entries"],
                          "verification": "catalog counts "
                                          "only; no store "
                                          "created on catalog "
                                          "reads"},
                "reply": f"Archives: {len(dept.SPECIALISTS)} "
                         f"specialists, {probe['bundles']} "
                         f"bundle(s), store "
                         f"{probe['state']}."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Archives store: "
                             f"{probe['state']}, "
                             f"{probe['bundles']} bundle(s), "
                             f"{probe['index_entries']} "
                             "index entr(ies)."}
        if act == "formats":
            health = dept.archives_health()
            formats = health["formats"]
            items = ([{"format": f, "engine": "stdlib"}
                      for f in formats["stdlib"]]
                     + [{"format": f, "engine": "external",
                         "available": bool(path)}
                        for f, path
                        in formats["external"].items()]
                     + [{"format": f, "engine": "bundle"}
                        for f in formats["bundle_containers"]])
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["format"].lower()]
            return {**base, **_page(items, limit, offset),
                    "caps_env": health["caps_env"],
                    "reply": f"Formats: {len(items)}."}
        if act in ("department", "health", "doctor", "qa"):
            if act == "qa":
                payload = _sanitize(dept.qa_self_check(), home)
                checks = payload.get("checks") or []
                return {**base, **_page(checks, limit, offset),
                        "qa": payload,
                        "store_state": probe["state"],
                        "reply": "Archives QA: "
                                 f"{'ok' if payload.get('ok') else 'FAILED'}"
                                 f" ({sum(1 for c in checks if c.get('ok'))}"
                                 f"/{len(checks)} checks)."}
            health = _sanitize(dept.archives_health(), home)
            if act == "department":
                return {**base,
                        **_page(specialists_items(),
                                limit, offset),
                        "health": health,
                        "store_state": probe["state"],
                        "reply": "Archives department: "
                                 f"{len(dept.SPECIALISTS)} "
                                 "specialists."}
            key = "health" if act == "health" else "doctor"
            return {**base, key: health,
                    "store_state": probe["state"],
                    "reply": f"Archives {act}: "
                             f"{health.get('status')}, store "
                             f"{probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home),
                    "store_state": probe["state"],
                    "reply": "Archives metrics from the "
                             "department ledger."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "store_state": probe["state"],
                    "reply": "Archives learning: success AND "
                             "failure, true labels."}
        if act == "identify":
            from .identify import detect_magic_bytes

            payload = data if data is not None \
                else (text_raw or "").encode("utf-8")
            found = detect_magic_bytes(payload)
            return {**base, "format": found,
                    "bytes": len(payload),
                    "reply": f"Identified by magic bytes: "
                             f"{found}."}
        if act == "digest":
            from .digest import sha256_bytes

            payload = data if data is not None \
                else (text_raw or "").encode("utf-8")
            return {**base, "sha256": sha256_bytes(payload),
                    "bytes": len(payload),
                    "reply": "SHA-256 digest computed."}
        if act == "audit":
            from .safety import audit_members

            payload = audit_members(member_names)
            items = ([{"member": n, "safe": True}
                      for n in payload["safe"]]
                     + [{"member": u["name"], "safe": False,
                         "reason": "unsafe member name"}
                        for u in payload["unsafe"]])
            return {**base, **_page(items, limit, offset),
                    "audit": {"ok": payload["ok"],
                              "total": payload["total"],
                              "duplicates":
                                  payload["duplicates"],
                              "risk": payload["risk"]},
                    "reply": f"Member audit: "
                             f"{payload['risk']} "
                             f"({payload['total']} member(s))."}
        if act == "manifest_compare":
            from .digest import compare_manifests

            payload = compare_manifests(before_in, after_in)
            return {**base, "comparison": _sanitize(
                        payload, home),
                    "reply": "Manifests compared: "
                             f"+{len(payload['added'])} "
                             f"-{len(payload['removed'])} "
                             f"~{len(payload['changed'])}."}
        if act == "bundles":
            items = []
            for path in _bundle_files(home):
                bundle_name, bundle_container = \
                    _bundle_name_of(path)
                items.append({
                    "bundle": bundle_name,
                    "container": bundle_container,
                    "bytes": path.stat().st_size})
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["bundle"].lower()]
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Bundles: {len(items)} "
                             f"(store {probe['state']})."}
        if act in ("bundle_list", "bundle_verify",
                   "bundle_read", "extract"):
            path = _find_bundle(home, name)
            if path is None:
                return _err("not_found", "no such bundle")
            if path.is_symlink():
                return _err("refused",
                            "bundle must not be a symlink")
            if act == "bundle_list":
                from .bundle import list_bundle, open_bundle

                info = open_bundle(path)
                items = _sanitize(list_bundle(path), home)
                return {**base, **_page(items, limit, offset),
                        "bundle": name,
                        "format": info.get("format"),
                        "legacy": info.get("legacy"),
                        "manifest": _sanitize(
                            info.get("manifest"), home),
                        "reply": f"Bundle {name}: "
                                 f"{len(items)} member(s)."}
            if act == "bundle_verify":
                from .bundle import verify_bundle

                payload = verify_bundle(
                    path, workers=workers or None)
                return {**base, "bundle": name,
                        "verified": bool(payload.get("ok")),
                        "checked": payload.get("checked"),
                        "problems": _sanitize(
                            payload.get("problems"), home),
                        "legacy": payload.get("legacy"),
                        "reply": f"Bundle {name} verify: "
                                 f"{'ok' if payload.get('ok') else 'FAILED'}"
                                 f" ({payload.get('checked')} "
                                 "checked)."}
            if act == "bundle_read":
                from .bundle import read_bundle_members

                members = read_bundle_members(path)
                items = []
                for member_name in sorted(members):
                    if member_name == "bundle.manifest.json":
                        continue
                    raw = members[member_name]
                    try:
                        member_text = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        member_text = None
                    items.append({
                        "member": member_name,
                        "bytes": len(raw),
                        "text": member_text,
                        "content_b64": None
                        if member_text is not None else
                        base64.b64encode(raw).decode("ascii")})
                return {**base, **_page(items, limit, offset),
                        "bundle": name,
                        "reply": f"Bundle {name}: "
                                 f"{len(items)} member(s) "
                                 "read."}
            # extract
            from .bundle import extract_bundle

            dest = _root(home) / "extracted" / name
            if dest.is_symlink() or (
                    dest.parent.is_symlink()):
                return _err("refused",
                            "extraction store must not be a "
                            "symlink")
            payload = extract_bundle(
                path, dest, workers=workers or None)
            return {**base, "bundle": name,
                    "extracted": payload.get("extracted"),
                    "bytes": payload.get("bytes"),
                    "files": payload.get("files"),
                    "format": payload.get("format"),
                    "reply": f"Extracted {name}: "
                             f"{payload.get('extracted')} "
                             "file(s) into the confined "
                             "extraction store."}
        if act == "bundle_create":
            from .bundle import create_bundle

            root = _bundles_dir(home)
            root.mkdir(parents=True, exist_ok=True)
            if root.is_symlink():
                return _err("refused",
                            "archives store must not be a "
                            "symlink")
            dest = root / f"{name}.{container}"
            if dest.is_symlink():
                return _err("refused",
                            "bundle must not be a symlink")
            manifest = create_bundle(
                dest, members_in, created_by="archives-query",
                kind=kind, container=container)
            return {**base, "bundle": name,
                    "container": container,
                    "manifest": _sanitize(manifest, home),
                    "bytes": dest.stat().st_size,
                    "reply": f"Bundle {name} created "
                             f"({len(members_in)} member(s), "
                             f"{container})."}
        if act in ("index_search", "duplicates",
                   "index_refresh", "index_prune"):
            from .index import ArchiveIndex

            if act in ("index_search", "duplicates") \
                    and probe["state"] == "missing":
                if act == "duplicates":
                    return {**base, **_page([], limit, offset),
                            "store_state": "missing",
                            "reply": "Duplicates: store "
                                     "missing, empty."}
                return {**base, **_page([], limit, offset),
                        "store_state": "missing",
                        "reply": "Index search: store "
                                 "missing, empty (reads "
                                 "create nothing)."}
            index = ArchiveIndex(_index_file(home))
            if act == "index_refresh":
                if name:
                    if not _confined_name(name):
                        return _err("bad_input",
                                    "name must be a plain "
                                    "confined name, never a "
                                    "path")
                    path = _find_bundle(home, name)
                    if path is None:
                        return _err("not_found",
                                    "no such bundle")
                    paths = [path]
                else:
                    paths = _bundle_files(home)
                result = index.refresh(
                    paths, workers=workers or None,
                    owner=owner)
                _root(home).mkdir(parents=True, exist_ok=True)
                index.save()
                items = [{"bundle": _bundle_name_of(
                              Path(r["path"]))[0],
                          "ok": r.get("ok"),
                          "cache_hit": r.get("cache_hit")}
                         for r in result["results"]]
                return {**base, **_page(items, limit, offset),
                        "indexed": result["indexed"],
                        "cache_hits": result["cache_hits"],
                        "failed": result["failed"],
                        "reply": f"Index refreshed: "
                                 f"{result['indexed']} "
                                 f"indexed, "
                                 f"{result['cache_hits']} "
                                 "cache hit(s)."}
            if act == "index_prune":
                result = index.prune()
                _root(home).mkdir(parents=True, exist_ok=True)
                index.save()
                return {**base, "pruned": result["pruned"],
                        "entries": result["entries"],
                        "reply": f"Index pruned: "
                                 f"{result['pruned']} gone "
                                 "entr(ies) dropped."}
            if act == "duplicates":
                payload = index.duplicates()
                items = [{"sha256": g["sha256"],
                          "bundles": [_bundle_name_of(
                              Path(p))[0]
                              for p in g["paths"]]}
                         for g in payload["groups"]]
                return {**base, **_page(items, limit, offset),
                        "store_state": probe["state"],
                        "reply": f"Duplicate groups: "
                                 f"{len(items)}."}
            result = index.search(
                query_text, format=fmt, member=member,
                limit=None)
            items = []
            for entry in result["entries"]:
                items.append({
                    "bundle": _bundle_name_of(
                        Path(str(entry.get("path", ""))))[0],
                    "format": entry.get("format"),
                    "entries": entry.get("entries"),
                    "total_bytes": entry.get("total_bytes"),
                    "members": entry.get("members"),
                    "sha256": entry.get("sha256"),
                    "size": entry.get("size")})
            return {**base, **_page(items, limit, offset),
                    "store_state": probe["state"],
                    "reply": f"Index search: {len(items)} "
                             "bundle(s)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = dept.self_proof(
                archives=count or 4,
                size_kib=64 if size_kib is None else size_kib)
            return {**base, "proof": _sanitize(payload, home),
                    "reply": "Archives standalone proof: "
                             f"{'ok' if payload.get('ok', True) else 'FAILED'}"
                             " (synthetic archives in an "
                             "isolated workspace; proof of "
                             "the organ, not of a live "
                             "host archive)."}
    except OSError:
        return _err("unavailable",
                    "archives store is unwritable")
    except ValueError:
        return _err("bad_input",
                    "archives organ refused the input")
    except Exception as exc:  # noqa: BLE001 — named below
        if type(exc).__name__ in ("ToolError", "_BombError"):
            return _err("bad_input",
                        "archives organ refused the input "
                        "(unsafe, unsupported or damaged "
                        "archive)")
        return _err("upstream",
                    f"archives organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown archives action")


def format_archives_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Archives: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Archives {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("specialist")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("bundle")
                         or item.get("member")
                         or item.get("format")
                         or item.get("check") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with "
                         "limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Archives: {stats['specialists']} "
                f"specialists, {stats['bundles']} bundle(s), "
                f"store {stats['store_state']}")
    return f"Archives {act}: ok"


__all__ = ["ARCHIVES_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "archives_is_write", "archives_query",
           "format_archives_query"]
