# Wave-23 suite queue (builder B)

Scope: the wave-22 remaining queue minus the social/chat parity
cluster (48+3, another builder): media capability specs (7),
economy/games raid_drops (2), storage sidecar registry (1),
deployment endpoints (2), singles (8) — 20 failures. Base
`438bb63f`. No commit/push by this builder; parity.py, the runtime
parity funnel, tech_radar/, and capability_ladder/ untouched.

Reproduction first, isolated env, shared tree: the scoped files
gave **17 failed, 153 passed** (play_progress passed locally; the
extra failure was rhythm exactly-once under the same run — it
passes in the final combined run below).

## Per-cluster cause + fix

### Media capability specs (7)

- **Cause:** the registry had ONE capability per tool, so
  read-shaped actions of write tools (`sonic_bible check`,
  `genre_lora spec`) demanded `fs.write`, pure-compute
  `music_critique` declared `fs.write`, and `video_explore
  trends` (local store) demanded `net.out`.
- **Fix (product):** per-action capability narrowing in
  `nomorals/tools/registry.py` — `register(action_capabilities=
  {...})`, `ToolSpec.capability_for(kwargs)`; every gate in
  `_call_inner` (confirm, policy, grant, audit), `explain_call`,
  `least_privilege(action=)`, routine grants/peeks judge the
  call's effective capability. Declared `capability` stays the
  maximum (catalog visibility, unknown actions). Narrowed:
  sonic_bible check/album/show→`fs.read`, save→`fs.write`;
  genre_lora spec/licence-check/kaggle→`fs.read`,
  train→`fs.write`; music_critique→`fs.read`+read_only (pure);
  video_explore run/sweep→`net.out`,
  status/observations/candidates/beats/niches→`fs.read`,
  trends/adopt/dismiss→`fs.write`. Tests grant exactly the
  per-action capability and pin denials (read grant cannot save;
  net.out cannot run trends).
- **Run-chain honesty (1):** the DSP beat producer bypassed
  fidelity routing in `run_chain`, shipping a below-rung bed
  under master/high requests with no route reason. It is now a
  routed candidate (`beat-producer`, quality 0.45 — clears
  standard 0.3, fails high/master; `dsp_probe` seam, default
  present). No candidate at the rung → bed skipped with the
  route reason, `ok=False`. New pins: DSP routes at standard,
  never master; master run_chain never ships the DSP bed.

### Economy/games raid_drops (2)

- `GameEconomy.store` gone: `_price` (and the gem-buy db read)
  did `getattr(self.store, "db", None)` — a store-less economy
  (catalog rendering) crashed instead of charging list price /
  refusing gems honestly. Both now
  `getattr(getattr(self, "store", None), "db", None)`.
- Unhashable dict loot: stale pin. The A2 declarative forge makes
  the MVP's drop a forged `LootItem`, non-MVP drops raid-exclusive
  slugs (documented in pvp.py/gear.py/engine grant path). Repinned
  stronger: both kinds occur over 400 rolls, raid slugs only from
  non-MVP and ⊆ `RAID_EXCLUSIVE_GEAR`, forged pieces only for the
  MVP with `loot:` slug, non-raid base, real rarity.

### Storage sidecar registry (1)

14 modules classified in `nomorals/storage/sidecars.py`, verdict
read off each connect site: **residue** (durable file, port
queued) — group-inbox, phone-presence, companion-sync,
member-registry, mesh-shard, notification-ledger, route-dedupe,
vision-store; **ephemeral** (:memory:/tempdir proof scratch) —
autonomy/backup/goals/scheduler department proofs,
core-namespaces; **reader** — scheduler-migration (mode=ro
census; journal/ledger/lock ride the caller's central Database).
Stale "queue EMPTY" comment corrected.

### Deployment endpoints (2)

- Weather 404: `geocode()` collapsed transport failure into
  None ("no such place"), so the endpoint 404'd Lagos offline.
  Now raises `GeocodeUnavailable`; None only on an answered
  no-match. Endpoint: unreachable→502 `weather_failed`,
  no-match→404 `place_not_found`. Weather facade + weather tool
  say "weather service unreachable", not place-not-found.
- Download 503 vs 202: endpoint pre-checked `import yt_dlp` and
  refused, narrowing a fallback CHAIN (direct/kit/connector/
  browser rungs need no yt-dlp) to one rung. Pre-check removed;
  the job queues (202) and fails honestly as `download_failed`
  when every rung fails.
- Verification is hermetic (no real network): new doubled tests
  pin both contracts. The live `test_network_utilities_*` and
  `test_download_bad_url_fails_honestly` were NOT run by this
  builder (real traffic); their contracts are the ones pinned.

### Singles (8)

- **books_forge (1):** product + stale pin. `/book status` said
  "no authored books on disk yet" over a corrupt-only store; it
  now says "no readable books — N book(s)…" like the list verb.
  Test reads the designed card's `.text`/buttons. (Also hardened
  a sibling pin that counted process-global `json.loads` calls —
  it flaked under parallel load; now counts by content.)
- **proactive_delivery (1):** stale pin. Wave-17 exactly-once:
  ONE owner surface delivers, the other stands down
  already-delivered. Repinned: exactly one send, subset of owner
  chats, both attempts accounted (sent + skipped/already-delivered).
- **play_progress_demonstrator (2):** product + hermeticity.
  Campaign log: fail.test's browser-stage `site_error` condemned
  kind `"url"`, so good.test was skipped as "already failed".
  Dead-source identity for direct URLs is now the HOST
  (`url:<host>`), not the shared kind. Test also doubles the
  browser stage (`_browser_session`→None) — it was really
  fetching https://fail.test, and the proxy/DNS error class
  decided the outcome.
- **d15p2 dedup (1):** product. The wave-17 exactly-once event
  key was a title/body fingerprint, collapsing two subjects
  sharing "Render completed"/"done" in the ledger and undoing
  semantic dedup. A decision's semantic identity is now the
  event key (`id:semantic:<identity>`); explicit producer
  event_id still wins, explicit force-resend still bypasses.
- **presentation_ack (1):** stale pin. Replies anchor to the
  TRIGGER's message_id by design (2026-12-04: `reply_to` is the
  message the trigger quoted — anchoring there quoted the wrong
  message). Repinned stronger: DM/group anchor = trigger id even
  when reply_to differs; id-less trigger falls back to reply_to.
- **rhythm timing (1):** stale pin + clock seam. `bot_admin
  False` alone is not absence (member-but-not-admin bot is the
  sender), so the owner correctly paid the full 5s yield the
  test asserted against. Now: verified absence
  (`bot_present False`) → zero poll sleeps; mere demotion →
  full yield, both counted on a fake clock (monotonic advances
  only through sleep; exactly 20×0.25s polls). No wall bound.
- **wave3 keyed-batch timing (1):** deterministic proof, no
  bound. First /tmp/a write blocks until /tmp/b write starts —
  serialized different-path writes would time out and fail the
  outcome. Overlap asserted by event order; same-path order and
  read-after-write values unchanged.

## Verification (exact, isolated env)

`env -i HOME=~/workspace/nomorals-sandbox/home
NM_HOME=~/workspace/nomorals-sandbox/nm-home-test
PYTHONDONTWRITEBYTECODE=1 ~/workspace/nomorals-sandbox/venv/bin/python
-m pytest -p no:cacheprovider -o addopts= … -q`

- Final combined scoped run (music organs, ws4p2, raid_drops,
  sidecar registry class, books_forge, proactive, d15p2,
  presentation_ack, weather, tool-registry routine, 2 hermetic
  endpoint tests, 3 rhythm claim tests, 2 wave3 batch tests):
  **206 passed**, 2 warnings (pre-existing selfheal thread
  warning), 189s.
- `test_play_progress_demonstrator` alone: **3 passed**.
- Regression batches: registry-fields + weather + books surfaces
  + games economy branch **108 passed**; music organs + ws4p2
  trends **27 passed**; wave3 batch + sidecar registry
  **9 passed**; tool-registry routine **22 passed** (this caught
  and fixed an `eff_cap_for` typo in explain_call mid-wave).

## Honestly remaining

- The parity 48+3 cluster is another builder's, untouched here.
- Live endpoint tests needing real network (weather/wikipedia/
  lyrics/bible/shorten, bad-url download chain) not run — no
  real traffic by instruction; hermetic doubles pin the same
  status contracts, and the campaign/CI run remains the proof.
- Full-suite green still owed (campaign resume), as in wave 22.
  Nothing here is claimed green beyond the counts above.
