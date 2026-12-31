"""Devon unified settings — the one settings organ.

Every Devon surface (personal agent, living economy, UX cards,
group rendering) reads and writes THE SAME per-person settings
through this module: one vocabulary, one defaults table, one
shared store. Before this organ each surface kept its own copy
of the defaults and its own stored choices, so turning a
setting off in one place silently did nothing in the other —
a decorative toggle. Now a choice made anywhere is honoured
everywhere it applies.

Have-all by default: every surface is ON for a new person —
commands, economy, gang (clan), federation (alliance), UX
buttons, instant feedback, quote context, daily brief,
anticipatory, silent DM, group redaction. The person turns any
of them off (or back on, or resets) per person; turning one
off never removes the command surface itself — commands stay,
the preference is honoured where it applies (economy=off
pauses living-economy participation, group_redaction=off
shows the person's own detail in group cards, and so on).
No person/account is hardcoded. Identity unification
(devon-identity1): a caller may pass a bare name (legacy) or a
descriptor ``{person_id, platform, platform_id, name, aliases}``.
Strong ids outrank display names — canonical key is
``person:<id>`` else ``<platform>:<id>`` else ``name:<canon>``
(NFKC, format chars stripped, casefolded) — and every weaker
spelling is recorded as an alias of that one record, so a
rename keeps the record, two people sharing a display name on
different platform ids never collide, and the same person_id
on two platforms merges into one record. A legacy bare-name
record is adopted by the first strong id that presents that
name; a later same-name strong id is NOT merged into it
(collision, not identity). Name-only callers resolve through
the alias table, preserving legacy behaviour.

Store: ``NM_DEVON_SETTINGS_STORE``, default
``~/.nomorals/devon-settings.json``, atomic under an
interprocess flock. When a caller passes its own organ store
path (tests, tenant dirs), the shared settings file sits
beside it (``devon-settings.json`` in the same directory), so
organs sharing a data directory unify automatically and test
stores never leak into the real home. Legacy per-organ stored
choices seed the shared record on first sync (migration);
after that the shared record is the source of truth and each
organ mirrors it into its local record.
"""

from __future__ import annotations

import fcntl
import json
import os
import threading
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any

__all__ = [
    "SETTINGS_DEFAULTS", "SETTING_ALIASES", "settings_of",
    "explicit_settings", "setting_key", "parse_setting_value",
    "canon_identity", "settings_store_path", "sync_settings",
    "read_settings", "write_setting", "reset_settings",
    "settings_door", "render_settings",
    "identity_aliases", "identity_key",
]

#: Have-all defaults: ON for every new person, every surface.
SETTINGS_DEFAULTS: dict[str, bool] = {
    "commands": True,
    "economy": True,
    "gang": True,
    "federation": True,
    "gang_invites": True,
    "federation_invites": True,
    "ux_buttons": True,
    "instant_feedback": True,
    "quote_context": True,
    "daily_brief": True,
    "anticipatory": True,
    "silent_dm": True,
    "group_redaction": True,
}

#: Plain-word aliases -> canonical setting key.
SETTING_ALIASES: dict[str, str] = {
    "clan": "gang", "clans": "gang", "house": "gang",
    "houses": "gang", "alliance": "federation",
    "alliances": "federation", "buttons": "ux_buttons",
    "feedback": "instant_feedback", "quote": "quote_context",
    "brief": "daily_brief", "dm": "silent_dm",
    "redaction": "group_redaction",
    "group_redact": "group_redaction",
    "living_economy": "economy",
}

_LOCK = threading.RLock()
_LOCK_LOCAL = threading.local()


@contextmanager
def _store_lock(path: Path):
    """In-process RLock + interprocess flock (reentrant per
    thread), same shape as the organ stores it unifies."""
    held = getattr(_LOCK_LOCAL, "held", None)
    if held is None:
        held = _LOCK_LOCAL.held = {}
    key = str(path)
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(str(path) + ".lock", "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        held[key] = 1
        yield
    finally:
        held.pop(key, None)
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def canon_identity(raw: Any) -> str:
    """One person, one record, however a surface spells them."""
    s = unicodedata.normalize("NFKC", str(raw or ""))
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    return " ".join(s.split()).casefold()


def _field(identity: Any, *names: str) -> str:
    for n in names:
        v = identity.get(n) if isinstance(identity, dict) \
            else getattr(identity, n, None)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def identity_aliases(identity: Any) -> list[str]:
    """Ordered identity spellings, strongest first:
    ``person:<id>``, ``<platform>:<id>`` (plus alt ids),
    ``name:<canon>``. A bare string is a legacy display name
    unless it already carries a person:/platform: prefix.
    Generic over surfaces — any platform name works."""
    out: list[str] = []

    def add(a: str) -> None:
        if a and a not in out:
            out.append(a)

    if isinstance(identity, str):
        raw = identity.strip()
        low = raw.casefold()
        if ":" in raw and not low.startswith("name:"):
            add(low.split(":", 1)[0] + ":"
                + raw.split(":", 1)[1].strip())
        elif canon_identity(raw):
            add("name:" + canon_identity(raw))
        return out
    if identity is None:
        return out
    person = _field(identity, "person_id", "person")
    if person:
        add("person:" + canon_identity(person))
    platform = canon_identity(
        _field(identity, "platform", "surface", "channel"))
    pid = _field(identity, "platform_id", "sender_id",
                 "user_id", "id")
    if platform and pid:
        add(f"{platform}:{pid}")
    alt = _field(identity, "sender_alt_id", "alt_id",
                 "platform_alt_id")
    if platform and alt:
        add(f"{platform}:{alt}")
    extra = identity.get("aliases") if isinstance(identity, dict) \
        else getattr(identity, "aliases", None)
    if isinstance(extra, (list, tuple)):
        for item in extra:
            for a in identity_aliases(item):
                add(a)
    name = _field(identity, "name", "display_name", "sender")
    if canon_identity(name):
        add("name:" + canon_identity(name))
    return out


def identity_key(identity: Any) -> str:
    """Strongest spelling, or "" when unidentifiable."""
    aliases = identity_aliases(identity)
    return aliases[0] if aliases else ""


def _resolve_identity(data: dict[str, Any],
                      identity: Any) -> tuple[str, bool]:
    """Canonical record key for ``identity`` in ``data``,
    unifying aliases in place. Returns (key, changed).
    Merges records reachable through mergeable aliases
    (stronger alias wins conflicts); a name/platform alias
    already claimed by a *different* strong record is a
    collision and is neither merged nor overwritten."""
    aliases = identity_aliases(identity)
    if not aliases:
        return "", False
    users = data.setdefault("users", {})
    amap = data.setdefault("aliases", {})
    if not isinstance(amap, dict):
        amap = data["aliases"] = {}
    strong = [a for a in aliases if not a.startswith("name:")]
    found: list[tuple[str, str]] = []
    for a in aliases:
        t = amap.get(a)
        if not (isinstance(t, str) and t):
            t = a if a in users else ""
        if not t and a.startswith("name:") \
                and a[5:] in users:  # legacy bare-name record
            t = a[5:]
        seen = set()
        while isinstance(t, str) and t in amap \
                and amap[t] != t and t not in seen:
            seen.add(t)
            t = amap[t]
        if t:
            found.append((a, t))
    strong_targets = {t for a, t in found
                      if not a.startswith("name:")}
    mergeable: list[tuple[str, str]] = []
    conflicted: set[str] = set()
    for a, t in found:
        claimed_elsewhere = (
            a in amap and t != a and ":" in t
            and t not in strong_targets and bool(strong)
            and (a.startswith("name:")
                 or aliases[0].startswith("person:")))
        if claimed_elsewhere:
            conflicted.add(a)
        else:
            mergeable.append((a, t))
    if mergeable:
        canonical = mergeable[0][1]
    else:
        canonical = aliases[0]
    if canonical.startswith("name:"):
        # Name-only records keep the legacy bare-name key.
        canonical = canonical[5:]

    def _rank(k: str) -> int:
        return 0 if k.startswith("person:") else \
            2 if ":" not in k or k.startswith("name:") else 1

    _targets = [t for _a, t in mergeable]
    if _targets and aliases[0] not in _targets and all(
            _rank(t) > _rank(aliases[0]) for t in _targets):
        # Adopt weaker records under the strongest spelling.
        canonical = aliases[0]
    changed = False
    targets = []
    for _a, t in mergeable:
        if t not in targets:
            targets.append(t)
    if len(targets) > 1 or (targets
                            and targets[0] != canonical):
        merged: dict[str, bool] = {}
        migrated = False
        for t in reversed(targets):
            rec = users.get(t)
            if isinstance(rec, dict):
                merged.update(
                    explicit_settings(rec.get("settings")))
                migrated = migrated or bool(rec.get("migrated"))
        for t in targets:
            if t != canonical:
                users.pop(t, None)
        for _a, _t in list(amap.items()):
            if _t in targets and _t != canonical:
                amap[_a] = canonical
        users[canonical] = {"settings": merged,
                            "migrated": migrated}
        changed = True
    for a in aliases:
        if a in conflicted:
            continue
        if amap.get(a) != canonical:
            amap[a] = canonical
            changed = True
    if amap.get(canonical) not in (None, canonical) \
            and canonical not in conflicted:
        amap[canonical] = canonical
        changed = True
    return canonical, changed


def explicit_settings(stored: Any) -> dict[str, bool]:
    """Only known keys with real bool values count; unknown
    stored keys are dropped, never surfaced, and a stored
    non-bool never flips a default."""
    if not isinstance(stored, dict):
        return {}
    return {k: v for k, v in stored.items()
            if k in SETTINGS_DEFAULTS and isinstance(v, bool)}


def settings_of(rec: Any) -> dict[str, bool]:
    """Current settings: have-all defaults overlaid with the
    explicit choices in ``rec`` (a record dict with a
    ``settings`` key, or a bare stored-settings dict)."""
    stored = rec.get("settings") if isinstance(rec, dict) else None
    if stored is None and isinstance(rec, dict):
        stored = rec
    out = dict(SETTINGS_DEFAULTS)
    out.update(explicit_settings(stored))
    return out


def setting_key(raw: Any) -> str:
    key = str(raw or "").strip().lower().replace("-", "_")
    key = key.replace(" ", "_")
    return SETTING_ALIASES.get(key, key)


def parse_setting_value(value: Any) -> bool | None:
    """on/off in any plain spelling; None = not a value."""
    if value is True:
        return True
    if value is False:
        return False
    want = str(value if value is not None else "").strip().lower()
    if want in ("on", "true", "yes", "enable", "enabled"):
        return True
    if want in ("off", "false", "no", "disable", "disabled"):
        return False
    return None


def _resolve_path(organ_store_path: str = "",
                        settings_store_path: str = "") -> Path:
    """Where the shared record lives. Explicit settings path
    wins, then the env, then beside the caller's organ store
    (same data dir = same person), then the home default."""
    raw = settings_store_path or os.environ.get(
        "NM_DEVON_SETTINGS_STORE", "")
    if raw:
        return Path(raw)
    if organ_store_path:
        return Path(organ_store_path).parent / "devon-settings.json"
    return Path.home() / ".nomorals" / "devon-settings.json"


#: Public name for the resolver above.
settings_store_path = _resolve_path


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"users": {}}
    if not isinstance(data, dict) \
            or not isinstance(data.get("users"), dict):
        return {"users": {}}
    return data


def _save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True),
                   encoding="utf-8")
    os.replace(tmp, path)


def sync_settings(identity: Any, legacy_stored: Any = None, *,
                  organ_store_path: str = "",
                  settings_store_path: str = "",
                  ) -> tuple[dict[str, bool], dict[str, bool]]:
    """(current, explicit) for one person from the shared
    store. First sync for a person with legacy per-organ
    choices seeds the shared record from them (migration,
    exactly the choices they already made); after that the
    shared record wins over any stale organ copy."""
    if not identity_aliases(identity):
        return dict(SETTINGS_DEFAULTS), {}
    path = _resolve_path(organ_store_path,
                               settings_store_path)
    with _LOCK, _store_lock(path):
        data = _load(path)
        key, unified = _resolve_identity(data, identity)
        if unified:
            _save(path, data)
        rec = data["users"].get(key)
        legacy = explicit_settings(legacy_stored)
        if not isinstance(rec, dict):
            rec = {"settings": dict(legacy),
                   "migrated": bool(legacy)}
            if legacy:
                data["users"][key] = rec
                _save(path, data)
        elif legacy and not rec.get("migrated"):
            # One-time migration merge: legacy choices the
            # shared record has never seen join it; keys the
            # shared record already decided keep its value.
            merged = {**legacy,
                      **explicit_settings(rec.get("settings"))}
            rec = {"settings": merged, "migrated": True}
            data["users"][key] = rec
            _save(path, data)
        explicit = explicit_settings(rec.get("settings"))
    current = dict(SETTINGS_DEFAULTS)
    current.update(explicit)
    return current, explicit


def read_settings(identity: Any, **kw: Any,
                  ) -> tuple[dict[str, bool], dict[str, bool]]:
    return sync_settings(identity, None, **kw)


def write_setting(identity: Any, raw_key: Any, value: Any, *,
                  organ_store_path: str = "",
                  settings_store_path: str = "",
                  ) -> tuple[dict[str, bool], dict[str, bool]]:
    """Set one setting in the shared store; returns
    (current, explicit). Caller validates key/value first."""
    skey = setting_key(raw_key)
    val = parse_setting_value(value)
    if not identity_aliases(identity) \
            or skey not in SETTINGS_DEFAULTS or val is None:
        raise ValueError("write_setting needs identity, known "
                         "setting and on/off value")
    path = _resolve_path(organ_store_path,
                               settings_store_path)
    with _LOCK, _store_lock(path):
        data = _load(path)
        key, _unified = _resolve_identity(data, identity)
        rec = data["users"].setdefault(key, {"settings": {}})
        if not isinstance(rec.get("settings"), dict):
            rec["settings"] = {}
        rec["settings"][skey] = val
        _save(path, data)
        explicit = explicit_settings(rec["settings"])
    current = dict(SETTINGS_DEFAULTS)
    current.update(explicit)
    return current, explicit


def reset_settings(identity: Any, *,
                   organ_store_path: str = "",
                   settings_store_path: str = "",
                   ) -> tuple[dict[str, bool], dict[str, bool]]:
    """Back to have-all defaults, everywhere at once."""
    path = _resolve_path(organ_store_path,
                               settings_store_path)
    with _LOCK, _store_lock(path):
        data = _load(path)
        key, unified = _resolve_identity(data, identity)
        if key in data["users"]:
            data["users"][key] = {"settings": {},
                                  "migrated": True}
            _save(path, data)
        elif unified:
            _save(path, data)
    return dict(SETTINGS_DEFAULTS), {}


#: Plain label per setting for the chat door (generic: any new
#: default key renders from its own name until labelled here).
SETTING_LABELS: dict[str, str] = {
    "commands": "commands", "economy": "living economy",
    "gang": "clan (gang)", "federation": "alliance (federation)",
    "gang_invites": "clan invites",
    "federation_invites": "alliance invites",
    "ux_buttons": "tap buttons",
    "instant_feedback": "instant feedback",
    "quote_context": "quote context",
    "daily_brief": "daily brief",
    "anticipatory": "anticipatory nudges",
    "silent_dm": "silent DM",
    "group_redaction": "group redaction",
}


def render_settings(current: dict[str, bool],
                    explicit: dict[str, bool]) -> str:
    """The /settings list: every switch, its state, and whether
    the person chose it or it is the have-all default."""
    lines = ["⚙️ Your Devon settings — one record, honoured "
             "everywhere it applies:"]
    for key in SETTINGS_DEFAULTS:
        label = SETTING_LABELS.get(key, key.replace("_", " "))
        state = "on" if current.get(key, True) else "off"
        mark = " · your choice" if key in explicit else ""
        lines.append(f"• {label} ({key}): {state}{mark}")
    lines.append("")
    lines.append("Change one: /settings <name> on|off — e.g. "
                 "/settings buttons off, /settings brief on. "
                 "Plain aliases work (clan, alliance, feedback, "
                 "quote, dm, redaction).")
    lines.append("Back to defaults: /settings reset. "
                 "One switch: /settings <name>.")
    lines.append("Group switches live in /gsettings (admins); "
                 "these are yours alone.")
    return "\n".join(lines)


def settings_door(identity: Any, tail: Any = "", *,
                  organ_store_path: str = "",
                  settings_store_path: str = "") -> str:
    """The /settings chat door over this organ — list, toggle,
    reset, in plain words. Generic over SETTINGS_DEFAULTS and
    SETTING_ALIASES: a new setting is reachable the day it is
    added, no door edit. Writes only the caller's own record;
    unknown names/values write nothing and say so."""
    if not identity_aliases(identity):
        return ("I can't tell whose settings these are on this "
                "surface, so I won't guess — send /settings "
                "from an account Devon can name.")
    kw = {"organ_store_path": organ_store_path,
          "settings_store_path": settings_store_path}
    words = str(tail or "").strip().lower().replace("=", " ").split()
    # Plain-word forms: "turn off buttons" / "set brief on".
    if words[:1] in (["turn"], ["switch"], ["set"]):
        words = words[1:]
        if len(words) == 2 and parse_setting_value(words[0]) is not None:
            words = [words[1], words[0]]
    if not words or words in (["list"], ["status"], ["show"],
                              ["help"]):
        current, explicit = read_settings(identity, **kw)
        return render_settings(current, explicit)
    if words == ["reset"]:
        current, explicit = reset_settings(identity, **kw)
        return ("Settings reset — everything back on "
                "(have-all defaults).\n\n"
                + render_settings(current, explicit))
    if words[0] == "reset" and len(words) == 2:
        key = setting_key(words[1])
        if key not in SETTINGS_DEFAULTS:
            return _unknown_setting(words[1])
        current, explicit = write_setting(
            identity, key, SETTINGS_DEFAULTS[key], **kw)
        return (f"{key} is back to its default "
                f"({'on' if current[key] else 'off'}).\n\n"
                + render_settings(current, explicit))
    if len(words) == 1:
        key = setting_key(words[0])
        if key not in SETTINGS_DEFAULTS:
            return _unknown_setting(words[0])
        current, explicit = read_settings(identity, **kw)
        label = SETTING_LABELS.get(key, key.replace("_", " "))
        state = "on" if current[key] else "off"
        other = "off" if current[key] else "on"
        return (f"{label} ({key}) is {state}"
                + (" — your choice." if key in explicit
                   else " — the default.")
                + f" Change it: /settings {key} {other}.")
    if len(words) == 2:
        key = setting_key(words[0])
        value = parse_setting_value(words[1])
        if key not in SETTINGS_DEFAULTS:
            return _unknown_setting(words[0])
        if value is None:
            return (f"I didn't change anything — '{words[1]}' "
                    f"isn't on or off. Try /settings {key} on "
                    f"or /settings {key} off.")
        current, explicit = write_setting(
            identity, key, value, **kw)
        label = SETTING_LABELS.get(key, key.replace("_", " "))
        return (f"{label} ({key}) is now "
                f"{'on' if current[key] else 'off'} — honoured "
                f"everywhere it applies.\n\n"
                + render_settings(current, explicit))
    return ("I didn't change anything — that shape isn't one "
            "I know. /settings lists yours; /settings "
            "<name> on|off changes one; /settings reset "
            "restores defaults.")


def _unknown_setting(raw: str) -> str:
    known = ", ".join(SETTINGS_DEFAULTS)
    return (f"I didn't change anything — '{raw}' isn't a "
            f"setting I know. Yours are: {known}. "
            f"Aliases: clan, alliance, buttons, feedback, "
            f"quote, brief, dm, redaction.")
