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
No person/account is hardcoded; identity is canonicalised
(NFKC, format chars stripped, casefolded) so the same person
named on two surfaces is one settings record.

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
    key = canon_identity(identity)
    if not key:
        return dict(SETTINGS_DEFAULTS), {}
    path = _resolve_path(organ_store_path,
                               settings_store_path)
    with _LOCK, _store_lock(path):
        data = _load(path)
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
    key = canon_identity(identity)
    skey = setting_key(raw_key)
    val = parse_setting_value(value)
    if not key or skey not in SETTINGS_DEFAULTS or val is None:
        raise ValueError("write_setting needs identity, known "
                         "setting and on/off value")
    path = _resolve_path(organ_store_path,
                               settings_store_path)
    with _LOCK, _store_lock(path):
        data = _load(path)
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
    key = canon_identity(identity)
    path = _resolve_path(organ_store_path,
                               settings_store_path)
    with _LOCK, _store_lock(path):
        data = _load(path)
        if key in data["users"]:
            data["users"][key] = {"settings": {},
                                  "migrated": True}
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
    if not canon_identity(identity):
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
