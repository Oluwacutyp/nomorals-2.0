"""Sources parity query: one validated composition for every surface.

Delegates to the sources department (specialists, parallel
refresh, health, metrics, learning, QA) and its three specialist
stores: the software catalogue + alternatives graph
(``software.py``), the outward outage watchtower
(``watchtower.py``) and the free-learning collection
(``learning.py``), over the shared store/lanes/learning layer
(``store.py``). Catalog reads (status/home/actions/help/
specialists/capabilities) create nothing and carry counts/names
only — an absent catalogue/collection answers from its seeds
in memory, never by seeding a file on a read. Watch targets,
urls, notes, subjects and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id: what the
owner watches, catalogues and learns never rides a query string
and never leaves unscoped. ``nm sources`` stays the media
candidate intake (a different registry); the department CLI is
``python -m nomorals.sources`` and the plain-words ``command``
action; no registered command/tool census moves.

Stores are pre-read read-only: a corrupt or emptied store is
named unavailable and never emptied, seed-degraded or
quarantine-renamed at this surface (the stores' own recovery
would otherwise launder damage into "nothing catalogued"), a
symlinked home/data dir/store is refused, and reads over a
missing store create nothing on disk. Blank NM_HOME never
means the working directory. Validation runs before any store
touch; no path, secret or supplied tenant/owner id is echoed.
Live legs (AlternativeTo refresh, watch probes, learning
health/search, refresh_all) are writes: they touch the network
only on the scoped POST surface, with injected fetchers honoured
from the context (``software_fetcher`` / ``watch_fetcher`` /
``watch_connector`` / ``learning_fetcher``) so tests and other
surfaces drive the same code offline.

Controls audit (no moral/artificial limits): nothing here gates
what the owner watches, catalogues or learns; lane width is the
owner ``NM_SOURCES_WORKERS`` / ``workers=`` knob (0 = unlimited,
sized to the work) and capability is identical across profiles.
What remains is owner sovereignty / anti-hijack / reliability
only: tenant+owner scoping, symlink/corrupt-store refusal, and
honest verdicts (unknown below the watchtower baseline, blocked
routes labelled denied, never success).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "software", "alternatives", "record",
         "watchlist", "verdict", "incidents", "samples",
         "learning_entries", "subjects", "directories",
         "metrics", "learning", "health", "qa")
WRITES = ("refresh_all", "watch_add", "watch_remove",
          "watch_check", "watch_tick", "software_refresh",
          "software_upsert", "software_edge", "learning_add",
          "learning_remove", "learning_refresh", "learn",
          "command")
SOURCES_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities")
_ALIASES = {"doctor": "qa", "catalogue": "software",
            "catalog": "software", "entries": "learning_entries",
            "targets": "watchlist", "tick": "watch_tick",
            "refresh": "refresh_all", "watch": "watchlist",
            "learn_free": "learn"}
_FIELDS = {"text", "args", "name", "url", "kind", "note",
           "subject", "title", "provider", "format", "level",
           "description", "provenance", "slug", "platform",
           "license_tier", "category", "state", "from_slug",
           "to_slug", "homepage", "license_id", "critical",
           "open_source", "discontinued", "active_only",
           "critical_only", "owner", "categories", "platforms",
           "signals", "since_year", "likes", "comments",
           "alternatives_count", "workers", "tenant_id",
           "owner_id", "actor_id", "limit", "offset", "root"}
_STR = {"text", "args", "name", "url", "kind", "note", "subject",
        "title", "provider", "format", "level", "description",
        "provenance", "slug", "platform", "license_tier",
        "category", "state", "from_slug", "to_slug", "homepage",
        "license_id", "tenant_id", "owner_id", "actor_id", "root"}
_BOOL = ("critical", "open_source", "discontinued", "active_only",
         "critical_only", "owner")
_INT = ("limit", "offset", "workers", "since_year", "likes",
        "comments", "alternatives_count")
_LIST = ("categories", "platforms", "signals")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_FILES = {"software": "software_catalog.json",
                "learning": "learning_collection.json",
                "watchtower": "data/watchtower.json"}
_HELP = ("Sources: software catalogue + alternatives, outage "
         "watchtower, free-learning collection. 'sources status' "
         "counts, 'alternatives Photoshop' ranked alternatives, "
         "'watch list' the watchlist, 'learn economics' free "
         "ways to learn, 'sources refresh' refreshes every "
         "specialist in parallel.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def sources_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "sources",
            "error_kind": kind, "error": message,
            "provenance": "sources organ", **extra}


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


def _probe(label: str, path: Path) -> str:
    """missing|ready|corrupt — read-only, creates nothing.

    An emptied catalogue/collection (``records``/``entries``
    missing or empty) is corrupt here: the constructors would
    seed over it and save, laundering the loss into a fresh
    catalogue. Refusing names it instead.
    """
    if not path.is_file():
        return "missing"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "corrupt"
    if not isinstance(data, dict):
        return "corrupt"
    if label == "software":
        if not isinstance(data.get("records"), dict) \
                or not data["records"]:
            return "corrupt"
        if "edges" in data and not isinstance(data["edges"], list):
            return "corrupt"
    elif label == "learning":
        if not isinstance(data.get("entries"), dict) \
                or not data["entries"]:
            return "corrupt"
    else:
        for key in ("targets", "samples"):
            if key in data and not isinstance(data[key], dict):
                return "corrupt"
        if "incidents" in data \
                and not isinstance(data["incidents"], list):
            return "corrupt"
    return "ready"


class _Stores:
    """Lazy specialist access over one home; reads create nothing."""

    def __init__(self, home: Path):
        self.home = home
        self.paths = {label: home / name
                      for label, name in _STORE_FILES.items()}
        self.state: dict[str, str] = {}
        self._cache: dict[str, Any] = {}
        self.problem: dict[str, Any] | None = None
        candidates = [home, home / "data"] + list(self.paths.values())
        for candidate in candidates:
            if candidate.is_symlink():
                self.problem = _err(
                    "refused", "sources store must not be a symlink")
                return
        for label, path in self.paths.items():
            self.state[label] = _probe(label, path)
            if self.state[label] == "corrupt":
                self.problem = _err(
                    "unavailable",
                    f"sources {label} store is damaged; refusing "
                    "to empty, seed over or quarantine it")
                return

    def catalog(self, *, write: bool = False) -> Any:
        key = "catalog_write" if write else "catalog"
        if key not in self._cache:
            from .software import SoftwareCatalog
            if write or self.state["software"] == "ready":
                self._cache[key] = SoftwareCatalog(self.home)
            else:  # absent: seeds in memory, no file on a read
                self._cache[key] = SoftwareCatalog(None)
        return self._cache[key]

    def collection(self, *, write: bool = False) -> Any:
        key = "collection_write" if write else "collection"
        if key not in self._cache:
            from .learning import LearningCollection
            if write or self.state["learning"] == "ready":
                self._cache[key] = LearningCollection(self.home)
            else:
                self._cache[key] = LearningCollection(None)
        return self._cache[key]

    def watch(self) -> Any:
        if "watch" not in self._cache:
            from .watchtower import WatchtowerStore
            # Constructor reads only; a missing store stays missing
            # until a write saves it.
            self._cache["watch"] = WatchtowerStore(self.home)
        return self._cache["watch"]


def _sanitize(value: Any, home: Path) -> Any:
    """Strip paths/secrets from a specialist result before it leaves."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("path", "store_path", "home", "root",
                       "recovery", "quarantined", "last_save_error",
                       "last_error", "tenant_id", "owner_id",
                       "api_key", "secret", "token", "password"):
                continue
            out[key] = _sanitize(item, home)
        return out
    if isinstance(value, list):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, str) and str(home) in value:
        return value.replace(str(home), "[home]")
    return value


def _record_view(record: Any) -> dict[str, Any]:
    row = record.to_dict()
    row["reason"] = getattr(record, "reason", "") or ""
    return row


def _slug_of(name: str) -> str:
    return re.sub(r"-+", "-", re.sub(
        r"[^a-z0-9]+", "-", name.strip().lower())).strip("-")


def sources_query(action: Any = "status", *, context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in SOURCES_QUERY_ACTIONS:
        return _err("bad_input", "unknown sources action")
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
    for key in _LIST:
        value = kw.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            return _err("bad_input",
                        f"{key} must be a list of strings, "
                        "not a bare string")
        if not isinstance(value, (list, tuple)) or any(
                not isinstance(item, str) for item in value):
            return _err("bad_input",
                        f"{key} must be a list of strings")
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
    numbers = {key: kw.pop(key, None)
               for key in ("since_year", "likes", "comments",
                           "alternatives_count")}
    for key, value in numbers.items():
        if value is not None and value < 0:
            return _err("bad_input", f"{key} must be at least 0")
    if numbers["since_year"] is not None and not (
            1900 <= numbers["since_year"] <= 2100):
        # since_year=0 is named, never silently dropped as falsy.
        return _err("bad_input",
                    "since_year must be between 1900 and 2100")
    lists = {key: [item.strip() for item in (kw.pop(key, None) or [])
                   if item.strip()] for key in _LIST}
    bools = {key: kw.pop(key, None) for key in _BOOL}

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    name, url, note = s("name"), s("url"), s("note")
    kind = s("kind").lower()
    subject, title, provider = s("subject"), s("title"), s("provider")
    format_ = s("format").lower()
    level = s("level").lower()
    description, provenance = s("description"), s("provenance")
    slug, platform = s("slug"), s("platform")
    license_tier, category = s("license_tier"), s("category")
    state = s("state").lower()
    from_slug, to_slug = s("from_slug"), s("to_slug")
    homepage, license_id = s("homepage"), s("license_id")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    root = kw.pop("root", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/sources ", "sources "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        simple = {"status": "status", "home": "home",
                  "help": "help", "actions": "actions",
                  "specialists": "specialists",
                  "capabilities": "capabilities",
                  "software": "software", "catalogue": "software",
                  "subjects": "subjects",
                  "directories": "directories",
                  "incidents": "incidents", "metrics": "metrics",
                  "learning": "learning", "health": "health",
                  "qa": "qa", "doctor": "qa",
                  "entries": "learning_entries",
                  "refresh": "refresh_all", "tick": "watch_tick"}
        if verb in simple and not rest:
            act = simple[verb]
        elif verb == "alternatives" and rest:
            act, name = "alternatives", rest
        elif verb == "record" and rest:
            act, name = "record", rest
        elif verb == "learn" and rest:
            act, subject = "learn", rest
        elif verb == "watch" and rest in ("", "list"):
            act = "watchlist"
        elif verb == "watch" and rest.startswith("add "):
            parts = rest[4:].split()
            if len(parts) < 2:
                return _err("bad_input",
                            "watch add needs a name and a url")
            act, name, url = "watch_add", parts[0], parts[1]
            kind = parts[2].lower() if len(parts) > 2 else kind
        elif verb == "watch" and rest.startswith("remove "):
            act, name = "watch_remove", rest[7:].strip()
        elif verb == "watch" and rest.startswith("check "):
            act, name = "watch_check", rest[6:].strip()
        elif verb == "verdict" and rest:
            act, name = "verdict", rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a sources command")

    # Validate everything before touching any store.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .learning import FORMATS, HEALTH_STATUSES, LEVELS
    from .watchtower import KINDS, STATES
    if kind and kind not in KINDS:
        return _err("bad_input", "kind is not valid")
    if format_ and format_ not in FORMATS:
        return _err("bad_input", "format is not valid")
    if level and level not in LEVELS:
        return _err("bad_input", "level is not valid")
    if state and state not in STATES + HEALTH_STATUSES:
        return _err("bad_input", "state is not valid")
    needs = {
        "alternatives": (name or text or slug,
                         "name"),
        "record": (name or text or slug, "name"),
        "verdict": (name or text, "name"),
        "samples": (name or text, "name"),
        "watch_add": (name and url, "name and url"),
        "watch_remove": (name or text, "name"),
        "watch_check": (name or text, "name"),
        "software_refresh": (name or text, "name"),
        "software_upsert": (name, "name"),
        "software_edge": (from_slug and to_slug,
                          "from_slug and to_slug"),
        "learning_add": (subject and title and provider and url,
                         "subject, title, provider and url"),
        "learning_remove": (slug or text, "slug"),
        "learn": (subject or text, "subject"),
    }
    if act in needs and not needs[act][0]:
        return _err("bad_input", f"{act} needs {needs[act][1]}")
    name = name or text
    subject = subject or text
    if act == "watch_add":
        probe_kind = kind or "http"
        if probe_kind in ("http", "feed") and not (
                url.lower().startswith(("http://", "https://"))):
            return _err("bad_input",
                        "url must be an http(s) url for this kind")
        if probe_kind == "tcp" and (
                "://" in url or any(c in url for c in " \t\r\n")):
            return _err("bad_input",
                        "url must be host[:port] for tcp")
    if act == "learning_add" and not url.lower().startswith(
            ("http://", "https://")):
        return _err("bad_input", "url must be an http(s) url")
    fetchers: dict[str, Any] = {}
    for attr in ("software_fetcher", "watch_fetcher",
                 "watch_connector", "learning_fetcher"):
        injected = getattr(context, attr, None) if context else None
        if injected is not None and not callable(injected):
            return _err("bad_input", f"{attr} must be callable")
        fetchers[attr] = injected

    home = _home(context, root)
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "sources", "action": act,
            "provenance": "sources organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in SOURCES_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.sources status",
                             "/alternatives Photoshop",
                             "sources watch list"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"specialist": key, **spec}
                 for key, spec in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "capabilities":
        from .department import SPECIALISTS
        items = [{"capability": cap} for cap in (
            "software catalogue + alternatives graph",
            "live AlternativeTo merge",
            "outage watch: probes, baselines, verdicts, incidents",
            "free-learning collection + health probes",
            "live learning search rungs",
            "parallel refresh on priority lanes",
            "durable atomic stores, corrupt-store refusal",
            "metrics + department learning")]
        return {**base, **_page(items, limit, offset),
                "specialists": len(SPECIALISTS),
                "surfaces": ["endpoint", "cli", "plain command",
                             "brain tools", "/alternatives"]}
    if act == "directories":
        from .learning import DIRECTORY_SPECS
        items = [{"key": key, "name": dname, "url": durl,
                  "kind": dkind}
                 for key, dname, durl, dkind in DIRECTORY_SPECS]
        return {**base, **_page(items, limit, offset)}
    if act == "metrics":
        from .store import metrics
        report = metrics()
        recovery = report.get("recovery") or {}
        return {**base, "metrics": {
            "actions": sorted(report.get("actions") or {}),
            "calls": int(report.get("calls") or 0),
            "failures": int(report.get("failures") or 0),
            "quarantined": len(recovery.get("quarantined") or []),
            "save_failures": int(recovery.get("save_failures")
                                 or 0)}}
    if act == "learning":
        from .store import learning_stats
        stats = learning_stats()
        local = stats.get("local") or {}
        return {**base, "learning": {
            "shared_available": bool(
                isinstance(stats.get("shared"), dict)
                and stats["shared"]
                and not stats["shared"].get("error")),
            "evolution_targets": len(
                stats.get("evolution_targets") or []),
            "local_calls": int(local.get("calls") or 0),
            "local_failures": int(local.get("failures") or 0)}}
    if act == "qa":
        from .department import qa_self_check
        verdict = qa_self_check()
        checks = verdict.get("checks") or {}
        return {**base, "qa": {
            "ok": bool(verdict.get("ok")),
            "checks": len(checks),
            "failed": sorted(k for k, v in checks.items() if not v)}}

    stores = _Stores(home)
    if stores.problem:
        return stores.problem
    try:
        if act in ("status", "home", "health"):
            catalog = stores.catalog()
            collection = stores.collection()
            watch = stores.watch()
            software_h = catalog.health()
            learning_h = collection.health()
            watch_h = watch.health()
            degraded = any(h.get("status") == "degraded" for h in
                           (software_h, learning_h, watch_h))
            stats = {
                "software_records": software_h["records"],
                "software_edges": software_h["edges"],
                "software_open_source": software_h["open_source"],
                "watch_targets": watch_h["targets"],
                "watch_samples": watch_h["samples"],
                "active_incidents": watch_h["active_incidents"],
                "learning_entries": learning_h["entries"],
                "learning_subjects": learning_h["subjects"],
                "stores_present": {
                    label: stores.state[label] == "ready"
                    for label in _STORE_FILES},
                "specialists": 5,
                "status": "degraded" if degraded else "ok",
                "profile": "capability identical across profiles; "
                           "only lane width adapts; "
                           "workers=0 unlimited",
                "verification": "catalog counts only; live probe "
                                "verdicts are not claimed here"}
            if act == "health":
                return {**base, "health": {
                    "status": stats["status"],
                    "software": {
                        k: software_h[k] for k in
                        ("records", "edges", "open_source",
                         "skipped_rows", "status")},
                    "watchtower": {
                        k: watch_h[k] for k in
                        ("targets", "samples", "active_incidents",
                         "incidents", "last_tick", "status")},
                    "learning": {
                        k: learning_h[k] for k in
                        ("entries", "by_health", "subjects",
                         "skipped_rows", "status")}}}
            return {**base, "stats": stats}
        if act == "software":
            catalog = stores.catalog()
            records = sorted(catalog.records.values(),
                             key=lambda r: r.name.lower())
            if platform:
                records = [r for r in records if any(
                    platform.lower() in p.lower()
                    for p in r.platforms)]
            if license_tier:
                records = [r for r in records
                           if r.license_tier.lower()
                           == license_tier.lower()]
            if category:
                records = [r for r in records if any(
                    category.lower() in c.lower()
                    for c in r.categories)]
            if bools["open_source"] is not None:
                records = [r for r in records
                           if r.open_source
                           == bools["open_source"]]
            if text:
                needle = text.lower()
                records = [r for r in records if needle in
                           " ".join((r.name, r.description,
                                     " ".join(r.categories))).lower()]
            return {**base, **_page(
                [_record_view(r) for r in records], limit, offset)}
        if act in ("alternatives", "record"):
            catalog = stores.catalog()
            wanted = slug or _slug_of(name)
            record = catalog.record(wanted)
            if record is None:
                # "Photoshop" must find the adobe-photoshop seed:
                # exact name, slug suffix, then unique substring.
                records = list(catalog.records.values())
                record = next(
                    (r for r in records
                     if r.name.lower() == name.lower()), None)
                if record is None and wanted:
                    suffix = [r for r in records
                              if r.slug.endswith(f"-{wanted}")]
                    record = suffix[0] if len(suffix) == 1 else None
                if record is None and name:
                    hits = [r for r in records
                            if name.lower() in r.name.lower()]
                    record = hits[0] if len(hits) == 1 else None
            if record is None:
                return _err("not_found", "no such software record")
            if act == "record":
                return {**base, "record": _record_view(record),
                        "reply": f"{record.name} — "
                                 f"{record.license_tier or 'listed'}"
                                 " in the catalogue."}
            ranked = catalog.alternatives_for(
                record.slug, platform=platform or None,
                license_tier=license_tier or None,
                open_source=bools["open_source"],
                limit=offset + limit)
            total = len(catalog.alternatives_for(
                record.slug, platform=platform or None,
                license_tier=license_tier or None,
                open_source=bools["open_source"],
                limit=10 ** 9))
            items = [_record_view(r) for r in ranked]
            return {**base, **_page(items, limit, offset),
                    "total": total,
                    "has_more": offset + limit < total,
                    "reply": f"{total} alternative(s) to "
                             f"{record.name} in the catalogue "
                             "(no network on this read)."}
        if act == "watchlist":
            from .watchtower import VANTAGE, evaluate_verdict
            watch = stores.watch()
            items = []
            for target in sorted(watch.list_targets(),
                                 key=lambda t: t.name.lower()):
                verdict = evaluate_verdict(
                    target.name, watch.samples_for(target.name))
                if state and verdict.state != state:
                    continue
                if bools["critical_only"] and not target.critical:
                    continue
                if kind and target.kind != kind:
                    continue
                items.append({**target.to_dict(),
                              "state": verdict.state,
                              "samples": verdict.samples})
            return {**base, **_page(items, limit, offset),
                    "vantage": VANTAGE}
        if act == "verdict":
            from .watchtower import evaluate_verdict
            watch = stores.watch()
            target = watch.get_target(name)
            if target is None:
                return _err("not_found", "no such watch target")
            verdict = evaluate_verdict(
                target.name, watch.samples_for(target.name),
                signals=lists["signals"] or None)
            return {**base, "verdict": verdict.to_dict(),
                    "reply": f"{target.name}: {verdict.state} — "
                             f"{verdict.reason}"}
        if act == "incidents":
            watch = stores.watch()
            incidents = watch.list_incidents(
                active_only=bool(bools["active_only"]))
            if name:
                incidents = [i for i in incidents
                             if i.target == name]
            if state:
                incidents = [i for i in incidents
                             if i.state == state]
            items = [i.to_dict() for i in incidents]
            return {**base, **_page(items, limit, offset)}
        if act == "samples":
            watch = stores.watch()
            if watch.get_target(name) is None:
                return _err("not_found", "no such watch target")
            items = [sample.to_dict()
                     for sample in watch.samples_for(name)]
            return {**base, **_page(items, limit, offset)}
        if act == "learning_entries":
            collection = stores.collection()
            entries = collection.all_entries()
            if subject:
                entries = [e for e in entries
                           if subject.lower() in e.subject.lower()]
            if format_:
                entries = [e for e in entries
                           if e.format == format_]
            if level:
                entries = [e for e in entries
                           if e.level in ("all", level)]
            if state:
                entries = [e for e in entries
                           if e.health_status == state]
            if text:
                needle = text.lower()
                entries = [e for e in entries if needle in
                           " ".join((e.subject, e.title, e.provider,
                                     e.description)).lower()]
            items = [{**e.to_dict(), "slug": e.slug}
                     for e in entries]
            return {**base, **_page(items, limit, offset)}
        if act == "subjects":
            collection = stores.collection()
            counts: dict[str, int] = {}
            for entry in collection.all_entries():
                if entry.subject:
                    counts[entry.subject] = \
                        counts.get(entry.subject, 0) + 1
            items = [{"subject": key, "entries": counts[key]}
                     for key in sorted(counts)]
            return {**base, **_page(items, limit, offset)}
        if act == "watch_add":
            from .watchtower import WatchTarget
            watch = stores.watch()
            if watch.get_target(name) is not None:
                return _err("refused",
                            "that target is already watched")
            target = WatchTarget(
                name=name, url=url, kind=kind or "http",
                critical=bool(bools["critical"]),
                added_at=time.time(), note=note)
            if not watch.add_target(target):
                return _err("refused",
                            "that target is already watched")
            if watch.last_save_error:
                return _err("unavailable",
                            "watchtower store is unwritable")
            return {**base, "target": target.to_dict(),
                    "reply": f"Watching {name} — no verdict yet; "
                             "the baseline needs 30 probes first."}
        if act == "watch_remove":
            watch = stores.watch()
            if watch.get_target(name) is None:
                return _err("not_found", "no such watch target")
            watch.remove_target(name)
            if watch.last_save_error:
                return _err("unavailable",
                            "watchtower store is unwritable")
            return {**base, "removed": True,
                    "reply": f"Stopped watching {name}."}
        if act == "watch_check":
            from .watchtower import check_target
            watch = stores.watch()
            target = watch.get_target(name)
            if target is None:
                return _err("not_found", "no such watch target")
            result = check_target(
                watch, target, fetcher=fetchers["watch_fetcher"],
                connector=fetchers["watch_connector"],
                signals=lists["signals"] or None)
            return {**base, "check": _sanitize(result, home),
                    "reply": f"{name}: {result.get('state')} — "
                             f"{result.get('reason', '')}"}
        if act == "watch_tick":
            from .watchtower import run_watchtower_tick_once
            result = run_watchtower_tick_once(
                home=home, fetcher=fetchers["watch_fetcher"],
                connector=fetchers["watch_connector"],
                workers=workers)
            return {**base, "tick": _sanitize(result, home),
                    "reply": f"Watchtower tick: "
                             f"{result.get('checked', 0)} checked, "
                             f"{result.get('alerts', 0)} alert(s)."}
        if act == "refresh_all":
            from .department import refresh_all
            result = refresh_all(
                home, fetcher=fetchers["watch_fetcher"],
                connector=fetchers["watch_connector"],
                learning_fetcher=fetchers["learning_fetcher"],
                workers=workers,
                owner=bool(bools["owner"]))
            return {**base, "refresh": _sanitize(result, home),
                    "reply": "Sources refresh "
                             + ("complete." if result.get("ok")
                                else "finished with failures — "
                                     "see per-specialist results.")}
        if act == "software_refresh":
            from .software import AlternativeToSource
            catalog = stores.catalog(write=True)
            source = AlternativeToSource(
                catalog=catalog,
                fetcher=fetchers["software_fetcher"])
            ranked = source.alternatives(
                name, platform=platform or None,
                license_tier=license_tier or None,
                open_source=bools["open_source"],
                limit=offset + limit)
            items = [_record_view(r) for r in ranked]
            return {**base, **_page(items, limit, offset),
                    "total": len(items),
                    "has_more": False,
                    "reply": f"{len(items)} alternative(s) to "
                             f"{name} after live refresh."}
        if act == "software_upsert":
            from .software import SoftwareRecord
            record = SoftwareRecord(
                name=name, slug=slug or _slug_of(name),
                description=description, url=url,
                homepage=homepage, license_tier=license_tier,
                open_source=bool(bools["open_source"]),
                license_id=license_id,
                categories=lists["categories"],
                platforms=lists["platforms"],
                since_year=numbers["since_year"],
                likes=numbers["likes"],
                comments=numbers["comments"],
                alternatives_count=numbers["alternatives_count"],
                discontinued=bool(bools["discontinued"]),
                source="owner")
            if not record.slug:
                return _err("bad_input",
                            "name does not yield a slug")
            catalog = stores.catalog(write=True)
            catalog.upsert(record)
            if catalog.last_save_error:
                return _err("unavailable",
                            "software catalogue is unwritable")
            return {**base, "record": _record_view(record),
                    "reply": f"Catalogued {name}."}
        if act == "software_edge":
            catalog = stores.catalog()
            if catalog.record(from_slug) is None \
                    or catalog.record(to_slug) is None:
                return _err("not_found",
                            "both edge records must be catalogued")
            if from_slug == to_slug:
                return _err("bad_input",
                            "an alternative edge needs two records")
            writable = stores.catalog(write=True)
            before = len(writable.edges)
            writable.add_edge(from_slug, to_slug, note)
            if writable.last_save_error:
                return _err("unavailable",
                            "software catalogue is unwritable")
            return {**base, "edge": {"from": from_slug,
                                     "to": to_slug, "note": note},
                    "added": len(writable.edges) > before,
                    "reply": f"{to_slug} recorded as an "
                             f"alternative to {from_slug}."}
        if act == "learning_add":
            from .learning import CollectionEntry
            entry = CollectionEntry(
                subject=subject, title=title, provider=provider,
                url=url, format=format_, level=level or "all",
                description=description,
                provenance=provenance or "owner",
                seeded_at=time.strftime("%Y-%m-%d"))
            collection = stores.collection(write=True)
            collection.upsert(entry)
            if collection.last_save_error:
                return _err("unavailable",
                            "learning collection is unwritable")
            return {**base,
                    "entry": {**entry.to_dict(), "slug": entry.slug},
                    "reply": f"Added '{title}' to the free-learning "
                             "collection (not yet checked)."}
        if act == "learning_remove":
            collection = stores.collection()
            wanted = slug or text
            if collection.entry(wanted) is None:
                return _err("not_found", "no such learning entry")
            writable = stores.collection(write=True)
            writable.remove(wanted)
            if writable.last_save_error:
                return _err("unavailable",
                            "learning collection is unwritable")
            return {**base, "removed": True,
                    "reply": "Learning entry removed."}
        if act == "learning_refresh":
            from .learning import refresh_health
            collection = stores.collection(write=True)
            result = refresh_health(
                collection, fetcher=fetchers["learning_fetcher"],
                workers=workers)
            return {**base, "refresh": _sanitize(result, home),
                    "reply": f"Learning health: "
                             f"{result.get('checked', 0)} checked, "
                             f"{result.get('live', 0)} live."}
        if act == "learn":
            from .learning import LiveLearningSearch, learn_free
            collection = stores.collection()
            searcher = LiveLearningSearch(
                fetcher=fetchers["learning_fetcher"])
            result = learn_free(
                collection, subject, format=format_ or None,
                level=level or None, limit=limit,
                live_search=searcher)
            bands = {band: len(result.get(band) or [])
                     for band in ("vetted", "unchecked",
                                  "flagged", "live")}
            return {**base, "learn": _sanitize(result, home),
                    "bands": bands,
                    "reply": f"Free ways to learn {subject}: "
                             f"{bands['vetted']} vetted, "
                             f"{bands['unchecked']} unchecked, "
                             f"{bands['live']} live-search."}
    except OSError:
        return _err("unavailable", "sources store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"sources organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown sources action")


def format_sources_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Sources: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Sources {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("title")
                         or item.get("subject")
                         or item.get("specialist")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("target") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Sources: {stats['software_records']} software "
                f"record(s), {stats['watch_targets']} watch "
                f"target(s), {stats['learning_entries']} learning "
                f"entries ({stats['status']})")
    return f"Sources {act}: ok"


__all__ = ["GET_READS", "READS", "SOURCES_QUERY_ACTIONS",
           "WRITES", "format_sources_query", "sources_is_write",
           "sources_query"]
