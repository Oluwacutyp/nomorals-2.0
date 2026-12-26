"""Craft parity query: one validated composition.

Wave 283. Delegates to the craft organ: the L0-L5 capability
ladder (parse/grade/handoff/derive from records, never assigned),
the seed taxonomy (domains/occupations/roles), the composer
presets and plan composition, and the department corporation
(specialists, backends, learning, QA, standalone proof).
Catalog reads (status/home/actions/help/specialists/
capabilities/catalog) create nothing and answer counts/catalogue
only; goals, filters and every write are POST-only at the
endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.craft`` (legacy department verbs preserved)
and plain ``craft <verb>`` delegation land here; the brain
``craft_department`` tool delegates parity verbs here too. The
chat ``/craft`` board and ``nm craft`` run path are the board/run
surface, named honestly, never faked as this query.

Honest provenance: levels/seed/composition are stateless reads
over shipped data; outcomes land in the shared
department-learning ledger under ``<home>/department_learning/``.
A missing ledger reads empty and is labelled missing — reads
never create it; writes create it. A corrupt ledger file is
named by scoped ``store``, blocks writes, and is never emptied
or overwritten by this surface; a symlinked ledger/home is
refused for actions that touch it. A blank NM_HOME never means
the working directory. ``latency_ms`` 0 is a real value, never
dropped as falsy; ``workers`` 0 = sized to the work
(owner-unlimited width). Validation runs before any store
touch; no absolute path, tenant/owner id or filter text is
echoed, and organ errors that quote caller input (level token,
preset name) are re-named generically here. No records earn no
level: ``derive`` with no facts returns level ``None``, never
an invented claim.

Controls audit (no moral/artificial limits): nothing gates what
goals the owner composes or which domains they extend; lane
width is owner-unlimited. What remains is owner sovereignty /
anti-hijack / reliability only: tenant+owner scoping,
symlink/corrupt-store refusal, strict types (a bare string is
never char-split into writes, ``"false"`` is never a success
verdict or a record fact, bool is never a number).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "backends", "learning", "qa", "store", "doctor",
         "levels", "level", "derive", "seed_domains",
         "seed_domain", "occupations", "occupation",
         "presets", "preset", "compose")
WRITES = ("outcome_record", "proof", "command", "dispatch")
CRAFT_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "domains": "seed_domains", "domain": "seed_domain",
            "plan": "compose", "list": "specialists"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "goal", "preset", "domain", "occupation", "level",
           "writes", "live_knowledge", "draft_knowledge",
           "produced", "tool_executed", "operated", "success",
           "latency_ms", "workers", "home", "tenant_id",
           "owner_id", "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "goal", "preset", "domain", "occupation", "level",
        "tenant_id", "owner_id", "actor_id"}
_FACTS = ("live_knowledge", "draft_knowledge", "produced",
          "tool_executed", "operated")
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "backends", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = ("Craft: Devon's capability corporation — L0-L5 levels "
         "derived from records, the seed taxonomy of domains/"
         "occupations, composer presets and plans. "
         "'python -m nomorals.craft status' counts, "
         "'python -m nomorals.craft compose --goal \"build a "
         "site\" --preset pipeline' composes a plan, "
         "'python -m nomorals.craft level L3' reads the ladder.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def craft_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "craft",
            "error_kind": kind, "error": message,
            "provenance": "craft organ", **extra}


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


def craft_query(action: Any = "status", *, context: Any = None,
                **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in CRAFT_QUERY_ACTIONS:
        return _err("bad_input", "unknown craft action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("success",) + _FACTS:
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    if kw.get("writes") is not None:
        writes_in = kw["writes"]
        if isinstance(writes_in, (str, bytes)) \
                or not isinstance(writes_in, (list, tuple)) \
                or any(not isinstance(w, str) or not w.strip()
                       for w in writes_in):
            return _err("bad_input",
                        "writes must be a list of non-empty "
                        "strings (a bare string is never "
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
    facts = {key: bool(kw.pop(key, None)) for key in _FACTS}
    writes = [w.strip() for w in (kw.pop("writes", None) or [])]

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name, detail = s("name"), s("detail")
    goal = s("goal") or text
    preset = s("preset")
    domain = s("domain") or name
    occupation = s("occupation")
    level_token = s("level") or text
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/craft ", "craft "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in CRAFT_QUERY_ACTIONS
                  if n not in ("command", "dispatch", "level",
                               "preset", "seed_domain",
                               "occupations", "compose",
                               "outcome_record", "occupation")}
        if verb in simple and not rest:
            act = verb
        elif verb == "level" and rest:
            act, level_token = verb, rest
        elif verb == "preset" and rest:
            act, preset = verb, rest
        elif verb in ("seed_domain", "occupations") and rest:
            act, domain = verb, rest
        elif verb == "compose" and rest:
            act, goal = verb, rest
        elif verb in ("specialists", "capabilities",
                      "seed_domains", "presets") and rest:
            act, contains = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a craft command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in CRAFT_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a craft action in text")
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
    if act == "level" and not level_token:
        return _err("bad_input", "level needs a level token")
    if act in ("seed_domain", "occupations") and not domain:
        return _err("bad_input", f"{act} needs domain")
    if act == "occupation" and not (domain and occupation):
        return _err("bad_input",
                    "occupation needs domain and occupation")
    if act == "preset" and not (preset or name or text):
        return _err("bad_input", "preset needs a preset name")
    if act == "compose" and not goal:
        return _err("bad_input", "compose needs goal")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "craft learning ledger must not be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) and probe["corrupt"]:
        return _err("unavailable",
                    "craft learning ledger is damaged; refusing "
                    "to write over corruption or empty/overwrite "
                    "it (store names the damage)")
    base = {"ok": True, "department": "craft", "action": act,
            "provenance": "craft organ"}
    from .department import SPECIALISTS
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in CRAFT_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.craft status",
                             "python -m nomorals.craft compose "
                             "--goal GOAL"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = [dict(spec) for spec in SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap, "specialist": spec["name"]}
                 for spec in SPECIALISTS
                 for cap in spec["capabilities"]]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        from .composer import preset_names
        from .levels import LEVELS
        from .seed import SEED_DOMAINS
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "actions": len(CRAFT_QUERY_ACTIONS),
                          "seed_domains": len(SEED_DOMAINS),
                          "presets": len(preset_names()),
                          "levels": len(LEVELS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no ledger created on "
                                          "catalog reads"},
                "reply": f"Craft: {len(SPECIALISTS)} specialists, "
                         f"{len(SEED_DOMAINS)} seed domains, "
                         f"store {probe['state']}."}

    # Scoped domain reads: stateless over shipped data.
    if act == "levels":
        from .levels import LEVEL_INFO, LEVELS, grade_for_level
        items = [{"level": lv, **LEVEL_INFO[lv],
                  "grade": (int(grade_for_level(lv))
                            if grade_for_level(lv) is not None
                            else None)}
                 for lv in LEVELS]
        return {**base, **_page(items, limit, offset),
                "reply": "Craft levels L0-L5: derived from "
                         "records, never assigned."}
    if act == "level":
        from .levels import (LEVEL_INFO, LevelError,
                             grade_for_level, is_handoff_level,
                             parse_level)
        try:
            lv = parse_level(level_token)
        except LevelError:
            return _err("bad_input",
                        "not a capability level (known: "
                        "L0, L1, L2, L3, L4, L5)")
        grade = grade_for_level(lv)
        return {**base, "level": lv, **LEVEL_INFO[lv],
                "grade": int(grade) if grade is not None else None,
                "handoff": is_handoff_level(lv),
                "reply": f"Craft {lv}: {LEVEL_INFO[lv]['name']} "
                         f"({LEVEL_INFO[lv]['kind']})."}
    if act == "derive":
        from .levels import LevelFacts, derive_level
        derived = derive_level(LevelFacts(**facts))
        return {**base, "level": derived.level,
                "basis": list(derived.basis),
                "notes": list(derived.notes),
                "reply": ("Craft derive: no records earn no "
                          "level (never invented)."
                          if derived.level is None else
                          f"Craft derive: records earn "
                          f"{derived.level}.")}
    if act in ("seed_domains", "seed_domain", "occupations",
               "occupation"):
        from .seed import SEED_DOMAINS, seed_domain, seed_occupation
        if act == "seed_domains":
            items = [{"id": d["id"], "title": d["title"],
                      "occupations": len(d["occupations"])}
                     for d in SEED_DOMAINS]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["id"].lower()
                         or needle in i["title"].lower()]
            return {**base, **_page(items, limit, offset),
                    "reply": f"Craft seed: {len(items)} domain(s) "
                             "(a floor, never the ceiling)."}
        found = seed_domain(domain.strip().lower())
        if found is None:
            return _err("not_found", "no such seed domain")
        if act == "seed_domain":
            occs = [{"id": o["id"], "title": o["title"],
                     "roles": list(o["roles"])}
                    for o in found["occupations"]]
            return {**base, "domain": {"id": found["id"],
                                       "title": found["title"]},
                    **_page(occs, limit, offset),
                    "reply": f"Craft domain {found['title']}: "
                             f"{len(occs)} occupation(s)."}
        if act == "occupations":
            occs = [{"id": o["id"], "title": o["title"],
                     "roles": list(o["roles"])}
                    for o in found["occupations"]]
            if contains:
                needle = contains.lower()
                occs = [o for o in occs
                        if needle in o["id"].lower()
                        or needle in o["title"].lower()]
            return {**base, **_page(occs, limit, offset)}
        occ = seed_occupation(found["id"],
                              occupation.strip().lower())
        if occ is None:
            return _err("not_found", "no such seed occupation")
        return {**base, "domain": found["id"],
                "occupation": {"id": occ["id"],
                               "title": occ["title"],
                               "roles": list(occ["roles"])},
                "reply": f"Craft occupation {occ['title']}."}
    if act in ("presets", "preset", "compose"):
        from .composer import (ComposerError, compose_plan,
                               get_preset, preset_names)
        if act == "presets":
            items = []
            for pname in preset_names():
                p = get_preset(pname)
                items.append({"preset": p.name, "title": p.title,
                              "shape": p.shape,
                              "steps": len(p.steps)})
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["preset"].lower()]
            return {**base, **_page(items, limit, offset)}
        if act == "preset":
            try:
                p = get_preset(preset or name or text)
            except ComposerError:
                return _err("bad_input",
                            "unknown preset (known: "
                            + ", ".join(preset_names()) + ")")
            steps = [{"name": st.name, "role": st.role,
                      "produces": st.produces,
                      "debate": st.debate} for st in p.steps]
            return {**base, "preset": p.name, "title": p.title,
                    "shape": p.shape,
                    **_page(steps, limit, offset),
                    "reply": f"Craft preset {p.title}: "
                             f"{len(steps)} step(s)."}
        try:
            plan = compose_plan(goal, preset=preset or "pipeline",
                                writes=writes)
        except ComposerError:
            return _err("bad_input",
                        "composition refused (unknown preset or "
                        "empty goal; known presets: "
                        + ", ".join(preset_names()) + ")")
        steps = [dict(step) for step in plan.steps]
        return {**base, "plan": _sanitize(
                    {"preset": plan.preset, "domain": plan.domain,
                     "pack_id": plan.pack_id,
                     "pack_draft": plan.pack_draft}, home),
                **_page(_sanitize(steps, home), limit, offset),
                "reply": f"Craft compose: {plan.preset} plan, "
                         f"{len(steps)} step(s) (preview; "
                         "nothing opened)."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Craft store: {probe['state']}."}
        if act == "department":
            items = [dict(spec) for spec in SPECIALISTS]
            return {**base, **_page(_sanitize(items, home),
                                    limit, offset),
                    "catalog": _sanitize(
                        {"department": "craft",
                         "capability_matrix":
                             dept.capability_matrix()}, home),
                    "reply": "Craft department: "
                             f"{len(items)} specialists."}
        if act == "health":
            payload = _sanitize(dept.health(), home)
            return {**base, "health": payload,
                    "reply": "Craft health: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "backends":
            return {**base, "backends": _sanitize(
                        dept.backend_status(), home),
                    "reply": "Craft backends: seed/presets/ladder "
                             "as-is; live coverage unprobed, "
                             "never guessed."}
        if act == "doctor":
            payload = _sanitize(dept.qa_self_check(), home)
            return {**base, "doctor": payload,
                    "reply": "Craft doctor: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Craft learning: success AND "
                             "failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Craft QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_craft_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.demo(), home)
            return {**base, "proof": payload,
                    "reply": "Craft standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic goal; proof of the "
                             "organ, not of a live run)."}
    except OSError:
        return _err("unavailable", "craft ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"craft organ failed ({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown craft action")


def format_craft_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Craft: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Craft {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("id")
                         or item.get("action")
                         or item.get("capability")
                         or item.get("level")
                         or item.get("preset") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Craft: {stats['specialists']} specialists, "
                f"store {stats['store_state']}")
    return f"Craft {act}: ok"


__all__ = ["CRAFT_QUERY_ACTIONS", "GET_READS", "READS", "WRITES",
           "craft_is_write", "craft_query", "format_craft_query"]
