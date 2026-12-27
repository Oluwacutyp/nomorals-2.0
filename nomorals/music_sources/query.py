"""Music sources parity query: one validated composition.

Wave 302. Delegates to the music_sources organ (legal source
registry census over the built-in catalogue or caller rows,
focus-mix planning over caller tracks, radio station filtering
over a caller list, profile-aware sizing, NM_MUSIC_SOURCES_*
owner caps) and the department corporation (specialists,
capabilities, sizing, metrics, learning, QA, doctor,
standalone proof). Catalog reads create nothing and answer
counts/catalogue only; caller rows/tracks/stations, filters
and every write are POST-only at the endpoint and fail closed
without tenant_id + owner_id. ``python -m
nomorals.music_sources`` (legacy department verbs preserved)
and plain ``music_sources <verb>`` delegation land here; the
brain ``music_sources_department`` tool delegates parity verbs
here too. Searching, probing, downloading, registry play,
enrichment and live radio stay on their service surfaces —
this query opens no socket, downloads nothing, plays nothing
and stores no caller rows; its computes are stateless over
caller input (registry/source counts, a focus-mix plan's
shape, radio filter counts, profile sizing widths).

Honest provenance: scoped computes are stateless over caller
input. Outcomes land in the shared department-learning ledger
under ``<home>/department_learning/`` — the only home store
this surface probes. A missing ledger reads empty and is
labelled missing — reads never create it. A corrupt ledger is
named by scoped ``store``, blocks writes, and is never
emptied, moved or overwritten by this surface; a symlinked
store/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
falsy-zero caller values (a 0-second track, 0 votes, 0
health-check hours, a 0-minute target) and ``workers`` 0
(sized to the work, owner-unlimited width) are real values,
never dropped as falsy; unknown profile kinds are named bad
input, never silently fallen back. Validation runs before
any store touch; no absolute path, tenant/owner id, filter,
source/station/track id or caller content is echoed, and
organ errors that quote caller input are re-named generically
here.

Controls audit (no moral/artificial limits): nothing filters
what sources the owner registers, mixes or stations they
plan; caps are owner-set with 0 = unlimited where a cap
exists and lane width is owner-set without ceiling. What
remains is owner sovereignty / anti-hijack / reliability
only: tenant+owner scoping, symlink/corrupt-store refusal,
strict types (a bare string is never a list and is never
char-split, ``"false"`` is never a success verdict, a boolean
flag or a number, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps', 'department', 'health', 'metrics', 'learning', 'qa', 'store', 'doctor', 'sizing', 'registry', 'mix', 'radio')
WRITES = ("outcome_record", "proof", "command", "dispatch")
MUSIC_SOURCES_QUERY_ACTIONS = READS + WRITES
GET_READS = ('status', 'home', 'actions', 'help', 'specialists', 'capabilities', 'catalog', 'modules', 'caps')
_ALIASES = {'demo': 'proof', 'selftest': 'proof', 'self_test': 'proof', 'list': 'specialists', 'retention': 'caps', 'sources': 'registry', 'census': 'registry', 'stations': 'radio', 'focus': 'mix', 'mixes': 'mix', 'profiles': 'sizing', 'profile': 'sizing', 'stats': 'metrics'}
_FIELDS = {'name', 'args', 'kind', 'tenant_id', 'contains', 'query', 'text', 'actor_id', 'latency_ms', 'success', 'home', 'sources', 'tracks', 'stations', 'target_minutes', 'owner_id', 'offset', 'workers', 'detail', 'limit'}
_STR = {'name', 'args', 'kind', 'tenant_id', 'contains', 'query', 'text', 'owner_id', 'actor_id', 'detail'}
_INTS = ('limit', 'offset', 'workers')
_FLOATS = ('latency_ms', 'target_minutes')
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = 'Music sources: Devon\'s legal source registry, health prober, enrichment chain, download plans, registry play, radio directory, focus mixes, placements. \'python -m nomorals.music_sources actions\' counts, \'python -m nomorals.music_sources caps\' lists owner caps (0 = unlimited), \'python -m nomorals.music_sources registry\' counts the source catalogue. Search/probe/download/play stay on their service surfaces; this query opens no socket and stores no caller rows.'
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret", "token", "password", "authorization", "home", "root", "path", "store", "last_error", "state_dir", "text"}

_SOURCE_STR = {"id", "name", "licence", "class", "source_class",
               "volatility", "auth", "quality_ceiling"}
_SOURCE_BOOL = {"bulk", "api", "bot_wall"}
_SOURCE_KEYS = _SOURCE_STR | _SOURCE_BOOL | {"health_check_hours",
                                             "formats"}
_TRACK_STR = {"id", "title", "artist", "key", "source_id"}
_TRACK_NUM = {"duration_s", "energy", "bpm"}
_TRACK_KEYS = _TRACK_STR | _TRACK_NUM | {"tags"}
_STATION_STR = {"id", "name", "city", "region", "country",
                "country_code", "language", "health", "source"}
_STATION_KEYS = _STATION_STR | {"genres", "votes", "lat", "lon"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def music_sources_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "music_sources",
            "error_kind": kind, "error": message,
            "provenance": "music_sources organ", **extra}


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
    """Read-only store census; creates/empties/moves nothing.

    Covers the shared department-learning ledger only.
    Corruption is named here, never quarantined, emptied or
    overwritten by this surface."""
    ledger_dir = home / "department_learning"
    journal = ledger_dir / "journal.jsonl"
    ledger_snapshot = ledger_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; organ service state "
                         "is never opened or read here",
        "journal_rows": 0,
        "ledger_snapshot_present": False}
    if any(p.is_symlink() for p in (home, ledger_dir, journal,
                                    ledger_snapshot)):
        probe["state"] = "symlink"
        return probe
    if not (journal.is_file() or ledger_snapshot.is_file()):
        return probe
    probe["present"] = True
    probe["ledger_snapshot_present"] = ledger_snapshot.is_file()
    try:
        if ledger_snapshot.is_file():
            json.loads(ledger_snapshot.read_text(
                encoding="utf-8"))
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


def _is_number(value: Any) -> bool:
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(float(value)))


def _validate_rows(rows_in: Any, label: str, keys: set,
                   str_keys: set, bool_keys: set,
                   num_keys: set, list_keys: set,
                   nonneg_keys: set) -> list[dict] | dict:
    """Strict caller-row validation; generic errors, no echo."""
    if isinstance(rows_in, (str, bytes, dict)) \
            or not isinstance(rows_in, (list, tuple)):
        return _err("bad_input",
                    f"{label} must be a list of objects (a bare "
                    "string is never char-split)")
    if not rows_in:
        return _err("bad_input", f"{label} must not be empty")
    rows: list[dict] = []
    for row in rows_in:
        if not isinstance(row, dict):
            return _err("bad_input",
                        f"each {label} entry must be an object "
                        "('false' is never an entry)")
        if set(row) - keys:
            return _err("bad_input",
                        f"unknown {label} field(s)")
        for key in str_keys & set(row):
            if row[key] is not None \
                    and not isinstance(row[key], str):
                return _err("bad_input",
                            f"{label} {key} must be a string")
        for key in bool_keys & set(row):
            if row[key] is not None \
                    and not isinstance(row[key], bool):
                return _err("bad_input",
                            f"{label} {key} must be a boolean "
                            "('false' is never a boolean)")
        for key in num_keys & set(row):
            if row[key] is None:
                continue
            if not _is_number(row[key]):
                return _err("bad_input",
                            f"{label} {key} must be a number "
                            "('false' is never a number)")
            if key in nonneg_keys and row[key] < 0:
                return _err("bad_input",
                            f"{label} {key} must be at least 0")
        for key in list_keys & set(row):
            value = row[key]
            if value is None:
                continue
            if isinstance(value, (str, bytes)) \
                    or not isinstance(value, (list, tuple)) \
                    or any(not isinstance(v, str) for v in value):
                return _err("bad_input",
                            f"{label} {key} must be a list of "
                            "strings (a bare string is never a "
                            "list)")
        rows.append(dict(row))
    return rows


def music_sources_query(action: Any = "status", *,
                        context: Any = None,
                        **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in MUSIC_SOURCES_QUERY_ACTIONS:
        return _err("bad_input", "unknown music_sources action")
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
    for key in _INTS:
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _FLOATS:
        if kw.get(key) is not None and not _is_number(kw[key]):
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
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    target_minutes = kw.pop("target_minutes", None)
    if target_minutes is not None and target_minutes < 0:
        return _err("bad_input",
                    "target_minutes must be at least 0")
    success = kw.pop("success", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name_, detail = s("name"), s("detail")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)
    kind = s("kind")
    sources_in = kw.pop("sources", None)
    tracks_in = kw.pop("tracks", None)
    stations_in = kw.pop("stations", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/music_sources ", "music_sources ",
                        "/music sources ", "music sources "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in MUSIC_SOURCES_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "outcome_record", "mix")
                  + ('sizing', 'registry', 'radio')}
        if verb in simple and not rest:
            act = verb
        elif verb in (("specialists", "capabilities", "modules")
                + ('caps', 'registry', 'radio')) and rest:
            act, contains = verb, rest
        elif verb == "sizing" and rest \
                and "sizing" in MUSIC_SOURCES_QUERY_ACTIONS:
            act, kind = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input",
                        "not a music_sources command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in MUSIC_SOURCES_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a music_sources action "
                        "in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                ch in val for ch in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "outcome_record" and not (name_ and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    sources: list[dict] | None = None
    if act == "registry" and sources_in is not None:
        checked = _validate_rows(
            sources_in, "sources", _SOURCE_KEYS, _SOURCE_STR,
            _SOURCE_BOOL, {"health_check_hours"}, {"formats"},
            {"health_check_hours"})
        if isinstance(checked, dict):
            return checked
        sources = checked
    tracks: list[dict] | None = None
    if act == "mix":
        checked = _validate_rows(
            tracks_in, "tracks", _TRACK_KEYS, _TRACK_STR, set(),
            _TRACK_NUM, {"tags"}, {"duration_s", "bpm"})
        if isinstance(checked, dict):
            return checked
        tracks = checked
    stations: list[dict] | None = None
    if act == "radio":
        checked = _validate_rows(
            stations_in, "stations", _STATION_KEYS, _STATION_STR,
            set(), {"votes", "lat", "lon"}, {"genres"},
            {"votes"})
        if isinstance(checked, dict):
            return checked
        for row in checked:
            if row.get("votes") is not None \
                    and not isinstance(row["votes"], int):
                return _err("bad_input",
                            "stations votes must be an integer")
            for key, low, high in (("lat", -90.0, 90.0),
                                   ("lon", -180.0, 180.0)):
                if row.get(key) is not None \
                        and not low <= row[key] <= high:
                    return _err("bad_input",
                                f"stations {key} out of range")
        stations = checked
    if act == "sizing" and kind:
        from .department import PROFILE_KINDS
        if kind.lower() not in PROFILE_KINDS:
            return _err("bad_input",
                        "unknown profile kind (named, never "
                        "silently fallen back)")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "music_sources store must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "music_sources store is damaged; refusing "
                    "to write over corruption or "
                    "empty/overwrite it (store names the "
                    "damage)")
    base = {"ok": True, "department": "music_sources",
            "action": act, "provenance": "music_sources organ"}
    from .department import CAPABILITIES, MODULES, SPECIALISTS
    specialists = [spec.to_dict() for spec in SPECIALISTS]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in MUSIC_SOURCES_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": [
                    "python -m nomorals.music_sources actions",
                    "python -m nomorals.music_sources status"]}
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
    if act == "modules":
        items = [{"module": m} for m in MODULES]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["module"].lower()]
        return {**base, **_page(items, limit, offset)}

    if act == "caps":
        def _env_int(env_name: str) -> int:
            raw = (os.environ.get(env_name) or "").strip()
            return int(raw) if raw.isdigit() else 0

        rows = [
            ("NM_MUSIC_SOURCES_WORKERS",
             _env_int("NM_MUSIC_SOURCES_WORKERS"),
             "owner-pinned lane workers", "sized to the work"),
            ("NM_MUSIC_SOURCES_OWNER_RESERVE",
             _env_int("NM_MUSIC_SOURCES_OWNER_RESERVE"),
             "owner interactive lane reserve", "no reserve pin"),
            ("NM_MUSIC_SOURCES_LEARNING",
             (os.environ.get("NM_MUSIC_SOURCES_LEARNING")
              or "on").strip().lower() or "on",
             "department learning switch",
             "mode string, not a cap"),
        ]
        items = [{"cap": cap, "default": value,
                  "description": desc, "zero_means": zero}
                 for cap, value, desc, zero in rows]
        if contains:
            items = [i for i in items
                     if contains.lower() in i["cap"].lower()]
        return {**base, **_page(items, limit, offset),
                "caps_total": len(rows)}

    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "modules": len(MODULES),
                          "actions": len(
                              MUSIC_SOURCES_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no store created on "
                                          "catalog reads"},
                "reply": f"Music sources: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless compute over caller input.
    if act in ('registry', 'mix', 'radio'):
        try:
            if act == "registry":
                from .registry import (VALID_CLASSES,
                                       VALID_VOLATILITIES,
                                       all_sources,
                                       registry_integrity)
                needle = contains.lower()

                def _bucket(value: Any, known: Any) -> str:
                    text_v = str(value or "").strip().lower()
                    return text_v if text_v in known else "other"

                if sources is None:
                    rows = all_sources()
                    integrity = registry_integrity()
                    classes: dict[str, int] = {}
                    volatilities: dict[str, int] = {}
                    for row in rows:
                        key = _bucket(row.source_class,
                                      VALID_CLASSES)
                        classes[key] = classes.get(key, 0) + 1
                        key = _bucket(row.volatility,
                                      VALID_VOLATILITIES)
                        volatilities[key] = \
                            volatilities.get(key, 0) + 1
                    matched = sum(
                        1 for row in rows if not needle or needle
                        in " ".join([row.id, row.name,
                                     row.source_class,
                                     row.licence]).lower())
                    payload = {
                        "caller_supplied": False,
                        "rows": len(rows),
                        "unique_ids": integrity["unique_ids"],
                        "integrity_ok": bool(integrity["ok"]),
                        "classes": classes,
                        "volatilities": volatilities,
                        "licence_present": sum(
                            1 for row in rows
                            if row.licence.strip()),
                        "bulk": sum(1 for row in rows if row.bulk),
                        "api": sum(1 for row in rows if row.api),
                        "bot_wall": sum(
                            1 for row in rows if row.bot_wall),
                        "matched": matched, "stored": False}
                else:
                    classes = {}
                    volatilities = {}
                    for row in sources:
                        key = _bucket(
                            row.get("source_class")
                            or row.get("class"), VALID_CLASSES)
                        classes[key] = classes.get(key, 0) + 1
                        key = _bucket(row.get("volatility"),
                                      VALID_VOLATILITIES)
                        volatilities[key] = \
                            volatilities.get(key, 0) + 1
                    matched = sum(
                        1 for row in sources if not needle
                        or needle in " ".join(
                            str(row.get(k) or "") for k in
                            ("source_class", "class", "licence",
                             "volatility")).lower())
                    payload = {
                        "caller_supplied": True,
                        "rows": len(sources),
                        "unique_ids": len({
                            row["id"] for row in sources
                            if row.get("id")}),
                        "classes": classes,
                        "volatilities": volatilities,
                        "licence_present": sum(
                            1 for row in sources
                            if str(row.get("licence")
                                   or "").strip()),
                        "bulk": sum(1 for row in sources
                                    if row.get("bulk") is True),
                        "api": sum(1 for row in sources
                                   if row.get("api") is True),
                        "bot_wall": sum(
                            1 for row in sources
                            if row.get("bot_wall") is True),
                        "zero_health_hours_honoured": any(
                            row.get("health_check_hours") == 0
                            for row in sources),
                        "matched": matched, "stored": False}
                return {**base, act: payload,
                        "reply": f"Music sources registry: "
                                 f"{payload['matched']}/"
                                 f"{payload['rows']} row(s) "
                                 "counted; nothing searched, "
                                 "probed, downloaded or stored."}
            if act == "mix":
                from .focus_mixes import FocusTrack, default_planner
                pool = [
                    FocusTrack(
                        id=f"track-{i}", title="track",
                        duration_s=float(
                            row["duration_s"]
                            if row.get("duration_s") is not None
                            else 180.0),
                        energy=float(
                            row["energy"]
                            if row.get("energy") is not None
                            else 0.5),
                        bpm=(float(row["bpm"])
                             if row.get("bpm") is not None
                             else None))
                    for i, row in enumerate(tracks or [])]
                target = (25.0 if target_minutes is None
                          else float(target_minutes))
                planned, _plan = default_planner(pool, target)
                payload = {
                    "tracks_in": len(pool),
                    "planned": len(planned),
                    "duration_in_s": round(
                        sum(t.duration_s for t in pool), 3),
                    "planned_duration_s": round(
                        sum(t.duration_s for t in planned), 3),
                    "target_minutes": target,
                    "zero_duration_honoured": any(
                        t.duration_s == 0 for t in pool),
                    "stored": False}
                return {**base, act: payload,
                        "reply": f"Music sources mix: "
                                 f"{payload['planned']} track(s) "
                                 f"planned from "
                                 f"{payload['tracks_in']}; "
                                 "nothing played or stored."}
            if act == "radio":
                from .radio import _genre_matches, normalize_place
                needle = normalize_place(contains)
                known_health = ("unchecked", "up", "down",
                                "unknown")
                matched_rows = []
                for row in stations or []:
                    if not needle:
                        matched_rows.append(row)
                        continue
                    places = " ".join(
                        normalize_place(str(row.get(k) or ""))
                        for k in ("name", "city", "region",
                                  "country"))
                    genres = [str(g) for g in
                              (row.get("genres") or [])]
                    if needle in places or _genre_matches(
                            contains, genres):
                        matched_rows.append(row)
                by_health: dict[str, int] = {}
                for row in matched_rows:
                    key = str(row.get("health")
                              or "unchecked").strip().lower()
                    key = key if key in known_health else "other"
                    by_health[key] = by_health.get(key, 0) + 1
                payload = {
                    "stations_in": len(stations or []),
                    "matched": len(matched_rows),
                    "by_health": by_health,
                    "votes_matched": sum(
                        int(row["votes"]) for row in matched_rows
                        if row.get("votes") is not None),
                    "zero_votes_honoured": any(
                        row.get("votes") == 0
                        for row in matched_rows),
                    "cities_matched": len({
                        normalize_place(str(row.get("city")))
                        for row in matched_rows
                        if row.get("city")}),
                    "genres_matched": len({
                        str(g).strip().lower()
                        for row in matched_rows
                        for g in (row.get("genres") or [])
                        if str(g).strip()}),
                    "stored": False}
                return {**base, act: payload,
                        "reply": f"Music sources radio: "
                                 f"{payload['matched']}/"
                                 f"{payload['stations_in']} "
                                 "station(s) matched; nothing "
                                 "probed, played or stored."}
        except Exception as exc:  # noqa: BLE001 — named, not echoed
            return _err("upstream",
                        f"music_sources organ failed "
                        f"({type(exc).__name__})")

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Music sources store: "
                             f"{probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "music_sources",
                                "capabilities": list(CAPABILITIES)},
                    "reply": f"Music sources department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Music sources department health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Music sources doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            sizing = dept.music_sources_sizing(kind.lower())
            return {**base,
                    "sizing": {"workers": sizing["workers"],
                               "requested_workers": workers,
                               "workers_defaulted": not workers,
                               "profile_kind":
                                   sizing.get("profile_kind"),
                               "batch_width":
                                   sizing.get("batch_width"),
                               "background_width":
                                   sizing.get("background_width"),
                               "capabilities": len(
                                   sizing.get("capabilities")
                                   or []),
                               "owner_reserve":
                                   sizing.get("owner_reserve", 1),
                               "capability_invariant": True},
                    "reply": "Music sources sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Music sources learning: success "
                             "AND failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            raw_checks = payload.get("checks") or []
            checks = ([{"check": k, "ok": bool(v)}
                       for k, v in sorted(raw_checks.items())]
                      if isinstance(raw_checks, dict)
                      else [{"check": ch.get("check")
                              or ch.get("name", "check"),
                             "ok": bool(ch.get("ok"))}
                            if isinstance(ch, dict)
                            else {"check": str(ch), "ok": True}
                            for ch in raw_checks])
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Music sources QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for ch in checks if ch.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_music_sources_outcome(
                name_, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "proof": payload,
                    "reply": "Music sources standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real organs, hermetic; no "
                             "network, no caller values)."}
    except OSError:
        return _err("unavailable",
                    "music_sources store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"music_sources organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown music_sources action")


def format_music_sources_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Music sources: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Music sources {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("module")
                         or item.get("cap")
                         or item.get("check", "item"))
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Music sources: {stats['specialists']} "
                f"specialists, store {stats['store_state']}")
    return f"Music sources {act}: ok"


__all__ = ["GET_READS", "MUSIC_SOURCES_QUERY_ACTIONS", "READS",
           "WRITES", "format_music_sources_query",
           "music_sources_is_write", "music_sources_query"]
