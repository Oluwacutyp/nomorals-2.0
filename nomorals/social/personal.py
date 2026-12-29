"""Personal surfaces (§15 slices 2–3): status saving, view-once
preservation, and DM antidelete/antiedit for the owner's OWN paired
accounts.

These are as-him surfaces.  The §33 system-output gate does not
apply — nothing here ever posts anywhere.  The organ has no send
capability at all: it observes what the owner's accounts receive,
keeps what the owner told it to keep, and answers the owner in his
DM (via ``/pair saved`` / ``/pair recovered``).  A counterpart never
sees any of it; nothing is reposted into a conversation, ever.

Surfaces, each behind a PER-ACCOUNT toggle in the pairing
registry (all default OFF — the owner enables them account by
account):

- **Status saving** — WhatsApp statuses / Telegram stories the
  account can see land in a per-account store (media copied, text
  journaled) with poster + timestamp.  A saver, not a viewer.
- **View-once preservation** — view-once / self-destruct media that
  ARRIVES at the account is copied into the same owner-only store
  before it vanishes.
- **DM antidelete / antiedit** — personal DM messages are cached in
  a bounded ring per conversation; when the counterpart deletes or
  edits, the original is written to the recovery journal for the
  owner to read.  (Group antidelete evidence is the group defense
  organ's job — this is the DM/personal surface only, and it does
  not touch group chats at all.)
- **Always online** (``always_online``) — while the account's
  surface is live, its presence is asserted "available" through
  the platform's real verb (bridge presence on WhatsApp, Telethon
  account status on Telegram) and re-asserted on the housekeeping
  beat.  An owner stop order defeats it absolutely; a surface
  that is down asserts nothing.  Episodes (online asserted /
  released) are journaled once per transition.
- **Status viewing** (``status_viewing``) — statuses/stories the
  account can see are marked VIEWED as the owner (WhatsApp read
  receipts on status@broadcast, Telegram ReadStories) — viewing
  only: no replies, no reactions, each post viewed at most once
  per process.  Independent of saving: a man can have his
  statuses read without Devon keeping copies, and vice versa.
- **Autoread / autotyping** (``autoread`` / ``autotyping``) —
  incoming DMs are marked read as the owner exactly once per
  message, and/or a throttled typing pulse shows in the DM when
  a message lands.  DM surface only; owner stop halts both.
- **Autodl** (``autodl``) — a supported media link posted in a
  DM or group is downloaded via the /download route and the
  file sent back into that chat, exactly once per link;
  owner stop halts it.
- **Autovv** (``autovv``) — an incoming view-once is captured
  into the vault (the view_once machinery, converged) and the
  saved copy forwarded to the owner's self-chat exactly once,
  captioned with the sender's name only; owner stop halts the
  forward.
- **Status posting** — not a toggle and not this organ's act:
  the owner's /poststatus command posts through the adapters'
  own verbs (bridge status_send / Telethon SendStory) and the
  landed post is journaled here (``status_posted``), so an act
  taken as him is never a silent one.

The acting half (presence + viewing) rides injected callables —
the same absence-honesty as ``story_fetcher``: no callable wired
(the adapter exposes no verb) means the surface reports exactly
that, and nothing is ever faked as done.

Store discipline, matching the registry's: the DM cache is a JSON
file written atomically; an unreadable cache raises (quarantined
aside), never a silent reset — cached originals are evidence.
Saved media is bounded per account by count AND bytes; pruning
takes the oldest first and the journal keeps the fact of the prune.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..core.limits import register_cap
from .failures import record_failure
from .pairing import (ANTICALL_STREAM_LIMIT, PERSONAL_TOGGLES,
                      AccountRecord, PairingRegistry,
                      anticall_video_of, resolve_account)

#: Bounds (constructor-overridable; the values are the shipped caps).
DM_CACHE_PER_CHAT = 100        # messages kept per conversation
DM_CACHE_CHATS = 200           # conversations kept per account
SAVED_PER_ACCOUNT = 500        # saved status/view-once items
#: Most bytes in one account's saved store. Registered cap
#: (slice 27); 0 = no byte bound (the count cap still applies).
SAVED_MAX_BYTES = register_cap(
    "NM_SOCIAL_PERSONAL_SAVED_MAX_BYTES",
    512 * 1024 * 1024,
    area="social",
    what="most bytes in one account's saved-media store (0 = unlimited)",
    protective=True,
)
#: Days a saved status/view-once item is kept (Empire's vault
#: keeps a week; the owner asked for the same window): the
#: retention rule in _prune_account, alongside the count/bytes
#: caps, which stay as a backstop.
SAVED_MAX_AGE_DAYS = 7
ORIGINALS_PER_ACCOUNT = 500    # DM originals held for delete/edit recovery
#: Most bytes in one account's originals store. Registered cap
#: (slice 27); 0 = no byte bound (the count cap still applies).
ORIGINALS_MAX_BYTES = register_cap(
    "NM_SOCIAL_PERSONAL_ORIGINALS_MAX_BYTES",
    512 * 1024 * 1024,
    area="social",
    what="most bytes in one account's DM-originals store (0 = unlimited)",
    protective=True,
)
#: The WhatsApp bridges' inbound-media download cache bound
#: (media-cache discipline, 2026-11-08): one hard cap per paired
#: account's cache directory, oldest first, swept on the
#: housekeeping beat.  The cache is a TRANSPORT scratch space —
#: anything a recovery feature depends on is copied into this
#: vault at capture time, so eviction can never reach a file the
#: record points at.  The live incident: the owner's cache grew
#: to 11.07 GB of re-downloaded channel media and filled his
#: disk; the session store beside it was 0.03 GB.
#: Registered cap (slice 27); 0 = never evict (the sweep in
#: ``core.diskspace.evict_cache_dir`` treats 0 as unlimited).
MEDIA_CACHE_MAX_BYTES = register_cap(
    "NM_SOCIAL_PERSONAL_MEDIA_CACHE_MAX_BYTES",
    512 * 1024 * 1024,
    area="social",
    what="most bytes in one account's WhatsApp media cache (0 = unlimited)",
    protective=True,
)
#: Files younger than this are evicted only when the older files
#: alone cannot satisfy the cap (the cap is hard; the grace only
#: orders one sweep, so a capture in flight is never the first
#: victim while anything older exists).
MEDIA_CACHE_MIN_AGE_SECONDS = 3600.0
JOURNAL_TAIL = 500             # entries returned by one listing
#: Mass-tag DM flags (wave F): at most one delivered flag per
#: (account, chat) per hour — a tagall-heavy room journals one
#: flag an hour with the suppressed count carried into it, not
#: a DM per message.
MASS_TAG_FLAG_COOLDOWN = 3600.0


class PersonalStoreError(RuntimeError):
    """A personal-surface store exists but cannot be read."""


def _slug(account_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (account_id or "").lower()).strip("_")


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _read_jsonl(path: Path, tail: int = JOURNAL_TAIL) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines[-max(tail * 4, tail):]:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out[-tail:]


class PersonalVault:
    """The owner-only store: saved media, journals, the DM cache."""

    def __init__(self, root: str | Path, *,
                 saved_per_account: int = SAVED_PER_ACCOUNT,
                 saved_max_bytes: int = SAVED_MAX_BYTES,
                 dm_per_chat: int = DM_CACHE_PER_CHAT,
                 dm_chats: int = DM_CACHE_CHATS) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.saved_per_account = int(saved_per_account)
        self.saved_max_bytes = int(saved_max_bytes)
        self.dm_per_chat = int(dm_per_chat)
        self.dm_chats = int(dm_chats)
        self._lock = threading.RLock()
        self._cache_path = self.root / "dm_cache.json"
        self._cache: dict[str, dict[str, list[dict[str, Any]]]] = {}
        self._load_cache()

    # ── paths ───────────────────────────────────────────────────────
    def account_dir(self, account_id: str) -> Path:
        d = self.root / _slug(account_id) / "saved"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def originals_dir(self, account_id: str) -> Path:
        d = self.root / _slug(account_id) / "originals"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def preserve_original(self, account_id: str,
                          src_path: str) -> str:
        """Copy one DM-original media file into the vault's
        originals store and return the VAULT path.

        The vault-copy rule (media-cache discipline,
        2026-11-08): delete/edit recovery reads the DM cache's
        media list, so those paths must name files whose
        lifetime the vault controls — never the bridge's
        download cache, which is volatile by design (deduped,
        capped, evicted).  A source already inside the vault is
        returned unchanged; the same original (same name, same
        size) already held is served, not re-copied.  Raises
        FileNotFoundError when the source is gone — a preserve
        that did not happen must never record as one."""
        src = Path(src_path)
        if not src.exists():
            raise FileNotFoundError(
                f"media source gone: {src_path}")
        root = self.root.resolve()
        resolved = src.resolve()
        if resolved == root or root in resolved.parents:
            return str(src)
        dest_dir = self.originals_dir(account_id)
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", src.name) or "media"
        size = src.stat().st_size
        dest = dest_dir / safe
        n = 1
        while dest.exists():
            if dest.stat().st_size == size:
                return str(dest)
            n += 1
            dest = dest_dir / f"{n}-{safe}"
        shutil.copyfile(src, dest)
        self._prune_originals(account_id)
        return str(dest)

    def _prune_originals(self, account_id: str) -> None:
        """Bound the originals store (count + bytes, oldest
        first) — the same cap shape as the saved store, over the
        directory itself (originals are cache-held, not
        journaled, so the journal-counting prune cannot see
        them)."""
        d = self.originals_dir(account_id)
        files: list[tuple[float, int, Path]] = []
        total = 0
        for p in d.iterdir():
            if not p.is_file():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            files.append((float(st.st_mtime), int(st.st_size), p))
            total += int(st.st_size)
        files.sort(key=lambda f: f[0])
        while files and (len(files) > ORIGINALS_PER_ACCOUNT
                         or (ORIGINALS_MAX_BYTES
                             and total > ORIGINALS_MAX_BYTES)):
            _mtime, size, victim = files.pop(0)
            total -= size
            try:
                victim.unlink()
            except OSError:
                continue

    @property
    def journal_path(self) -> Path:
        return self.root / "journal.jsonl"

    @property
    def recovery_path(self) -> Path:
        return self.root / "recoveries.jsonl"

    # ── saved media (statuses + view-once) ──────────────────────────
    def save_media(self, account_id: str, kind: str, src_path: str, *,
                   platform: str, counterpart_id: str = "",
                   poster_name: str = "", media_kind: str = "",
                   source_id: str = "", ts: float = 0.0,
                   text: str = "",
                   chat_key: str = "") -> dict[str, Any]:
        """Copy one media file into the owner's store + journal it.

        Raises FileNotFoundError when the source is gone — a save
        that did not happen must never journal as one."""
        src = Path(src_path)
        if not src.exists():
            raise FileNotFoundError(f"media source gone: {src_path}")
        ts = float(ts or time.time())
        dest_dir = self.account_dir(account_id)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(ts))
        safe_src = re.sub(r"[^A-Za-z0-9_.-]+", "_", src.name) or "media"
        dest = dest_dir / f"{stamp}-{kind}-{safe_src}"
        n = 1
        while dest.exists():
            n += 1
            dest = dest_dir / f"{stamp}-{kind}-{n}-{safe_src}"
        shutil.copyfile(src, dest)
        entry = {
            "ts": ts, "kind": kind, "account": account_id,
            "platform": platform, "counterpart_id": counterpart_id,
            "poster_name": poster_name, "media_kind": media_kind,
            "source_id": source_id, "path": str(dest),
            "bytes": dest.stat().st_size,
        }
        if chat_key:
            # The conversation the capture was taken in. Message
            # ids repeat across chats and counterpart_id is the
            # SENDER in a group, so reply resolution needs the
            # chat itself on the row (wave 24).
            entry["chat_key"] = chat_key
        if text:
            # A media post's caption is text the owner may later
            # pull (channel-texts build, G4): it rides the row
            # instead of being dropped at the save seam.
            entry["text"] = text
        with self._lock:
            _append_jsonl(self.journal_path, entry)
            self._prune_account(account_id)
        return entry

    def save_text(self, account_id: str, kind: str, text: str, *,
                  platform: str, counterpart_id: str = "",
                  poster_name: str = "", source_id: str = "",
                  ts: float = 0.0,
                  media_kind: str = "text") -> dict[str, Any]:
        """A media-less item (text status): the journal IS the store."""
        entry = {
            "ts": float(ts or time.time()), "kind": kind,
            "account": account_id, "platform": platform,
            "counterpart_id": counterpart_id,
            "poster_name": poster_name, "media_kind": media_kind,
            "source_id": source_id, "text": text, "path": "",
            "bytes": 0,
        }
        with self._lock:
            _append_jsonl(self.journal_path, entry)
        return entry

    def _prune_account(self, account_id: str,
                       now: float | None = None) -> None:
        """Enforce the per-account count + byte caps, oldest first,
        and the 7-day retention rule: anything older than
        SAVED_MAX_AGE_DAYS is pruned first, then the count/bytes
        caps still apply as a backstop.

        Only rows whose file still exists count: the journal is
        append-only, so a pruned item's original entry stays in it
        forever — counting ghosts would make every later pass
        delete real files to satisfy a cap already met.  Each
        pruned file journals one ``pruned`` row naming the policy
        that took it (``age`` for the retention window, ``cap``
        for the count/bytes caps)."""
        now = float(now if now is not None else time.time())
        rows = [r for r in _read_jsonl(self.journal_path, tail=100000)
                if r.get("account") == account_id and r.get("path")
                and Path(str(r["path"])).exists()]
        rows.sort(key=lambda r: float(r.get("ts") or 0))
        total = sum(int(r.get("bytes") or 0) for r in rows)

        def _drop(victim: dict[str, Any], policy: str) -> None:
            try:
                Path(str(victim["path"])).unlink(missing_ok=True)
            except OSError as exc:
                record_failure("personal._prune_account", exc)
            _append_jsonl(self.journal_path, {
                "ts": now, "kind": "pruned",
                "account": account_id,
                "platform": victim.get("platform", ""),
                "counterpart_id": victim.get("counterpart_id", ""),
                "poster_name": victim.get("poster_name", ""),
                "media_kind": victim.get("media_kind", ""),
                "source_id": victim.get("source_id", ""),
                "path": "", "bytes": 0,
                "note": f"{policy} prune of {victim.get('kind')} "
                        f"item from {victim.get('ts')}"})

        # The retention window first: a week-old capture goes
        # even when the caps are nowhere near full.  Age is the
        # vault file's mtime — when the vault RECEIVED it — not
        # the row's ts: a replayed or backfilled arrival carries
        # an old message timestamp but landed in the vault just
        # now, and pruning it at save time would delete a capture
        # the owner has not had a week to look at.  (The row's
        # ts stays the display time and the caps' ordering key.)
        cutoff = now - SAVED_MAX_AGE_DAYS * 86400.0
        aged = []
        for r in rows:
            try:
                mtime = Path(str(r["path"])).stat().st_mtime
            except OSError:
                continue
            if mtime < cutoff:
                aged.append(r)
        for victim in aged:
            rows.remove(victim)
            total -= int(victim.get("bytes") or 0)
            _drop(victim, "age (7-day retention)")
        while rows and (len(rows) > self.saved_per_account
                        or (self.saved_max_bytes
                            and total > self.saved_max_bytes)):
            victim = rows.pop(0)
            total -= int(victim.get("bytes") or 0)
            _drop(victim, "cap")

    def journal(self, account_id: str = "",
                kind: str = "") -> list[dict[str, Any]]:
        rows = _read_jsonl(self.journal_path)
        if account_id:
            rows = [r for r in rows if r.get("account") == account_id]
        if kind:
            rows = [r for r in rows if r.get("kind") == kind]
        return rows

    def saved_entries(self, account_id: str = "") -> list[dict[str, Any]]:
        return [r for r in self.journal(account_id)
                if r.get("kind") in ("status", "story", "view_once",
                                     "channel_post")]

    #: The journal kinds that make up a channel's stored record:
    #: followed-channel posts on WhatsApp (channel_post) and
    #: Telegram (tg_channel_post — the brain-isolated archive),
    #: WhatsApp posts whose media never landed
    #: (channel_post_missed), and the owner's own published
    #: posts (channel_posted).  /channeltexts reads exactly
    #: these; nothing else in the journal is channel text.
    CHANNEL_TEXT_KINDS = ("channel_post", "tg_channel_post",
                          "channel_post_missed", "channel_posted")

    def channel_index(self) -> list[dict[str, Any]]:
        """Every channel the journal holds texts for, merged per
        (platform, channel id): the newest known name, the
        owning account(s), per-kind counts and the stored time
        span.  This is the /channeltexts resolver's map of what
        actually exists — a channel with no rows is not in it,
        however well Devon knows the channel otherwise."""
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for row in self.journal():
            if row.get("kind") not in self.CHANNEL_TEXT_KINDS:
                continue
            platform = str(row.get("platform") or "")
            cid = str(row.get("counterpart_id") or "")
            if not platform or not cid:
                continue
            slot = merged.setdefault((platform, cid), {
                "platform": platform, "channel_id": cid,
                "channel_name": "", "accounts": [],
                "text": 0, "media": 0, "missed": 0, "own": 0,
                "first_ts": 0.0, "last_ts": 0.0})
            name = str(row.get("poster_name") or "")
            if name:
                slot["channel_name"] = name
            account = str(row.get("account") or "")
            if account and account not in slot["accounts"]:
                slot["accounts"].append(account)
            kind = str(row.get("kind") or "")
            if kind == "channel_post_missed":
                slot["missed"] += 1
            elif kind == "channel_posted":
                slot["own"] += 1
            elif str(row.get("path") or "") \
                    or str(row.get("media_kind") or "text") \
                    not in ("", "text"):
                slot["media"] += 1
            else:
                slot["text"] += 1
            ts = float(row.get("ts") or 0)
            if ts:
                if not slot["first_ts"] or ts < slot["first_ts"]:
                    slot["first_ts"] = ts
                if ts > slot["last_ts"]:
                    slot["last_ts"] = ts
        return sorted(merged.values(),
                      key=lambda s: (s["platform"],
                                     s["channel_name"].lower()))

    def channel_texts(self, platform: str = "",
                      channel_id: str = "",
                      channel_name: str = "") -> list[dict[str, Any]]:
        """One channel's stored rows, oldest → newest: followed
        posts, missed posts and the owner's own posts to it.
        A row matches on its channel id; a row whose stored id
        is a reference rather than the resolved id (an own post
        journaled under the @name it was addressed to) matches
        on the channel name instead — the caller has already
        disambiguated WHICH channel, so name matching inside
        one platform cannot pull a stranger's rows.  One row
        per post: a re-pull that finally downloaded the media
        archives a second row for the same source id, and the
        export shows the post once — the row carrying the file
        wins, else the latest."""
        out: list[dict[str, Any]] = []
        want_name = str(channel_name or "").strip().lower()
        for row in self.journal():
            if row.get("kind") not in self.CHANNEL_TEXT_KINDS:
                continue
            if platform and str(row.get("platform") or "") \
                    != platform:
                continue
            cid = str(row.get("counterpart_id") or "")
            if (channel_id and cid == channel_id) \
                    or (want_name and str(row.get("poster_name")
                                          or "").strip().lower()
                        == want_name):
                out.append(row)
        best: dict[tuple[str, str], dict[str, Any]] = {}
        plain: list[dict[str, Any]] = []
        for row in out:
            sid = str(row.get("source_id") or "")
            if not sid:
                plain.append(row)
                continue
            key = (str(row.get("kind") or ""), sid)
            cur = best.get(key)
            if cur is None:
                best[key] = row
                continue
            cur_path = bool(str(cur.get("path") or ""))
            new_path = bool(str(row.get("path") or ""))
            if (new_path and not cur_path) or (
                    new_path == cur_path and float(
                        row.get("ts") or 0)
                    >= float(cur.get("ts") or 0)):
                best[key] = row
        out = plain + list(best.values())
        out.sort(key=lambda r: float(r.get("ts") or 0))
        return out

    # ── recoveries ──────────────────────────────────────────────────
    def add_recovery(self, entry: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            _append_jsonl(self.recovery_path, entry)
        return entry

    def recoveries(self, account_id: str = "") -> list[dict[str, Any]]:
        rows = _read_jsonl(self.recovery_path)
        if account_id:
            rows = [r for r in rows if r.get("account") == account_id]
        return rows

    # ── DM message cache (bounded rings) ────────────────────────────
    def _load_cache(self) -> None:
        if not self._cache_path.exists():
            return
        try:
            data = json.loads(self._cache_path.read_text(
                encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("dm cache is not an object")
            self._cache = data
        except Exception as exc:  # noqa: BLE001 - quarantine, no reset
            aside = self._cache_path.with_suffix(
                f".corrupt-{int(time.time())}.json")
            try:
                os.replace(self._cache_path, aside)
            except OSError:
                aside = self._cache_path  # type: ignore[assignment]
            raise PersonalStoreError(
                f"DM message cache unreadable ({exc}); original "
                f"moved to {aside} — cached originals were not "
                "silently forgotten") from exc

    def _save_cache(self) -> None:
        tmp = self._cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._cache), encoding="utf-8")
        os.replace(tmp, self._cache_path)

    def note_message(self, account_id: str, chat_key: str,
                     entry: dict[str, Any]) -> None:
        # The vault-copy rule, enforced at the vault's own
        # boundary so EVERY writer inherits it: the media list
        # this cache holds is what delete/edit recovery later
        # reads, so each path is preserved into the originals
        # store NOW, at capture.  Before this, the cache held
        # raw bridge-download paths and a recovery row could
        # point into a cache the eviction sweep had already
        # reaped.  A source gone (or uncopyable) before capture
        # is journaled as a miss, in the view-once family's
        # shape — never silently dropped from the record.
        entry = dict(entry)
        held: list[str] = []
        for raw in (entry.get("media") or []):
            p = str(raw or "")
            if not p:
                continue
            try:
                held.append(self.preserve_original(account_id, p))
            except FileNotFoundError:
                _append_jsonl(self.journal_path, {
                    "ts": time.time(), "kind": "dm_original_missed",
                    "account": account_id, "platform": "",
                    "counterpart_id": "", "poster_name": "",
                    "media_kind": "", "source_id":
                    str(entry.get("message_id") or ""), "path": "",
                    "bytes": 0,
                    "note": "DM original media was gone before "
                            "it could be preserved into the "
                            "vault"})
            except OSError as exc:
                _append_jsonl(self.journal_path, {
                    "ts": time.time(), "kind": "dm_original_missed",
                    "account": account_id, "platform": "",
                    "counterpart_id": "", "poster_name": "",
                    "media_kind": "", "source_id":
                    str(entry.get("message_id") or ""), "path": "",
                    "bytes": 0,
                    "note": "DM original media could not be "
                            f"preserved into the vault "
                            f"({type(exc).__name__}: {exc})"})
        entry["media"] = held
        with self._lock:
            acct = self._cache.setdefault(account_id, {})
            ring = acct.setdefault(chat_key, [])
            mid = str(entry.get("message_id") or "")
            if mid:
                ring[:] = [r for r in ring
                           if str(r.get("message_id") or "") != mid]
            ring.append(dict(entry))
            if len(ring) > self.dm_per_chat:
                del ring[:len(ring) - self.dm_per_chat]
            if len(acct) > self.dm_chats:
                # evict the conversation whose newest entry is oldest
                def _newest(k: str) -> float:
                    rows = acct.get(k) or []
                    return float(rows[-1].get("ts") or 0) if rows else 0
                for k in sorted(acct, key=_newest)[:len(acct)
                                                   - self.dm_chats]:
                    del acct[k]
            self._save_cache()

    def get_message(self, account_id: str, chat_key: str,
                    message_id: str) -> dict[str, Any] | None:
        with self._lock:
            ring = (self._cache.get(account_id) or {}).get(
                chat_key) or []
            for row in ring:
                if str(row.get("message_id") or "") == str(message_id):
                    return dict(row)
            return None

    def cached_chat(self, account_id: str, chat_key: str
                    ) -> list[dict[str, Any]]:
        """One chat's cached DM ring (oldest → newest), copies.
        Empty when the account never cached that chat — the
        cache only holds chats seen while antidelete/antiedit
        was on, bounded per chat."""
        with self._lock:
            ring = (self._cache.get(account_id) or {}).get(
                chat_key) or []
            return [dict(row) for row in ring]

    def drop_message(self, account_id: str, chat_key: str,
                     message_id: str) -> None:
        with self._lock:
            ring = (self._cache.get(account_id) or {}).get(chat_key)
            if not ring:
                return
            ring[:] = [r for r in ring
                       if str(r.get("message_id") or "")
                       != str(message_id)]
            self._save_cache()


class PersonalSurfaces:
    """The observation service the runtime feeds and /pair reads.

    Every method is gated on the account's own toggles and returns
    what it DID (entries written), so callers and tests can see the
    truth.  Nothing here sends a message anywhere — recovery is
    pull-only, in the owner's DM, by his command.  The presence
    pack's acting seams (presence assertion, status viewing) post
    nothing either: they flip the account's own presence and read
    receipts, through the injected callables, only where the
    owner's toggles say so.
    """

    def __init__(self, registry: PairingRegistry, vault: PersonalVault,
                 *, story_fetcher: Callable[[AccountRecord],
                                            list[dict[str, Any]]] | None
                 = None,
                 presence_setter: Callable[[str, AccountRecord, bool],
                                           bool] | None = None,
                 status_viewer: Callable[[AccountRecord,
                                          dict[str, Any]], bool] | None
                 = None,
                 story_viewer: Callable[[AccountRecord, str, int],
                                        bool] | None = None,
                 story_reactor: Callable[[AccountRecord, str, int,
                                          str], bool] | None = None,
                 status_reactor: Callable[[AccountRecord,
                                           dict[str, Any]], bool] | None
                 = None,
                 channel_fetcher: Callable[[AccountRecord],
                                           list[dict[str, Any]]] | None
                 = None,
                 channel_viewer: Callable[[AccountRecord,
                                           dict[str, Any]], bool] | None
                 = None,
                 call_rejector: Callable[[AccountRecord,
                                          dict[str, Any]], bool] | None
                 = None,
                 read_marker: Callable[[AccountRecord, str],
                                       bool] | None = None,
                 typing_sender: Callable[[AccountRecord, str],
                                         bool] | None = None,
                 autodl_dispatcher: Callable[[AccountRecord, str,
                                              str], bool] | None
                 = None,
                 message_reactor: Callable[[AccountRecord, str,
                                            str, str],
                                           bool] | None = None,
                 pm_blocker: Callable[[AccountRecord, str],
                                      bool] | None = None,
                 bio_setter: Callable[[AccountRecord, str],
                                      bool] | None = None,
                 call_streamer: Callable[[AccountRecord,
                                          dict[str, Any]],
                                         Any] | None
                 = None,
                 view_once_forwarder: Callable[
                     [AccountRecord, str, str, str],
                     bool] | None = None,
                 status_react_pool: Callable[[AccountRecord],
                                             list[str]] | None = None,
                 media_cache_max_bytes: int
                 = MEDIA_CACHE_MAX_BYTES,
                 media_cache_min_age_seconds: float
                 = MEDIA_CACHE_MIN_AGE_SECONDS,
                 clock: Callable[[], float] = time.time) -> None:
        self.registry = registry
        self.vault = vault
        self.story_fetcher = story_fetcher
        #: The acting seams (presence pack).  Each returns True only
        #: when the platform verb actually landed; None = the
        #: surface has no such verb wired, which the state surfaces
        #: report as absence, never as success.
        self.presence_setter = presence_setter
        self.status_viewer = status_viewer
        self.story_viewer = story_viewer
        #: Story reactions (parity bundle #12): (record, poster
        #: id, story id, emoji) -> landed — the story cycle's
        #: react leg, driven by the same status_react toggle and
        #: pool as status reactions.  An ACTION on his account:
        #: the cycle honors the owner's sticky stop before it.
        self.story_reactor = story_reactor
        #: The chat & privacy wave's acting seams, same contract:
        #: status_reactor places one reaction on a contact's status
        #: post as the owner; call_rejector rejects one incoming
        #: WhatsApp call as the owner.  Both are ACTIONS on his
        #: account, so their observe paths additionally honor the
        #: owner's sticky stop — a stopped platform never acts.
        self.status_reactor = status_reactor
        self.call_rejector = call_rejector
        #: Presence-parity seams, same contract: read_marker marks
        #: one DM read as the owner (autoread toggle), typing_sender
        #: shows one typing pulse in one DM (autotyping toggle).
        #: Both are ACTIONS on his account — owner stop suppresses
        #: them completely, and absence is journaled, never faked.
        self.read_marker = read_marker
        self.typing_sender = typing_sender
        #: Autodl seam, same contract: (record, chat_key, url)
        #: -> True only when the download job was actually
        #: dispatched into that chat.  None = no downloader
        #: wired, journaled as absence, never faked.
        self.autodl_dispatcher = autodl_dispatcher
        #: Next-gaps seams, same contract: message_reactor
        #: (autoreact), pm_blocker (pmblocker), bio_setter
        #: (autobio).  None = no verb wired, journaled as
        #: not landed, never faked.
        self.message_reactor = message_reactor
        self.pm_blocker = pm_blocker
        self.bio_setter = bio_setter
        self._autoreact_done: dict[tuple[str, str, str], None] = {}
        self._pmblocked_done: set[tuple[str, str]] = set()
        self._autobio_last: dict[str, str] = {}
        #: Anticall video seam: (record, item-with-clip) ->
        #: True/dict-ok ONLY when a bridge verb actually
        #: answered the call and streamed the chosen clip.
        #: None (today's bridges: reject-only) or a refusal
        #: routes the call to the honest fallback — named
        #: route limit, reject, notify — never a fake stream.
        self.call_streamer = call_streamer
        #: Exactly-once call routing: (account, call_id) pairs
        #: already routed this process, seeded once from the
        #: journal so a restart + bridge redelivery of the
        #: same offer never double-rejects or double-notifies.
        self._routed_calls: set[tuple[str, str]] = set()
        self._routed_calls_seeded = False
        #: Autovv seam, same contract: (record, saved_path,
        #: media_kind, caption) -> True only when the copy
        #: actually landed in the owner's self-chat.  None =
        #: no self-chat verb wired, journaled as absence.
        self.view_once_forwarder = view_once_forwarder
        #: The channel-stories seams (2026-11-07), same contract
        #: as the story seams: the fetcher returns the followed
        #: channels' recent posts (WhatsApp newsletters), the
        #: viewer marks one post viewed as the owner.  None =
        #: the surface has no channel feed wired, reported as
        #: absence, never as success.
        self.channel_fetcher = channel_fetcher
        self.channel_viewer = channel_viewer
        #: The rotation's custom half: her /customemoji set's
        #: unicode faces for this account, supplied by the
        #: runtime (the expression library lives a layer away;
        #: this surface stays transport- and library-free).
        #: None → the pool is the account's own + the built-in.
        self.status_react_pool = status_react_pool
        #: The download-cache discipline knobs (media-cache
        #: build, 2026-11-08): the per-account cap the
        #: housekeeping sweep enforces over each WhatsApp
        #: bridge's media directory, and the young-file grace
        #: that orders eviction within one sweep.
        self.media_cache_max_bytes = int(media_cache_max_bytes)
        self.media_cache_min_age_seconds = float(
            media_cache_min_age_seconds)
        self._clock = clock
        self._seen_status: set[tuple[str, str]] = set()
        self._missed_status: set[tuple[str, str]] = set()
        self._seen_channel_posts: set[tuple[str, str]] = set()
        self._seen_tg_channel_posts: set[tuple[str, str]] = set()
        self._missed_channel_posts: set[tuple[str, str]] = set()
        self._viewed_channel_posts: set[tuple[str, str]] = set()
        self._view_failed_channel_posts: set[tuple[str, str]] = set()
        self._seen_stories: set[tuple[str, str]] = set()
        self._viewed_status: set[tuple[str, str]] = set()
        self._viewed_stories: set[tuple[str, str]] = set()
        self._reacted_status: set[tuple[str, str]] = set()
        # Refused-verb journaling guards (truth pass, 2026-11-07):
        # a bridge verdict of not-ok used to vanish — the post
        # simply "stayed unviewed" and no record anywhere said the
        # verb had been tried and refused, which is how a dead
        # status surface read as "audited intact".  One journal
        # row per post per process keeps the refusal visible in
        # the vault without a row per redelivery.
        self._view_failed_status: set[tuple[str, str]] = set()
        self._react_failed_status: set[tuple[str, str]] = set()
        self._story_view_failed: set[tuple[str, str, int]] = set()
        #: Story-reaction dedupe (parity bundle #12): landed
        #: reactions seed from the journal at init (a restart
        #: never re-fires at a story already reacted to), and a
        #: refused reaction journals once per story per process,
        #: the same law as the status pair above.
        self._reacted_stories: set[tuple[str, str]] = set()
        self._react_failed_stories: set[tuple[str, str]] = set()
        # Status-fix guards (2026-11-07): views WhatsApp
        # downgraded to read-self (receipts off — landed on the
        # wire, invisible to the poster) journal apart from
        # refusals, and EVERY observed post leaves one
        # status_view_trace row: the resolved record, the toggle
        # value read from it, the exact values handed to the
        # viewer seam and the bridge's raw verdict — the live
        # chain's evidence, once per post per process like the
        # rest of the family.
        self._view_ineffective_status: set[tuple[str, str]] = set()
        self._view_traced_status: set[tuple[str, str]] = set()
        # Coverage truth (2026-11-08): the status feed's arrival
        # ledger and this process's attempt record.  Viewing /
        # reacting used to be purely event-driven and one-shot:
        # a post observed while its toggle was off, or whose
        # verb was refused, or that the bridge delivered while
        # the surface was down, was gone forever — and with no
        # arrival record anywhere, the loss was invisible (the
        # owner watched a tray of dozens of statuses sit
        # unviewed while the journal showed seven landed
        # attempts).  Now every observed post writes a
        # status_arrival row (durable, seeded back below), the
        # landed view/react sets seed from the journal too (a
        # restart no longer re-fires verbs at posts already
        # done), and cycle_statuses sweeps the ledger for posts
        # still owed an attempt inside their 24h life.
        self._status_arrivals: dict[tuple[str, str],
                                    dict[str, Any]] = {}
        self._status_attempted: set[tuple[str, str]] = set()
        self._status_react_attempted: set[tuple[str, str]] = set()
        #: View-once arrival traces already written this process
        #: (one row per arrival; a bridge redelivery of the same
        #: message does not write a second one).
        self._view_once_traced: set[tuple[str, str, str]] = set()
        #: Autovv exactly-once: (account, chat, message) already
        #: forwarded to the self-chat; seeded from the journal
        #: below so a restart never re-forwards a capture.
        self._autovv_forwarded: set[tuple[str, str, str]] = set()
        #: Mass-tag DM flags: (account, chat_key) → last delivered
        #: flag ts, and the count suppressed since (carried into
        #: the next delivered flag so he sees the volume, once).
        #: Autoread exactly-once: (account, chat, message) already
        #: attempted this process (bounded, oldest evicted), plus
        #: autotyping's per-chat throttle + first-pulse journal
        #: guards — a redelivery never re-fires either verb.
        self._autoread_done: dict[tuple[str, str, str], None] = {}
        self._autotyping_last: dict[tuple[str, str], float] = {}
        self._autotyping_journaled: set[tuple[str, str]] = set()
        #: Autodl exactly-once: (account, chat, message, url)
        #: already dispatched this process (bounded).
        self._autodl_done: dict[tuple[str, str, str, str],
                                None] = {}
        self._mass_tag_last: dict[tuple[str, str], float] = {}
        self._mass_tag_suppressed: dict[tuple[str, str], int] = {}
        #: account_id -> {"asserted": bool, "state": str} — the
        #: presence truth the last cycle_presence computed.
        self._presence: dict[str, dict[str, Any]] = {}
        for row in vault.journal():
            sid = str(row.get("source_id") or "")
            if sid and row.get("kind") == "status":
                self._seen_status.add((str(row.get("account") or ""),
                                       sid))
            if sid and row.get("kind") == "autovv" and \
                    "did not land" not in str(
                        row.get("note") or ""):
                self._autovv_forwarded.add(
                    (str(row.get("account") or ""),
                     str(row.get("chat_key") or ""), sid))
            if sid and row.get("kind") == "status_missed":
                self._missed_status.add(
                    (str(row.get("account") or ""), sid))
            if sid and row.get("kind") == "story":
                self._seen_stories.add((str(row.get("account") or ""),
                                        sid))
            if sid and row.get("kind") == "channel_post":
                self._seen_channel_posts.add(
                    (str(row.get("account") or ""), sid))
            if sid and row.get("kind") == "tg_channel_post":
                self._seen_tg_channel_posts.add(
                    (str(row.get("account") or ""), sid))
            if sid and row.get("kind") == "channel_post_missed":
                self._missed_channel_posts.add(
                    (str(row.get("account") or ""), sid))
            if sid and row.get("kind") == "status_arrival":
                self._status_arrivals[
                    (str(row.get("account") or ""), sid)] = row
            if sid and row.get("kind") == "status_view_trace" \
                    and row.get("view_attempted"):
                # A landed view in an earlier process is a fact,
                # not a per-process accident: seed the viewed
                # set so a restart (and the sweep) never re-fires
                # the verb at a post already viewed.  A
                # read-self verdict is NOT landed — the poster
                # was never notified — so it never seeds.
                verdict = row.get("bridge_verdict")
                if isinstance(verdict, dict) \
                        and verdict.get("ok") \
                        and str(verdict.get("receipt_mode")
                                or "") != "read-self":
                    self._viewed_status.add(
                        (str(row.get("account") or ""), sid))
            if sid and row.get("kind") == "status_react":
                self._reacted_status.add(
                    (str(row.get("account") or ""), sid))
            if sid and row.get("kind") == "story_react":
                self._reacted_stories.add(
                    (str(row.get("account") or ""), sid))

    # ── account resolution ──────────────────────────────────────────
    def account_for(self, platform: str,
                    account_id: str = "") -> AccountRecord | None:
        return resolve_account(self.registry, platform, account_id)

    def ensure_primary(self, platform: str) -> AccountRecord:
        """The gateway's live session for a platform, as a PERSISTED
        registry record — an owner act (he runs /pair toggle/use on
        it), never an observation side effect.  Paired accounts win;
        when the registry has none for the platform, the live
        session is recorded as ``<platform>:primary`` (status
        linked — it demonstrably is) so its toggles have somewhere
        honest to live."""
        existing = self.registry.accounts_for(platform)
        if existing:
            return resolve_account(self.registry, platform) \
                or existing[0]
        rec = AccountRecord(
            id=f"{platform}:primary", platform=platform,
            identity="primary", label="live session (gateway)",
            status="linked", created_at=self._clock())
        return self.registry.upsert(rec)

    def resolve_event_account(self, platform: str,
                              account_id: str = "") -> AccountRecord:
        """The account an inbound event belongs to.  Resolution
        never writes: with no registry account for the platform the
        event resolves to an unpersisted ``<platform>:primary``
        stand-in whose toggles are all off — observation of a
        platform the owner never paired stays a no-op, and the
        registry only grows by his acts."""
        rec = self.account_for(platform, account_id)
        if rec is not None:
            return rec
        return AccountRecord(
            id=f"{platform}:primary", platform=platform,
            identity="primary", label="live session (gateway)",
            status="linked")

    # ── message observation ─────────────────────────────────────────
    def observe_message(self, platform: str, *, chat_key: str,
                        counterpart_id: str = "",
                        sender_id: str = "", sender_name: str = "",
                        message_id: str = "", text: str = "",
                        media: list[dict[str, Any]] | None = None,
                        view_once: bool = False, ttl_seconds: int = 0,
                        media_missing: bool = False,
                        download_error: str = "",
                        withheld: bool = False,
                        incoming: bool = True,
                        account_id: str = "",
                        ts: float = 0.0) -> list[dict[str, Any]]:
        """One DM message the account saw.  Caches it when the
        antidelete toggle is on; preserves its media when the
        view-once toggle is on and the message is view-once /
        self-destruct.  ``media_missing`` is the adapter saying
        the ephemeral media could not be downloaded in time —
        the miss is journaled, exactly like a vanished file.
        ``download_error`` is the bridge's own failure string
        when it has one, so the miss names the reason instead
        of a bare "download failed".  ``withheld`` is the
        November 2026 shape: WhatsApp withheld the view-once
        content from this linked device before it arrived —
        there was never anything to download, so the arrival
        journals as outcome "withheld" (no missed row) and /vv
        can name it.  Returns the vault entries written."""
        rec = self.resolve_event_account(platform, account_id)
        out: list[dict[str, Any]] = []
        media = media or []
        ts = float(ts or self._clock())
        # The cache feeds BOTH recovery halves: delete recovery is
        # antidelete's, edit recovery is antiedit's — either toggle
        # on means originals are worth holding.  (Delete recovery
        # itself still gates on antidelete alone, in observe_delete.)
        if (rec.toggle("antidelete") or rec.toggle("antiedit")) \
                and message_id:
            self.vault.note_message(rec.id, chat_key, {
                "message_id": message_id, "sender_id": sender_id,
                "sender_name": sender_name, "text": text,
                "media": [str(m.get("path") or "") for m in media],
                "incoming": bool(incoming), "ts": ts})
        if incoming and message_id and chat_key:
            self._presence_parity(platform, rec, chat_key=chat_key,
                                  message_id=str(message_id),
                                  counterpart_id=counterpart_id
                                  or sender_id, ts=ts)
        if message_id and chat_key and text and not media:
            # Autodl rides plain-text link messages only: a
            # media caption (including Devon's own download
            # delivery, whose caption can carry the source
            # link) must never retrigger a download.
            self.observe_autodl(
                platform, chat_key=chat_key,
                message_id=str(message_id), text=text,
                counterpart_id=counterpart_id or sender_id,
                account_id=rec.id, ts=ts)
            self._next_gaps_parity(
                platform, rec, chat_key=chat_key,
                message_id=str(message_id),
                counterpart_id=counterpart_id or sender_id, ts=ts)
        ephemeral = bool(view_once) or int(ttl_seconds or 0) > 0
        if ephemeral:
            # Message ids repeat across chats (Telegram numbers
            # every chat from 1; WhatsApp ids collide across
            # conversations too), so the redelivery dedupe key
            # must carry the chat: (account, message_id) alone
            # ate the second chat's same-id capture whole —
            # no save, no trace (wave 24, Finding E sibling).
            vo_tkey = (rec.id, str(chat_key or ""),
                       str(message_id or ""))
            if message_id and vo_tkey in self._view_once_traced:
                # Redelivery of an arrival already traced: the
                # adapter's groupdup dedupe normally eats these,
                # but a second intake can still hand one over —
                # and the trace dedupe below used to run AFTER
                # the save loop, so the replay re-saved the
                # media (a second vault entry) while writing no
                # second trace.  One arrival, one capture, one
                # trace — the replay writes nothing at all.
                return out
            # EVERY view-once-class arrival leaves a trace row
            # (2026-11-08 truth fix): with the toggle OFF the
            # branches below used to write nothing at all, so a
            # lifetime of arrivals read in the journal exactly
            # like a lifetime of nothing arriving — the owner's
            # vault held zero view-once rows of any kind while
            # /pair called the toggle "live".  The trace names
            # the toggle state the arrival met, whether media
            # was present, and the outcome, so "did she see it,
            # did she try" is always answerable from the record.
            vo_toggle = bool(rec.toggle("view_once"))
            autovv_on = bool(rec.toggle("autovv")) and incoming
            capture_on = vo_toggle or autovv_on
            saved_any = False
            saved_rows: list[dict[str, Any]] = []
            missed_any = False
            if media and capture_on:
                for m in media:
                    path = str(m.get("path") or "")
                    if not path:
                        # Media arrived but no local file backs
                        # it (the bridge's download produced
                        # nothing usable): a miss with a reason —
                        # never a silent skip the trace then
                        # misreports as outcome "no_media".
                        missed_any = True
                        _append_jsonl(self.vault.journal_path, {
                            "ts": ts, "kind": "view_once_missed",
                            "account": rec.id, "platform": platform,
                            "counterpart_id": counterpart_id
                            or sender_id,
                            "poster_name": sender_name,
                            "media_kind": str(m.get("kind") or ""),
                            "source_id": message_id, "path": "",
                            "bytes": 0,
                            "note": "media arrived without a "
                                    "local file — nothing to "
                                    "preserve"})
                        continue
                    try:
                        _row = self.vault.save_media(
                            rec.id, "view_once", path,
                            platform=platform,
                            counterpart_id=counterpart_id
                            or sender_id,
                            poster_name=sender_name,
                            media_kind=str(m.get("kind") or ""),
                            source_id=message_id, ts=ts,
                            chat_key=chat_key)
                        out.append(_row)
                        saved_rows.append(_row)
                        saved_any = True
                    except FileNotFoundError:
                        missed_any = True
                        _append_jsonl(self.vault.journal_path, {
                            "ts": ts, "kind": "view_once_missed",
                            "account": rec.id, "platform": platform,
                            "counterpart_id": counterpart_id
                            or sender_id,
                            "poster_name": sender_name,
                            "media_kind": str(m.get("kind") or ""),
                            "source_id": message_id, "path": "",
                            "bytes": 0,
                            "note": "media was gone before it "
                                    "could be preserved"})
                    except Exception as exc:  # noqa: BLE001 - journaled
                        # A capture that fails to WRITE (disk
                        # full, permissions, a dying store) is a
                        # miss with the reason named.  Letting it
                        # propagate — the old shape — also skipped
                        # the arrival trace below: a failed
                        # capture left exactly the zero-row
                        # silence this surface exists to end.
                        missed_any = True
                        _append_jsonl(self.vault.journal_path, {
                            "ts": ts, "kind": "view_once_missed",
                            "account": rec.id, "platform": platform,
                            "counterpart_id": counterpart_id
                            or sender_id,
                            "poster_name": sender_name,
                            "media_kind": str(m.get("kind") or ""),
                            "source_id": message_id, "path": "",
                            "bytes": 0,
                            "note": "capture write failed: "
                                    f"{type(exc).__name__}: {exc}"})
            if media_missing and not media and capture_on \
                    and not withheld:
                # The adapter saw the ephemeral message but its
                # media never made it to disk (expired file
                # reference, a failed download) — the same honest
                # miss as a vanished file, journaled instead of
                # silently dropped.  The bridge's failure string
                # names the reason when it has one.  A WITHHELD
                # arrival writes no missed row: nothing was ever
                # there to download, and the trace row below is
                # the whole record of it.
                missed_any = True
                _append_jsonl(self.vault.journal_path, {
                    "ts": ts, "kind": "view_once_missed",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": counterpart_id or sender_id,
                    "poster_name": sender_name,
                    "media_kind": "", "source_id": message_id,
                    "path": "", "bytes": 0,
                    "note": ("download failed: " + download_error
                             if download_error
                             else "media could not be downloaded "
                                  "before it expired")})
            if withheld:
                vo_outcome = "withheld"
            elif not capture_on:
                vo_outcome = "skipped_toggle_off"
            elif saved_any:
                vo_outcome = "saved"
            elif missed_any:
                vo_outcome = "missed"
            else:
                vo_outcome = "no_media"
            if autovv_on and saved_rows:
                self._autovv_forward(
                    platform, rec, chat_key=str(chat_key or ""),
                    message_id=str(message_id or ""),
                    sender_name=sender_name, rows=saved_rows,
                    ts=ts)
            if not message_id or vo_tkey not in \
                    self._view_once_traced:
                if message_id:
                    self._view_once_traced.add(vo_tkey)
                _append_jsonl(self.vault.journal_path, {
                    "ts": ts, "kind": "view_once_trace",
                    "account": rec.id, "platform": platform,
                    "chat_key": chat_key,
                    "counterpart_id": counterpart_id or sender_id,
                    "poster_name": sender_name,
                    "media_kind": (str(media[0].get("kind") or "")
                                   if media else ""),
                    "source_id": message_id, "path": "",
                    "bytes": 0,
                    "view_once_toggle": vo_toggle,
                    "media_present": bool(media),
                    "media_missing": bool(media_missing),
                    "download_error": download_error,
                    "outcome": vo_outcome,
                    "note": ("view-once arrival — WhatsApp "
                             "withheld its content from this "
                             "linked device; open it on your phone"
                             if withheld else
                             "view-once arrival — capture "
                             f"{'on' if vo_toggle else 'OFF'}; "
                             f"outcome {vo_outcome}")})
        return out

    @staticmethod
    def autovv_caption(sender_name: str) -> str:
        """Self-chat caption: sender NAME only.  Long digit runs
        (a phone number riding in a display name) and JID-shaped
        tokens never render; no group title ever rides."""
        name = re.sub(r"\S*@\S*", "", str(sender_name or ""))
        name = re.sub(r"\+?\d[\d\s\-()]{6,}\d", "", name)
        name = " ".join(name.split()).strip(" -·")
        return f"👁️ view-once from {name or 'someone'}"

    def _autovv_forward(self, platform: str,
                        rec: AccountRecord, *, chat_key: str,
                        message_id: str, sender_name: str,
                        rows: list[dict[str, Any]],
                        ts: float) -> bool:
        """Forward saved view-once copies to the owner's
        self-chat, exactly once per (account, chat, message) —
        redelivery and restart both no-op (journal-seeded).
        Owner stop suppresses completely; absence/refusal is
        journaled, never faked.  The vault copy stays either
        way (/viewonce still opens it)."""
        key = (rec.id, chat_key, message_id)
        if message_id and key in self._autovv_forwarded:
            return False
        if self.registry.owner_stopped(platform):
            return False
        caption = self.autovv_caption(sender_name)
        landed = False
        if self.view_once_forwarder is not None:
            landed = True
            for row in rows:
                try:
                    ok = bool(self.view_once_forwarder(
                        rec, str(row.get("path") or ""),
                        str(row.get("media_kind") or ""),
                        caption))
                except Exception:  # noqa: BLE001 - journaled
                    ok = False
                landed = landed and ok
        if landed and message_id:
            self._autovv_forwarded.add(key)
        _append_jsonl(self.vault.journal_path, {
            "ts": ts, "kind": "autovv", "account": rec.id,
            "platform": platform, "chat_key": chat_key,
            "counterpart_id": "", "poster_name": sender_name,
            "media_kind": str(rows[0].get("media_kind") or "")
            if rows else "",
            "source_id": message_id, "path": "", "bytes": 0,
            "note": ("view-once forwarded to your self-chat "
                     "(autovv on)" if landed else
                     "autovv on, but the self-chat forward did "
                     "not land — no self-chat verb wired or it "
                     "refused; capture kept in vault")})
        return landed

    #: Autotyping throttle: one typing pulse per chat per window.
    AUTOTYPING_WINDOW_S = 12.0
    #: Bound on the autoread dedupe ledger (oldest evicted).
    AUTOREAD_DEDUPE_CAP = 4000

    def _presence_parity(self, platform: str, rec: AccountRecord,
                         *, chat_key: str, message_id: str,
                         counterpart_id: str = "",
                         ts: float = 0.0) -> None:
        """Autoread + autotyping on one incoming DM.

        Both toggles default OFF, both are ACTIONS on the owner's
        account (a standing owner stop suppresses them completely
        — no seam call, no journal), and neither ever sends a
        message.  Autoread fires exactly once per (account, chat,
        message): a bridge redelivery of the same arrival is a
        no-op, and the outcome — landed, refused, or no verb
        wired — is journaled so /pair can tell live from broken.
        Autotyping is throttled per chat and journals only its
        first landed/refused pulse per chat per process (a pulse
        is garnish, not per-message evidence; the throttle state
        is the record).  DM surface only: group arrivals reach
        this organ solely as view-once captures, and those are
        not auto-read or typed at — the help text says so."""
        autoread = bool(rec.toggle("autoread"))
        autotyping = bool(rec.toggle("autotyping"))
        if not (autoread or autotyping):
            return
        # DM only, enforced here not just in prose: a group
        # view-once capture also reaches observe_message, and it
        # must never be auto-read or typed at.  Group keys are
        # WhatsApp @g.us JIDs and negative Telegram chat ids.
        _cid = str(chat_key).partition(":")[2] or str(chat_key)
        if _cid.endswith("@g.us") or _cid.startswith("-"):
            return
        if self.registry.owner_stopped(platform):
            return
        ts = float(ts or self._clock())
        if autoread:
            key = (rec.id, str(chat_key), str(message_id))
            if key not in self._autoread_done:
                self._autoread_done[key] = None
                while len(self._autoread_done) > \
                        self.AUTOREAD_DEDUPE_CAP:
                    self._autoread_done.pop(
                        next(iter(self._autoread_done)))
                landed = False
                if self.read_marker is not None:
                    try:
                        landed = bool(self.read_marker(
                            rec, str(chat_key)))
                    except Exception:  # noqa: BLE001 - seam records
                        landed = False
                _append_jsonl(self.vault.journal_path, {
                    "ts": ts, "kind": "autoread",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": counterpart_id,
                    "poster_name": "", "media_kind": "",
                    "source_id": str(message_id), "path": "",
                    "bytes": 0,
                    "note": ("marked read (autoread on)"
                             if landed else
                             "autoread on, but the read mark did "
                             "not land — no read verb wired or "
                             "it refused")})
        if autotyping:
            tkey = (rec.id, str(chat_key))
            last = self._autotyping_last.get(tkey, 0.0)
            if ts - last < self.AUTOTYPING_WINDOW_S:
                return
            self._autotyping_last[tkey] = ts
            landed = False
            if self.typing_sender is not None:
                try:
                    landed = bool(self.typing_sender(
                        rec, str(chat_key)))
                except Exception:  # noqa: BLE001 - seam records
                    landed = False
            if tkey not in self._autotyping_journaled:
                self._autotyping_journaled.add(tkey)
                _append_jsonl(self.vault.journal_path, {
                    "ts": ts, "kind": "autotyping",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": counterpart_id,
                    "poster_name": "", "media_kind": "",
                    "source_id": str(message_id), "path": "",
                    "bytes": 0,
                    "note": ("typing pulse shown (autotyping on; "
                             "further pulses throttled, not "
                             "journaled)" if landed else
                             "autotyping on, but the typing pulse "
                             "did not land — no typing verb wired "
                             "or it refused")})

    #: Hosts autodl recognises — the platforms /download has a
    #: named route for.  Anything else is left alone (a random
    #: link in chat is conversation, not a download order).
    AUTODL_HOSTS = (
        "youtube.com", "youtu.be", "tiktok.com",
        "instagram.com", "facebook.com", "fb.watch",
        "x.com", "twitter.com", "open.spotify.com",
        "soundcloud.com")
    #: Most links one message may dispatch.
    AUTODL_PER_MESSAGE_CAP = 3
    #: Bound on the autodl dedupe ledger (oldest evicted).
    AUTODL_DEDUPE_CAP = 4000
    _AUTODL_URL_RE = re.compile(r"https?://[^\s<>\"']+")

    @classmethod
    def autodl_links(cls, text: str) -> list[str]:
        """Supported media links in *text*, order kept, dupes
        dropped, capped.  Trailing sentence punctuation is not
        part of the link."""
        out: list[str] = []
        for raw in cls._AUTODL_URL_RE.findall(str(text or "")):
            url = raw.rstrip(").,!?;:")
            host = url.split("://", 1)[-1].split("/", 1)[0]
            host = host.split("@")[-1].split(":")[0].lower()
            if host.startswith("www."):
                host = host[4:]
            if not any(host == h or host.endswith("." + h)
                       for h in cls.AUTODL_HOSTS):
                continue
            if url not in out:
                out.append(url)
            if len(out) >= cls.AUTODL_PER_MESSAGE_CAP:
                break
        return out

    def observe_autodl(self, platform: str, *, chat_key: str,
                       message_id: str = "", text: str = "",
                       counterpart_id: str = "",
                       account_id: str = "",
                       ts: float = 0.0) -> list[str]:
        """Autodl on one plain-text message (DM or group).

        Toggle default OFF; an owner stop suppresses it
        completely (no seam call, no journal).  Each supported
        link dispatches exactly once per (account, chat,
        message, url) — a bridge redelivery is a no-op — and
        the outcome is journaled so /pair can tell live from
        broken.  Returns the links dispatched."""
        rec = self.resolve_event_account(platform, account_id)
        if not rec.toggle("autodl"):
            return []
        links = self.autodl_links(text)
        if not links:
            return []
        if self.registry.owner_stopped(platform):
            return []
        ts = float(ts or self._clock())
        dispatched: list[str] = []
        for url in links:
            key = (rec.id, str(chat_key), str(message_id), url)
            if key in self._autodl_done:
                continue
            self._autodl_done[key] = None
            while len(self._autodl_done) > self.AUTODL_DEDUPE_CAP:
                self._autodl_done.pop(next(iter(self._autodl_done)))
            landed = False
            if self.autodl_dispatcher is not None:
                try:
                    landed = bool(self.autodl_dispatcher(
                        rec, str(chat_key), url))
                except Exception:  # noqa: BLE001 - seam records
                    landed = False
            if landed:
                dispatched.append(url)
            _append_jsonl(self.vault.journal_path, {
                "ts": ts, "kind": "autodl",
                "account": rec.id, "platform": platform,
                "counterpart_id": counterpart_id,
                "poster_name": "", "media_kind": "",
                "source_id": str(message_id), "path": "",
                "bytes": 0, "url": url,
                "note": (f"auto-download dispatched (autodl on): "
                         f"{url[:120]}" if landed else
                         "autodl on, but the download did not "
                         "land — no downloader wired or it "
                         f"refused: {url[:120]}")})
        return dispatched
    def _next_gaps_parity(self, platform: str, rec: AccountRecord,
                          *, chat_key: str, message_id: str,
                          counterpart_id: str = "",
                          ts: float = 0.0) -> None:
        """Autoreact + pmblocker on one incoming DM.

        Both default OFF, both ACTIONS on the owner's account
        (standing stop suppresses completely), DM only (group
        keys refused here, not just in prose).  Autoreact fires
        exactly once per (account, chat, message); pmblocker
        once per (account, sender) and never at the account
        itself.  Landed/refused/no-verb journaled either way."""
        autoreact = bool(rec.toggle("autoreact"))
        pmblocker = bool(rec.toggle("pmblocker"))
        if not (autoreact or pmblocker):
            return
        _cid = str(chat_key).partition(":")[2] or str(chat_key)
        if _cid.endswith("@g.us") or _cid.startswith("-"):
            return
        if self.registry.owner_stopped(platform):
            return
        ts = float(ts or self._clock())
        if autoreact:
            key = (rec.id, str(chat_key), str(message_id))
            if key not in self._autoreact_done:
                self._autoreact_done[key] = None
                while len(self._autoreact_done) > \
                        self.AUTOREAD_DEDUPE_CAP:
                    self._autoreact_done.pop(
                        next(iter(self._autoreact_done)))
                landed = False
                if self.message_reactor is not None:
                    try:
                        landed = bool(self.message_reactor(
                            rec, str(chat_key), str(message_id),
                            "❤️"))
                    except Exception:  # noqa: BLE001
                        landed = False
                _append_jsonl(self.vault.journal_path, {
                    "ts": ts, "kind": "autoreact",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": counterpart_id,
                    "poster_name": "", "media_kind": "",
                    "source_id": str(message_id), "path": "",
                    "bytes": 0,
                    "note": ("reacted ❤️ (autoreact on)"
                             if landed else
                             "autoreact on, but the reaction "
                             "did not land — no react verb "
                             "wired or it refused")})
        if pmblocker:
            sender = str(counterpart_id or "").strip()
            own = {str(rec.identity or ""), str(rec.id or "")}
            if sender and sender not in own:
                key = (rec.id, sender)
                if key not in self._pmblocked_done:
                    self._pmblocked_done.add(key)
                    landed = False
                    if self.pm_blocker is not None:
                        try:
                            landed = bool(self.pm_blocker(
                                rec, sender))
                        except Exception:  # noqa: BLE001
                            landed = False
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "pmblocker",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": sender,
                        "poster_name": "", "media_kind": "",
                        "source_id": str(message_id), "path": "",
                        "bytes": 0,
                        "note": ("blocked DM sender "
                                 "(pmblocker on)" if landed else
                                 "pmblocker on, but the block "
                                 "did not land — no block verb "
                                 "wired or it refused")})

    def cycle_autobio(self, ts: float = 0.0) -> dict[str, str]:
        """Autobio beat: refresh each autobio-ON account's
        About/bio clock line, only when the minute text
        changed.  Owner stop suppresses; landed/refused
        journaled; returns {account_id: line-or-reason}."""
        ts = float(ts or self._clock())
        line = "🕐 " + time.strftime(
            "%H:%M · %a %d %b", time.localtime(ts)) + " · Devon"
        out: dict[str, str] = {}
        for rec in self.registry.all():
            if not rec.toggle("autobio"):
                continue
            if self.registry.owner_stopped(rec.platform):
                out[rec.id] = "held — owner stop"
                continue
            if self._autobio_last.get(rec.id) == line:
                out[rec.id] = line
                continue
            landed = False
            if self.bio_setter is not None:
                try:
                    landed = bool(self.bio_setter(rec, line))
                except Exception:  # noqa: BLE001
                    landed = False
            if landed:
                self._autobio_last[rec.id] = line
            _append_jsonl(self.vault.journal_path, {
                "ts": ts, "kind": "autobio", "account": rec.id,
                "platform": rec.platform, "counterpart_id": "",
                "poster_name": "", "media_kind": "",
                "source_id": "", "path": "", "bytes": 0,
                "note": (f"bio clock set: {line}" if landed else
                         "autobio on, but the bio did not "
                         "land — no about verb wired or it "
                         "refused")})
            out[rec.id] = line if landed else "not landed"
        return out

    def observe_delete(self, platform: str, *, chat_key: str,
                       counterpart_id: str = "",
                       deleted_ids: list[str] | tuple[str, ...] = (),
                       account_id: str = "",
                       ts: float = 0.0) -> list[dict[str, Any]]:
        """Counterpart deleted message(s) in a DM.  Each original we
        hold is written to the recovery journal; each id we never
        cached is journaled as unrecovered — the owner sees both,
        the counterpart sees nothing."""
        rec = self.resolve_event_account(platform, account_id)
        out: list[dict[str, Any]] = []
        if not rec.toggle("antidelete"):
            return out
        ts = float(ts or self._clock())
        for mid in deleted_ids:
            cached = self.vault.get_message(rec.id, chat_key, str(mid))
            entry = {
                "ts": ts, "kind": "delete", "account": rec.id,
                "platform": platform, "chat_key": chat_key,
                "counterpart_id": counterpart_id
                or (str(cached.get("sender_id") or "") if cached
                    else ""),
                "message_id": str(mid),
                "recovered": cached is not None,
                "original_text": (str(cached.get("text") or "")
                                  if cached else ""),
                "original_media": (list(cached.get("media") or [])
                                   if cached else []),
                "original_ts": (float(cached.get("ts") or 0)
                                if cached else 0.0),
            }
            out.append(self.vault.add_recovery(entry))
            if cached is not None:
                self.vault.drop_message(rec.id, chat_key, str(mid))
        return out

    def observe_edit(self, platform: str, *, chat_key: str,
                     counterpart_id: str = "", message_id: str = "",
                     new_text: str = "", sender_id: str = "",
                     sender_name: str = "",
                     account_id: str = "",
                     ts: float = 0.0) -> dict[str, Any] | None:
        """Counterpart edited a DM message.  When the cached
        original differs, the pair (original, new) is journaled and
        the cache moves to the new text — a second edit compares
        against the newest, never a ghost.  Gated on antidelete OR
        antiedit: edit recovery historically rode the antidelete
        toggle, and antiedit (wave F) is its own switch over the
        same organ — either one on keeps it alive, both off is
        silence, exactly like the cache gate in observe_message."""
        rec = self.resolve_event_account(platform, account_id)
        if not (rec.toggle("antidelete") or rec.toggle("antiedit")) \
                or not message_id:
            return None
        ts = float(ts or self._clock())
        cached = self.vault.get_message(rec.id, chat_key,
                                        str(message_id))
        if cached is None:
            # Nothing to recover against; cache the edit as the
            # earliest known state so a later delete still lands.
            self.vault.note_message(rec.id, chat_key, {
                "message_id": message_id, "sender_id": sender_id,
                "sender_name": sender_name, "text": new_text,
                "media": [], "incoming": True, "ts": ts})
            return None
        original = str(cached.get("text") or "")
        if original == new_text:
            return None
        entry = {
            "ts": ts, "kind": "edit", "account": rec.id,
            "platform": platform, "chat_key": chat_key,
            "counterpart_id": counterpart_id
            or str(cached.get("sender_id") or ""),
            "message_id": str(message_id), "recovered": True,
            "original_text": original, "new_text": new_text,
            "original_ts": float(cached.get("ts") or 0),
        }
        self.vault.add_recovery(entry)
        cached["text"] = new_text
        cached["ts"] = ts
        self.vault.note_message(rec.id, chat_key, cached)
        return entry

    # ── statuses / stories ──────────────────────────────────────────
    def observe_status_post(self, platform: str, *, poster_id: str,
                            poster_name: str = "", text: str = "",
                            media: list[dict[str, Any]] | None = None,
                            source_id: str = "",
                            media_missing: bool = False,
                            view_once: bool = False,
                            account_id: str = "",
                            poster_alt_id: str = "",
                            ts: float = 0.0,
                            sweep: bool = False
                            ) -> list[dict[str, Any]]:
        """One status post the account can see (WhatsApp
        status@broadcast feed).  Saved when the account's
        status-saving toggle is on; the same post never saves
        twice.  Marked viewed as the owner when the status-viewing
        toggle is on — independently of saving, at most once per
        post per process; every observed post also leaves one
        ``status_view_trace`` row (the resolved record, the
        toggle read from it, the exact values handed to the
        viewer seam, the bridge's raw verdict), and a view the
        platform downgraded to read-self journals
        ``status_view_ineffective`` instead of counting as
        viewed.  Reacted to as the owner when the
        status-react toggle is on (wave F): one reaction per
        post, at most once per post per process, journaled —
        the face drawn from the account's rotation pool (her
        custom set ∪ his additions ∪ the built-in pool), or the
        pinned emoji when rotation is off — and never while an
        owner stop order
        stands for the platform, because a reaction is an ACTION
        on his account, not an observation.  ``media_missing`` is
        the adapter saying the post carried media its download
        failed on: when saving is on, the miss is journaled
        (``status_missed``, once per post) instead of the post
        vanishing from the record entirely.  ``view_once`` is the
        adapter saying the post is a view-once status: it saves
        with kind ``"view_once"`` (so /viewonce finds it) and
        the arrival ledger carries the flag — the view/react
        verbs below are untouched, a view-once status is
        viewed/reacted exactly like any other.

        Coverage (2026-11-08 truth fix): the FIRST thing an
        observed post does is enter the arrival ledger
        (``status_arrival``, once per post, durable across
        processes) — before any toggle is read — so the funnel
        reconciles from the record: arrivals → attempts →
        landed/failed.  ``cycle_statuses`` replays ledger
        entries still owed a view/react attempt inside their
        24h life with ``sweep=True``; those passes write their
        trace with stage "sweep".  Viewing and reacting are
        ONE act in this pass: when both toggles are on, the
        post is viewed and then reacted to right here, each
        keeping its own journal rows and its own honest
        verdict — a failed view never blocks the reaction
        and a failed reaction never unlands the view."""
        rec = self.resolve_event_account(platform, account_id)
        out: list[dict[str, Any]] = []
        ts = float(ts or self._clock())
        if source_id:
            akey = (rec.id, str(source_id))
            if akey not in self._status_arrivals:
                arrival = {
                    "ts": float(self._clock()),
                    "kind": "status_arrival",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": poster_id,
                    "poster_name": poster_name,
                    # The poster's other addressing form (LID <->
                    # phone), gapfix166: the ledger carries it so
                    # the sweep replay can address the receipt/
                    # reaction with the form WhatsApp keyed the
                    # status under, exactly like the live pass.
                    "poster_alt_id": str(poster_alt_id or ""),
                    "media_kind": "",
                    "source_id": str(source_id),
                    "path": "", "bytes": 0,
                    "post_ts": ts,
                    "text": str(text or ""),
                    # Kinds only — NEVER the download-cache
                    # paths (media-cache discipline, 2026-11-08):
                    # a vault record must not point into the
                    # volatile cache.  A save owed by this post
                    # happens in the live pass below, from the
                    # event's own media, copied into the vault
                    # by save_media; the ledger's job is the
                    # funnel count and the view/react replay,
                    # neither of which needs the bytes' address.
                    "media": [{"kind": str(m.get("kind") or "")}
                              for m in (media or [])
                              if m.get("path")],
                    "media_missing": bool(media_missing),
                    "view_once": bool(view_once),
                    "note": "status post observed — the funnel's "
                            "arrival record"}
                _append_jsonl(self.vault.journal_path, arrival)
                self._status_arrivals[akey] = arrival
        # The exact item handed to the viewer seam for this post
        # (kept so the trace below can journal what the chain
        # carried, including the seam's verdict annotation).
        view_item: dict[str, Any] | None = None
        if source_id and rec.toggle("status_viewing") \
                and self.status_viewer is not None:
            vkey = (rec.id, str(source_id))
            if vkey not in self._viewed_status:
                view_item = {
                    "poster_id": poster_id,
                    "poster_name": poster_name,
                    # The poster's other form rides the item
                    # (gapfix166): the seam hands it to the
                    # bridge, which prefers it as the receipt's
                    # participant when present.
                    "poster_alt_id": str(poster_alt_id or ""),
                    "source_id": str(source_id), "ts": ts}
                self._status_attempted.add(vkey)
                try:
                    viewed = bool(self.status_viewer(rec, view_item))
                except Exception:  # noqa: BLE001 - the wired seam
                    viewed = False     # records its own failures
                if viewed:
                    self._viewed_status.add(vkey)
                elif str(view_item.get("receipt_mode") or "") \
                        == "read-self":
                    # The verb LANDED but WhatsApp downgraded
                    # the receipt to read-self — the account's
                    # read receipts are OFF, so the poster is
                    # never notified (status mining, 2026-11-07).
                    # Not a landed view (the post stays unviewed
                    # for dedupe; a redelivery retries) and not
                    # a bridge refusal either: journal the fact,
                    # once per post per process, so a SETTING can
                    # never again read as either "broken" or
                    # "live".  (The mode gates the branch: a
                    # retried read-self must never fall through
                    # to the refusal journal below.)
                    if vkey not in self._view_ineffective_status:
                        self._view_ineffective_status.add(vkey)
                        _append_jsonl(self.vault.journal_path, {
                            "ts": ts,
                            "kind": "status_view_ineffective",
                            "account": rec.id, "platform": platform,
                            "counterpart_id": poster_id,
                            "poster_name": poster_name,
                            "media_kind": "",
                            "source_id": str(source_id),
                            "path": "", "bytes": 0,
                            "note": "status view fired but cannot "
                                    "register — WhatsApp read "
                                    "receipts are OFF on this "
                                    "account, so the receipt went "
                                    "out as read-self and the "
                                    "poster is not notified"})
                elif vkey not in self._view_failed_status:
                    # A refused view is a FACT about the surface,
                    # not a miss: journal it (once per post per
                    # process) so "off" and "broken" can never
                    # read the same again.  The post itself stays
                    # unviewed and a redelivery retries the verb.
                    self._view_failed_status.add(vkey)
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "status_view_failed",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": poster_id,
                        "poster_name": poster_name,
                        "media_kind": "", "source_id": str(source_id),
                        "path": "", "bytes": 0,
                        "note": "status_view verb did not land — "
                                "the bridge refused it or is "
                                "unreachable; the post stays "
                                "unviewed"})
        if source_id:
            # The live trace (status fix, 2026-11-07): one row
            # per observed post per process, on EVERY outcome —
            # success included — carrying the resolved record,
            # the status_viewing value read from THAT record,
            # the exact poster/source/ts the seam was handed and
            # the bridge's raw verdict once known.  The chain
            # has been read three times and found canonically
            # shaped while dying live; this row is the evidence
            # that names the break point on the real account
            # instead of a fourth reading.  A SWEEP pass
            # (2026-11-08) always writes its row — its attempt
            # is a distinct funnel event the once-per-process
            # guard would otherwise hide — with stage "sweep"
            # against the live pass's "live".
            tkey = (rec.id, str(source_id))
            if sweep or tkey not in self._view_traced_status:
                self._view_traced_status.add(tkey)
                _append_jsonl(self.vault.journal_path, {
                    "ts": ts, "kind": "status_view_trace",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": poster_id,
                    "poster_name": poster_name,
                    "media_kind": "", "source_id": str(source_id),
                    "path": "", "bytes": 0,
                    "stage": "sweep" if sweep else "live",
                    "status_viewing_toggle": bool(
                        rec.toggle("status_viewing")),
                    "seam_poster_id": poster_id,
                    # Both addressing forms, so the live trace
                    # can arbitrate which one WhatsApp keyed the
                    # status under (gapfix166).
                    "seam_poster_alt_id": str(poster_alt_id or ""),
                    "seam_source_id": str(source_id),
                    "seam_ts": ts,
                    "view_attempted": view_item is not None,
                    "bridge_verdict": (
                        view_item.get("bridge_verdict")
                        if view_item is not None else None),
                    "note": "status view trace — the exact "
                            "values the view chain carried for "
                            "this post"})
        if source_id and rec.toggle("status_react") \
                and self.status_reactor is not None \
                and not self.registry.owner_stopped(platform):
            rkey = (rec.id, str(source_id))
            if rkey not in self._reacted_status:
                # The rotation (expression completion): each
                # status draws the NEXT face from the pool —
                # her custom set ∪ the account's additions ∪
                # the built-in pool — never the same face twice
                # in a row; rotation off means the pinned emoji.
                # The pick is a peek: cursor + last commit onto
                # the record only when the reaction lands.
                from .pairing import status_react_pick

                custom: list[str] = []
                if self.status_react_pool is not None:
                    try:
                        custom = list(self.status_react_pool(rec)
                                      or [])
                    except Exception:  # noqa: BLE001 - pool is garnish
                        custom = []
                emoji, new_cursor = status_react_pick(rec, custom)
                self._status_react_attempted.add(rkey)
                try:
                    reacted = bool(self.status_reactor(rec, {
                        "poster_id": poster_id,
                        "poster_name": poster_name,
                        "poster_alt_id": str(poster_alt_id or ""),
                        "source_id": str(source_id),
                        "emoji": emoji, "ts": ts}))
                except Exception:  # noqa: BLE001 - the wired seam
                    reacted = False    # records its own failures
                if not reacted and rkey not in \
                        self._react_failed_status:
                    # Same law as the view: a refused reaction is
                    # journaled once per post per process instead
                    # of vanishing into "stays unreacted".
                    self._react_failed_status.add(rkey)
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "status_react_failed",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": poster_id,
                        "poster_name": poster_name,
                        "media_kind": "", "source_id": str(source_id),
                        "path": "", "bytes": 0,
                        "note": "status_react verb did not land — "
                                "the bridge refused it or is "
                                "unreachable; no reaction was "
                                "placed"})
                if reacted:
                    self._reacted_status.add(rkey)
                    if rec.status_react_rotate:
                        rec.status_react_cursor = new_cursor
                        rec.status_react_last = emoji
                        # the walk state is garnish — a failed
                        # persist never undoes a landed reaction
                        with contextlib.suppress(Exception):
                            self.registry.upsert(rec)
                    # (the journal below is the reaction's record)
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "status_react",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": poster_id,
                        "poster_name": poster_name,
                        "media_kind": "", "source_id": str(source_id),
                        "path": "", "bytes": 0,
                        "note": f"reacted {emoji}"})
        if media_missing and rec.toggle("status_saving"):
            mkey = (rec.id, str(source_id or ""))
            if not (source_id and mkey in self._missed_status):
                if source_id:
                    self._missed_status.add(mkey)
                entry = {
                    "ts": ts, "kind": "status_missed",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": poster_id,
                    "poster_name": poster_name, "media_kind": "",
                    "source_id": str(source_id or ""), "path": "",
                    "bytes": 0,
                    "note": "status media could not be downloaded "
                            "before it expired"}
                _append_jsonl(self.vault.journal_path, entry)
                out.append(entry)
        if not rec.toggle("status_saving"):
            return out
        dedupe_key = (rec.id, str(source_id or ""))
        if source_id and dedupe_key in self._seen_status:
            return out
        media = media or []
        # A view-once status saves as view-once, so /viewonce
        # finds it — the vault kind is the retrieval key.
        save_kind = "view_once" if view_once else "status"
        if media:
            for m in media:
                path = str(m.get("path") or "")
                if not path:
                    continue
                try:
                    out.append(self.vault.save_media(
                        rec.id, save_kind, path, platform=platform,
                        counterpart_id=poster_id,
                        poster_name=poster_name,
                        media_kind=str(m.get("kind") or ""),
                        source_id=source_id, ts=ts))
                except FileNotFoundError:
                    continue
        elif text:
            out.append(self.vault.save_text(
                rec.id, save_kind, text, platform=platform,
                counterpart_id=poster_id, poster_name=poster_name,
                source_id=source_id, ts=ts))
        if source_id and out:
            self._seen_status.add(dedupe_key)
        return out

    def cycle_statuses(self, platform: str = "whatsapp",
                       account_id: str = ""
                       ) -> list[dict[str, Any]]:
        """One WhatsApp status sweep: replay the arrival
        ledger for posts still owed a view/react attempt.

        The live path is one-shot — a post observed while its
        toggle was off, whose verb was refused, or that
        arrived in a reconnect batch the live pass only
        traced, never gets a second chance from observation
        alone (WhatsApp does not redeliver acked posts).
        This sweep is the backlog half the story/channel
        cycles already have: every ledger entry inside its
        24h life whose view (toggle on, not landed, not
        already attempted in THIS process) or reaction
        (same tests) is still owed is re-observed through
        the full consumer path with ``sweep=True`` — view
        and react together, exactly like a live arrival,
        with the trace staging the attempt "sweep".  One
        sweep attempt per post per process: a persistently
        refused verb is retried on the next process (where
        the journal re-derives what's landed), never beaten
        on every housekeeping beat.  WhatsApp only —
        Telegram stories have their own fetcher sweep
        (cycle_stories); a platform with no ledger simply
        has nothing to replay."""
        if platform != "whatsapp":
            return []
        rec = self.resolve_event_account(platform, account_id)
        viewing = bool(rec.toggle("status_viewing")) \
            and self.status_viewer is not None
        reacting = bool(rec.toggle("status_react")) \
            and self.status_reactor is not None \
            and not self.registry.owner_stopped(platform)
        if not viewing and not reacting:
            return []
        now = float(self._clock())
        owed: list[dict[str, Any]] = []
        for (acc, sid), row in self._status_arrivals.items():
            if acc != rec.id or not sid:
                continue
            if now - float(row.get("post_ts")
                           or row.get("ts") or 0.0) > 86400.0:
                continue            # the post has expired
            key = (acc, sid)
            need_view = viewing and key not in self._viewed_status \
                and key not in self._status_attempted
            need_react = reacting \
                and key not in self._reacted_status \
                and key not in self._status_react_attempted
            if need_view or need_react:
                owed.append(row)
        owed.sort(key=lambda r: float(r.get("post_ts")
                                      or r.get("ts") or 0.0))
        out: list[dict[str, Any]] = []
        for row in owed:
            out.extend(self.observe_status_post(
                platform,
                poster_id=str(row.get("counterpart_id") or ""),
                poster_name=str(row.get("poster_name") or ""),
                poster_alt_id=str(row.get("poster_alt_id") or ""),
                text=str(row.get("text") or ""),
                # Ledger rows written before the media-cache
                # discipline carry download-cache paths, and the
                # replay's save reads them while they last
                # (a vanished file is skipped by the save loop,
                # as always).  New rows carry kinds only: a
                # replayed media post without bytes saves its
                # text, never a pointer into the volatile cache.
                media=[dict(m) for m in (row.get("media") or [])
                       if m.get("path")],
                source_id=str(row.get("source_id") or ""),
                media_missing=bool(row.get("media_missing")),
                account_id=rec.id,
                ts=float(row.get("post_ts") or row.get("ts")
                         or 0.0),
                sweep=True))
        return out

    def note_status_posted(self, platform: str, *,
                           account_id: str = "", text: str = "",
                           media_kind: str = "",
                           source_id: str = "",
                           via: str = "/poststatus",
                           group_id: str = "",
                           ts: float = 0.0) -> dict[str, Any]:
        """Journal one status the OWNER posted through Devon
        (/poststatus): his own acts on his account are part of
        the personal record like everything the surface does —
        an unjournaled act would be a silent one.  ``via``
        names the command that posted it (``/gstatus`` posts a
        GROUP status — ``group_id`` then carries the group it
        went to, in the entry's counterpart slot).  Returns the
        journal entry written."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "status_posted", "account": rec.id,
            "platform": platform,
            "counterpart_id": str(group_id or ""),
            "poster_name": "", "media_kind": media_kind,
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0,
            "text": str(text or "")[:200],
            "note": f"posted as the owner via {via}"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_status_audience_set(self, platform: str, *,
                                 account_id: str = "",
                                 mode: str = "",
                                 audience: list[str] | None = None,
                                 ts: float = 0.0) -> dict[str, Any]:
        """Journal one status-audience change the OWNER made
        through Devon (/statusaud, parity #13): who his
        status goes to is part of the personal record, and
        the change was read back from the account before it
        was journaled, so the entry carries the values the
        surface confirmed — mode plus the list as JIDs.
        Returns the journal entry written."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "status_audience_set", "account": rec.id,
            "platform": platform, "counterpart_id": "",
            "poster_name": "", "media_kind": "",
            "source_id": "", "path": "", "bytes": 0,
            "text": "",
            "mode": str(mode or ""),
            "audience": [str(j) for j in (audience or [])],
            "note": "status audience set as the owner via "
                    "/statusaud"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    # ── channel posts (channel stories build, 2026-11-07) ──────

    def observe_channel_post(self, platform: str, *, channel_id: str,
                             channel_name: str = "", text: str = "",
                             media: list[dict[str, Any]] | None = None,
                             source_id: str = "",
                             media_missing: bool = False,
                             account_id: str = "",
                             ts: float = 0.0) -> list[dict[str, Any]]:
        """One post from a channel the account follows (WhatsApp
        newsletters — a WhatsApp channel's "stories" ARE its
        posts; there is no separate story object on the
        platform).  The status family's posture, mirrored
        exactly: saved when the account's status-saving toggle
        is on (the same post never saves twice, across restarts
        too — the seen set is journal-seeded), marked viewed as
        the owner when the status-viewing toggle is on (at most
        once per post per process), and a media post whose bytes
        could not be fetched is journaled
        (``channel_post_missed``, once) instead of vanishing.
        A refused view verb journals ``channel_view_failed``
        once per post per process, with the seam's own failure
        record carrying the bridge's reason — "off" and
        "broken" never read the same (truth-pass law)."""
        rec = self.resolve_event_account(platform, account_id)
        out: list[dict[str, Any]] = []
        ts = float(ts or self._clock())
        if source_id and rec.toggle("status_viewing") \
                and self.channel_viewer is not None:
            vkey = (rec.id, str(source_id))
            if vkey not in self._viewed_channel_posts:
                try:
                    viewed = bool(self.channel_viewer(rec, {
                        "poster_id": channel_id,
                        "poster_name": channel_name,
                        "source_id": str(source_id), "ts": ts}))
                except Exception:  # noqa: BLE001 - the wired seam
                    viewed = False     # records its own failures
                if viewed:
                    self._viewed_channel_posts.add(vkey)
                elif vkey not in self._view_failed_channel_posts:
                    self._view_failed_channel_posts.add(vkey)
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "channel_view_failed",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": channel_id,
                        "poster_name": channel_name,
                        "media_kind": "", "source_id": str(source_id),
                        "path": "", "bytes": 0,
                        "note": "channel_view verb did not land — "
                                "the bridge refused it or is "
                                "unreachable; the post stays "
                                "unviewed"})
        if media_missing and rec.toggle("status_saving"):
            mkey = (rec.id, str(source_id or ""))
            if not (source_id and mkey in self._missed_channel_posts):
                if source_id:
                    self._missed_channel_posts.add(mkey)
                entry = {
                    "ts": ts, "kind": "channel_post_missed",
                    "account": rec.id, "platform": platform,
                    "counterpart_id": channel_id,
                    "poster_name": channel_name, "media_kind": "",
                    "source_id": str(source_id or ""), "path": "",
                    "bytes": 0,
                    "note": "channel post media could not be "
                            "downloaded"}
                _append_jsonl(self.vault.journal_path, entry)
                out.append(entry)
        if not rec.toggle("status_saving"):
            return out
        dedupe_key = (rec.id, str(source_id or ""))
        if source_id and dedupe_key in self._seen_channel_posts:
            return out
        media = media or []
        if media:
            for m in media:
                path = str(m.get("path") or "")
                if not path:
                    continue
                try:
                    out.append(self.vault.save_media(
                        rec.id, "channel_post", path,
                        platform=platform, counterpart_id=channel_id,
                        poster_name=channel_name,
                        media_kind=str(m.get("kind") or ""),
                        source_id=source_id, ts=ts,
                        text=text))
                except FileNotFoundError:
                    continue
        elif text:
            out.append(self.vault.save_text(
                rec.id, "channel_post", text, platform=platform,
                counterpart_id=channel_id,
                poster_name=channel_name, source_id=source_id,
                ts=ts))
        if source_id and out:
            self._seen_channel_posts.add(dedupe_key)
        return out

    def cycle_channel_posts(self, platform: str = "whatsapp",
                            account_id: str = ""
                            ) -> list[dict[str, Any]]:
        """One channel sweep: ask the fetcher for the followed
        channels' recent posts and observe each (save + view
        per the account's toggles — see observe_channel_post).
        The fetcher runs only when at least one of the two
        toggles could act; no fetcher wired (the surface has no
        channel feed) → nothing happens and the caller can say
        exactly that."""
        if self.channel_fetcher is None:
            return []
        rec = self.resolve_event_account(platform, account_id)
        if not (rec.toggle("status_saving")
                or (rec.toggle("status_viewing")
                    and self.channel_viewer is not None)):
            return []
        out: list[dict[str, Any]] = []
        try:
            posts = self.channel_fetcher(rec) or []
        except Exception:  # noqa: BLE001 - the wired seam
            return []                  # records its own failures
        for post in posts:
            media: list[dict[str, Any]] = []
            path = str(post.get("path") or "")
            if path:
                media.append({"path": path,
                              "kind": str(post.get("kind") or "")})
            out.extend(self.observe_channel_post(
                platform,
                channel_id=str(post.get("poster_id") or ""),
                channel_name=str(post.get("poster_name") or ""),
                text=str(post.get("text") or ""),
                media=media,
                source_id=str(post.get("story_id") or ""),
                media_missing=bool(post.get("media_missing")),
                account_id=rec.id,
                ts=float(post.get("ts") or 0.0)))
        return out

    def observe_channel_text(self, platform: str, *, channel_id: str,
                             channel_name: str = "", text: str = "",
                             media_kind: str = "",
                             source_id: str = "",
                             account_id: str = "",
                             media_path: str = "",
                             ts: float = 0.0) -> list[dict[str, Any]]:
        """One Telegram channel post, archived as TEXT — plus its
        media file when one is handed in (channel-texts build,
        2026-11-09; images bundle, 2026-12-06).  Telegram channel
        posts reach Devon as sightings at the runtime's channel
        funnel; the 2026-11-02 posture keeps them out of memory,
        the interest models and the brain — and that stands.
        What changes is only that the post's text is no longer
        dropped on the floor: it lands in the personal vault's
        own archive kind (``tg_channel_post``), an owner-only
        store nothing in the brain ever reads, which
        /channeltexts pulls from.  The gate is the account's
        status_saving toggle — the same switch that saves
        WhatsApp channel posts, honestly one switch for both
        platforms' channel saving.  The same post never archives
        twice (the seen set is journal-seeded, across restarts).
        A media post archives its caption (or, captionless, a
        media row naming the kind).  When *media_path* names a
        file on disk — the --pull download, or the live
        sighting's in-hand file — the bytes are stored with it
        (``vault.save_media``) so the export can bundle them;
        a path that is gone by write time falls back to the
        text-only row, never a lie.  A re-pull whose download
        worked upgrades a text-only row archived when the
        download failed; the reader keeps one row per post (see
        PersonalVault.channel_texts).  Returns the entries
        written ([] when the toggle is off or the post is a
        duplicate)."""
        rec = self.resolve_event_account(platform, account_id)
        if not rec.toggle("status_saving"):
            return []
        text = str(text or "")
        media_kind = str(media_kind or "")
        if not text and not media_kind:
            return []
        media_path = str(media_path or "")
        have_media = bool(media_path) and os.path.exists(media_path)
        dedupe_key = (rec.id, str(source_id or ""))
        if source_id and dedupe_key in self._seen_tg_channel_posts:
            # A re-pull whose download worked upgrades a
            # text-only row archived when the download failed;
            # without media in hand there is nothing to upgrade,
            # and a post already archived WITH its media stays
            # archived.
            if not have_media:
                return []
            prior = [r for r in self.vault.journal(
                kind="tg_channel_post")
                if r.get("account") == rec.id
                and str(r.get("source_id") or "") == str(source_id)]
            if any(str(r.get("path") or "") for r in prior):
                return []
            # fall through: the media row lands beside the
            # text-only row and the reader keeps the one with
            # the file (see PersonalVault.channel_texts).
        if have_media:
            try:
                entry = self.vault.save_media(
                    rec.id, "tg_channel_post", media_path,
                    platform=platform, counterpart_id=channel_id,
                    poster_name=channel_name,
                    media_kind=media_kind or "media",
                    source_id=str(source_id or ""),
                    ts=float(ts or self._clock()), text=text)
            except (FileNotFoundError, OSError):
                have_media = False
        if not have_media:
            entry = self.vault.save_text(
                rec.id, "tg_channel_post", text, platform=platform,
                counterpart_id=channel_id, poster_name=channel_name,
                source_id=str(source_id or ""),
                ts=float(ts or self._clock()),
                media_kind=media_kind or "text")
        if source_id:
            self._seen_tg_channel_posts.add(dedupe_key)
        return [entry]

    def note_channel_posted(self, platform: str, *,
                            account_id: str = "", channel_id: str = "",
                            channel_name: str = "", text: str = "",
                            media_kind: str = "",
                            source_id: str = "",
                            ts: float = 0.0) -> dict[str, Any]:
        """Journal one channel post the OWNER published through
        Devon (/chanstory): his own acts on his account are
        part of the personal record like everything the surface
        does — an unjournaled act would be a silent one.  The
        FULL text is kept (channel-texts build: a /channeltexts
        pull of his own channel must be able to give back what
        he actually posted, not a 200-character receipt).
        Returns the journal entry written."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "channel_posted", "account": rec.id,
            "platform": platform, "counterpart_id": channel_id,
            "poster_name": channel_name, "media_kind": media_kind,
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0, "text": str(text or ""),
            "note": "posted as the owner via /chanstory"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_channel_texts_exported(self, platform: str, *,
                                    account_id: str = "",
                                    channel_id: str = "",
                                    channel_name: str = "",
                                    count: int = 0,
                                    fmt: str = "txt",
                                    filename: str = "",
                                    ts: float = 0.0) -> dict[str, Any]:
        """Journal one /channeltexts export: the pull is an
        owner act on his own archive and lands in the record
        like every other (/pair journal shows it)."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "channel_texts_exported", "account": rec.id,
            "platform": platform, "counterpart_id": channel_id,
            "poster_name": channel_name, "media_kind": "",
            "source_id": "", "path": "", "bytes": 0,
            "text": "",
            "note": f"exported {int(count)} channel post(s) as "
                    f"{filename or fmt}"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_conversation_texts_exported(
            self, platform: str, *,
            account_id: str = "", conversation_id: str = "",
            conversation_name: str = "", count: int = 0,
            fmt: str = "txt", filename: str = "",
            ts: float = 0.0) -> dict[str, Any]:
        """Journal one /convtexts export — the sibling of
        note_channel_texts_exported.  A conversation pull is
        an owner act on his own messages and lands in the
        record like every other export, as kind
        conversation_texts_exported (not a channel post)."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "conversation_texts_exported",
            "account": rec.id,
            "platform": platform,
            "counterpart_id": conversation_id,
            "poster_name": conversation_name, "media_kind": "",
            "source_id": "", "path": "", "bytes": 0,
            "text": "",
            "note": f"exported {int(count)} conversation "
                    f"message(s) as {filename or fmt}"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_profile_changed(self, platform: str, *,
                             account_id: str = "", field: str = "",
                             value: str = "",
                             ts: float = 0.0) -> dict[str, Any]:
        """Journal one own-identity change on a paired account
        (parity G3): the profile name, about text or photo, or
        one privacy category — the acts /myprofile and /privacy
        perform AS the owner.  The change itself is the record:
        kind ``profile_changed``, ``field`` naming what moved
        (``name`` / ``about`` / ``photo`` / ``privacy:<cat>``)
        and the text carrying the new value (a photo change
        carries its picture id, or "removed")."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "profile_changed", "account": rec.id,
            "platform": platform, "counterpart_id": rec.id,
            "poster_name": "", "media_kind": "",
            "source_id": "", "path": "", "bytes": 0,
            "text": str(value or "")[:200],
            "field": str(field or ""),
            "note": "identity change as the owner via /myprofile"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_label_changed(self, platform: str, *,
                           account_id: str = "",
                           action: str = "",
                           label_id: str = "",
                           label_name: str = "",
                           chat_key: str = "",
                           source_id: str = "",
                           ts: float = 0.0) -> dict[str, Any]:
        """Journal one label act AS the owner (parity bundle
        #17, /labels): a definition created, renamed or
        deleted, or a label applied to / lifted from a chat
        or a message.  Kind ``label_changed``; ``action``
        names which of those moved, the entry's text carries
        the label's name (what the owner reads), the target
        chat rides in ``chat_key`` and a labeled message's
        id in ``source_id`` — the act changes the owner's
        own organization of his account, so it belongs in
        the personal record like every act taken as him."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "label_changed", "account": rec.id,
            "platform": platform, "counterpart_id": rec.id,
            "poster_name": "", "media_kind": "",
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0,
            "text": str(label_name or "")[:200],
            "field": str(action or ""),
            "label_id": str(label_id or ""),
            "chat_key": str(chat_key or ""),
            "note": "label change as the owner via /labels"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_catalog_changed(self, platform: str, *,
                             account_id: str = "",
                             action: str = "",
                             product_id: str = "",
                             product_name: str = "",
                             ts: float = 0.0) -> dict[str, Any]:
        """Journal one catalog write AS the owner (parity
        bundle #17, /catalog): a product created, updated
        or deleted on the account's own WhatsApp Business
        catalog.  Kind ``catalog_changed``; ``action`` names
        the write, the entry's text carries the product's
        name (what the owner reads) and its id rides in
        ``source_id``, the journal's internal-id field —
        the id never prints in chat, the name does."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "catalog_changed", "account": rec.id,
            "platform": platform, "counterpart_id": rec.id,
            "poster_name": "", "media_kind": "",
            "source_id": str(product_id or ""), "path": "",
            "bytes": 0,
            "text": str(product_name or "")[:200],
            "field": str(action or ""),
            "note": "catalog change as the owner via /catalog"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_contact_added(self, platform: str, *,
                           account_id: str = "",
                           counterpart_id: str = "",
                           name: str = "", phone: str = "",
                           ts: float = 0.0) -> dict[str, Any]:
        """Journal one contact added AS the owner (parity G5,
        /addcontact): kind ``contact_added``, the added
        account's id in counterpart_id and the name + number
        the contact was saved under as the text — the act
        changes the owner's own address book on his account,
        so it belongs in the personal record like every act
        taken as him."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "contact_added", "account": rec.id,
            "platform": platform,
            "counterpart_id": str(counterpart_id or ""),
            "poster_name": "", "media_kind": "",
            "source_id": "", "path": "", "bytes": 0,
            "text": (f"{str(name or '')} · "
                     f"{str(phone or '')}")[:200],
            "note": "contact added as the owner via /addcontact"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_poll_posted(self, platform: str, *,
                         account_id: str = "",
                         counterpart_id: str = "",
                         source_id: str = "", question: str = "",
                         options: Any = (),
                         ts: float = 0.0) -> dict[str, Any]:
        """Journal one native poll posted AS the owner (parity
        G3, /makepoll): kind ``poll_posted``, the chat in
        counterpart_id, the poll's own message id in source_id
        (the handle /pollres reads back), the question as the
        text and the option list beside it."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "poll_posted", "account": rec.id,
            "platform": platform,
            "counterpart_id": str(counterpart_id or ""),
            "poster_name": "", "media_kind": "",
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0, "text": str(question or "")[:200],
            "options": [str(o) for o in (options or ())],
            "note": "poll posted as the owner via /makepoll"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_location_sent(self, platform: str, *,
                           account_id: str = "",
                           counterpart_id: str = "",
                           source_id: str = "",
                           latitude: float = 0.0,
                           longitude: float = 0.0,
                           name: str = "", address: str = "",
                           ts: float = 0.0) -> dict[str, Any]:
        """Journal one location pin dropped AS the owner
        (parity bundle #9, /sendloc): kind ``location_sent``,
        the chat in counterpart_id, the pin's message id in
        source_id, and the coordinates + any place name in
        the entry — a pin's whole content, nothing invented."""
        rec = self.resolve_event_account(platform, account_id)
        label = str(name or "").strip()
        text = (f"{label} — " if label else "")
        text += f"{latitude:.6f}, {longitude:.6f}"
        if address:
            text += f" · {str(address).strip()}"
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "location_sent", "account": rec.id,
            "platform": platform,
            "counterpart_id": str(counterpart_id or ""),
            "poster_name": "", "media_kind": "",
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0, "text": text[:200],
            "latitude": float(latitude),
            "longitude": float(longitude),
            "note": "location pin sent as the owner via /sendloc"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_contact_shared(self, platform: str, *,
                            account_id: str = "",
                            counterpart_id: str = "",
                            source_id: str = "",
                            name: str = "", phone: str = "",
                            ts: float = 0.0) -> dict[str, Any]:
        """Journal one contact card shared AS the owner
        (parity bundle #9, /sendcontact): kind
        ``contact_shared``, the chat in counterpart_id, the
        card's message id in source_id, and the carded name +
        number as the text — the /addcontact journal's shape,
        for the send side."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "contact_shared", "account": rec.id,
            "platform": platform,
            "counterpart_id": str(counterpart_id or ""),
            "poster_name": "", "media_kind": "",
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0,
            "text": (f"{str(name or '')} · "
                     f"{str(phone or '')}")[:200],
            "note": "contact card shared as the owner via "
                    "/sendcontact"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_vcf_exported(self, platform: str, *,
                          account_id: str = "",
                          counterpart_id: str = "",
                          group_title: str = "",
                          people: int = 0, cards: int = 0,
                          hidden: int = 0,
                          sources: Any = (),
                          ts: float = 0.0) -> dict[str, Any]:
        """Journal one /vcf group-contacts export taken on a
        personal surface: kind ``vcf_exported``, the group in
        counterpart_id, and the coverage counts (people seen,
        cards written, people left uncarded for having no
        visible number) with the roster sources named — the
        export hands out other people's numbers, so the act
        itself is part of the personal record like every act
        taken as the owner."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "vcf_exported", "account": rec.id,
            "platform": platform,
            "counterpart_id": str(counterpart_id or ""),
            "poster_name": "", "media_kind": "",
            "source_id": "", "path": "", "bytes": 0,
            "text": str(group_title or "")[:200],
            "people": int(people), "cards": int(cards),
            "hidden": int(hidden),
            "sources": [str(s) for s in (sources or ())],
            "note": "group contacts exported via /vcf"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_message_acted(self, platform: str, *,
                           kind: str,
                           account_id: str = "",
                           chat_id: str = "",
                           source_id: str = "",
                           dest_id: str = "",
                           note: str = "",
                           ts: float = 0.0) -> dict[str, Any]:
        """Journal one message-level act the OWNER took through
        Devon on a personal surface (/react, /forward — parity
        G1): his own acts on his account are part of the
        personal record like everything the surface does — an
        unjournaled act would be a silent one.  Returns the
        journal entry written."""
        rec = self.resolve_event_account(platform, account_id)
        entry = {
            "ts": float(ts or self._clock()),
            "kind": str(kind or ""), "account": rec.id,
            "platform": platform, "counterpart_id": chat_id,
            "poster_name": "", "media_kind": "",
            "source_id": str(source_id or ""), "path": "",
            "bytes": 0, "text": "",
            "note": str(note or "")[:200]}
        if dest_id:
            entry["dest_id"] = str(dest_id)
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_viewonce_reveal(self, *,
                             outcome: str,
                             account_id: str = "",
                             platform: str = "",
                             source_id: str = "",
                             poster_name: str = "",
                             form: str = "",
                             ts: float = 0.0) -> dict[str, Any]:
        """Journal one /viewonce reveal ATTEMPT (2026-11-08
        truth fix): the handler used to journal nothing, so
        the record could never distinguish "the owner asked
        and the vault missed" from "the owner never reached
        the handler at all" — the distinction the /viewonce
        silence investigation had to establish by reading
        code.  Every handler exit that answers the owner
        about a capture (found / miss / empty / file_gone /
        send_failed) leaves this row; usage errors are not
        attempts and stay unjournaled."""
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "viewonce_reveal",
            "account": str(account_id or ""),
            "platform": platform,
            "counterpart_id": "",
            "poster_name": str(poster_name or ""),
            "media_kind": "",
            "source_id": str(source_id or ""),
            "path": "", "bytes": 0,
            "outcome": str(outcome or ""),
            "form": str(form or ""),
            "note": f"/viewonce reveal attempt — {outcome}"}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_button_probe(self, *,
                          phase: str,
                          form: str = "",
                          requested: str = "",
                          account_id: str = "",
                          note: str = "",
                          ts: float = 0.0) -> dict[str, Any]:
        """Journal one step of the /pair buttons render probe
        (buttons completion, 2026-11-08): phase "sent" records
        the form the bridge reported for the probe send
        (interactive / list / text — a text form is the
        degradation the owner's "no buttons on WhatsApp"
        complaint is made of), phase "tap" records a probe
        button coming back as a command — the loop closed.
        The rows are the per-account evidence the send path's
        form choice stands on (/pair journal button_probe)."""
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "button_probe",
            "account": str(account_id or ""),
            "platform": "whatsapp",
            "counterpart_id": "",
            "poster_name": "",
            "media_kind": "",
            "source_id": "",
            "path": "", "bytes": 0,
            "phase": str(phase or ""),
            "form": str(form or ""),
            "requested": str(requested or ""),
            "note": str(note or "")[:200]}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def note_disk_low(self, *, free_bytes: int, need_bytes: int,
                      store_count: int, store_bytes: int,
                      ts: float = 0.0, level: str = "critical",
                      shortfall_bytes: int = 0) -> dict[str, Any]:
        """Journal one low-disk observation (2026-11-08 disk
        discipline): the housekeeping beat writes this when the
        install volume's free space falls under what one update
        needs, so a filling disk is a journal fact the owner can
        read (/pair journal disk_low) long before an /update
        discovers it by failing at its snapshot step.
        Account-less on purpose: the disk belongs to the install,
        not to any one paired account."""
        entry = {
            "ts": float(ts or self._clock()),
            "kind": "disk_low",
            "account": "", "platform": "",
            "counterpart_id": "", "poster_name": "",
            "media_kind": "", "source_id": "",
            "path": "", "bytes": 0,
            "free_bytes": int(free_bytes),
            "need_bytes": int(need_bytes),
            "store_count": int(store_count),
            "store_bytes": int(store_bytes),
            "level": str(level or "critical"),
            "shortfall_bytes": int(shortfall_bytes),
            "note": (f"disk low ({level or 'critical'}) — "
                     f"{int(free_bytes):,} bytes free, an "
                     f"update needs ~{int(need_bytes):,} bytes"
                     + (f", short by {int(shortfall_bytes):,} bytes"
                        if shortfall_bytes else "")
                     + f"; snapshots {int(store_count)} using "
                     f"{int(store_bytes):,} bytes. Safe cleanup: "
                     "/storage disk cleanup (dry-run list first)")}
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def cycle_media_cache(self) -> list[dict[str, Any]]:
        """One download-cache sweep (media-cache discipline,
        2026-11-08): every paired WhatsApp account's bridge
        media directory is held to the cap, oldest first, and
        each run that evicts (or fails to evict) journals ONE
        ``media_cache_evicted`` row for the account — readable
        in /pair journal like every other surface fact.

        The directory is derived exactly as the bridge launcher
        derives it (pairing.py): the sibling ``<creds>-media``
        of the account's session store.  The sweep is safe to
        run against a live bridge: downloads land as new files
        (a file mid-write is the youngest in its directory and
        the grace spares it while anything older exists), and
        nothing the vault's records point at lives here — the
        vault-copy rule (note_message / save_media) saw to
        that at capture time."""
        from ..core import diskspace

        out: list[dict[str, Any]] = []
        for rec in self.registry.all():
            if rec.platform != "whatsapp":
                continue
            creds = Path(rec.creds_dir or "")
            if not creds.name:
                continue
            media_dir = creds.parent / (creds.name + "-media")
            if not media_dir.is_dir():
                continue
            res = diskspace.evict_cache_dir(
                media_dir, cap_bytes=self.media_cache_max_bytes,
                min_age_seconds=self.media_cache_min_age_seconds,
                now=float(self._clock()))
            if not res["files_evicted"] and not res["errors"]:
                continue
            entry = {
                "ts": float(self._clock()),
                "kind": "media_cache_evicted",
                "account": rec.id, "platform": rec.platform,
                "counterpart_id": "", "poster_name": "",
                "media_kind": "", "source_id": "",
                "path": str(media_dir), "bytes": 0,
                "files_evicted": int(res["files_evicted"]),
                "bytes_freed": int(res["bytes_freed"]),
                "bytes_remaining": int(res["bytes_remaining"]),
                "cap_bytes": int(self.media_cache_max_bytes),
                "errors": int(res["errors"]),
                "note": (f"media cache eviction — "
                         f"{int(res['files_evicted'])} files, "
                         f"{int(res['bytes_freed']):,} bytes "
                         f"freed; {int(res['bytes_remaining']):,} "
                         f"bytes remain under a "
                         f"{int(self.media_cache_max_bytes):,} "
                         f"byte cap"
                         + (f"; {int(res['errors'])} file(s) "
                            f"could not be removed"
                            if res["errors"] else ""))}
            _append_jsonl(self.vault.journal_path, entry)
            out.append(entry)
        return out

    def toggle_activity(self, account_id: str
                        ) -> dict[str, float]:
        """Last-activity timestamps per personal toggle,
        read from the journal: view_once → the newest
        capture; view_once_arrival → the newest OBSERVED
        view-once arrival (a view_once_trace row), including
        arrivals that never saved — the middle state the
        2026-11-12 diagnostic needs, so /pair can tell
        "arrivals seen, none saved" from "nothing ever
        arrived"; status_saving → the newest saved status,
        story or channel post (WhatsApp sweep saves and the
        Telegram archive both answer to the same switch, so
        both are its activity evidence); status_viewing → the
        newest LANDED view (a
        trace whose bridge verdict is ok and not downgraded
        to read-self); status_react → the newest landed
        reaction.  A toggle with no activity ever is ABSENT
        from the map — the /pair verdict layer renders that
        absence in words, so "✓ live" never again prints
        naked over an organ that has produced nothing."""
        last: dict[str, float] = {}
        for row in self.vault.journal(account_id):
            kind = str(row.get("kind") or "")
            try:
                rts = float(row.get("ts") or 0)
            except (TypeError, ValueError):
                continue
            if not rts:
                continue
            name: str | None = None
            if kind == "view_once":
                name = "view_once"
            elif kind == "view_once_trace":
                name = "view_once_arrival"
            elif kind == "status_react":
                name = "status_react"
            elif kind in ("autoread", "autotyping", "autodl",
                          "autoreact", "pmblocker", "autobio",
                          "autovv") and \
                    "did not land" not in str(row.get("note")
                                              or ""):
                name = kind
            elif kind in ("status", "story", "channel_post",
                          "tg_channel_post"):
                name = "status_saving"
            elif kind == "status_view_trace" \
                    and row.get("view_attempted"):
                verdict = row.get("bridge_verdict")
                if isinstance(verdict, dict) \
                        and verdict.get("ok") \
                        and str(verdict.get("receipt_mode")
                                or "") != "read-self":
                    name = "status_viewing"
            if name and rts > last.get(name, 0.0):
                last[name] = rts
        return last

    def cycle_stories(self, platform: str = "telegram",
                      account_id: str = "") -> list[dict[str, Any]]:
        """One story sweep: ask the fetcher for the account's
        currently-visible stories, save the new ones (saving
        toggle), mark the unseen ones viewed as the owner
        (viewing toggle — ReadStories per peer at its newest
        story id), and react to the unreacted ones (react toggle
        — one SendReaction per story, parity bundle #12).  The
        toggles are independent: a story can be reacted to
        without being viewed, exactly as a status can.  Reacting
        is an ACTION on his account, so the owner's sticky stop
        suppresses it while saving/viewing (reads) continue.
        No fetcher (adapter exposes none) → nothing happens and
        the caller can say exactly that."""
        if self.story_fetcher is None:
            return []
        rec = self.resolve_event_account(platform, account_id)
        saving = rec.toggle("status_saving")
        viewing = rec.toggle("status_viewing") \
            and self.story_viewer is not None
        reacting = rec.toggle("status_react") \
            and self.story_reactor is not None \
            and not self.registry.owner_stopped(platform)
        if not saving and not viewing and not reacting:
            return []
        out: list[dict[str, Any]] = []
        stories = self.story_fetcher(rec) or []
        if saving:
            for story in stories:
                sid = str(story.get("story_id") or "")
                dedupe_key = (rec.id, sid)
                if sid and dedupe_key in self._seen_stories:
                    continue
                path = str(story.get("path") or "")
                ts = float(story.get("ts") or self._clock())
                entry = None
                if path:
                    try:
                        entry = self.vault.save_media(
                            rec.id, "story", path, platform=platform,
                            counterpart_id=str(story.get("poster_id")
                                               or ""),
                            poster_name=str(story.get("poster_name")
                                            or ""),
                            media_kind=str(story.get("kind") or ""),
                            source_id=sid, ts=ts)
                    except FileNotFoundError:
                        entry = None
                if entry is not None:
                    out.append(entry)
                    if sid:
                        self._seen_stories.add(dedupe_key)
        if viewing:
            # ReadStories marks everything up to a peer's newest
            # story id as read — one call per peer per sweep, for
            # peers with stories this process has not viewed yet.
            newest: dict[str, tuple[int, list[str]]] = {}
            for story in stories:
                sid = str(story.get("story_id") or "")
                poster = str(story.get("poster_id") or "")
                if not sid or not poster:
                    continue
                if (rec.id, sid) in self._viewed_stories:
                    continue
                try:
                    sid_int = int(sid)
                except ValueError:
                    continue
                cur = newest.get(poster)
                if cur is None or sid_int > cur[0]:
                    newest[poster] = (sid_int,
                                      (cur[1] if cur else []) + [sid])
                elif cur is not None:
                    cur[1].append(sid)
            for poster, (max_id, sids) in newest.items():
                try:
                    viewed = bool(self.story_viewer(rec, poster,
                                                    max_id))
                except Exception:  # noqa: BLE001 - the wired seam
                    viewed = False     # records its own failures
                if viewed:
                    for sid in sids:
                        self._viewed_stories.add((rec.id, sid))
                else:
                    # A refused story view journals like a refused
                    # status view (truth pass): once per peer per
                    # newest-id per process — visible, not a silent
                    # "stays unviewed" on every sweep.
                    fkey = (rec.id, poster, max_id)
                    if fkey not in self._story_view_failed:
                        self._story_view_failed.add(fkey)
                        _append_jsonl(self.vault.journal_path, {
                            "ts": float(self._clock()),
                            "kind": "story_view_failed",
                            "account": rec.id, "platform": platform,
                            "counterpart_id": poster,
                            "poster_name": "",
                            "media_kind": "",
                            "source_id": str(max_id),
                            "path": "", "bytes": 0,
                            "note": "story view verb did not land "
                                    "— the surface refused it or "
                                    "is unreachable; the stories "
                                    "stay unviewed"})
        if reacting:
            # One reaction per story (parity bundle #12): the
            # same rotation the status funnel runs — each story
            # draws the NEXT face from the pool (her custom set ∪
            # the account's additions ∪ the built-in pool), the
            # pick a peek whose cursor commits only when the
            # reaction lands.  A landed reaction journals and
            # dedupes across restarts (seeded at init); a refused
            # one journals once per story per process.
            from .pairing import status_react_pick

            custom: list[str] = []
            if self.status_react_pool is not None:
                try:
                    custom = list(self.status_react_pool(rec) or [])
                except Exception:  # noqa: BLE001 - pool is garnish
                    custom = []
            for story in stories:
                sid = str(story.get("story_id") or "")
                poster = str(story.get("poster_id") or "")
                if not sid or not poster:
                    continue
                rkey = (rec.id, sid)
                if rkey in self._reacted_stories:
                    continue
                try:
                    sid_int = int(sid)
                except ValueError:
                    continue
                emoji, new_cursor = status_react_pick(rec, custom)
                try:
                    reacted = bool(self.story_reactor(
                        rec, poster, sid_int, emoji))
                except Exception:  # noqa: BLE001 - the wired seam
                    reacted = False    # records its own failures
                ts = float(story.get("ts") or self._clock())
                if reacted:
                    self._reacted_stories.add(rkey)
                    if rec.status_react_rotate:
                        rec.status_react_cursor = new_cursor
                        rec.status_react_last = emoji
                        # the walk state is garnish — a failed
                        # persist never undoes a landed reaction
                        with contextlib.suppress(Exception):
                            self.registry.upsert(rec)
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "story_react",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": poster,
                        "poster_name": str(story.get("poster_name")
                                           or ""),
                        "media_kind": "", "source_id": sid,
                        "path": "", "bytes": 0,
                        "note": f"reacted {emoji}"})
                elif rkey not in self._react_failed_stories:
                    self._react_failed_stories.add(rkey)
                    _append_jsonl(self.vault.journal_path, {
                        "ts": ts, "kind": "story_react_failed",
                        "account": rec.id, "platform": platform,
                        "counterpart_id": poster,
                        "poster_name": str(story.get("poster_name")
                                           or ""),
                        "media_kind": "", "source_id": sid,
                        "path": "", "bytes": 0,
                        "note": "story react verb did not land — "
                                "the surface refused it or is "
                                "unreachable; no reaction was "
                                "placed"})
        return out

    # ── calls & mass tags (chat & privacy wave) ─────────────────
    def set_anticall_video(self, account_id: str, *, path: str,
                           kind: str = "video",
                           source_id: str = "") -> AccountRecord:
        """Choose one account's anticall clip (the /anticall set
        door).  The clip is stored per account — tenant state,
        never shared across accounts — and choosing one also
        arms the anticall toggle, because a clip nobody routes
        to is a dead setting.  Empty path / unknown account ->
        ValueError with the plain reason."""
        path = str(path or "").strip()
        if not path:
            raise ValueError("no video to choose — reply to a "
                             "video with /anticall set")
        rec = self.registry.get(str(account_id or ""))
        if rec is None:
            raise ValueError(f"no paired account {account_id!r}")
        rec.anticall_video = {
            "path": path, "kind": str(kind or "video"),
            "source_id": str(source_id or ""),
            "set_at": float(self._clock())}
        toggles = dict(rec.toggles or {})
        toggles["anticall"] = True
        rec.toggles = toggles
        return self.registry.upsert(rec)

    def clear_anticall_video(self, account_id: str) -> AccountRecord:
        """Forget the chosen anticall clip (the /anticall video
        off door).  The toggle itself is untouched — clearing
        the clip and switching anticall off are separate acts
        (/anticalloff does the second)."""
        rec = self.registry.get(str(account_id or ""))
        if rec is None:
            raise ValueError(f"no paired account {account_id!r}")
        rec.anticall_video = {}
        return self.registry.upsert(rec)

    def _seed_routed_calls(self) -> None:
        if self._routed_calls_seeded:
            return
        self._routed_calls_seeded = True
        try:
            for row in self.vault.journal(kind="call_offer"):
                cid = str(row.get("source_id") or "")
                if cid:
                    self._routed_calls.add(
                        (str(row.get("account") or ""), cid))
        except Exception:  # noqa: BLE001 - seeding is garnish;
            pass           # in-process dedupe still holds

    def observe_call(self, platform: str, *, from_id: str = "",
                     from_name: str = "", call_id: str = "",
                     account_id: str = "",
                     ts: float = 0.0) -> dict[str, Any] | None:
        """One incoming call offer on the account (WhatsApp — the
        only surface whose bridges forward call events).

        Routing, exactly once per (account, call_id) — a
        redelivered offer returns None and acts never twice:
        anticall off or a standing owner stop suppresses
        everything (no seam, no journal).  With a chosen
        anticall clip AND a wired streamer seam, the clip is
        offered to the bridge verb first; only a landed stream
        is journaled as streamed.  No streamer, or a refusal,
        is the honest fallback: the named route limit, a
        reject through the rejector seam, and ``deliver`` set
        so the runtime notifies the owner — never a fake
        stream claim.  Without a clip the plain reject path
        runs, notifying only when the rejection did not land.
        Returns the journal entry when routing happened."""
        rec = self.resolve_event_account(platform, account_id)
        if not rec.toggle("anticall"):
            return None
        if self.registry.owner_stopped(platform):
            return None
        call_id = str(call_id or "")
        if call_id:
            self._seed_routed_calls()
            key = (rec.id, call_id)
            if key in self._routed_calls:
                return None
            self._routed_calls.add(key)
        ts = float(ts or self._clock())
        clip = anticall_video_of(rec)
        item = {"from_id": from_id, "from_name": from_name,
                "call_id": call_id, "ts": ts, "clip": clip}
        streamed = False
        stream_note = ""
        if clip and call_id:
            if self.call_streamer is None:
                stream_note = ANTICALL_STREAM_LIMIT
            else:
                try:
                    res = self.call_streamer(rec, item)
                except Exception:  # noqa: BLE001 - seam records
                    res = False     # its own failures
                if isinstance(res, dict):
                    streamed = bool(res.get("ok"))
                    if not streamed:
                        stream_note = str(
                            res.get("error") or ANTICALL_STREAM_LIMIT)
                else:
                    streamed = bool(res)
                    if not streamed:
                        stream_note = ANTICALL_STREAM_LIMIT
        rejected = False
        if not streamed and self.call_rejector is not None \
                and call_id:
            try:
                rejected = bool(self.call_rejector(rec, item))
            except Exception:  # noqa: BLE001 - the wired seam
                rejected = False       # records its own failures
        if streamed:
            note = "streamed the chosen anticall video into the call"
            deliver = False
        elif clip:
            note = (f"anticall video chosen but not streamed — "
                    f"{stream_note}; "
                    + ("rejected instead (anticall on)" if rejected
                       else "and the rejection did not land — "
                            "no reject verb wired or it refused"))
            deliver = True
        elif rejected:
            note = "rejected (anticall on)"
            deliver = False
        else:
            note = ("anticall on, but the rejection did not land "
                    "— no reject verb wired or it refused")
            deliver = True
        entry = {
            "ts": ts, "kind": "call_offer", "account": rec.id,
            "platform": platform, "counterpart_id": from_id,
            "poster_name": from_name,
            "media_kind": clip.get("kind", "") if clip else "",
            "source_id": call_id,
            "path": clip.get("path", "") if clip else "",
            "bytes": 0, "note": note, "deliver": bool(deliver),
            "streamed": bool(streamed), "rejected": bool(rejected),
        }
        _append_jsonl(self.vault.journal_path, entry)
        return entry

    def observe_mass_tag(self, platform: str, *, chat_key: str,
                         sender_id: str = "", sender_name: str = "",
                         mention_count: int = 0,
                         account_id: str = "",
                         ts: float = 0.0) -> dict[str, Any] | None:
        """One group message that mass-tagged the owner (the
        caller counted the mention payload and confirmed his own
        mention is in it).  When the antitag toggle is on, the
        detection is journaled and — at most once per chat per
        cooldown — an entry marked ``deliver`` comes back for the
        runtime to DM him; repeats inside the cooldown only bump
        the suppressed count the next delivered flag carries.
        A standing owner stop suppresses delivery (the flag is a
        send as him-adjacent surface traffic) but the journal
        still records the detection."""
        rec = self.resolve_event_account(platform, account_id)
        if not rec.toggle("antitag"):
            return None
        ts = float(ts or self._clock())
        key = (rec.id, str(chat_key))
        last = self._mass_tag_last.get(key)
        stopped = self.registry.owner_stopped(platform)
        deliver = not stopped and (
            last is None
            or (ts - float(last)) >= MASS_TAG_FLAG_COOLDOWN)
        suppressed = int(self._mass_tag_suppressed.get(key) or 0)
        entry = {
            "ts": ts, "kind": "mass_tag", "account": rec.id,
            "platform": platform, "chat_key": str(chat_key),
            "counterpart_id": sender_id,
            "poster_name": sender_name,
            "mention_count": int(mention_count),
            "deliver": bool(deliver),
            "suppressed_before": (0 if deliver else suppressed),
            "note": ("owner mass-tagged in a group message"
                     + (" — flag suppressed by owner stop"
                        if stopped and not deliver else "")),
        }
        _append_jsonl(self.vault.journal_path, entry)
        if deliver:
            self._mass_tag_last[key] = ts
            self._mass_tag_suppressed[key] = 0
            entry["suppressed_before"] = suppressed
            return entry
        self._mass_tag_suppressed[key] = suppressed + 1
        return None

    def set_status_react_emoji(self, account_id: str,
                               emoji: str) -> AccountRecord:
        """Set one account's status-react emoji (the /statusreact
        emoji surface).  Unknown account / empty emoji → ValueError
        with the plain reason; the caller turns it into its line."""
        emoji = str(emoji or "").strip()
        if not emoji:
            raise ValueError("the emoji is empty")
        rec = self.registry.get(str(account_id or ""))
        if rec is None:
            raise ValueError(f"no paired account {account_id!r}")
        rec.status_react_emoji = emoji
        return self.registry.upsert(rec)

    def set_status_react_rotation(self, account_id: str, *,
                                  rotate: bool | None = None,
                                  add: Any = (),
                                  remove: Any = ()
                                  ) -> AccountRecord:
        """The rotation controls behind /statusreact: turn
        rotation on/off, and manage the account's own pool
        additions (her custom set and the built-in pool are
        always members — this list is only the owner's extras).
        Same contract as set_status_react_emoji: unknown
        account → ValueError with the plain reason."""
        rec = self.registry.get(str(account_id or ""))
        if rec is None:
            raise ValueError(f"no paired account {account_id!r}")
        pool = [str(e).strip() for e in (rec.status_react_pool
                                         or []) if str(e).strip()]
        for emoji in add or ():
            emoji = str(emoji or "").strip()
            if emoji and emoji not in pool:
                pool.append(emoji)
        for emoji in remove or ():
            emoji = str(emoji or "").strip()
            pool = [e for e in pool if e != emoji]
        rec.status_react_pool = pool
        if rotate is not None:
            rec.status_react_rotate = bool(rotate)
        return self.registry.upsert(rec)

    # ── presence (always online) ────────────────────────────────
    def presence_state(self, account_id: str) -> str:
        """The presence truth for one account as of the last
        cycle ("" when no cycle has considered it)."""
        row = self._presence.get(account_id) or {}
        return str(row.get("state") or "")

    def _journal_presence(self, rec: AccountRecord, online: bool,
                          reason: str) -> None:
        _append_jsonl(self.vault.journal_path, {
            "ts": self._clock(), "kind": "presence",
            "account": rec.id, "platform": rec.platform,
            "counterpart_id": "", "poster_name": "",
            "media_kind": "", "source_id": "", "path": "",
            "bytes": 0,
            "note": ("online asserted" if online
                     else f"online released — {reason}")})

    def cycle_presence(self) -> dict[str, str]:
        """One presence beat: for every registered account, hold
        its presence online iff the owner asked for exactly that
        (always_online on, account linked, NO owner stop order
        standing for the platform, and the wired verb lands).
        Asserting is a keepalive — the verb is re-sent every beat
        while wanted — but journal episodes record TRANSITIONS
        only, once each.  A stopped or down surface asserts
        nothing and resurrects nothing.  Returns account_id →
        plain state text (also kept for presence_state())."""
        states: dict[str, str] = {}
        for rec in self.registry.all():
            cur = self._presence.get(rec.id) or {
                "asserted": False, "state": "off"}
            asserted = bool(cur.get("asserted"))
            toggle_on = rec.toggle("always_online")
            stopped = self.registry.owner_stopped(rec.platform)
            linked = rec.status == "linked"
            if not toggle_on:
                reason, want = "toggle off", False
            elif stopped:
                reason, want = "stopped by the owner", False
            elif not linked:
                reason, want = f"account {rec.status}", False
            else:
                reason, want = "", True
            if self.presence_setter is None:
                state = ("on — but no presence verb is wired for "
                         "this surface" if toggle_on else "off")
                self._presence[rec.id] = {
                    "asserted": False, "state": state}
                states[rec.id] = state
                continue
            if want:
                try:
                    landed = bool(self.presence_setter(
                        rec.platform, rec, True))
                except Exception:  # noqa: BLE001 - the wired seam
                    landed = False     # records its own failures
                if landed:
                    if not asserted:
                        self._journal_presence(rec, True, "")
                    self._presence[rec.id] = {
                        "asserted": True, "state": "online"}
                    states[rec.id] = "online"
                else:
                    self._presence[rec.id] = {
                        "asserted": False,
                        "state": "wanted, but the surface is not "
                                 "live to assert it"}
                    states[rec.id] = self._presence[rec.id]["state"]
                continue
            if asserted:
                try:
                    self.presence_setter(rec.platform, rec, False)
                except Exception:  # noqa: BLE001 - releasing is
                    pass               # best-effort by contract
                self._journal_presence(rec, False, reason)
            self._presence[rec.id] = {
                "asserted": False, "state": f"off — {reason}"}
            states[rec.id] = self._presence[rec.id]["state"]
        return states

    # ── toggles ─────────────────────────────────────────────────────
    def set_toggle(self, account_id: str, name: str,
                   on: bool) -> AccountRecord:
        if name not in PERSONAL_TOGGLES:
            raise ValueError(
                f"unknown personal toggle {name!r} — known: "
                f"{', '.join(PERSONAL_TOGGLES)}")
        return self.registry.set_toggles(account_id, **{name: on})
