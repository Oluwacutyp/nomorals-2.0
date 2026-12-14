# Documented-gaps sweep — 2026-12-14

Branch: `feat/documented-gaps`, base `origin/main` @ `b77c69c`.
Method: grep of `docs/` for "not built / follow-up / TODO / known gap /
still needs / unverified / not wired / not enforced", then verified each
hit against the LIVE code on main (a census line is not proof — several
"missing" items were already built by the round that wrote the census).

## Already built on main — do NOT rebuild (census was stale)

- **A1. Scheduler origin stamping** (PROFILE_RUNTIME_CENSUS fix #14):
  `nomorals/agents/scheduler.py` — `Scheduler.add(..., chat_key="",
  profile_id="")` (L1904), stored in `schedule_jobs.chat_key /
  profile_id` (lazy migration L1507, INSERT L2111, re-register UPDATE
  L2094), exposed in list views (L4197, L5321, L5535), and riding the
  firing as `job_context` (L4194) delivered to tools via
  `_job_call_context` → `loop_ctx` (L5625). Stamping + job-context
  exposure are both done.
- **A2. Instagram / Facebook / Threads adapters**: exist and are
  registered — `nomorals/social/adapters/{instagram,facebook,threads}.py`,
  `nomorals/social/manager.py:132-134` `register_builtins`. The
  BUSINESS_OPERATOR_CENSUS "no adapter at all" line predates the
  business-devon build. Live posting is still unverified (needs the
  user's accounts/keys) — see L4.
- **A3. Business authority policy + shop profile + FAQ + what-sold**:
  `tests/test_business_devon_policy.py` (authority decisions, shop
  profile, FAQ from real facts, spine veto); `nomorals/commerce/
  analytics.py` — `bestsellers`, `per_product_sell_through`,
  `stock_turnover`, `what_sold_summary/report`. All built by the
  business-devon round.
- **A4. Per-person profile machinery**: merged at `f363a24` (user merged
  it), but the user corrected 2026-12-13 that per-person profiles were
  built by mistake — the real profile is the system/machine profile.
  `nomorals/family/store.py:168,229` `put_profile/get_profile` exist
  with no chat-path callers (only the `nm profile` CLI command). The
  code is live but unwired; see L1/L2 for why it is left, not extended.

## Built this round

- **B1. Trainer vectorization finish** (`nomorals/training/trainer.py`):
  `_AdamW.step` and `NativeTrainer.evaluate()` were still pure Python
  after the distill-no-stall round vectorized only the batch gradients.
  Now numpy-vectorized behind the same `_vectorize_enabled` gate
  (`TrainConfig.vectorize`, `NM_TRAIN_VECTORIZE=0` forces pure Python;
  numpy absent → pure path). Parity-tested against the pure path.
  Tests: `tests/test_distill_no_stall.py` (new parity + timing tests).
- **B2. DistillationStore bound** (`nomorals/training/distillation.py`):
  the store was unbounded; at ~2000+ pairs the tick creeps toward the
  window again. `NM_DISTILL_STORE_MAX_PAIRS` (default 0 = unlimited,
  per the user's no-caps rule) caps in-memory + on-disk pairs; over-cap
  adds evict the oldest pairs, `prune()` enforces the cap on load.
  Tests: `tests/test_distill_no_stall.py`.
- **B3. Remote-box poller bootstrap** (`scripts/spawn_remote_box.py`):
  `poll_and_execute` existed (`nomorals/workspace/spawn.py:1485`) but
  no bootstrap/provisioning for a far box to run it. New: a runnable
  poller (register box, loop `poll_and_execute` against the mesh DB,
  `--once` / `--interval` / `--batch`, heartbeat), plus a hub
  end-to-end test (`HubEnvelopeRunner` → far-side poller → result)
  over a shared-DB `MeshTasks`. Docs: `docs/VCPU_REMOTE_BOX.md`.
  Tests: `tests/test_vcpu_spawn.py`.
- **B4. Endpoint service routes through endpoint-backends**
  (`nomorals/api/devon_endpoints.py`): TTS, STT and removebg had their
  own hand-rolled native-only paths (503 when the binary was absent,
  even with a usable key). They now go through
  `nomorals/core/endpoint_backends.call()` with the service's native
  implementation as `native_fn` — native first, keyed external fallback
  with a receipt, instead of a 503. Also removed the dead Sora rung
  (`_openai_video_job` called the retired OpenAI Videos API, 410 Gone
  since 2026-09-24); sora-model video requests now render via the local
  motion-studio job with an honest note. Chat, image-gen and image-edit
  are deliberately NOT re-routed: the service's chat router (multi-
  provider, streaming) and its `/imgedit` op chain are richer than
  `endpoint_backends`' single-path natives; re-routing would be a
  downgrade. Tests: `tests/test_devon_endpoints.py`.
- **B5. rembg wired into the models command**
  (`nomorals/tools/models_provision.py`): background removal 503'd
  everywhere with "rembg not installed" and no install path existed.
  `rembg` is now a provisioned backend (`BACKENDS`, `_BACKEND_INFO`
  family `image`, `_ENGINE_INSTALL` with a warm load that downloads
  the profile-default model, and `_detect_rembg`, which counts it
  installed only when the package AND the cached default model are
  present — rembg 2.x caches at `~/.rembg/models/<model>/<model>.onnx`,
  not the old flat `~/.u2net`). `nm models` provisions it like every
  other backend. Live proof on this VM: `provision_models(['rembg'])`
  → `{"ok": true, "status": "installed"}` (pip rc=0, warm rc=0);
  `_detect_rembg()` → `True`; `remove_background(img, model="u2net")`
  → real RGBA PNG in 7.7 s. Caveat, measured: the profile-default
  model on laptop/workstation is birefnet-general (~973 MB on disk);
  its inference OOM-kills on this 6 GB shared VM (twice, 64×64 and
  200×200 inputs — rembg upscales to 1024 internally), so the
  endpoint's default-model call is NOT proven live here; it needs a
  bigger box (the user's machine). The routing itself is proven by
  the mocked-call tests plus the live u2net call through the same
  `remove_background` the endpoint delegates to.
  Tests: `tests/test_models_provision.py` (detector + provision entry
  + inventory order).
  (`nomorals/api/devon_endpoints.py`): TTS, STT and removebg had their
  own hand-rolled native-only paths (503 when the binary was absent,
  even with a usable key). They now go through
  `nomorals/core/endpoint_backends.call()` with the service's native
  implementation as `native_fn` — native first, keyed external fallback
  with a receipt, instead of a 503. Also removed the dead Sora rung
  (`_openai_video_job` called the retired OpenAI Videos API, 410 Gone
  since 2026-09-24); sora-model video requests now render via the local
  motion-studio job with an honest note. Chat, image-gen and image-edit
  are deliberately NOT re-routed: the service's chat router (multi-
  provider, streaming) and its `/imgedit` op chain are richer than
  `endpoint_backends`' single-path natives; re-routing would be a
  downgrade. Tests: `tests/test_devon_endpoints.py`.

## Left, with the exact step that would remove each

- **L1. Per-profile secrets scoping** (PROFILE_RUNTIME_CENSUS L6: all
  secrets global on the shared `Settings`). LEAVE: the only profile
  model it could scope to is the per-person model the user said was
  built by mistake (see A4). Scoping secrets per person would entrench
  the wrong model. Step that removes it: the user deciding the profile
  model (or confirming system/machine-profile secrets, which are
  already env/vault via `endpoint_backends._vault_key`).
- **L2. Full scheduler data-scoping enforcement** (census: "full
  data-scoping is a follow-up"). LEAVE: the groundwork (stamping +
  job_context, A1) is done; enforcement means a per-actor grant design
  across every tool, premised on the same per-person model as L1. Step:
  a user-approved per-actor grant design.
- **L3. Duplicate-sends live bot-outage confirmation**: needs the
  user's box — kill/stop the Telegram bot, confirm the userbot takes
  over only then, restore the bot, confirm stand-down. Nothing to
  build on this VM; the detector + gates are tested
  (`tests/test_duplicate_sends.py`).
- **L4. Live verification needing accounts/keys/box**: IG/FB/Threads
  live posting, Jumia/Shopify live calls, any external endpoint call
  with a real paid key, neural video/diffusion on a GPU box, OCR/
  removebg/TTS/STT on a box with the binaries. Step: run on the
  user's box with keys; the code paths refuse honestly until then.
- **L5. WhatsApp parked-bridge seam** (HANG_DIAGNOSIS "Known
  follow-up"): when the bridge parks its WA session it keeps the TCP
  socket open, so the adapter never cycles the connection. Step:
  adapter-forced reconnect on a long-dead session + supervisor
  relaunch of a parked bridge — bridge-lifecycle work on the user's
  box, not a silent-hang fix.
- **L6. Clicky screen-driving join** (`docs/CLICKY_SCREEN_JOIN.md`)
  **and DOM/browser navigation**: sibling rounds own these; untouched
  here by instruction.
- **L7. "care-send drafts-only, no send path"**: no such component
  exists in the repo (grep for `care-send`/`care_send` finds nothing).
  What exists is drafts-only by design: engagement replies land at
  `pending_review` and post only after owner approval
  (`nomorals/social/engagement.py:573`, `drafts.py:1074`); the send
  path is approve → `post_scheduled_draft`. Building an unapproved
  send path would violate the user's own approval gates. Not a gap.
- **L8. Competitor best-times default scrape honestly empty**
  (`nomorals/marketing/competitor.py`): by design — no login, no
  injected `scrape_fn`, no data. Step: the browser-navigation round's
  DOM seam, or an injected scraper; not this round's to fake.
- **L9. Counted stock in Medusa** (`nomorals/commerce/medusa.py`
  `manage_inventory` forces quantity 100/0 — binary in/out): real but
  medium-sized, touches the store's stock model and the chat stock
  commands; left for a commerce-focused round. Step: model counted
  quantities in `manage_inventory` + `CommerceStore` + stock commands.
- **L10. Avatar backends (EchoMimicV2/PrunaAI) honest stubs**
  (`nomorals/media_edit/avatar.py:42-45`): external-service stubs with
  no install path wired. Step: pick a backend, wire its install +
  driver; needs a GPU/service decision from the user, not a blind build.

## Verification (this round, this VM)

- Boot check: `NM_HOME=/tmp/nm-boot-check scripts/run_chat_bot.py`
  reaches **`Devon: ready…`** (log line 124) and runs (feed traffic,
  clean stop on SIGTERM; exit 124 is the 240 s `timeout` killing the
  long-running bot, not a failure). No provider configured in the
  isolated home, so it runs on the scripted mock — expected.
- `tests/test_distill_no_stall.py` — 22 passed (B1 parity/timing +
  B2 store bound).
- `tests/test_vcpu_spawn.py` — hub-HTTP end-to-end + script tests pass
  (9 in the hub/remote classes); full file re-run in the final sweep.
- `tests/test_devon_endpoints.py` — 21 passed, 1 skipped.
- `tests/test_models_provision.py` — 29 passed.
- `tests/test_endpoint_backends.py`, `tests/test_skill_distillation.py`,
  `tests/test_mesh*.py`, `tests/test_hub*.py` — re-run in the final sweep.
- Pre-existing failure, NOT caused by this round (fails identically
  on base `b77c69c` with this branch stashed):
  `tests/test_gapfix_train_distill.py::JobTests::test_ensure_distill_job_is_idempotent`
  — `ensure_distill_job` adds no job to the fake scheduler
  (`0 != 1`). Left untouched; belongs to the distill-driver round.

## Found but out of scope (not from the merged recent rounds)

- `docs/MODEL_BROKER.md`: "`source='live'` ... not yet wired" — predates
  the recent rounds; not verified here, not pursued.
- `docs/BROWSER_TAKEOVER.md`: GoLogin SDK "not wired", Dolphin profile
  creation unverified, live proxy end-to-end needs a live provider —
  browser takeover is parked by the user; untouched.
- `docs/MEDIA_EDIT_VOICE.md`: echomimic/minimax/kling drivers spec-only
  — same family as L10.
