"""Plugins parity query: one validated composition.

Wave 284. Delegates to the plugins organ: the manifest contract
(validate, version specs, dependency ordering, conflicts), the
render themes, profile-aware sizing, honest posture, and the
department corporation (specialists, metrics, learning, QA,
standalone proof on synthetic plugins). Catalog reads
(status/home/actions/help/specialists/capabilities/catalog)
create nothing and answer counts/catalogue only; manifest
content, filters and every write are POST-only at the endpoint
and fail closed without tenant_id + owner_id.
``python -m nomorals.plugins`` (legacy department verbs
preserved) and plain ``plugins <verb>`` delegation land here;
the brain ``plugins_department`` tool delegates parity verbs
here too. Install/enable/remove stay on the registry surfaces
(``nm plugin ...``, chat) — this query never installs, loads or
executes plugin code, and says so instead of faking it.

Honest provenance: manifest/version/dependency/render reads are
stateless over caller-supplied manifests; outcomes land in the
shared department-learning ledger under
``<home>/department_learning/``. A missing ledger reads empty
and is labelled missing — reads never create it; writes create
it. A corrupt ledger file is named by scoped ``store``, blocks
writes, and is never emptied or overwritten by this surface; a
symlinked ledger/home is refused for actions that touch it. A
blank NM_HOME never means the working directory.
``latency_ms`` 0 is a real value, never dropped as falsy;
``workers`` 0 = sized to the work (owner-unlimited width).
Validation runs before any store touch; no absolute path,
tenant/owner id or filter text is echoed, and organ errors that
quote caller input (manifest name/version, spec, theme) are
re-named generically here. A garbage version is named bad
input, never silently padded to 0.0.0.

Controls audit (no moral/artificial limits): nothing filters
what plugins the owner validates, renders or installs
elsewhere; consent/capability budgets are the owner's own
sovereignty knobs, lane width owner-unlimited. What remains is
owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, symlink/corrupt-store refusal, strict
types (a bare string is never a manifest list, ``"false"`` is
never a success verdict, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "store", "doctor",
         "sizing", "posture", "manifest_validate",
         "version_check", "dependency_order", "render_card")
WRITES = ("outcome_record", "proof", "command", "dispatch")
PLUGINS_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "validate": "manifest_validate",
            "version": "version_check",
            "order": "dependency_order", "card": "render_card",
            "list": "specialists"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "version", "spec", "manifest", "manifests", "theme",
           "profile", "success", "latency_ms", "workers",
           "home", "tenant_id", "owner_id", "actor_id",
           "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "version", "spec", "theme", "profile", "tenant_id",
        "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof",
                "dependency_order"}
_THEMES = ("unicode", "plain", "compact", "markdown")
_VERSION_RE = re.compile(
    r"^\d+(\.\d+){0,2}(([ab]\d+)|([-+][0-9A-Za-z.-]+))?$")
_HELP = ("Plugins: Devon's plugin corporation — manifest "
         "contract, version specs, dependency ordering, render "
         "themes, consent posture. "
         "'python -m nomorals.plugins status' counts, "
         "'python -m nomorals.plugins version-check "
         "--version 1.2.0 --spec \">=1.0\"' checks a spec. "
         "Installs stay on 'nm plugin install'.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def plugins_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "plugins",
            "error_kind": kind, "error": message,
            "provenance": "plugins organ", **extra}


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
    """Read-only ledger census; creates/empties nothing."""
    store_dir = home / "department_learning"
    journal = store_dir / "journal.jsonl"
    snapshot = store_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home",
        "journal_rows": 0, "snapshot_present": False}
    if any(p.is_symlink()
           for p in (home, store_dir, journal, snapshot)):
        probe["state"] = "symlink"
        return probe
    if not journal.is_file() and not snapshot.is_file():
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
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


def _manifest_summary(manifest: Any) -> dict[str, Any]:
    return {
        "name": manifest.name, "version": manifest.version,
        "display_name": manifest.display_name,
        "permissions": list(manifest.permissions),
        "dependencies": [{"name": d.name, "spec": d.spec}
                         for d in manifest.dependencies],
        "conflicts": [{"name": d.name, "spec": d.spec}
                      for d in manifest.conflicts],
        "entry_points": sorted(manifest.entry_points),
        "contributions": manifest.contribution_summary(),
        "warnings": len(manifest.warnings),
        "requires_devon": manifest.requires_devon,
    }


def plugins_query(action: Any = "status", *, context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in PLUGINS_QUERY_ACTIONS:
        return _err("bad_input", "unknown plugins action")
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
    if kw.get("manifest") is not None \
            and not isinstance(kw["manifest"], dict):
        return _err("bad_input", "manifest must be an object")
    if kw.get("manifests") is not None:
        manifests_in = kw["manifests"]
        if isinstance(manifests_in, (str, bytes, dict)) \
                or not isinstance(manifests_in, (list, tuple)) \
                or any(not isinstance(m, dict)
                       for m in manifests_in):
            return _err("bad_input",
                        "manifests must be a list of manifest "
                        "objects (a bare string is never "
                        "char-split)")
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
    manifest_in = kw.pop("manifest", None)
    manifests_in = kw.pop("manifests", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name, detail = s("name"), s("detail")
    version = s("version") or text
    spec = s("spec")
    theme = s("theme") or "unicode"
    profile = s("profile")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/plugins ", "plugins ",
                       "/plugin ", "plugin "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in PLUGINS_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "version_check",
                               "manifest_validate",
                               "dependency_order", "render_card",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb == "version_check" and rest:
            act, version = verb, rest
        elif verb in ("specialists", "capabilities") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a plugins command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in PLUGINS_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a plugins action in text")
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
    if act in ("manifest_validate", "render_card") \
            and manifest_in is None:
        return _err("bad_input", f"{act} needs manifest")
    if act == "dependency_order" and not manifests_in:
        return _err("bad_input",
                    "dependency_order needs manifests")
    if act == "version_check" and not version:
        return _err("bad_input", "version_check needs version")
    if act == "version_check" and not _VERSION_RE.match(version):
        return _err("bad_input",
                    "version is not a version (want semver "
                    "like 1.2.0; garbage is never padded)")
    if act == "render_card" and theme not in _THEMES:
        return _err("bad_input",
                    "unknown render theme (known: "
                    + ", ".join(_THEMES) + ")")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "plugins learning ledger must not be a "
                    "symlink")
    if (act in WRITES or act in ("qa", "doctor")) and probe["corrupt"]:
        return _err("unavailable",
                    "plugins learning ledger is damaged; "
                    "refusing to write over corruption or "
                    "empty/overwrite it (store names the damage)")
    base = {"ok": True, "department": "plugins", "action": act,
            "provenance": "plugins organ"}
    from .department import CAPABILITIES, SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in PLUGINS_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.plugins status",
                             "python -m nomorals.plugins "
                             "version-check --version 1.2.0"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [spec.to_dict() for spec in SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap, "specialist": spec.name}
                 for spec in SPECIALISTS
                 for cap in spec.capabilities]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "actions": len(PLUGINS_QUERY_ACTIONS),
                          "themes": len(_THEMES),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no ledger created on "
                                          "catalog reads, no "
                                          "plugin code loaded"},
                "reply": f"Plugins: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped domain reads: stateless over caller manifests.
    if act in ("manifest_validate", "render_card",
               "version_check"):
        from .manifest import (ManifestError, load_manifest,
                               satisfies_version)
        if act == "version_check":
            try:
                satisfied = satisfies_version(version, spec)
            except ManifestError:
                return _err("bad_input",
                            "version spec is not valid (want "
                            "clauses like '>=1.2, <2.0')")
            return {**base, "version": version, "spec": spec,
                    "satisfied": satisfied,
                    "reply": f"Plugins version {version} "
                             f"{'satisfies' if satisfied else 'does not satisfy'} "
                             "the spec."}
        try:
            manifest = load_manifest(manifest_in)
        except ManifestError:
            return _err("bad_input",
                        "manifest invalid (name/version/"
                        "entry_points/permissions/dependencies "
                        "contract; nothing installed or loaded)")
        summary = _manifest_summary(manifest)
        if act == "manifest_validate":
            return {**base, "manifest": _sanitize(summary, home),
                    "reply": f"Plugins manifest {manifest.name} "
                             f"{manifest.version} valid "
                             "(validated only; not installed)."}
        from .render import render_plugin_card
        card = render_plugin_card(
            SimpleNamespace(name=manifest.name,
                            version=manifest.version,
                            manifest=manifest, enabled=True),
            theme=theme)
        return {**base, "card": card, "theme": theme,
                "manifest": _sanitize(summary, home),
                "reply": f"Plugins card {manifest.name} "
                         f"({theme})."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Plugins store: {probe['state']}."}
        if act == "department":
            items = [spec.to_dict() for spec in SPECIALISTS]
            return {**base, **_page(_sanitize(items, home),
                                    limit, offset),
                    "catalog": _sanitize(
                        {"department": "plugins",
                         "registry": dept.specialist_registry()},
                        home),
                    "reply": "Plugins department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Plugins health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "doctor":
            payload = _sanitize(dept.doctor(), home)
            return {**base, "doctor": payload,
                    "reply": "Plugins doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            return {**base, "sizing": _sanitize(
                        dept.plugins_sizing(profile), home),
                    "reply": "Plugins sizing: scheduling adapts, "
                             "capability never does."}
        if act == "posture":
            posture = dept._posture()  # noqa: SLF001 — organ seam
            return {**base, "posture": _sanitize(posture, home),
                    "reply": "Plugins posture: cooperative "
                             "sandbox honestly labelled, consent "
                             "is the owner's knob."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Plugins learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Plugins QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "dependency_order":
            from .manifest import ManifestError, load_manifest
            loaded = []
            for index, raw in enumerate(manifests_in):
                try:
                    loaded.append(load_manifest(raw))
                except ManifestError:
                    return _err(
                        "bad_input",
                        f"manifests[{index}] invalid (nothing "
                        "installed or loaded)")
            report = dept.dependency_order(loaded)
            order = [{"plugin": plugin_name}
                     for plugin_name in report["order"]]
            return {**base, **_page(order, limit, offset),
                    "report": _sanitize(
                        {key: report[key] for key in
                         ("ok", "cycle", "missing", "conflicts")},
                        home),
                    "reply": "Plugins dependency order: "
                             + (", ".join(report["order"])
                                if report["order"] else
                                "no clean order (see report)")
                             + "."}
        if act == "outcome_record":
            outcome = dept.record_plugins_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.demo(), home)
            return {**base, "proof": payload,
                    "reply": "Plugins standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic plugins; proof of the "
                             "organ, not of a live install)."}
    except OSError:
        return _err("unavailable", "plugins ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"plugins organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown plugins action")


def format_plugins_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Plugins: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Plugins {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("plugin")
                         or item.get("action")
                         or item.get("capability") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Plugins: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Plugins {act}: ok"


__all__ = ["PLUGINS_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "plugins_is_write", "plugins_query",
           "format_plugins_query"]
