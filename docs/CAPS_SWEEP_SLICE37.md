# CAPS SWEEP — SLICE 37: in-handler progress milestones + learn/train sweep

Branch: `feat/games-classes-improve-slice37`
Base: `4e6f4ab` (slice 36 — reply-first async long chat verbs)

Slice 36 built the reply-first/async pattern (`ChatJobRunner` over
`nomorals/core/jobs.py`, `/jobs` list/status/cancel/collect) and wired
in-handler progress/cancel into tour, heal, models, and DJ. It
deliberately left the other long pipelines with registry heartbeat +
`/jobs` visibility only, and left `learn`/`train` and other
possibly-slow verbs unswept. This slice closes both gaps.

## 1. The shared hooks

`nomorals/core/jobs.py` gained the one shared form every handler now
uses instead of the slice-36 hand-wiring:

- `job_hooks() -> (report, cancelled)` — `report` is
  `report_progress` (a no-op outside a job, so the synchronous path
  is untouched); `cancelled` is True only while a live job has had
  its stop requested. Outside a job it is always False, so a pipeline
  that honours it never stops a CLI run.
- `job_cancelled()` — the one-line form.

`nomorals/agents/partner/chat_jobs.py` re-exports both so chat
handlers import one name from one module; the implementation lives in
`core.jobs`. (Cleanup in this slice: the now-unused `report_progress`
import in `chat_jobs.py` was removed; the unused `job_cancelled`
import in the local-backup branch of `runtime_reach.py` was removed.)

## 2. Per-pipeline milestones and cancel semantics

Every pipeline below reports real stage notes to the running job
(visible in `/jobs`) and polls cancel between stages. A stop always
returns an honest partial result — never a finished-looking one.

### Mix renders — `nomorals/media/mix_surface.py`, `mix_chat.py`

- `RenderedMix.cancelled: bool = False`, in `to_dict()`.
- `render_mix(..., progress, cancel)`: a note per track —
  `mix: track N/M — title`; cancel polled before each track.
- On cancel: returns the partial `RenderedMix` (`cancelled=True`,
  `completed_indices` = finished tracks, checkpoint already holding
  them, `audio_path=None` — no partial WAV is ever presented as a
  finished mix). `_render_reply()` renders the stopped state and says
  `/mix render` resumes from the checkpoint.
- `_control_mix_inner` wires the job hooks into both `render` and
  `send`; `/mix send` returns the stopped reply instead of attempting
  delivery after cancellation.

### Podcast / hub — `nomorals/media/__init__.py`, `runtime_system.py`

- `MediaHub.run()` / `podcast()` / `_podcast_transcribe()` take
  `progress`/`cancel`. Stage notes: song compose, search, download,
  transcribe, summarize/chapters, save, transcript send.
- Cancel between stages returns the partial result with
  `cancelled: True`, `stopped_after: <stage>`, and whatever
  pick/download/transcript/chapter data was already obtained.
- `_control_hub()` wires the hooks into song, video, and podcast
  runs; `RuntimeSystemMixin._hub_stopped_line()` renders the
  stopped-after line in all three branches. `/podcast` is covered
  because it delegates to `_control_hub("podcast...")`.

### Video watch — `nomorals/media/video_watch.py`, `runtime_media.py`

- `watch_video(..., progress, cancel)`: notes for frames sampled,
  each frame seen, and transcription starting.
- Cancel polled before each frame description and before
  transcription; returns the frames already seen, no fabricated
  transcript, `cancelled: True`, and a limit naming the stop and the
  partial state. If nothing was seen/heard, the existing unavailable
  shape is preserved and now carries `cancelled` — including the
  probe-failure and empty-video early returns (fixed in this slice:
  those two returned without the key).
- `_control_video_watch()` reports the download stage and passes the
  hooks in.

### Video brief — `nomorals/media/video_brief.py`, `runtime_media.py`

- `VideoBrief.cancelled: bool = False`, in `to_dict()` and restored
  by `from_dict()`.
- `brief_video(..., progress, cancel)`: stage notes for captions,
  download, transcription, section building, and saving. Cancel
  polled before the ASR fallback, after download, and after
  transcript acquisition.
- On cancel: `ok=False`, `cancelled=True`, reason naming the stage
  and what had already been obtained. Nothing is saved.
  `format_brief_reply()` already renders `ok=False` reasons honestly,
  so a cancelled brief reads as stopped, not complete.

### Video studio / QC / motion / generation

- `videogen/qc.py::render_matrix(..., progress, cancel)`: a note per
  variant; cancel between variants returns a partial report with
  `cancelled`, `cancelled_after`, `planned_variants`, only the
  finished variants, and the winner picked only from finished
  variants. `matrix_message()` renders the stopped-after line.
- `motion_studio`: `make_music_visualizer()`, `make_slideshow()`,
  `make_trailer()` accept and forward `progress_cb`/`cancel_cb`
  (matching lyric video); `render_visualizer()` forwards the hooks to
  `render_sequence()`; `assemble()` reports per joined segment and
  checks cancel between joins — assemble is atomic, so cancel raises
  `MotionStudioError` naming the joined segments and that no file was
  written; `kenburns()` and `render_quote_card()` accept and forward
  frame-pipe hooks.
- `videogen/pipeline.py::generate(..., progress, cancel)`: reports
  the selected backend/model and clip duration; cancel before dispatch
  raises `VideogenError` saying nothing was written; the motion
  fallback forwards per-frame progress/cancel into Ken Burns or
  quote-card rendering. Neural and code renders remain single
  dispatches: they can be stopped before starting, not mid-render.
- `videogen/presets.py::render_preset()` forwards both hooks to
  `generate()`.
- `runtime_media.py` wires `_video_studio_gen`, `_video_studio_qc`,
  `_video_studio_motion` (lyric, visual, slideshow, trailer),
  `_control_video_explain`, `_control_video_watch`,
  `_control_video_brief`; `_control_video_studio()` renders a
  cancellation as `🛑 stopped — video studio: …` instead of calling it
  an error when the running job was asked to stop. (Also fixed: a
  variable-name collision in `_video_studio_qc` — the matrix result is
  now `matrix`, not `report`.)
- **Deepening beyond milestones — the director.** `Director.shoot`
  now takes `progress`/`cancel` and reports per shot
  (`director: shot N/M — <id>…`), polls cancel before each shot, and
  forwards the hooks into `videogen.generate` per shot, so a motion
  shot also stops mid-render. A stop ends the shoot with the finished
  shots saved and the rest in their prior status; re-running the shoot
  finishes it. `Director.regen` takes the same hooks (note + stop
  before the render). A custom `generate_fn` that does not accept the
  hooks falls back to a plain call rather than failing the shot. The
  chat handler renders `🛑 stopped — N/M shots done; re-run /director
  shoot <id> to finish the rest`.

### Provision fetches — `nomorals/accounts/provisioning.py`, `runtime_provision.py`

- `ProvisionOutcome.CANCELLED = "cancelled"`.
- `ProvisionDriver.provision(..., progress, cancel)`: stage notes for
  checking the service, driving on a saved login, and creating an
  account. Cancel polled before the saved-login browser drive and
  before account creation; returns `CANCELLED` with a message saying
  nothing was fetched or stored.
- **Known limit:** the browser drive itself is one automation and
  cannot be stopped mid-flight.
- `_run_provision_drive()` passes the hooks to the driver. Bundle
  provisioning checks cancel between services and reports which
  services were not started.
- **Fix:** the worker re-enters with `message=None`, so a
  backgrounded drive had no chat ref to attach its LiveView to;
  `_run_provision_drive()` now rebuilds the chat ref from `chat_key`
  (a slice-36 degradation).

### Backup runs — `nomorals/backup/coordinator.py`, `runtime_reach.py`

- `BackupCoordinator.run_backup(..., progress, cancel)`: stage notes
  for snapshot, encryption, shipping, blob-store copy, and pruning.
  Cancel polled after snapshot (before protection), after manifest
  (before shipping), and after shipping (before pruning).
- Partial results carry `cancelled`, `stopped_after`, `backup_id`,
  and an honest reason. A generation stopped after snapshot exists
  without a manifest (the result says re-running finishes it); a
  generation stopped after manifest is sealed but not shipped (the
  result says so). Cancelled returns intentionally skip
  `report_backup_result()` and `clear_backup_failure_streak()` — a
  stopped run is not reported as a completed backup and does not clear
  the failure streak.
- `run_drill(..., progress, cancel)`: reports the target generation;
  cancel before the drill raises `BackupError` saying nothing was
  verified. **Known limit:** the drill itself is one verification pass
  and cannot stop mid-file.
- `_control_backup_action()` wires the hooks into coordinator
  run/drill. The local snapshot reports its stage and checks cancel
  before starting; local verify reports its stage (no mid-verify
  hook — the verify is one pass).

### Produce — `runtime_media.py`

Handler-level only: the Producer exposes no progress/cancel hooks.
The handler reports taste composition, rework, reference analysis,
song-spec composition, and rendering stages, and checks cancel before
`produce_from_profile()` / `produce_from_spec()`. A stopped
production returns an explicit `🛑 stopped — … not started` reply.
**Known limit:** mid-render cancel is not wired inside the Producer.

### OSINT campaign — `nomorals/agents/osint_graph.py`, `runtime_intel.py`

- `CampaignRunner.run(..., progress, cancel)`: a note per investigated
  entity; cancel polled before each BFS step; a stop preserves
  findings/clusters gathered so far and returns `cancelled: True`,
  `stopped: "cancelled"`.
- The `osint_campaign` tool method accepts and forwards both hooks
  for direct in-process callers.
- **Known limit (seam):** the chat handler reaches the campaign
  through `context.tools.call`, whose argument digesting/JSON-like
  contract cannot safely carry callables. So `_control_osint()`
  checks cancel before starting, reports campaign start, and reports
  completion with steps/entities — but does not receive per-step notes
  or stop the BFS mid-walk from chat. The per-step hooks serve direct
  callers; unblocking the chat seam needs a tool-call contract change
  (a later slice).

### Attached-video slice-36 gap — `chat_jobs.py`

`/video watch` prefers an attached video from `message.media`, but
slice 36 backgrounds it and the worker re-enters with
`message=None` — the attachment would be lost and the job would
return usage instead of watching the video. Fixed: `_has_attached_video()`
keeps `/video watch` synchronous when the message carries `video` or
`video_note` media. URL/path watches still background. This restores
pre-slice-36 behaviour for attached-video watches.

## 3. The sweep — 18 conversions, 2 leave-sync, the rest out of scope

Decided by evidence: a single slow batch call converts to async per
the slice-36 pattern (immediate ack, `/jobs` visibility, background
execution, delivery, honest job state); an interactive session, a
planning/approval flow, a live-session control surface, or a verb
that already backgrounds itself stays synchronous. Fast sub-paths
stay sync on purpose, exactly like the slice-36 verbs.

| kind | converts | stays sync |
|---|---|---|
| `form` | `analyze`, `gait` — video sampling + vision per frame | `movements`, `apply` — local reads/writes |
| `film` | `analyze` — whole-VOD frame/vision breakdown | `games`, `fingerprint`, `list`, `export` — local reads |
| `audio` | `edit`, `fillers`, `enhance` — whole-file transcription/denoise | `status`, `backends`, `caps` — local reads |
| `overview` | `make` — LLM script + audio render | `list`, `voices`, `questions`, `ask`, `export` — reads / one Q&A turn |
| `research` | `run` — one full web+LLM cycle | `status`, `ideas`, `queue` (reads); `from`, `ask`, `docs`, `done`, `clear` (interactive grounded-research turns) |
| `imggen` | any non-empty prompt or `upscale` — diffusion/upscale | bare usage, `checkpoints`, `dashboard` |
| `audiobook` | `make` — whole-EPUB audio render | `status`, `stores`, `check` |
| `trellis` | any non-empty invocation — image-to-3D GPU job | bare usage |
| `unirig` | any non-empty invocation — mesh-rigging GPU job (up to ~30 min) | bare usage |
| `shorts` | `hero`, `resume`, `make --now` | plain `make` (only queues); `status`, `niches`, `calendar`, `ledger`, `estimate` |
| `clip` | bare URL form (ingest/transcribe/score) and `render` | bare usage, `status`, `queue` |
| `filmcraft` | `render` — finished-timeline render | edit verbs — local project-state operations |
| `effect` | `render` — finished-video render | composition-edit verbs — local state |
| `build` | `verify` — full lifecycle verification (minutes on first run) | `kinds`, `describe`, `scaffold` |
| `evolve` | `audit`, `research` — codebase audit / one evidence pass | `revert`, `git`, `publish`, `auto`, `queue`, `list`, `apply`, `show`, `diff`, `approve`, `deny`, `applied` — gated planning/approval flow |
| `movie` | any non-empty invocation — multi-scene FilmProject timeline render | bare usage; sibling single-scene code-format verbs `map-route`, `headline`, `teardown` stay sync |
| `benchmark` | bare (all dimensions) or `reasoning`, `planning`, `tool_use`, `self_correction` — real LLM tasks | unknown dimension (usage) |
| `director` | `shoot`, `regen`, `cover`, `plan` | `styles`, `show`, `list` |

`LONG_CHAT_VERBS` now holds 30 kinds (the slice-36 12 + these 18).

Handler-level notes were also added at the slow call site for each
converted verb (a stage note + a pre-call cancel check), so the job
shows the stage and `/jobs cancel` is effective in the ack→start
window. The subsystems behind most of these do not yet accept
progress/cancel hooks, so there is no mid-call stop inside them —
that is the documented limit for the conversions (see §5).

### Leave synchronous, with evidence

- **`learn`**: an interactive tutor/quiz/flashcards/mastery/WAEC/JAMB/
  genetics surface. Tutor and quiz turns are conversational;
  backgrounding would break turn-taking. Exam/flashcard/bank
  operations inspected are local/session based, not one slow batch
  pipeline.
- **`train`**: `generate_plan()` in `nomorals/health/training.py` is
  pure local templating, not an LLM call. `today`, `readiness`, `log`
  and related verbs are local reads/writes.
- **`braineval run`**: already backgrounds itself by default through
  its own thread and the `braineval_chat_run_mode` knob. Unifying it
  into the jobs registry would need care to avoid double-backgrounding
  and changing knob semantics.
- **`novel` / `book`**: their long write/digest paths already
  background through their own threads. Novel work is also parked by
  the user; not this slice's work.
- **`audit <repo>`**: already queues a job and delivers the report later.
- **`blender`**: live-session steering, not a batch job.
- **`mocap`**: live rig/ingest/session control, not a batch job.
- **`tts`**: one synthesis call for normal chat-length text; no batch loop.
- **`digest`**: local message-log read plus summary; not a multi-stage
  batch pipeline.
- **`trailer` / `studio`**: anime-organ lookups, not renders.
- **`scan` / `download`**: already asynchronous/queued by earlier design.
- Single-call network/model verbs (alternatives/compute/breach/vision/
  OCR/translate/STT/single-target OSINT) do not meet the "single slow
  batch pipeline" threshold.

**Sweep boundary, stated honestly:** the sweep was candidate-based —
verbs already known or found to be possibly slow — not an exhaustive
audit of all 769 registered kinds. Do not read this doc as a complete
census.

## 4. Tests

New: `tests/test_chat_jobs_slice37.py` (17 tests) — per-pipeline
progress notes and cancel behaviour with injected fakes:

- mix: notes per track; cancel after track 1 → partial, no WAV,
  checkpoint resume finishes the mix;
- video watch: notes for sampling/frames/transcription; cancel after
  frame 1 → 1 partial frame, no transcript, stop named in limits;
- video brief: cancel before transcription → `ok=False`,
  `cancelled=True`, nothing saved; stage notes on the full path;
- QC matrix: note per variant; cancel after variant 1 → only the
  finished variant, winner from finished only;
- videogen: cancel before dispatch raises `VideogenError` ("nothing
  was written"); motion fallback forwards per-frame progress;
- provision: cancel before the drive → `CANCELLED`, "nothing was
  fetched"; unknown service is not a cancel;
- backup: stage notes; cancel after snapshot → `stopped_after:
  "snapshot"`, generation on disk without a manifest, not shipped;
  full run with no connector queues honestly;
- OSINT: note per entity; cancel after 1 step → findings kept,
  `stopped: "cancelled"`;
- director shoot: note per shot; cancel after shot 1 → shot 2 left
  unshot, `stopped after 1/2` noted.

Extended: `tests/test_chat_jobs.py` — predicate tests for all 17
conversions (including fast sub-paths staying sync), `learn`/`train`
absent from `LONG_CHAT_VERBS`, attached-video watch staying sync
while a URL watch backgrounds, and `job_hooks` behaviour outside vs
inside a job (report no-op + cancel False outside; cancel flips
after a request inside).

Results (TMPDIR `~/workspace/cap-sweep-scratch/s37/tmp`,
PYTHONPATH `~/.local/lib/python3.12/site-packages`):

| suite | result | baseline |
|---|---|---|
| `tests/test_chat_jobs.py` + `tests/test_chat_jobs_slice37.py` | 48 passed | 26 passed (`test_chat_jobs.py` alone, pre-slice) |
| `tests/test_hub.py` | 35 passed | 35 |
| `tests/test_media_video_brief.py` | 20 passed | 20 |
| `tests/test_video_watch.py` | 18 passed | 18 |
| `tests/test_motion_studio.py` | 26 passed | 26 |
| `tests/test_gapfix_mix.py` | 21 passed | 21 |
| `tests/test_gapfix_backup_jobs.py` | 15 passed | 15 |
| `tests/test_director_pass6.py` + `tests/test_videogen.py` + `tests/test_videogen_code.py` + `tests/test_osint_wiring.py` + `tests/test_provisioning.py` | 103 passed, 1 failed | 1 failed (see below) |

`tests/test_provisioning_chat.py`: 4 failures — **verified
pre-existing on a clean checkout of base `4e6f4ab`** (same 4 fail
there, in a `nomorals-2.0-gc-s37-base` worktree). They are slice-36
async artefacts: the tests call `/provision` synchronously and expect
the drive result inline, but slice 36 backgrounds it and returns the
ack; one also trips the duplicate guard because the earlier job is
still running, and the image-offer tests see the system's
`<code>/provision</code>` markup. Not caused by this slice; left for
the coordinator (the tests need a `--sync`/await-aware form, or the
handlers need a test seam).

`tests/test_osint_wiring.py::test_temp_mail_providers_registered`:
1 failure — also **verified pre-existing on the clean base**
(`assert 'owndomain' == 'mailtm'` fails there too; the test even
notes it "failed on a clean tree"). Unrelated to this slice's
`CampaignRunner` hooks.

## 5. Known limits / deliberately left for a later slice

- Provision browser drive: one automation, cannot stop mid-flight.
- Neural/code video renders: single dispatches, stoppable before
  starting, not mid-render.
- Backup drill: one verification pass, cannot stop mid-file. Local
  verify: one pass, no mid-verify hook.
- Produce: no mid-render cancel inside the Producer (handler-level
  notes + pre-call check only).
- OSINT campaign from chat: per-step hooks do not cross the
  `context.tools.call` boundary (see §2).
- The 18 sweep conversions have handler-level start notes and
  pre-call cancel checks, but no subsystem-level mid-call cancel —
  their subsystems generally do not accept progress/cancel hooks yet.
- Attached-video `/video watch` intentionally stays synchronous.
- The sweep was candidate-based, not an exhaustive audit of all 769
  kinds.
- Live Telegram/WhatsApp behaviour was not proven on this VM — all
  proof is harnesses/mocks; the live leg needs the user's box.

## 6. Boot check

Probe: `boot_probe.py` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s37/boot-home`) — builds the real
`PartnerRuntime` over a fresh home (the same shape the chat tests
use) and asserts the slice-37 surface (30 long chat verbs,
`learn`/`train` absent, `job_hooks` clean outside a job).

Observed: `BOOT OK: PartnerRuntime built, 30 long chat verbs,
job_hooks clean`. The only warning was the pre-existing environment
one (no tesseract binary for the OCR verify rung). No "Devon: ready"
banner exists in the codebase to quote — the probe asserts the build
itself, not a banner string. Live Telegram/WhatsApp behaviour was not
proven on this VM.
