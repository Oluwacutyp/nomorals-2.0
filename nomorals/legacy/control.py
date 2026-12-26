"""Shared control for the digital will — chat /legacy, ``nm legacy`` and the ``legacy`` brain tool.

One implementation, three surfaces: the partner runtime's
``_control_legacy``, the CLI and the brain tool all call
:func:`legacy_control` with a :class:`WillStore` and a vault factory,
so the verbs, parsing and rendering can never drift apart again.

Dead-man's watch (this round): ``checkin`` records the owner is
alive today; ``watch [days]`` sets the silence window (default 30
days); the daily ``__legacy_watch_tick__`` nudges the owner when the
window passes without a check-in. The executor is NOT contacted
automatically and the sealed body is NEVER released by the watch:
releasing it needs the owner's vault key, and no key escrow exists —
automated executor release is genuinely impossible until the owner
decides a key-escrow design (see ``library.json``). The nudge says
exactly that, so the limit is visible, not silent.
"""

from __future__ import annotations

from datetime import date
from typing import Any

__all__ = ["legacy_control", "render_will", "render_will_full",
           "watch_status", "DEFAULT_WATCH_DAYS"]

#: Default silence window for the dead-man's watch, in days.
DEFAULT_WATCH_DAYS = 30


def watch_status(watch: dict[str, Any]) -> list[str]:
    """Watch lines for /legacy show (empty when the watch is off).

    Garbage is named, never coerced: ``enabled="false"``, a
    boolean/zero/string ``days`` or an unparseable
    ``last_checkin`` raise ``ValueError`` instead of silently
    reading as off, the default window, or zero silent days.
    """
    if not isinstance(watch, dict):
        raise ValueError("watch must be an object")
    if not watch:
        return []
    enabled = watch.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("watch enabled must be a boolean")
    if not enabled:
        return []
    days = watch.get("days", DEFAULT_WATCH_DAYS)
    if isinstance(days, bool) or not isinstance(days, int) \
            or days < 1:
        raise ValueError("watch days must be a whole number >= 1")
    last_raw = watch.get("last_checkin")
    if last_raw is not None and not isinstance(last_raw, str):
        raise ValueError("watch last_checkin must be a date string")
    last = last_raw or "never"
    lines = [f"  watch: silence window {days} days, last check-in {last}"]
    if last_raw:
        try:
            silent = (date.today()
                      - date.fromisoformat(last_raw)).days
        except ValueError as exc:
            raise ValueError(
                "watch last_checkin must be a YYYY-MM-DD date") from exc
        lines.append(f"  silent for {silent} day(s)"
                     + (" — OVERDUE, nudge sent" if silent >= days
                        else " — within window"))
    return lines


def render_will(will: Any) -> str:
    """Metadata-only rendering — the sealed body surfaces as the marker, never content.

    Shared by chat /legacy, ``nm legacy`` and the ``legacy`` brain tool.
    """
    from .will import SEALED_MARKER

    summary = will.summary(is_owner=True)
    lines = [
        f"will for {will.owner_name} — {will.id} "
        f"(created {summary['created']})",
        "  executor: " + will.executor.name
        + (f" (backup: {will.executor.backup_name})"
           if will.executor.backup_name else ""),
        "  beneficiaries (" + str(summary["beneficiaries"]) + "): "
        + (", ".join(b.name for b in will.beneficiaries) or "none"),
        "  digital assets (" + str(summary["digital_assets"]) + "): "
        + (", ".join(a.label for a in will.digital_assets) or "none"),
        "  instructions (" + str(summary["instructions"]) + "):",
    ]
    for text in will.instructions:
        lines.append(f"    - {text}")
    lines.append(
        "  witnesses (" + str(summary["witnesses"]) + "): "
        + (", ".join(will.witnesses) or "none"))
    if summary["has_sealed_content"]:
        lines.append("  sealed body: " + SEALED_MARKER)
    else:
        lines.append(
            "  no sealed body yet — /legacy seal <text> seals one.")
    return "\n".join(lines)


def render_will_full(will: Any, watch: dict[str, Any] | None = None) -> str:
    """``render_will`` plus the dead-man's watch lines."""
    lines = render_will(will).split("\n")
    try:
        lines.extend(watch_status(watch or {}))
    except ValueError as exc:
        lines.append(f"  watch: damaged ({exc}) — /legacy watch "
                     "<days> re-arms it; the will itself is "
                     "untouched")
    return "\n".join(lines)



def legacy_control(tail: str, *, store: Any, vault_factory: Any) -> str:
    """Digital will: /legacy show|create|executor|beneficiary|asset|instruction|witness|seal|reveal|checkin|watch|reset.

    One control for chat, CLI and the brain tool (see the module
    docstring). Owner-only: the kind is absent from PUBLIC_COMMANDS,
    so caller_may_run denies non-owners before this runs
    (is_owner=True below means the dispatch layer already established
    the owner). The sealed body is written ONLY through the accounts
    vault (encrypt_blob, purpose "legacy-will") and read back ONLY
    through it; this handler never sees a key, and a locked vault
    fails closed. A corrupt will file refuses to load instead of
    silently becoming an empty will.
    """
    from .will import (
        Beneficiary,
        DigitalAsset,
        Executor,
        Will,
    )

    usage = ("usage: /legacy show | create <owner> | <executor> "
             "[| contact | backup] | executor <name> [| contact | backup] "
             "| beneficiary <name> [| relationship | share note] "
             "| asset <label> [| kind | location hint | instruction] "
             "| instruction <text> | witness <name> "
             "| seal <text> | reveal | checkin | watch [days|off] "
             "| reset yes")
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "show"
    rest = parts[1] if len(parts) > 1 else ""
    will = store.get()
    if verb == "show":
        if will is None:
            return ("no will yet — /legacy create <owner> | <executor> "
                    "[| contact | backup] records one.")
        return render_will_full(will, getattr(store, "watch", None))
    if verb == "create":
        if will is not None:
            return ("a will already exists (" + will.id + ") — edit it "
                    "with /legacy executor | beneficiary | asset | "
                    "instruction | witness, or /legacy reset yes to "
                    "start over.")
        fields = [f.strip() for f in rest.split("|")]
        owner = fields[0] if fields else ""
        executor_name = fields[1] if len(fields) > 1 else ""
        if not owner or not executor_name:
            return ("usage: /legacy create <owner> | <executor> "
                    "[| contact | backup]")
        executor = Executor(
            name=executor_name,
            contact=fields[2] if len(fields) > 2 else "",
            backup_name=fields[3] if len(fields) > 3 else "")
        new_will = Will(owner_name=owner, executor=executor)
        store.put(new_will)
        return ("recorded: " + new_will.id + ": will for " + owner
                + " — executor " + executor_name + ". Add beneficiaries "
                "with /legacy beneficiary <name>, assets with /legacy "
                "asset <label>, and seal the body with "
                "/legacy seal <text>.")
    if will is None:
        return ("no will yet — /legacy create <owner> | <executor> "
                "[| contact | backup] records one.")
    if verb == "executor":
        fields = [f.strip() for f in rest.split("|")]
        name = fields[0] if fields else ""
        if not name:
            return "usage: /legacy executor <name> [| contact | backup]"
        will.executor = Executor(
            name=name,
            contact=fields[1] if len(fields) > 1 else "",
            backup_name=fields[2] if len(fields) > 2 else "")
        store.put(will)
        return "executor set: " + name
    if verb == "beneficiary":
        fields = [f.strip() for f in rest.split("|")]
        name = fields[0] if fields else ""
        if not name:
            return ("usage: /legacy beneficiary <name> "
                    "[| relationship | share note]")
        will.beneficiaries.append(Beneficiary(
            name=name,
            relationship=fields[1] if len(fields) > 1 else "",
            share_note=fields[2] if len(fields) > 2 else ""))
        store.put(will)
        return "recorded beneficiary: " + name
    if verb == "asset":
        fields = [f.strip() for f in rest.split("|")]
        label = fields[0] if fields else ""
        if not label:
            return ("usage: /legacy asset <label> "
                    "[| kind | location hint | instruction]")
        kind = fields[1] if len(fields) > 1 and fields[1] else "account"
        will.digital_assets.append(DigitalAsset(
            label=label, kind=kind,
            location_hint=fields[2] if len(fields) > 2 else "",
            instruction=fields[3] if len(fields) > 3 else ""))
        store.put(will)
        return "recorded asset: " + label + " (" + kind + ")"
    if verb == "instruction":
        text = rest.strip()
        if not text:
            return "usage: /legacy instruction <text>"
        will.instructions.append(text)
        store.put(will)
        return "recorded instruction."
    if verb == "witness":
        name = rest.strip()
        if not name:
            return "usage: /legacy witness <name>"
        will.witnesses.append(name)
        store.put(will)
        return "recorded witness: " + name
    if verb == "seal":
        text = rest.strip()
        if not text:
            return "usage: /legacy seal <text>"
        from ..accounts.vault import VaultLockedError

        try:
            vault = vault_factory()
        except VaultLockedError as exc:
            return "cannot seal — vault locked: " + str(exc)
        already = will.summary(is_owner=True)["has_sealed_content"]

        def seal_fn(plaintext: str) -> str:
            return vault.encrypt_blob(plaintext, purpose="legacy-will")

        will.seal_content(text, seal_fn, is_owner=True)
        store.put(will)
        note = "sealed — the body is stored only as a vault blob"
        if already:
            note += " (replaces the previous sealed body)"
        return (note + "; /legacy show never shows it, /legacy reveal "
                "unlocks it with the vault.")
    if verb == "reveal":
        if not will.summary(is_owner=True)["has_sealed_content"]:
            return ("no sealed body on this will — "
                    "/legacy seal <text> seals one.")
        from ..accounts.vault import VaultLockedError
        from ..core.cipher import CipherError
        from .will import SealedError

        try:
            vault = vault_factory()
        except VaultLockedError as exc:
            return "cannot reveal — vault locked: " + str(exc)

        def unlock_fn(blob: str) -> str:
            return vault.decrypt_blob(blob, purpose="legacy-will")

        try:
            return will.reveal(unlock_fn, is_owner=True)
        except SealedError as exc:
            return "reveal failed: " + str(exc)
        except CipherError as exc:
            return ("reveal failed — the vault could not unlock this: "
                    + str(exc))
    if verb == "checkin":
        # Dead-man's watch: the owner proves they are alive today.
        # A fresh check-in also clears a stale nudge flag, so the
        # next silence starts a new overdue episode.
        watch = dict(getattr(store, "watch", None) or {})
        watch["last_checkin"] = date.today().isoformat()
        watch.setdefault("days", DEFAULT_WATCH_DAYS)
        watch.setdefault("enabled", True)
        watch.pop("nudged_for", None)
        store.put_watch(watch)
        return ("checked in — " + watch["last_checkin"] + ". The watch "
                "stays quiet for " + str(watch["days"]) + " days.")
    if verb == "watch":
        arg = rest.strip().lower()
        watch = dict(getattr(store, "watch", None) or {})
        if not arg:
            if not watch:
                return ("no watch set — /legacy watch <days> arms it "
                        f"(default {DEFAULT_WATCH_DAYS} days), "
                        "/legacy checkin records you are alive.")
            try:
                return "\n".join(watch_status(watch) or
                                 ["watch is off."])
            except ValueError as exc:
                return (f"watch is damaged ({exc}) — /legacy "
                        "watch <days> re-arms it.")
        if arg == "off":
            watch["enabled"] = False
            store.put_watch(watch)
            return "watch off — no silence nudge will be sent."
        try:
            days = int(arg)
        except ValueError:
            return "usage: /legacy watch [days|off] — days is a whole number."
        if days < 1:
            return "the silence window must be at least 1 day."
        watch["days"] = days
        watch["enabled"] = True
        watch.setdefault("last_checkin", date.today().isoformat())
        watch.pop("nudged_for", None)
        store.put_watch(watch)
        return (f"watch armed — {days} days of silence and I nudge you. "
                "Check in with /legacy checkin. The executor is never "
                "contacted and the sealed body is never released "
                "automatically: that needs your vault key, and no key "
                "escrow exists.")
    if verb == "reset":
        if rest.strip() != "yes":
            return ("reset needs confirmation — /legacy reset yes "
                    "deletes the will. This cannot be undone.")
        store.clear()
        return "will deleted."
    return usage

