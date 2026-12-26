"""Wave 229 parity composition: ``preferences_query``.

The preferences organ (cross-domain learned taste: per-domain
descriptor axes, weights learned only from explicit
approve/disapprove signals starting at zero, a signal audit log,
suggest/reader ranking read back by music and search, and
representation-ledger learning) behind one composed query:
status/home/actions/list/search/show/weights/signals/adapters/
capabilities/config/health/metrics/learning/department/qa/doctor
reads (paged, creating nothing) and like/dislike/record/rank/
reader_rank/score/learn/clear/batch_record/batch_rank writes
(POST-only, so an item, candidate or ledger entry never rides a
query string; rank/score are POST-only because candidate content
is the payload and ranking records a learning outcome).  The
brain tool (``preferences``), the ``nm prefs`` CLI and the
``/prefs`` chat board delegate to this same query, legacy shapes
kept at those surfaces.

Validation runs before the store is touched; garbage types,
bare-string candidate/entry/batch lists, ``"false"`` truthiness
(an approve of ``"false"`` is refused, never read as approval),
bool-as-number (limit/weight), falsy-zero laundering (limit 0
widening to everything, reader weight 0 read as absent) and
blank-home cwd drift refuse by name, and a field that does not
belong to an action is named, never silently ignored.  A missing
store reads as an empty, not-ready taste store and creates
nothing (renders run over an in-memory store); a symlinked store
file (or symlinked ``data`` directory under the home) is refused;
a corrupt SQLite store is named unavailable and left
byte-for-byte untouched, a corrupt JSON store is quarantined by
name and named unavailable — never silently emptied or read as a
fabricated zero.  An ambiguous domain or axis prefix is named as
ambiguous, never folded into not-found; rows are scoped to one
person id (``owner`` by default) fail-closed — a blank person id
never falls back to the owner — and no caller-sent text,
filesystem path, person id or learned value is echoed back in an
error.  Owner-context only, like every preferences surface.  No
taste is baked in and nothing is filtered or moralised: weights
are learned from the person's own signals only.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

__all__ = ["PREFERENCES_QUERY_ACTIONS", "preferences_is_write",
           "preferences_query", "format_preferences_query"]

PREFERENCES_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "weights", "signals", "adapters", "capabilities", "config",
    "health", "metrics", "learning", "department", "qa",
    "doctor",
    "like", "dislike", "record", "rank", "reader_rank",
    "score", "learn", "clear", "batch_record", "batch_rank")
_PQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "domains": "list",
               "approve": "like", "disapprove": "dislike",
               "erase": "clear", "reset": "clear",
               "department_status": "department"}
_PQ_WRITE_ACTIONS = frozenset((
    "like", "dislike", "record", "rank", "reader_rank",
    "score", "learn", "clear", "batch_record", "batch_rank"))
_PQ_SOURCE = (
    "Devon preferences organ (nomorals.preferences — learned "
    "cross-domain taste, weights from explicit signals only, "
    "starting at zero; owner-context only)")
_PQ_DOMAIN_ACTIONS = ("show", "like", "dislike", "record",
                      "rank", "reader_rank", "score", "clear")
_PQ_FIELDS = {
    "query": ("actions", "search", "list", "adapters",
              "capabilities"),
    "domain": _PQ_DOMAIN_ACTIONS + ("weights", "signals"),
    "axis": ("weights", "search"),
    "value": ("weights",),
    "item": ("like", "dislike", "record", "score"),
    "candidates": ("rank", "reader_rank"),
    "entries": ("learn",),
    "batch": ("batch_record", "batch_rank"),
    "approve": ("record",),
    "source": ("like", "dislike", "record", "learn",
               "batch_record"),
    "confirm": ("clear",),
    "mode": ("reader_rank", "score"),
    "weight": ("reader_rank", "score"),
    "include_zero": ("weights",),
}
_PQ_STR_FIELDS = ("query", "domain", "axis", "value", "source",
                  "mode")
_PQ_BOOL_FIELDS = ("approve", "confirm", "include_zero")
_PQ_LIST_FIELDS = ("candidates", "entries", "batch")
_PQ_MODES = ("boost", "filter", "off")
_PQ_CONTAINERS = ("attributes", "axes", "features",
                  "descriptor", "metadata")
# Actions that mutate the taste store itself (rank/reader_rank/
# score/batch_rank are POST-only for candidate content but read
# the store — over a missing store they create nothing).
_PQ_STORE_WRITE_ACTIONS = frozenset((
    "like", "dislike", "record", "learn", "clear",
    "batch_record"))


def preferences_is_write(action: Any) -> bool:
    """True when the action writes / is POST-only."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _PQ_ALIASES.get(act, act) in _PQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, os.PathLike)) \
                and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _resolve_store_path(context: Any, home: Any,
                        store_path: Any) -> tuple[Path, bool]:
    """(store path, derived_from_home).  Explicit store path wins,
    then an explicit/context home (the chat surface's store),
    then ``NM_PREFS_STORE``, then the env home — a blank
    ``NM_HOME`` falls through to ``NOMORALS_HOME`` and then
    ``~/.nomorals``, never the current directory."""
    if isinstance(store_path, (str, os.PathLike)) \
            and str(store_path).strip():
        return Path(os.path.expanduser(
            os.fspath(store_path).strip())), False
    if (isinstance(home, (str, os.PathLike))
            and str(home).strip()) or _home_from_context(context):
        return Path(_resolve_home(context, home)) / "data" \
            / "preferences.sqlite", True
    explicit = (os.environ.get("NM_PREFS_STORE") or "").strip()
    if explicit:
        return Path(os.path.expanduser(explicit)), False
    return Path(_resolve_home(context, home)) / "data" \
        / "preferences.sqlite", True


def _pq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _PQ_SOURCE, **extra}
    out["reply"] = format_preferences_query(out)
    return out


def _pq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _probe_store(path: Path) -> str:
    """``missing`` | ``empty`` | ``ready`` | ``corrupt`` —
    read-only, creates nothing, never repairs."""
    if not path.is_file():
        return "missing"
    if str(path).lower().endswith(".json"):
        return "ready" if _json_shape_ok(path) else "corrupt"
    if path.stat().st_size == 0:
        return "empty"
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE "
                "type='table' AND name='preferences'").fetchone()
            if row is None:
                return "empty"
            cols = {r[1] for r in conn.execute(
                "PRAGMA table_info(preferences)")}
            if not {"domain", "axis", "value", "weight"} <= cols:
                return "corrupt"
            conn.execute(
                "SELECT COUNT(*) FROM preferences").fetchone()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return "corrupt"
    return "ready"


def _json_shape_ok(path: Path) -> bool:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(raw, dict):
        return False
    weights = raw.get("weights", {})
    signals = raw.get("signals", [])
    if not isinstance(weights, dict) \
            or not isinstance(signals, list) \
            or any(not isinstance(s, dict) for s in signals):
        return False
    # Walk person/domain/axis/value nesting (legacy domain-keyed
    # shape is one level shallower); every leaf weight must be a
    # finite non-bool number, never silently dropped garbage.
    stack = [weights]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, bool) \
                or not isinstance(node, (int, float)) \
                or not math.isfinite(float(node)):
            return False
    return True


def _quarantine_json(path: Path) -> str:
    """Move a corrupt JSON store aside by name; returns the
    quarantine basename (never a path)."""
    stamp = int(time.time())
    for suffix in range(100):
        name = f"{path.name}.corrupt-{stamp}" + (
            f"-{suffix}" if suffix else "")
        target = path.with_name(name)
        if not target.exists():
            try:
                os.replace(path, target)
                return name
            except OSError:
                return ""
    return ""


def _resolve_store(context: Any, home: Any, store_path: Any,
                   store: Any, service: Any, person: str,
                   *, write: bool):
    """(service, store_state, refusal, owned_store).

    ``store``/``service`` is the internal seam for surfaces that
    already hold one; endpoint and direct callers pass
    home/context/store_path.  Reads over a missing/empty store
    run on an in-memory store so they create nothing on disk."""
    from .service import PreferencesService
    from .store import PreferenceStore

    if service is not None:
        held = getattr(service, "store", None)
        if getattr(service, "person_id", person) == person:
            return service, "ready", None, None
        return PreferencesService(store=held, person_id=person), \
            "ready", None, None
    if store is not None:
        if getattr(store, "recovered_from_corruption", False):
            backup = os.path.basename(
                str(getattr(store, "corrupt_backup", "") or ""))
            return None, "corrupt", (
                "preferences store was corrupt — quarantined"
                + (f" as {backup}" if backup else "")
                + " and named here, never silently emptied"), None
        return PreferencesService(store=store, person_id=person), \
            "ready", None, None
    path, from_home = _resolve_store_path(context, home, store_path)
    if path.is_symlink() or (from_home
                             and path.parent.is_symlink()):
        return None, "refused", (
            "preferences store is a symlink — refused, nothing "
            "read or written through it"), None
    state = _probe_store(path)
    if state == "corrupt":
        if str(path).lower().endswith(".json"):
            quarantined = _quarantine_json(path)
            return None, state, (
                "preferences store is corrupt — quarantined"
                + (f" as {quarantined}" if quarantined else "")
                + " and named here, never silently emptied"), None
        return None, state, (
            "preferences store is corrupt — named here and left "
            "untouched, never silently emptied"), None
    if state in ("missing", "empty") and not write:
        memory = PreferenceStore(":memory:")
        return PreferencesService(store=memory, person_id=person), \
            state, None, memory
    if write and state == "missing":
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None, state, (
                "preferences home is unwritable — named here, "
                "nothing created"), None
        if path.is_symlink() or (from_home
                                 and path.parent.is_symlink()):
            return None, "refused", (
                "preferences store is a symlink — refused, "
                "nothing read or written through it"), None
    try:
        real = PreferenceStore(str(path))
    except (sqlite3.Error, OSError):
        return None, "corrupt", (
            "preferences store is damaged or unwritable — named "
            "here, never silently emptied"), None
    if getattr(real, "recovered_from_corruption", False):
        backup = os.path.basename(
            str(getattr(real, "corrupt_backup", "") or ""))
        return None, "corrupt", (
            "preferences store was corrupt — quarantined"
            + (f" as {backup}" if backup else "")
            + " and named here, never silently emptied"), real
    return PreferencesService(store=real, person_id=person), \
        state, None, real


def _resolve_domain(ref: str):
    """Exact domain or unique prefix; ambiguity named.
    (domain, candidates, ambiguous) — catalogue only, the store
    is never touched to resolve a domain."""
    from .store import DOMAIN_DESCRIPTORS

    if ref in DOMAIN_DESCRIPTORS:
        return ref, [], False
    by_prefix = [d for d in sorted(DOMAIN_DESCRIPTORS)
                 if d.startswith(ref)]
    if len(by_prefix) == 1:
        return by_prefix[0], [], False
    if len(by_prefix) > 1:
        return None, by_prefix, True
    return None, sorted(DOMAIN_DESCRIPTORS), False


def _resolve_axis(domain: str, ref: str):
    from .store import DOMAIN_DESCRIPTORS

    axes = list(DOMAIN_DESCRIPTORS[domain]["axes"])
    if ref in axes:
        return ref, [], False
    by_prefix = [a for a in axes if a.startswith(ref)]
    if len(by_prefix) == 1:
        return by_prefix[0], [], False
    if len(by_prefix) > 1:
        return None, by_prefix, True
    return None, axes, False


def _validate_item(item: Any, domain: str, label: str,
                   *, allow_empty: bool = False) -> str | None:
    """Item/candidate shape: a dict whose axis values are scalars
    or lists of scalars — a nested dict or a bool on an axis is
    garbage named here, never stringified into a learned value."""
    from .store import DOMAIN_DESCRIPTORS

    if not isinstance(item, dict):
        return f"{label} must be an object of axis:value pairs"
    if not item and not allow_empty:
        return f"{label} must be a non-empty object"
    axes = set(DOMAIN_DESCRIPTORS[domain]["axes"])
    for key, value in item.items():
        if not isinstance(key, str) or not key.strip():
            return f"{label} keys must be non-blank strings"
        problem = _validate_value(value, key.strip().lower(),
                                  axes, domain, label)
        if problem:
            return problem
    return None


def _validate_value(value: Any, key: str, axes: set,
                    domain: str, label: str) -> str | None:
    if isinstance(value, dict):
        if key not in _PQ_CONTAINERS and key != domain:
            return (f"{label} value for a field must be a scalar "
                    "or a list of scalars, not an object")
        for inner_key, inner in value.items():
            if not isinstance(inner_key, str) \
                    or not inner_key.strip():
                return f"{label} keys must be non-blank strings"
            problem = _validate_value(
                inner, inner_key.strip().lower(), axes, domain,
                label)
            if problem:
                return problem
        return None
    if isinstance(value, (list, tuple)):
        if key == "tags":
            if any(not isinstance(v, str) for v in value):
                return f"{label} tags must be a list of strings"
            return None
        for entry in value:
            problem = _validate_value(entry, key, axes, domain,
                                      label)
            if problem:
                return problem
        return None
    if isinstance(value, bool):
        if key in axes:
            return (f"{label} axis values must not be booleans")
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return f"{label} numbers must be finite"
        return None
    if isinstance(value, str) or value is None:
        return None
    return f"{label} values must be scalars or lists of scalars"


def _scrub_paths(value: Any) -> Any:
    """Absolute filesystem paths collapse to their final name."""
    import re

    if isinstance(value, dict):
        return {k: _scrub_paths(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_paths(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"/(?:[\w.\-]+/){2,}[\w.\-]*",
                      lambda m: m.group(0).rsplit("/", 1)[-1],
                      value)
    return value


def preferences_query(action: str = "status", *, query: Any = "",
                      domain: Any = None, axis: Any = None,
                      value: Any = None, item: Any = None,
                      candidates: Any = None,
                      entries: Any = None, batch: Any = None,
                      approve: Any = None, source: Any = None,
                      confirm: Any = None, mode: Any = None,
                      weight: Any = None,
                      include_zero: Any = None,
                      person_id: Any = None, user_id: Any = None,
                      limit: Any = 20, offset: Any = 0,
                      home: Any = None, store_path: Any = None,
                      context: Any = None, store: Any = None,
                      service: Any = None) -> dict[str, Any]:
    """Compose the preferences organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; like/dislike/record/rank/reader_rank/score/
    learn/clear/batch_record/batch_rank are the writes
    (POST-only).  ``store``/``service`` is the internal seam for
    surfaces that hold the store (brain/chat/CLI); endpoint and
    direct callers pass home/context/store_path instead."""
    if action is not None and not isinstance(action, str):
        return _pq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PQ_ALIASES.get(raw, raw)
    if action not in PREFERENCES_QUERY_ACTIONS:
        return _pq_err(
            "unknown preferences action — "
            + " | ".join(PREFERENCES_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _pq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _pq_err("home must be a non-blank path",
                       action=action)
    if store_path is not None and (not isinstance(
            store_path, (str, os.PathLike))
            or not str(store_path).strip()):
        return _pq_err("store_path must be a non-blank path",
                       action=action)
    for fname, val in (("person_id", person_id),
                       ("user_id", user_id)):
        if val is not None and (not isinstance(val, str)
                                or not val.strip()):
            return _pq_err(
                f"{fname} must be a non-blank string — a blank "
                "person never falls back to the owner",
                action=action)
    if person_id is not None and user_id is not None \
            and person_id.strip() != user_id.strip():
        return _pq_err("person_id and user_id disagree",
                       action=action)
    person = (person_id or user_id or "owner").strip()
    supplied = {"query": query, "domain": domain, "axis": axis,
                "value": value, "item": item,
                "candidates": candidates, "entries": entries,
                "batch": batch, "approve": approve,
                "source": source, "confirm": confirm,
                "mode": mode, "weight": weight,
                "include_zero": include_zero}
    for fname, allowed in _PQ_FIELDS.items():
        val = supplied[fname]
        if val is None:
            continue
        if fname in _PQ_STR_FIELDS:
            if not isinstance(val, str):
                return _pq_err(f"{fname} must be a string",
                               action=action)
            if val.strip() and action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to preferences "
                    f"{action}", action=action)
        elif fname in _PQ_BOOL_FIELDS:
            if not isinstance(val, bool):
                return _pq_err(f"{fname} must be a boolean",
                               action=action)
            if action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to preferences "
                    f"{action}", action=action)
        elif fname in _PQ_LIST_FIELDS:
            if isinstance(val, str) or not isinstance(
                    val, (list, tuple)):
                return _pq_err(
                    f"{fname} must be a list of objects, "
                    "not a bare string", action=action)
            if any(not isinstance(v, dict) for v in val):
                return _pq_err(
                    f"{fname} must be a list of objects",
                    action=action)
            if action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to preferences "
                    f"{action}", action=action)
        elif fname == "item":
            if not isinstance(val, dict):
                return _pq_err(
                    "item must be an object of axis:value pairs",
                    action=action)
            if action not in allowed:
                return _pq_err(
                    f"item does not belong to preferences {action}",
                    action=action)
        else:  # weight: a finite number, 0 is real
            if isinstance(val, bool) or not isinstance(
                    val, (int, float)) \
                    or not math.isfinite(float(val)):
                return _pq_err("weight must be a finite number",
                               action=action)
            if action not in allowed:
                return _pq_err(
                    f"weight does not belong to preferences "
                    f"{action}", action=action)
    query = (query or "").strip()
    domain_ref = (domain or "").strip().lower()
    axis_ref = (axis or "").strip().lower()
    value_ref = (value or "").strip().lower()
    source = (source or "").strip()
    mode = (mode or "").strip().lower()
    if mode and mode not in _PQ_MODES:
        return _pq_err("mode must be one of "
                       + " | ".join(_PQ_MODES), action=action)
    if action == "search" and not query:
        return _pq_err("search needs words", action=action)
    if action in _PQ_DOMAIN_ACTIONS and not domain_ref:
        return _pq_err(f"{action} needs a domain", action=action)
    if action in ("like", "dislike", "record", "score") \
            and item is None:
        return _pq_err(f"{action} needs an item", action=action)
    if action in ("rank", "reader_rank") and candidates is None:
        return _pq_err(f"{action} needs candidates",
                       action=action)
    if action in ("batch_record", "batch_rank") and batch is None:
        return _pq_err(f"{action} needs a batch", action=action)
    if action == "record" and approve is None:
        return _pq_err(
            "record needs approve=true or approve=false — "
            "approval is never defaulted", action=action)
    if action == "clear" and confirm is not True:
        return _pq_err(
            "clear needs confirm=true — it erases that domain's "
            "learned weights and signals for good", action=action)
    # Domain / axis resolution is catalogue-only: ambiguity and
    # unknown refs refuse before the store is touched, and the
    # caller's ref text is never echoed back.
    resolved_domain = None
    if domain_ref:
        resolved_domain, candidates_domains, ambiguous = \
            _resolve_domain(domain_ref)
        if resolved_domain is None:
            if ambiguous:
                return _pq_err(
                    f"ambiguous domain — {len(candidates_domains)}"
                    " domains match; use the full domain name",
                    kind="refused", action=action, ambiguous=True,
                    matches=len(candidates_domains),
                    candidates=candidates_domains)
            return _pq_err(
                "unknown domain — /prefs list shows the domains",
                kind="not_found", action=action,
                candidates=candidates_domains)
    resolved_axis = None
    if axis_ref:
        if resolved_domain is not None:
            resolved_axis, axis_candidates, ambiguous = \
                _resolve_axis(resolved_domain, axis_ref)
            if resolved_axis is None:
                if ambiguous:
                    return _pq_err(
                        f"ambiguous axis — {len(axis_candidates)}"
                        " axes match; use the full axis name",
                        kind="refused", action=action,
                        ambiguous=True,
                        matches=len(axis_candidates),
                        candidates=axis_candidates)
                return _pq_err(
                    "unknown axis for that domain — /prefs show "
                    "lists its axes", kind="not_found",
                    action=action, candidates=axis_candidates)
        else:
            from .store import DOMAIN_DESCRIPTORS

            known_axes = {a for d in DOMAIN_DESCRIPTORS.values()
                          for a in d["axes"]}
            if axis_ref not in known_axes:
                return _pq_err(
                    "unknown axis — /prefs list shows the axes",
                    kind="not_found", action=action,
                    candidates=sorted(known_axes))
            resolved_axis = axis_ref
    if item is not None:
        problem = _validate_item(item, resolved_domain, "item")
        if problem:
            return _pq_err(problem, action=action)
    if candidates is not None:
        for candidate in candidates:
            problem = _validate_item(
                candidate, resolved_domain, "candidate",
                allow_empty=True)
            if problem:
                return _pq_err(problem, action=action)
    batch_rows: list[dict[str, Any]] = []
    if batch is not None:
        problem = _validate_batch(action, batch, person, source)
        if isinstance(problem, str):
            return _pq_err(problem, action=action)
        batch_rows = problem

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _PQ_SOURCE, **extra}
        out["reply"] = format_preferences_query(out)
        return out

    if action == "home":
        path, _from_home = _resolve_store_path(
            context, home, store_path)
        state = ("refused" if path.is_symlink()
                 else _probe_store(path))
        return base(home=str(Path(_resolve_home(context, home))),
                    store=path.name, store_state=state,
                    store_exists=state == "ready")
    if action == "actions":
        needle = query.lower()
        rows = [{"name": act, "write": act in _PQ_WRITE_ACTIONS}
                for act in PREFERENCES_QUERY_ACTIONS
                if needle in act]
        page, paging = _pq_page(rows, limit, offset)
        return base(catalogue=page, post_only=sorted(
            _PQ_WRITE_ACTIONS), **paging)

    owned = None
    try:
        from . import config
        from .store import DOMAIN_DESCRIPTORS

        if action in ("adapters", "capabilities", "config",
                      "health", "metrics", "learning",
                      "department", "qa", "doctor"):
            return _department_action(
                action, base, query=query, limit=limit,
                offset=offset, context=context, home=home,
                store_path=store_path)
        svc, store_state, refusal, owned = _resolve_store(
            context, home, store_path, store, service, person,
            write=action in _PQ_STORE_WRITE_ACTIONS)
        if refusal:
            kind_err = ("refused" if store_state == "refused"
                        else "unavailable")
            return _pq_err(refusal, kind=kind_err, action=action)
        ready = store_state == "ready"
        held_store = svc.store

        if action == "status":
            out = svc.status()
            return base(
                status={k: out.get(k) for k in (
                    "learned_weights", "signals", "reader_mode",
                    "reader_weight", "approve_weight",
                    "disapprove_weight", "adapters")},
                learned_weights=out["learned_weights"],
                signals_total=out["signals"],
                reader_mode=out["reader_mode"],
                reader_weight=out["reader_weight"],
                approve_weight=out["approve_weight"],
                disapprove_weight=out["disapprove_weight"],
                adapters=out["adapters"], domains=out["domains"],
                store=(os.path.basename(str(out["store"]))
                       if out.get("store") else None),
                text=out["text"], buttons=out["buttons"],
                person_id=person, ready=ready,
                store_state=store_state)
        if action == "list":
            out = svc.list_domains()
            rows = out["domains"]
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["domain"]
                        or needle in r["description"].lower()
                        or any(needle in a for a in r["axes"])]
            page, paging = _pq_page(rows, limit, offset)
            return base(domains=page, rows=page,
                        text=out["text"], buttons=out["buttons"],
                        person_id=person, ready=ready, **paging)
        if action == "show":
            out = svc.show(resolved_domain)
            if not out.get("ok"):
                return _pq_err(
                    "unknown domain — /prefs list shows the "
                    "domains", kind="not_found", action=action)
            return base(domain=resolved_domain,
                        axes=out["axes"],
                        description=out["description"],
                        learned_weights=out["learned_weights"],
                        signals_total=out["signals"],
                        weights=out["weights"], text=out["text"],
                        buttons=out["buttons"], person_id=person,
                        ready=ready)
        if action == "weights":
            rows = _weight_rows(
                held_store, person,
                domain=resolved_domain, axis=resolved_axis,
                value=value_ref or None,
                include_zero=bool(include_zero))
            page, paging = _pq_page(rows, limit, offset)
            return base(weights=page, rows=page,
                        domain=resolved_domain,
                        axis=resolved_axis, person_id=person,
                        ready=ready, **paging)
        if action == "search":
            needle = query.lower()
            rows = []
            for name in sorted(DOMAIN_DESCRIPTORS):
                descriptor = DOMAIN_DESCRIPTORS[name]
                if needle in name or needle in descriptor.get(
                        "description", "").lower() or any(
                        needle in a for a in descriptor["axes"]):
                    rows.append({
                        "kind": "domain", "domain": name,
                        "axes": list(descriptor["axes"]),
                        "description": descriptor.get(
                            "description", "")})
            for row in _weight_rows(held_store, person):
                if resolved_axis and row["axis"] != resolved_axis:
                    continue
                if needle in row["value"] \
                        or needle in row["axis"] \
                        or needle in row["domain"]:
                    rows.append({"kind": "weight", **row})
            page, paging = _pq_page(rows, limit, offset)
            return base(results=page, rows=page,
                        person_id=person, ready=ready, **paging)
        if action == "signals":
            rows = held_store.signals(resolved_domain,
                                      person_id=person)
            page, paging = _pq_page(list(rows), limit, offset)
            return base(signals=page, rows=page,
                        domain=resolved_domain,
                        person_id=person, ready=ready, **paging)
        if action in ("like", "dislike", "record"):
            verdict = (action == "like" if action != "record"
                       else bool(approve))
            out = svc.record(resolved_domain, dict(item), verdict,
                             source=source or "query")
            if not out.get("ok"):
                return _pq_err(
                    "preferences refused that signal — /prefs "
                    "actions lists the verbs", kind="refused",
                    action=action)
            return base(domain=resolved_domain,
                        recorded=bool(out.get("recorded")),
                        approve=verdict, delta=out.get("delta"),
                        updates=out.get("updates") or {},
                        signal_source=source or "query",
                        text=out.get("text"),
                        buttons=out.get("buttons"),
                        person_id=person, ready=True)
        if action == "rank":
            out = svc.rank(resolved_domain,
                           [dict(c) for c in candidates],
                           limit=1_000_000)
            ranked = out["ranked"]
            page, paging = _pq_page(ranked, limit, offset)
            return base(domain=resolved_domain, ranked=page,
                        rows=page, text=out.get("text"),
                        buttons=out.get("buttons"),
                        person_id=person, ready=ready, **paging)
        if action in ("reader_rank", "score"):
            from .reader import (preference_score,
                                 rank_candidates,
                                 score_adjustment)

            effective_mode = mode or config.reader_mode()
            if action == "score":
                learned = preference_score(
                    resolved_domain, dict(item), store=held_store,
                    person_id=person)
                adjustment = score_adjustment(
                    resolved_domain, dict(item), store=held_store,
                    weight=(float(weight)
                            if weight is not None else None),
                    mode=effective_mode, person_id=person)
                return base(domain=resolved_domain, item=dict(item),
                            learned_score=learned,
                            adjustment=adjustment,
                            kept=adjustment is not None,
                            reader_mode=effective_mode,
                            person_id=person, ready=ready)
            wrappers = [{"item": dict(c), "index": i}
                        for i, c in enumerate(candidates)]

            def _base_score(wrapper: dict[str, Any]) -> float:
                raw = wrapper["item"].get(
                    "score", wrapper["item"].get("base_score"))
                if isinstance(raw, bool) or not isinstance(
                        raw, (int, float)) \
                        or not math.isfinite(float(raw)):
                    return 0.0
                return float(raw)

            ordered = rank_candidates(
                resolved_domain, wrappers,
                key_fn=lambda w: w["item"],
                base_score_fn=_base_score, store=held_store,
                weight=(float(weight)
                        if weight is not None else None),
                mode=effective_mode, person_id=person)
            rows = []
            for wrapper in ordered:
                cand = wrapper["item"]
                learned = preference_score(
                    resolved_domain, cand, store=held_store,
                    person_id=person)
                adjustment = score_adjustment(
                    resolved_domain, cand, store=held_store,
                    weight=(float(weight)
                            if weight is not None else None),
                    mode=effective_mode, person_id=person)
                rows.append({
                    "item": cand, "index": wrapper["index"],
                    "base_score": _base_score(wrapper),
                    "learned_score": learned,
                    "adjustment": adjustment,
                    "total_score": _base_score(wrapper)
                    + (adjustment or 0.0)})
            page, paging = _pq_page(rows, limit, offset)
            return base(domain=resolved_domain, ranked=page,
                        rows=page, reader_mode=effective_mode,
                        dropped=len(candidates) - len(rows),
                        person_id=person, ready=ready, **paging)
        if action == "learn":
            if entries is not None:
                out = svc.learn([dict(e) for e in entries])
            else:
                settings = getattr(context, "settings", None) \
                    if context is not None else None
                if settings is not None:
                    try:
                        from ..cognition.representation import (
                            _ledger_for)

                        ledger = _ledger_for(settings)
                        out = svc.learn(
                            list(ledger.recent(limit=200)))
                    except Exception:  # noqa: BLE001
                        out = {"ok": False, "recorded": 0,
                               "skipped": 0}
                else:
                    out = svc.learn()
            if not out.get("ok"):
                return _pq_err(
                    "representation ledger unavailable — named "
                    "here, nothing learned or invented",
                    kind="unavailable", action=action,
                    recorded=0, skipped=0)
            return base(recorded=out.get("recorded", 0),
                        skipped=out.get("skipped", 0),
                        text=out.get("text"),
                        buttons=out.get("buttons"),
                        person_id=person, ready=True)
        if action == "clear":
            out = svc.clear(resolved_domain)
            return base(domain=resolved_domain,
                        removed=out.get("removed"),
                        text=out.get("text"),
                        buttons=out.get("buttons"),
                        person_id=person, ready=True)
        if action in ("batch_record", "batch_rank"):
            from . import department

            if action == "batch_record":
                results = department.batch_record(
                    batch_rows, store=held_store)
                rows = [{"ok": bool(r.get("recorded")),
                         "domain": r.get("domain"),
                         "approve": r.get("approve"),
                         "delta": r.get("delta"),
                         "updates": r.get("updates") or {}}
                        for r in results]
            else:
                results = department.batch_rank(
                    batch_rows, store=held_store)
                rows = [{"ok": bool(r.get("ok")),
                         "domain": r.get("domain"),
                         "ranked": r.get("ranked") or []}
                        for r in results]
            page, paging = _pq_page(rows, limit, offset)
            return base(results=page, rows=page,
                        person_id=person, ready=True, **paging)
    except (sqlite3.Error, OSError):
        return _pq_err(
            "preferences store is damaged or unwritable — named "
            "here, never silently emptied",
            kind="unavailable", action=action)
    except ValueError:
        return _pq_err(
            "preferences refused that — /prefs actions lists "
            "the verbs", kind="refused", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _pq_err("preferences failed", kind="upstream",
                       action=action)
    finally:
        if owned is not None:
            try:
                owned.close()
            except Exception:  # noqa: BLE001
                pass
    return _pq_err("preferences failed", kind="upstream",
                   action=action)


def _validate_batch(action: str, batch: list, person: str,
                    source: str):
    """Batch rows validated before the store: every row an object
    with a resolvable domain, a bool approve (record), a dict
    item/candidates and a non-blank person when named.  Returns
    normalised rows, or an error string naming the row index —
    never the row's content."""
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(batch):
        allowed = ({"domain", "item", "approve", "source",
                    "person_id"} if action == "batch_record"
                   else {"domain", "candidates", "person_id"})
        unknown = sorted(set(row) - allowed)
        if unknown:
            return (f"batch row {index} has fields that do not "
                    "belong to it")
        ref = row.get("domain")
        if not isinstance(ref, str) or not ref.strip():
            return f"batch row {index} needs a domain"
        resolved, _cands, ambiguous = _resolve_domain(
            ref.strip().lower())
        if resolved is None:
            return (f"batch row {index} domain is "
                    + ("ambiguous" if ambiguous else "unknown"))
        row_person = row.get("person_id", person)
        if not isinstance(row_person, str) \
                or not row_person.strip():
            return (f"batch row {index} person_id must be a "
                    "non-blank string")
        if action == "batch_record":
            if not isinstance(row.get("approve"), bool):
                return (f"batch row {index} approve must be a "
                        "boolean")
            problem = _validate_item(row.get("item"), resolved,
                                     f"batch row {index} item")
            if problem:
                return problem
            row_source = row.get("source", source or "batch")
            if not isinstance(row_source, str) \
                    or not row_source.strip():
                return (f"batch row {index} source must be a "
                        "non-blank string")
            rows.append({"domain": resolved,
                         "item": dict(row["item"]),
                         "approve": row["approve"],
                         "source": row_source.strip(),
                         "person_id": row_person.strip()})
        else:
            cands = row.get("candidates")
            if isinstance(cands, str) or not isinstance(
                    cands, (list, tuple)) or any(
                    not isinstance(c, dict) for c in cands):
                return (f"batch row {index} candidates must be "
                        "a list of objects")
            for candidate in cands:
                problem = _validate_item(
                    candidate, resolved,
                    f"batch row {index} candidate",
                    allow_empty=True)
                if problem:
                    return problem
            rows.append({"domain": resolved,
                         "candidates": [dict(c) for c in cands],
                         "person_id": row_person.strip()})
    return rows


def _weight_rows(store: Any, person: str, *,
                 domain: str | None = None,
                 axis: str | None = None,
                 value: str | None = None,
                 include_zero: bool = False) -> list[dict[str, Any]]:
    from .store import DOMAIN_DESCRIPTORS

    rows = []
    for name in sorted(DOMAIN_DESCRIPTORS):
        if domain is not None and name != domain:
            continue
        weights = store.get_weights(name, person)
        for axis_name in DOMAIN_DESCRIPTORS[name]["axes"]:
            if axis is not None and axis_name != axis:
                continue
            bucket = weights.get(axis_name, {})
            for val, weight in bucket.items():
                if value is not None and val != value:
                    continue
                if weight == 0.0 and not include_zero:
                    continue
                rows.append({"domain": name, "axis": axis_name,
                             "value": val, "weight": weight})
    rows.sort(key=lambda r: (r["domain"], r["axis"],
                             -r["weight"], r["value"]))
    return rows


def _department_action(action: str, base: Any, *, query: str,
                       limit: int, offset: int, context: Any,
                       home: Any, store_path: Any):
    """Catalogue/department reads: no taste store touched, reads
    create nothing, filesystem paths never leave by name only."""
    from . import config
    from .adapters import list_adapters
    from .domain_adapters import ensure_domain_adapters
    from .store import DOMAIN_DESCRIPTORS

    if action == "adapters":
        ensure_domain_adapters()
        rows = [{"domain": name,
                 "axes": list(DOMAIN_DESCRIPTORS[name]["axes"])
                 if name in DOMAIN_DESCRIPTORS else [],
                 "description": DOMAIN_DESCRIPTORS.get(
                     name, {}).get("description", "")}
                for name in list_adapters()
                if query.lower() in name]
        page, paging = _pq_page(rows, limit, offset)
        return base(adapters=page, rows=page, **paging)
    if action == "config":
        path, _from_home = _resolve_store_path(
            context, home, store_path)
        state = ("refused" if path.is_symlink()
                 else _probe_store(path))
        try:
            from .caps import PREFS_CAPS

            caps = [{"env": env, "default": default,
                     "what": what, "protective": protective}
                    for env, default, what, protective
                    in PREFS_CAPS]
        except Exception:  # noqa: BLE001 - caps are a view
            caps = []
        return base(config={
            "reader_mode": config.reader_mode(),
            "reader_weight": config.reader_weight(),
            "reader_max_adj": config.reader_max_adj(),
            "filter_threshold": config.filter_threshold(),
            "approve_weight": config.approve_weight(),
            "disapprove_weight": config.disapprove_weight(),
            "signals_limit": config.signals_limit(),
            "rank_limit": config.rank_limit(),
            "store": path.name, "store_state": state,
            "caps": caps,
            "env_keys": ["NM_PREFS_STORE",
                         "NM_PREFS_APPROVE_WEIGHT",
                         "NM_PREFS_DISAPPROVE_WEIGHT",
                         "NM_PREFS_READER_MODE",
                         "NM_PREFS_READER_WEIGHT",
                         "NM_PREFS_READER_MAX_ADJ",
                         "NM_PREFS_FILTER_THRESHOLD",
                         "NM_PREFS_SIGNALS_LIMIT",
                         "NM_PREFS_RANK_LIMIT"]})
    from . import department

    if action == "capabilities":
        registry = department.specialist_registry()
        rows = registry["specialists"]
        if query:
            needle = query.lower()
            rows = [r for r in rows
                    if needle in r["name"]
                    or any(needle in c
                           for c in r["capabilities"])]
        page, paging = _pq_page(rows, limit, offset)
        return base(capabilities=list(department.CAPABILITIES),
                    specialists=page, rows=page,
                    unowned_capabilities=registry[
                        "unowned_capabilities"],
                    capability_invariant_holds=department
                    .capability_matrix()[
                        "capability_invariant_holds"],
                    **paging)
    if action == "health":
        report = department.health()
        return base(health=_scrub_paths(report),
                    status_text="ok" if report.get("ok")
                    else "degraded")
    if action == "metrics":
        return base(metrics=_scrub_paths(department.metrics()))
    if action == "learning":
        return base(learning=_scrub_paths(
            department.learning_stats()))
    if action == "department":
        return base(department=_scrub_paths(
            department.department_status()))
    if action == "qa":
        report = department.qa_self_check()
        return base(qa=_scrub_paths(report),
                    status_text="ok" if report.get("ok")
                    else "degraded")
    if action == "doctor":
        report = department.doctor()
        return base(doctor=_scrub_paths(report),
                    status_text="ok" if report.get("ok")
                    else "degraded")
    return _pq_err("preferences failed", kind="upstream",
                   action=action)


_USAGE = [
    "status · list · search <words> · show <domain> · weights [domain]",
    "signals [domain] · adapters · capabilities · config · health",
    "metrics · learning · department · qa · doctor · actions",
    "like <domain> | axis:value · dislike <domain> | axis:value",
    "record <domain> approve|disapprove | axis:value · clear <domain>",
    "rank <domain> | label=axis:value | ... · score <domain> | axis:value",
]


def format_preferences_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces."""
    if not isinstance(out, dict):
        return "preferences: no result"
    if not out.get("ok"):
        return f"🎚 prefs: {out.get('error') or 'preferences failed'}"
    action = out.get("action", "")
    if action == "status":
        text = (f"🎚 Preferences — {out.get('learned_weights', 0)} "
                f"learned weight(s) from "
                f"{out.get('signals_total', 0)} signal(s); reader "
                f"{out.get('reader_mode')}")
        if not out.get("ready"):
            text += ("\n  (no preferences store yet — reads "
                     "create nothing; /prefs like teaches it)")
        return text
    if action == "home":
        return f"preferences home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return ("🎚 prefs verbs:\n  " + "\n  ".join(_USAGE)
                + f"\nactions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "list":
        rows = out.get("rows", [])
        lines = [f"🎚 {out.get('total', len(rows))} domain(s):"]
        for row in rows:
            lines.append(
                f"  {row.get('domain')}: "
                f"{row.get('learned_weights', 0)} learned "
                f"weight(s), {row.get('signals', 0)} signal(s)")
        if out.get("has_more"):
            lines.append("  … more — page with limit/offset")
        return "\n".join(lines)
    if action == "show":
        weights = out.get("weights") or {}
        lines = [f"🎚 {out.get('domain')} — "
                 + ", ".join(out.get("axes") or [])]
        shown = False
        for axis_name in out.get("axes") or []:
            for val, weight in sorted(
                    weights.get(axis_name, {}).items(),
                    key=lambda kv: -kv[1]):
                mark = "♥" if weight > 0 else "✕"
                lines.append(
                    f"  {mark} {axis_name}:{val} {weight:+.2f}")
                shown = True
        if not shown:
            lines.append("  no learned weights yet — /prefs like "
                         f"{out.get('domain')} | axis:value "
                         "teaches it")
        return "\n".join(lines)
    if action in ("weights", "search"):
        rows = out.get("rows", [])
        if not rows:
            return "🎚 no learned weights match — /prefs like teaches it"
        lines = [f"🎚 {out.get('total', len(rows))} match(es):"]
        for row in rows:
            if row.get("kind") == "domain":
                lines.append(f"  {row.get('domain')} — axes: "
                             + ", ".join(row.get("axes") or []))
            else:
                lines.append(
                    f"  {row.get('domain')} {row.get('axis')}:"
                    f"{row.get('value')} "
                    f"{row.get('weight', 0):+.2f}")
        if out.get("has_more"):
            lines.append("  … more — page with limit/offset")
        return "\n".join(lines)
    if action == "signals":
        rows = out.get("rows", [])
        if not rows:
            return "🎚 no signals yet — /prefs like teaches it"
        lines = [f"🎚 {out.get('total', len(rows))} signal(s):"]
        for row in rows:
            verdict = "approve" if row.get("approve") \
                else "disapprove"
            lines.append(
                f"  {row.get('domain')} {verdict} "
                f"{float(row.get('delta') or 0):+.2f} "
                f"[{row.get('source', '')}] {row.get('item')}")
        if out.get("has_more"):
            lines.append("  … more — page with limit/offset")
        return "\n".join(lines)
    if action in ("like", "dislike", "record"):
        verdict = "approve" if out.get("approve") else "disapprove"
        lines = [f"🎚 recorded: {out.get('domain')} — {verdict} "
                 f"({float(out.get('delta') or 0):+.2f})"]
        for axis_name, values in sorted(
                (out.get("updates") or {}).items()):
            for val, weight in sorted(values.items()):
                lines.append(
                    f"  {axis_name}:{val} now {weight:+.2f}")
        if not out.get("updates"):
            lines.append("  no known axes on that item — signal "
                         "logged, nothing learned")
        return "\n".join(lines)
    if action in ("rank", "reader_rank"):
        rows = out.get("rows", [])
        if not rows:
            return "🎚 no candidates supplied — nothing ranked"
        lines = [f"🎚 ranked ({out.get('domain')}):"]
        for position, row in enumerate(rows, 1):
            item = row.get("item") or {}
            label = ""
            if isinstance(item, dict):
                label = str(item.get("title") or item.get("label")
                            or item.get("name") or "")
            score = row.get("score", row.get("total_score", 0))
            lines.append(f"  {position}. {label or item} — "
                         f"{float(score or 0):+.2f}")
        if out.get("has_more"):
            lines.append("  … more — page with limit/offset")
        return "\n".join(lines)
    if action == "score":
        adjustment = out.get("adjustment")
        shown = ("filtered out" if adjustment is None
                 else f"adjustment {adjustment:+.2f}")
        return (f"🎚 {out.get('domain')} learned score "
                f"{float(out.get('learned_score') or 0):+.2f} · "
                f"{shown} (reader {out.get('reader_mode')})")
    if action == "learn":
        return (f"🎚 learned from the representation ledger: "
                f"recorded {out.get('recorded', 0)}, "
                f"skipped {out.get('skipped', 0)}")
    if action == "clear":
        removed = out.get("removed") or {}
        return (f"🎚 cleared {out.get('domain')}: erased "
                f"{removed.get('weights', 0)} weight(s) and "
                f"{removed.get('signals', 0)} signal(s)")
    if action in ("batch_record", "batch_rank"):
        return (f"🎚 {action}: {out.get('total', 0)} job(s) done")
    if action == "adapters":
        names = ", ".join(r["domain"]
                          for r in out.get("rows", []))
        return f"🎚 adapters: {names}"
    if action == "capabilities":
        return ("🎚 capabilities: "
                + ", ".join(out.get("capabilities") or []))
    if action == "config":
        cfg = out.get("config") or {}
        return (f"🎚 reader {cfg.get('reader_mode')} · weight "
                f"{cfg.get('reader_weight')} · approve "
                f"+{cfg.get('approve_weight')} · disapprove "
                f"-{cfg.get('disapprove_weight')} · store "
                f"{cfg.get('store')} ({cfg.get('store_state')})")
    if action in ("health", "qa", "doctor"):
        return f"🎚 preferences {action}: {out.get('status_text')}"
    if action in ("metrics", "learning", "department"):
        return f"🎚 preferences {action}: see structured result"
    return "preferences: done"
