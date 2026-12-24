"""Unified moderation store — one facade over the five state systems.

Census (2026-12-11): moderation state lived in five+ places that
drifted apart — the strike spine (``member["strikes"]``) vs the
legacy ``warns``/``warn_count`` counters, the Moderator's
memory-only flood/repeat/warned windows (a restart forgave a
flooder mid-episode), the BanList (``bans.json``) which auto
escalation bans and brain-tool bans never wrote to, no local mute
record at all (WhatsApp has no per-member mute, so a mute there
was simply unexecuted), three ladder configs
(``warn_threshold`` / ``defense.escalation`` / ``escalation``),
and whole-file JSON saves with no lock or merge (bot + userbot
clobbering each other).

This module is the compat-first unification seam.  It does NOT
replace the existing files or shapes:

* **Sanction ledger** — an additive ``"sanctions"`` key in
  ``bans.json`` (v2): every ban / mute / kick / warn / restrict /
  unban the system intends or executes lands here with its
  outcome (``ok`` | ``refused`` | ``pending``), so "who muted
  whom, until when, did the platform accept it" is always
  answerable.  Old readers ignore the key; the BanList preserves
  it across saves.
* **Legacy warn derived view** — ``warn_count``/``warns`` derived
  from the strike spine on read, with drift reported, and a sync
  helper that rewrites the legacy counters from the spine.
* **Ladder migration** — derive the canonical ``escalation``
  block from ``warn_threshold`` + ``defense.escalation`` when it
  is absent, and keep ``warn_threshold`` agreeing with the
  ladder's first mute step when it is present.
* **Flood/repeat window persistence** — extras keys
  (``flood_windows`` / ``repeat_windows`` / ``repeat_warned_at``)
  in the group entry, pruned on load/save; a repeat-warned mark
  expires with its window.
* **Lock + reload-merge saves** — a cross-platform lockfile plus
  a three-way merge against the last-loaded snapshot, so two
  processes (bot + userbot) writing the same JSON store merge
  per-id / per-group instead of clobbering.  Where both sides
  changed the same scalar, the record with the newer
  ``updated_at`` wins; otherwise the local (last) writer wins.

The facade is duck-typed over a BanList (``ban_list=``) so this
module never imports ``community.welcome_moderation`` — the
BanList lazy-imports the merge helpers from here, and a cycle
would break both.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

__all__ = [
    "ModerationStore",
    "SANCTION_KINDS",
    "WA_MUTE_MODES",
    "file_lock",
    "merge3",
    "save_json_merged",
    "legacy_warn_view",
    "sync_legacy_warns",
    "migrate_ladder_config",
    "prune_windows",
    "windows_to_extras",
    "windows_from_extras",
]

SANCTION_KINDS = (
    "warn", "mute", "unmute", "restrict", "kick", "ban", "tban",
    "tmute", "unban", "delete",
)
#: WhatsApp has no per-member mute; the group's chosen equivalent.
WA_MUTE_MODES = ("delete_on_sight", "admins_only", "remove",
                 "refuse")

# ── lock + reload-merge JSON saves ────────────────────────────────

_PROCESS_LOCKS: dict[str, threading.RLock] = {}
_PROCESS_LOCKS_GUARD = threading.Lock()


def _process_lock(path: Path) -> threading.RLock:
    key = str(path.resolve()) if path.parent.exists() else str(path)
    with _PROCESS_LOCKS_GUARD:
        lock = _PROCESS_LOCKS.get(key)
        if lock is None:
            lock = _PROCESS_LOCKS[key] = threading.RLock()
        return lock


@contextlib.contextmanager
def file_lock(path: str | Path, *, timeout_s: float = 10.0,
              stale_s: float = 30.0) -> Iterator[None]:
    """Cross-process advisory lock via an O_EXCL lockfile beside
    ``path`` (works on Windows, where fcntl does not exist), plus
    an in-process RLock so threads of one runtime serialise too.
    A lockfile older than ``stale_s`` is broken — a crashed holder
    must not wedge every later save.  On timeout the lock is
    yielded anyway (best effort): a save that proceeds unlocked
    beats a save that never happens, and the reload-merge below
    still protects the common case."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_name(target.name + ".lock")
    with _process_lock(target):
        fd: int | None = None
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                fd = os.open(lock_path,
                             os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                break
            except FileExistsError:
                try:
                    age = time.time() - lock_path.stat().st_mtime
                except OSError:
                    age = 0.0
                if age > stale_s:
                    with contextlib.suppress(OSError):
                        lock_path.unlink()
                    continue
                if time.monotonic() >= deadline:
                    break  # proceed unlocked rather than lose the save
                time.sleep(0.02)
            except OSError:
                break  # lockfile unusable — proceed, merge still runs
        try:
            yield
        finally:
            if fd is not None:
                with contextlib.suppress(OSError):
                    os.close(fd)
                with contextlib.suppress(OSError):
                    lock_path.unlink()


def merge3(base: Any, local: Any, disk: Any) -> Any:
    """Three-way merge of JSON-shaped values.

    ``base`` is the snapshot both writers started from, ``local``
    this writer's new value, ``disk`` what is currently stored.
    Unchanged-on-one-side takes the other side; dicts recurse
    (per-id / per-group merging falls out of the keyed shapes);
    lists changed on both sides union by identity of their JSON
    form (audit rings, strike lists); scalars changed on both
    sides take the side whose enclosing record carries the newer
    ``updated_at`` when that is decidable, else local (the last
    writer)."""
    if local == base:
        return copy.deepcopy(disk)
    if disk == base or local == disk:
        return copy.deepcopy(local)
    if isinstance(local, dict) and isinstance(disk, dict):
        base_d = base if isinstance(base, dict) else {}
        # updated_at last-writer: when both records stamp it and
        # one is strictly newer, that side wins scalar conflicts
        # (sub-dicts still merge key by key below).
        newer: str | None = None
        lu, du = local.get("updated_at"), disk.get("updated_at")
        if isinstance(lu, (int, float)) \
                and isinstance(du, (int, float)) and lu != du:
            newer = "local" if lu > du else "disk"
        out: dict[str, Any] = {}
        for key in set(base_d) | set(local) | set(disk):
            if key not in local and key not in disk:
                continue  # deleted on both sides
            if key not in local:
                # Deleted locally; keep the deletion only when
                # disk did not change it since base.
                if disk.get(key) != base_d.get(key):
                    out[key] = copy.deepcopy(disk[key])
                continue
            if key not in disk:
                if local.get(key) != base_d.get(key):
                    out[key] = copy.deepcopy(local[key])
                continue
            lv, dv, bv = local[key], disk[key], base_d.get(key)
            if lv == bv:
                out[key] = copy.deepcopy(dv)
            elif dv == bv or lv == dv:
                out[key] = copy.deepcopy(lv)
            elif isinstance(lv, dict) and isinstance(dv, dict):
                out[key] = merge3(bv, lv, dv)
            elif isinstance(lv, list) and isinstance(dv, list):
                out[key] = _merge_lists(bv, lv, dv)
            elif newer == "disk":
                out[key] = copy.deepcopy(dv)
            else:
                out[key] = copy.deepcopy(lv)
        return out
    if isinstance(local, list) and isinstance(disk, list):
        return _merge_lists(base, local, disk)
    return copy.deepcopy(local)


def _merge_lists(base: Any, local: list, disk: list) -> list:
    """Both sides changed a list: union, local order first, then
    disk-only items appended.  Items deleted on one side but
    untouched on the other stay deleted only when they were in
    base and one side removed them while the other kept them
    verbatim — indistinguishable from an append in a ring, so
    the union (keep) is the safe direction for enforcement
    records: a strike/audit entry resurrecting beats one lost."""
    def key(item: Any) -> str:
        try:
            return json.dumps(item, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return repr(item)

    seen = {key(i) for i in local}
    out = copy.deepcopy(local)
    for item in disk:
        if key(item) not in seen:
            out.append(copy.deepcopy(item))
            seen.add(key(item))
    return out


def save_json_merged(path: str | Path, payload: dict[str, Any],
                     base: dict[str, Any] | None) -> dict[str, Any]:
    """Persist ``payload`` to ``path`` under the file lock,
    reload-merging against whatever a sibling process wrote
    since ``base`` (the snapshot this writer loaded).  Returns
    the merged payload actually written, so the caller can adopt
    it as its new state + snapshot.  A corrupt/unreadable disk
    file is NOT merged over silently by this helper's callers —
    they quarantine on load; here an unreadable file falls back
    to writing ``payload`` (the load path already refused)."""
    target = Path(path)
    with file_lock(target):
        disk: Any = None
        if target.exists():
            try:
                disk = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                disk = None
        if isinstance(disk, dict) and isinstance(base, dict):
            merged = merge3(base, payload, disk)
        elif isinstance(disk, dict) and base is None:
            # No snapshot (first save from a writer that never
            # loaded): merge against empty so sibling keys the
            # payload does not know about survive.
            merged = merge3({}, payload, disk)
        else:
            merged = copy.deepcopy(payload)
        from ...storage.atomic_write import atomic_write_json

        atomic_write_json(target, merged)
        return merged


# ── legacy warn derived view ──────────────────────────────────────

def legacy_warn_view(member: dict[str, Any] | None, *,
                     now: float | None = None,
                     window_days: int = 7) -> dict[str, Any]:
    """The legacy ``warn_count``/``warns`` as a DERIVED view of
    the strike spine — the spine is the truth, the counters are
    a rendering of it.  ``warn_count`` counts live manual_warn
    strikes inside the window (what /warn historically counted);
    ``warns`` renders those strikes in the legacy row shape.
    ``drift`` is True when the stored legacy counters disagree
    with the derivation (the census drift), so surfaces can show
    / repair it instead of trusting either blindly."""
    member = member or {}
    when = now if now is not None else time.time()
    live = [s for s in (member.get("strikes") or [])
            if isinstance(s, dict)
            and when - float(s.get("ts") or 0)
            <= window_days * 86400]
    manual = [s for s in live if s.get("rule") == "manual_warn"]
    warns = [{"ts": float(s.get("ts") or 0),
              "by": str(s.get("by") or ""),
              "reason": str(s.get("reason") or "")}
             for s in manual][-20:]
    stored_count = int(member.get("warn_count") or 0)
    stored_warns = member.get("warns") or []
    return {
        "warn_count": len(manual),
        "warns": warns,
        "strike_count": len(live),
        "stored_warn_count": stored_count,
        "stored_warns": list(stored_warns),
        "drift": stored_count != len(manual)
        or len(stored_warns) != len(warns),
    }


def sync_legacy_warns(member: dict[str, Any], *,
                      now: float | None = None,
                      window_days: int = 7) -> dict[str, Any]:
    """Rewrite the member's legacy counters from the spine.
    Returns the derived view that was written."""
    view = legacy_warn_view(member, now=now, window_days=window_days)
    member["warn_count"] = view["warn_count"]
    member["warns"] = view["warns"]
    return view


# ── ladder config migration ───────────────────────────────────────

def migrate_ladder_config(settings: dict[str, Any] | None
                          ) -> tuple[dict[str, Any], bool]:
    """One ladder config, derived compat-first.

    Returns ``(settings_copy, changed)``.  When the canonical
    ``escalation`` block is absent/empty it is derived from the
    legacy pair (``warn_threshold`` = mute step,
    ``defense.escalation`` kick/ban/window) exactly as
    ``EscalationConfig.from_settings`` already reads them, and
    ``on_final`` defaults to ``"clear"``.  When the block is
    present, ``warn_threshold`` is re-synced to the ladder's
    first mute step so legacy readers (and the old
    ``/gsettings warns`` knob's readers) agree with the ladder
    instead of drifting as a dead knob.  ``wa_mute_mode`` and
    ``defense.flood_strike`` defaults are filled when absent."""
    from .group_defense import ESCALATION_DEFAULTS, EscalationConfig

    out = copy.deepcopy(settings or {})
    changed = False
    block = out.get("escalation")
    if not isinstance(block, dict) or not block:
        ladder = EscalationConfig.from_settings(out)
        out["escalation"] = {
            "warn_limit": ladder.warn_limit,
            "final_action": ladder.final_action,
            "window_days": ladder.window_days,
            "intervals": copy.deepcopy(ladder.intervals),
            "on_final": "clear",
        }
        changed = True
    else:
        merged = dict(ESCALATION_DEFAULTS)
        merged.update(block)
        if merged.get("on_final") not in ("clear", "keep"):
            merged["on_final"] = "clear"
            changed = True
        out["escalation"] = merged
        ladder = EscalationConfig.from_settings(out)
        mute_at = next((int(s["at"]) for s in ladder.intervals
                        if s.get("action") == "mute"), 0)
        if mute_at and int(out.get("warn_threshold") or 0) != mute_at:
            out["warn_threshold"] = mute_at
            changed = True
    if out.get("wa_mute_mode") not in WA_MUTE_MODES:
        if "wa_mute_mode" in out:
            out["wa_mute_mode"] = "delete_on_sight"
            changed = True
    defense = out.get("defense")
    if isinstance(defense, dict) \
            and defense.get("flood_strike") not in ("episode",
                                                    "message"):
        if "flood_strike" in defense:
            defense["flood_strike"] = "episode"
            changed = True
    return out, changed


# ── flood / repeat window persistence (group extras) ─────────────

def prune_windows(extras: dict[str, Any], *, now: float,
                  flood_window_s: float,
                  repeat_window_s: float) -> dict[str, Any]:
    """Prune the persisted window extras in place: flood stamps
    older than the flood window, repeat rows older than the
    repeat window, and repeat-warned marks whose window has
    emptied or aged out (a warned mark never outlives the
    episode that earned it).  Empty users drop entirely so the
    extras stay small."""
    flood = extras.get("flood_windows")
    if isinstance(flood, dict):
        for user in list(flood):
            stamps = [float(t) for t in (flood.get(user) or [])
                      if isinstance(t, (int, float))
                      and now - float(t) <= flood_window_s]
            if stamps:
                flood[user] = stamps
            else:
                del flood[user]
    repeat = extras.get("repeat_windows")
    if isinstance(repeat, dict):
        for user in list(repeat):
            rows = [[float(r[0]), str(r[1])]
                    for r in (repeat.get(user) or [])
                    if isinstance(r, (list, tuple)) and len(r) >= 2
                    and now - float(r[0]) <= repeat_window_s]
            if rows:
                repeat[user] = rows
            else:
                del repeat[user]
    warned = extras.get("repeat_warned_at")
    if isinstance(warned, dict):
        live_repeat = repeat if isinstance(repeat, dict) else {}
        for user in list(warned):
            ts = warned.get(user)
            if not isinstance(ts, (int, float)) \
                    or now - float(ts) > repeat_window_s \
                    or not live_repeat.get(user):
                del warned[user]
    return extras


def windows_to_extras(extras: dict[str, Any], *,
                      flood: dict[str, list[float]],
                      repeat: dict[str, list[list[Any]]],
                      warned_at: dict[str, float],
                      now: float, flood_window_s: float,
                      repeat_window_s: float) -> dict[str, Any]:
    """Write one group's Moderator windows into its extras
    (pruned).  Only users with live state are stored."""
    extras["flood_windows"] = {
        str(u): [float(t) for t in stamps]
        for u, stamps in flood.items() if stamps}
    extras["repeat_windows"] = {
        str(u): [[float(r[0]), str(r[1])] for r in rows]
        for u, rows in repeat.items() if rows}
    extras["repeat_warned_at"] = {
        str(u): float(ts) for u, ts in warned_at.items()}
    return prune_windows(extras, now=now,
                         flood_window_s=flood_window_s,
                         repeat_window_s=repeat_window_s)


def windows_from_extras(extras: dict[str, Any] | None, *,
                        now: float, flood_window_s: float,
                        repeat_window_s: float
                        ) -> tuple[dict[str, list[float]],
                                   dict[str, list[list[Any]]],
                                   dict[str, float]]:
    """Read (and prune) the persisted windows back out."""
    clean = prune_windows(copy.deepcopy(extras or {}), now=now,
                          flood_window_s=flood_window_s,
                          repeat_window_s=repeat_window_s)
    flood = {str(u): [float(t) for t in stamps]
             for u, stamps in (clean.get("flood_windows")
                               or {}).items()}
    repeat = {str(u): [[float(r[0]), str(r[1])] for r in rows]
              for u, rows in (clean.get("repeat_windows")
                              or {}).items()}
    warned = {str(u): float(ts) for u, ts
              in (clean.get("repeat_warned_at") or {}).items()}
    return flood, repeat, warned


# ── the sanction ledger facade ────────────────────────────────────

class ModerationStore:
    """Facade over ``bans.json``: the sanction ledger plus the
    helpers above, bound to one BanList (preferred — one in-memory
    truth) or to a bare path (brain tools resolving the default
    store without a surface).

    With a BanList, sanctions live on ``ban_list.sanctions`` and
    persist through its (merge-safe) save.  With only a path,
    sanctions load/save directly with lock+merge, preserving the
    bans/appeals keys a sibling wrote.  With neither, the ledger
    is in-memory (bare rigs) and says so via ``durable``."""

    def __init__(self, ban_list: Any = None,
                 bans_path: str | Path | None = None) -> None:
        self.ban_list = ban_list
        if bans_path is None and ban_list is not None:
            bans_path = getattr(ban_list, "path", None)
        self.path = Path(bans_path) if bans_path else None
        self._own: dict[str, dict[str, Any]] = {}
        self._own_base: dict[str, Any] | None = None
        if self.ban_list is None and self.path is not None:
            self._load_own()

    @property
    def durable(self) -> bool:
        return self.path is not None

    # -- storage plumbing -------------------------------------------
    def _sanctions(self) -> dict[str, dict[str, Any]]:
        if self.ban_list is not None:
            sanctions = getattr(self.ban_list, "sanctions", None)
            if not isinstance(sanctions, dict):
                sanctions = {}
                self.ban_list.sanctions = sanctions
            return sanctions
        return self._own

    def _load_own(self) -> None:
        if self.path is None or not self.path.exists():
            self._own_base = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            self._own_base = raw
            sanctions = raw.get("sanctions")
            if isinstance(sanctions, dict):
                self._own = {str(k): dict(v) for k, v
                             in sanctions.items()
                             if isinstance(v, dict)}
        else:
            self._own_base = {}

    def _persist(self) -> None:
        if self.ban_list is not None:
            save = getattr(self.ban_list, "save", None)
            if callable(save):
                save()
            return
        if self.path is None:
            return
        payload = dict(self._own_base or {})
        payload.setdefault("seq", 0)
        payload.setdefault("bans", {})
        payload.setdefault("appeals", {})
        payload["sanctions"] = copy.deepcopy(self._own)
        merged = save_json_merged(self.path, payload,
                                  self._own_base)
        self._own_base = merged
        sanctions = merged.get("sanctions")
        if isinstance(sanctions, dict):
            self._own = {str(k): dict(v) for k, v
                         in sanctions.items() if isinstance(v, dict)}

    def reload(self) -> None:
        """Re-read the ledger from disk (sibling wrote)."""
        if self.ban_list is not None:
            load = getattr(self.ban_list, "load", None)
            if callable(load):
                load()
        elif self.path is not None:
            self._load_own()

    # -- ledger ------------------------------------------------------
    def record_sanction(self, *, group: str = "", user: str = "",
                        kind: str, until: float | None = None,
                        reason: str = "", by: str = "",
                        source: str = "",
                        executed: str = "pending",
                        platform_detail: str = "",
                        ts: float | None = None,
                        sanction_id: str = "",
                        ban_id: str = "") -> dict[str, Any]:
        """Record one sanction intent/outcome.  Passing an
        existing ``sanction_id`` updates that row (intent →
        outcome) instead of appending a second one."""
        if kind not in SANCTION_KINDS:
            raise ValueError(f"unknown sanction kind {kind!r}")
        if executed not in ("ok", "refused", "pending"):
            raise ValueError(f"unknown executed state {executed!r}")
        now = ts if ts is not None else time.time()
        sanctions = self._sanctions()
        sid = sanction_id or f"san-{uuid.uuid4().hex[:16]}"
        row = sanctions.get(sid)
        if row is None:
            row = {"id": sid, "ts": now}
            sanctions[sid] = row
        row.update({
            "group": str(group or ""), "user": str(user or ""),
            "kind": kind,
            "until": float(until) if until else None,
            "reason": str(reason or "")[:500],
            "by": str(by or ""), "source": str(source or ""),
            "executed": executed,
            "platform_detail": str(platform_detail or "")[:500],
            "ban_id": str(ban_id or row.get("ban_id") or ""),
            "updated_at": now,
        })
        self._persist()
        return dict(row)

    def update_sanction(self, sanction_id: str, *,
                        executed: str | None = None,
                        platform_detail: str | None = None,
                        until: float | None = None,
                        ban_id: str = "") -> dict[str, Any] | None:
        row = self._sanctions().get(sanction_id)
        if row is None:
            return None
        if executed is not None:
            if executed not in ("ok", "refused", "pending"):
                raise ValueError(
                    f"unknown executed state {executed!r}")
            row["executed"] = executed
        if platform_detail is not None:
            row["platform_detail"] = str(platform_detail)[:500]
        if until is not None:
            row["until"] = float(until) if until else None
        if ban_id:
            row["ban_id"] = ban_id
        row["updated_at"] = time.time()
        self._persist()
        return dict(row)

    def lift_sanction(self, sanction_id: str, *, by: str = ""
                      ) -> dict[str, Any] | None:
        row = self._sanctions().get(sanction_id)
        if row is None:
            return None
        row["lifted_at"] = time.time()
        row["lifted_by"] = by
        row["updated_at"] = row["lifted_at"]
        self._persist()
        return dict(row)

    def list_sanctions(self, *, group: str | None = None,
                       user: str | None = None,
                       kind: str | None = None,
                       limit: int = 100) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self._sanctions().values()
                if (group is None or r.get("group") == group)
                and (user is None or r.get("user") == user)
                and (kind is None or r.get("kind") == kind)]
        rows.sort(key=lambda r: float(r.get("ts") or 0))
        return rows[-max(1, int(limit)):]

    def active_sanctions(self, *, group: str = "", user: str = "",
                         kinds: tuple[str, ...] | None = None,
                         now: float | None = None
                         ) -> list[dict[str, Any]]:
        """Sanctions currently in force: not lifted, not refused
        by the platform, and not past ``until``.  A ``pending``
        row counts as active — the intent stands until the
        executor reports refusal (delete-on-sight mutes live
        exactly there)."""
        when = now if now is not None else time.time()
        out = []
        for row in self._sanctions().values():
            if group and row.get("group") != group:
                continue
            if user and row.get("user") != user:
                continue
            if kinds and row.get("kind") not in kinds:
                continue
            if row.get("lifted_at"):
                continue
            if row.get("executed") == "refused":
                continue
            until = row.get("until")
            if until and float(until) <= when:
                continue
            out.append(dict(row))
        out.sort(key=lambda r: float(r.get("ts") or 0))
        return out

    def muted_until(self, group: str, user: str, *,
                    now: float | None = None) -> float | None:
        """The member's live mute expiry (None = not muted;
        an indefinite mute returns ``float("inf")``)."""
        rows = self.active_sanctions(
            group=group, user=user,
            kinds=("mute", "tmute", "restrict"), now=now)
        if not rows:
            return None
        untils = [float(r["until"]) for r in rows if r.get("until")]
        return max(untils) if untils else float("inf")

    def is_muted(self, group: str, user: str, *,
                 now: float | None = None) -> bool:
        return bool(self.active_sanctions(
            group=group, user=user,
            kinds=("mute", "tmute", "restrict"), now=now))

    def clear_mutes(self, group: str, user: str, *, by: str = ""
                    ) -> int:
        """Lift every live mute/restrict sanction (unmute)."""
        rows = self.active_sanctions(
            group=group, user=user,
            kinds=("mute", "tmute", "restrict"))
        for row in rows:
            stored = self._sanctions().get(row["id"])
            if stored is not None:
                stored["lifted_at"] = time.time()
                stored["lifted_by"] = by
                stored["updated_at"] = stored["lifted_at"]
        if rows:
            self._persist()
        return len(rows)
