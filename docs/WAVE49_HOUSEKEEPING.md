# Wave 49 — Housekeeping off the message path (602 s stall root fix)

## The live failure

2026-12-24, owner's RDP (`C:\devon`, Python 3.11): a group actor
stalled **602 s**; the group watchdog threshold is 600 s, so the
actor was rescued only after ten minutes of silence for that group.

Root cause chain:

1. `PartnerRuntime._process_inner` called `_housekeeping_beat()`
   **synchronously on the actor thread** for every inbound message
   (60 s throttle inside the beat).
2. The beat's disk-watch leg called `core.diskspace.disk_report`,
   which walked the home tree **four-plus times, unbounded**:
   blob store, snapshot store, every top-level area
   (`home_areas`), and the WhatsApp media caches — each a full
   `os.walk`. The media-cache eviction leg added another walk.
3. On a huge RDP home tree that is minutes of `stat` calls on the
   message path. Throttling only decided *which* message paid.

Quarantining the symbol/feed or raising the watchdog would have
hidden it. The fix removes the work from the actor, bounds every
walk, and gives housekeeping its own recovery lease far below the
actor threshold.

## The fix

### 1. Beat = throttle-check + spawn on message paths

`_housekeeping_beat(background=True)` (both message call sites:
`_process_inner` and `_personal_surface_turn`) only:

- checks the runtime-stop flag and the shared 60 s throttle stamp
  (`svc["last_cycle"]`, read only if the service bundle already
  exists — building it is no longer message-path work either);
- single-flight spawns the labelled daemon thread
  `housekeeping-beat-<generation>` and returns.

Measured contract (pinned in `tests/test_wave49_housekeeping.py`):
returns in **<50 ms with a 2 s disk leg**.

The synchronous form (`_housekeeping_beat()`) remains for direct
callers (doctor, `/pair` flows, tests): it joins an in-flight
background beat instead of double-running, then runs inline if
still due. `_housekeeping_join(timeout)` and
`_housekeeping_status()` (generation, per-leg seconds, skipped
legs, lease recoveries) are the observability surface.

### 2. Single-flight, lease, generation — watchdog recovery

- One beat at a time. A due beat arriving mid-beat coalesces:
  it re-runs once after the current beat if still due.
- **Lease** (`NM_HOUSEKEEPING_LEASE_S`, default 180 s): a beat
  wedged inside a leg past its lease does not block housekeeping
  forever. The next due beat starts a **new generation**, records
  a `housekeeping_lease` failure naming the wedged leg, and the
  zombie abandons its remaining legs when its leg finally returns
  (generation check between legs; a late zombie finish never
  clears the replacement's slot).
- **Total budget** (`NM_HOUSEKEEPING_BUDGET_S`, default 150 s):
  deadline-checked between legs; legs past the budget are skipped
  *this* beat, labelled in `_housekeeping_status()["skipped_legs"]`
  and the failure ledger, retried next window.
- Owner/runtime stop (`_stopped`) spawns nothing and abandons
  remaining legs; per-platform owner stops keep being honoured
  inside the presence/reconcile legs, in the historical leg order
  (presence before reconciles, so a stop releases presence first).

The group-actor watchdog (600 s, `NM_GROUP_STALL_S`) and pump
watchdog are **unchanged** — actor rescue semantics stay. What
changed is that housekeeping can no longer be the thing that
trips them: it runs on its own thread with a 180 s lease, so the
housekeeping-class stall is detected and recovered at 180 s in
the background instead of silencing a group for 600 s. No separate
lower actor threshold was added: with the beat off the actor, a
lower threshold would only false-rescue legitimate long turns
(tool loop alone may run 300 s).

### 3. Disk measurement: one bounded pass, cached, labelled

`core/diskspace.py`:

- `disk_report` now does **one iterative `os.scandir` pass** over
  home computing top areas + snapshot-store count/bytes + media
  cache dirs/bytes together; a blob store under home is
  subtotalled in the same pass. No repeat walks. (Blob outside
  home: one additional bounded walk sharing the same budget.)
- Every walk is **bounded**: `max_entries` (default 250 000,
  `NM_DISK_WALK_MAX_ENTRIES`) and `time_budget_s` (default 30 s,
  `NM_DISK_WALK_TIME_BUDGET_S`), checked cooperatively in batches.
  `<= 0` means explicitly unbounded — doctor-grade full measure
  on request, never by default.
- Budget exhaustion ⇒ `partial: True`, `partial_reason`,
  `entries_scanned`, per-area `partial` flags; sizes are honest
  lower bounds. `low` is certain when true; partial-and-not-low
  is flagged `low_uncertain` instead of posing as exact.
- Walk-derived numbers are **cached** (`cache_ttl_s`, default
  120 s, 0 disables, `cached: True` labelled). `free_bytes` and
  db/WAL sizes are always fresh — a cached report cannot hide a
  disk that filled since.
- `snapshot_bytes_estimate` / `update_need_bytes` /
  `snapshot_store_stats` / `home_areas` / `media_cache_stats`
  take the same budget kwargs; `evict_cache_dir`'s listing walk
  is bounded and labelled (`partial`, `entries_scanned`): a
  partial listing evicts oldest-seen when the seen total alone
  exceeds the cap (progress every beat) and never evicts on a
  partial listing that merely *looks* under cap.

### 4. Disk watch is cheap

`_disk_watch` (background beat leg) no longer runs the full
report. It is `free_bytes` (one syscall, fresh) against a cached
need estimate (db/WAL stats + bounded blob walk, refreshed at
most every `NM_DISK_WATCH_NEED_TTL_S`, default 900 s, on the
background thread). Snapshot-store footprint is measured
(bounded) only on the once-a-day journal path. The full area
accounting belongs to doctor/preflight, which call
`disk_report` directly. Journal semantics unchanged: one
`disk_low` row per crossing per day, recovery clears the stamp.

## Sibling audit — every beat on the message path

`_process_inner` intake beats, audited for unbounded work:

| Beat | Work | Verdict |
|---|---|---|
| Chat-title index (`note_chat_title`) | 1 indexed read; write only on title change | **Keep inline** — bounded per message |
| Play/download harvest (`_harvest_play_downloads`) | Job-registry scan + a gateway send per dead job in this chat | **Moved**: background single-flight per chat, coalesced (`_spawn_background_beat`); exactly-once preserved by `collect_ready` marking |
| Startup card (`_deliver_pending_startup_card`) | Owner chats only; cheap pending check; ≤ pending readiness cards, once ever | **Keep inline** — bounded, self-terminating |
| Housekeeping beat | Supervision, presence, WA/TG sync, stories/channels/status, disk, media cache | **Moved**: background single-flight + lease (this wave) |
| Personal-surface turn | Observes/consumes *this* message (status, delete, view-once) | **Keep inline** — consume/ordering semantics; its housekeeping sub-beat is now background |
| Webshot page-watch (`_drive_webshot_watches`) | Network fetch + render per due watch, serially | **Moved**: background single-flight, 120 s throttle pre-check in spawner |
| Security-audit drive (`_drive_security_audits`) | A full audit job (minutes of network work) | **Moved**: background single-flight, 15 s throttle pre-check, 1800 s lease |
| Channel note/drive (`_channel_note_and_drive`) | Adapter analytics sampling + posting due queue entries | **Moved**: background single-flight per channel, coalesced; silence posture unchanged |
| Group surface turn | Moderation/ledger for *this* message | **Keep inline** — it is the message's own handling |
| Secret intake / wise-boot / triage / ack / autonomy note | Per-message claim, scoring, reaction, idle-clock feed | **Keep inline** — bounded per message, ordering-relevant |

`_spawn_background_beat(name, fn, throttle_s=, lease_s=)` is the
shared mechanism: labelled daemon thread
(`background-beat-<name>`), throttle pre-check so a message never
spawns a thread just to hit the drive's own throttle,
single-flight with lease recovery, and pending-coalesce (a drive
arriving mid-drive runs once after, with the latest callable —
harvest/channel work is deferred, never dropped). Direct callers
of the drives keep the synchronous behaviour.

Ordering note: harvest notices and channel drives may now land
just after the current message's reply instead of just before it.
Both are notifications/control-plane, not replies; exactly-once
and per-chat/per-channel serialisation are preserved.

## Windows / RDP notes

- `os.scandir` + iterative stack: no recursion limit, no
  `os.walk` re-stat of every path component; dir symlinks/junctions
  are neither descended nor counted (previous `os.walk`
  semantics), file symlinks count at target size.
- Paths are handled as `Path`/str throughout; nothing assumes
  POSIX separators (media-cache layout matching is on path
  *parts*).
- Daemon threads: a wedged leg can never hold process exit.

## Env knobs

| Knob | Default | Meaning |
|---|---|---|
| `NM_HOUSEKEEPING_LEASE_S` | 180 | Beat lease before generation recovery |
| `NM_HOUSEKEEPING_BUDGET_S` | 150 | Total beat budget; later legs defer |
| `NM_DISK_WATCH_NEED_TTL_S` | 900 | Disk-watch need-estimate cache TTL |
| `NM_DISK_WALK_MAX_ENTRIES` | 250000 | Default walk entry cap |
| `NM_DISK_WALK_TIME_BUDGET_S` | 30 | Default walk time budget |

## Tests

`tests/test_wave49_housekeeping.py`: background beat <50 ms with
a slow disk leg (labelled thread, legs complete), sync direct
beat preserved, single-flight, lease recovery with zombie
abandonment, owner stop, single-pass exact report, bounded-walk
partial labelling, cache TTL + fresh free, disk watch never runs
the full report + need-cache, bounded eviction, background-beat
helper single-flight/throttle.

Known integration follow-up: tests that drive the beat *through
a message* and assert leg effects synchronously (e.g.
`test_pairing_walive2.py` bot-message beat counts and channel
notes) now race the background thread by design — they should
join via `_housekeeping_join()` / poll, the same way
`test_presencefix_live_gate.py` already `wait_for`s. Direct
`_housekeeping_beat()` callers (pairing presence, stopfix,
truthfix status sweep) are unaffected.
