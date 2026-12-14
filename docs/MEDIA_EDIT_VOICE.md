# Media edit / audio / voice / visuals — standalone (census queue #11)

Base main 4f0beb8. All caps env-configurable, 0/unset = unlimited default unless protective (named). Brain tools: audio_standalone+audio_status, media_edit_status, voice_status, visuals_status+visuals_action. Chat: /audio status, /voice status, /scene status (appended). CLI: nm visuals status|probe|render|codegraph|bridge|profile.


---

# Audio standalone notes (census queue #11)

## Census (verified on main 4f0beb8)

`nomorals/audio/`: 16 modules + `soundscapes/` (6 files), ~15.1k LOC.
Entry points before: chat `/audio`, `/audiobook`, `/sham`; CLI
`nm audio/soundscape/soundtrack`; brain tools `soundscape`,
`soundtrack`, `songrecon`, `speak/transcribe/audio_info`.
**Core edit/DSP/transcript-edit/analysis/fingerprint had no brain
tool.** Dead: `melodic_bench.py` zero references tree-wide;
`songrecon_bench.py` referenced only by tests + `melodic_bench`
(its own `main()` was the only surface). No dishonest stubs found
(no NotImplemented/TODO/placeholder in the package); missing
backends already degraded honestly in edit/fingerprint.

## What landed

- `nomorals/audio/caps.py` — every quantity cap is now
  `NM_AUDIO_*` env-configurable, **0/unlimited by default**:
  soundscape duration (was hard 300 s raise), fingerprint hashes
  (was 4000), fingerprint window (was 120 s), analysis window
  (was 60 s), edit/fx/enhance/silence/duck read window (was
  1800/3600 s), constellation peaks (was 500), lineage scan hashes
  (was 1,000,000), failure-ledger ring (was 200), echo taps
  (was clamped 8), phaser stages (was clamped 8). Pagination
  `limit=0` now means all (audiobook/overview/failure list).
  Protective finite defaults kept, still configurable:
  subprocess timeouts keep each site's default, overridden by
  `NM_AUDIO_SUBPROCESS_TIMEOUT_S` (0 = no timeout); soundscape
  slider range −30…+12 dB via
  `NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB/MAX_DB`. Legacy constants
  (`MAX_DURATION_S`, `_MAX_HASHES`, window constants,
  `SCAN_MAX_HASHES`) remain importable, documented as legacy.
  Algorithmic validity clamps (feedback ≤0.95, bit depth 2–16,
  normalized depths) and acceptance thresholds
  (`MAX_TRANSPOSITION_MAD`, match floors) are meaning, not caps,
  and stay.
- `nomorals/audio/standalone.py` — `audio_status()` /
  `format_audio_status()`: backends present/missing with the
  surface each gates + named fix, engines, effective caps.
- `nomorals/tools/audio_standalone.py` — brain tools
  `audio_status` and `audio_standalone` (actions: status, analyze,
  understand, fingerprint, constellation, fx, list_fx, enhance,
  silences, remove_silences, remove_fillers, transcript, duck,
  variant, variants, hum, enroll_melody, bench_songrecon,
  bench_melodic). Variant renders **delegate** to
  `nomorals.music.variants.render_variant` (music owns variant
  creation). Hum identification delegates to the melodic catalog —
  hypotheses only, never an identification. Both benchmarks are
  wired to this surface (fixture-scope, labeled).
- `tests/test_audio_standalone.py` — caps, status honesty, brain
  actions on synthetic WAVs, measured fx gain, hum enroll→match,
  melodic bench smoke run.

## Integration needs (shared files, not edited here)

1. `nomorals/tools/registry.py` `register_builtins`: add
   `"audio_standalone"` to the module tuple (next to `"songrecon"`).
2. `nomorals/tools/soundscape.py`: description says
   `duration_s=<seconds, max 300>` — now unlimited by default;
   update copy.
3. `tests/test_audio_soundscapes.py::test_duration_cap_refused_honestly`
   asserts the old 300 s hard cap — rewrite to set
   `NM_AUDIO_SOUNDSCAPE_MAX_DURATION_S` (see
   `test_audio_standalone.TestCaps` for the pattern).
4. Command catalog / help: `/audio` help and any catalog entry
   claiming duration/hash/window caps should say unlimited /
   `NM_AUDIO_*`. No config-map entry required (env-only), but if
   the config map lists audio keys, mirror the `NM_AUDIO_*` names
   from `caps.CAPS`.
5. Provisioning: `faster-whisper` and `pyannote.audio` are the
   optional backends `audio_status` reports; wire into the models
   provisioning registry if not already present.

## Honest gaps

- Fingerprint/analysis unlimited windows mean long files cost
  linearly more time/memory and catalog hash counts grow; matching
  thresholds were tuned under the 120 s/4000-hash regime. Env vars
  restore the old regime exactly. Fixture tests are unaffected
  (short files); real-library re-measurement is still owed.
- `characters.py` still truncates stored text fields (facts,
  backstory, prompt excerpts) to fixed lengths — data shaping for
  prompts/storage, not quantity caps; left as a follow-up.
- Transcript action needs faster-whisper on the box; without it
  the tool refuses honestly (verified), it does not fake words.
- Bench numbers remain fixture-scope synthesized audio, not
  real-recording cover/hum accuracy.

---

# media_edit standalone — census #11 notes (feat/media-edit-voice, base 4f0beb8)

## Census before
- 23 modules, 21,110 LOC (+6 workflow JSONs). Entry points: CLI
  `nm media edit|probe|jobs|convert` + `nm studio`
  (cmdline/commands/media.py), brain tools tools/media_edit.py
  (media_edit, media_edit_video, media_edit_probe, media_job_status,
  media_jobs, media_convert, studio_*), tools/studio.py,
  tools/bgremove.py, tools/media_pipeline.py; chat indirect via
  runtime_media (incl. clothes `/outfit`). No module was fully dead:
  every module has ≥2 inbound refs (clothes fewest, via runtime_media).
- Caps: `MAX_VIDEO_BYTES=500MB` hard in videos.py AND cv_video.py
  (38 `_check_size` call sites); `FFMPEG_TIMEOUT=600s` baked into ~25
  op defaults + studio 600s defaults + cv_video scene-cut 600s;
  avatar backend subprocess 3600s; jobs wait 900s / list 20;
  captions 4 words/2s grouping. Outside package (reported, not edited):
  tools/media_edit.py `MAX_IMAGE_BYTES=50MB` + `MAX_VIDEO_BYTES=500MB`;
  social/chat/media_convert.py `MAX_INPUT_BYTES=200MB`,
  `CONVERT_TIMEOUT_S=120`, anim bounds 900 frames/60s.
- Stubs/placeholders: avatar echomimic + api honest stubs, no install
  path; studio smart-crop "saliency" was edge-density, faces mode had
  no detector; video_models minimax/kling honest no-connector error.
- Dishonesty found: `run_ffmpeg` timeout only applied to
  `communicate()` after stdout drained — a hung ffmpeg with no
  progress never timed out despite the docstring. No `ok:True`-on-
  failure found in package (faceswap_guard ok is post-write).

## After (this round)
- `media_edit/limits.py`: every limit env-configurable, read fresh,
  0/unset = unlimited (default): NM_MEDIA_EDIT_MAX_VIDEO_BYTES,
  _MAX_IMAGE_BYTES (new check in load_image), _MAX_AUDIO_BYTES,
  _FFMPEG_TIMEOUT_S, _JOB_WAIT_TIMEOUT_S, _AVATAR_TIMEOUT_S,
  _CAPTION_MAX_WORDS/_MAX_EVENT_S (style defaults 4/2s, 0 disables),
  _SMART_CROP_MODE. Invalid values raise naming the var. Legacy
  MAX_VIDEO_BYTES/FFMPEG_TIMEOUT names kept = 0 (unlimited).
  Op `timeout=None` = env/unlimited; explicit positive still honoured;
  run_ffmpeg now enforces via timer kill during the run.
  jobs: list_jobs(limit=None/0)=all, wait timeout env/unlimited.
- Smart crop real: modes edge|saliency|center (+thirds, faces in
  studio). Saliency = OpenCV-contrib StaticSaliencySpectralResidual
  when cv2.saliency exists, else Pillow center-surround contrast +
  saturation + light edge term; integral-image window scoring;
  `smart_crop_info()`/`saliency_map()` report the serving engine.
  Faces: callable > cv2 Haar cascade > honest saliency fallback.
  `op_crop(anchor="smart", smart_mode=...)`, studio mode=None→env.
- Avatar: `backend="local"`/`"still"` implemented (ffmpeg animated
  photo + audio, NM_MEDIA_EDIT_AVATAR_LOCAL_SIZE/_FPS/_ZOOM) —
  honestly NOT lip-synced; `backend="auto"` = latentsync>wav2lip>local.
  echomimic/api remain honest stubs but now carry provisioning-ready
  specs via `avatar_backend_specs()` (repo URL/env/needs; echomimic
  antgroup/echomimic_v2 → ~/EchoMimicV2, ECHOMIMIC_REPO/_PYTHON/
  _CKPT_DIR; api NM_MEDIA_EDIT_PRUNA_API_KEY via vault) and error
  messages point at local/spec instead of a dead end.
- `media_edit/standalone.py`: `media_edit_status()`/`status_text()` —
  Pillow/ffmpeg/ffprobe/OpenCV/numpy/rembg/faster-whisper/torch/
  diffusers/insightface present-missing + named fix each, smart-crop
  engine, avatar backends+specs, generative backend_status, limits.
  `ok` only when Pillow+ffmpeg core can run.
- Brain parity: `nomorals/tools/media_edit_standalone.py` registers
  `media_edit_status` (format=dict|text). Needs registry wiring (below).

## Probe (this box)
Pillow 10.2.0, ffmpeg/ffprobe 8.1.2, numpy 1.26.4 present; cv2,
rembg, faster-whisper, torch, diffusers, insightface missing (named
fixes in status). Saliency engine: pillow-center-surround. Avatar
local ready; latentsync/wav2lip/echomimic/api unavailable honestly.
Smart-crop probe 400x200, red subject right: edge/saliency box
(200,0,400,200), center (100,0,300,200).

## Integration needs (exact, for the integrator — shared files untouched)
1. tools registry list: import + register
   `from .media_edit_standalone import register as register_media_edit_standalone`
   then `register_media_edit_standalone(registry)` alongside the other
   tool registers (wherever tools/media_edit.register is called).
2. tools/media_edit.py caps (outside package): replace
   `MAX_IMAGE_BYTES = 50 * 1024 * 1024` / `MAX_VIDEO_BYTES = 500 * 1024 * 1024`
   checks with `media_edit.limits.max_image_bytes()/max_video_bytes()`
   (0=unlimited) — else brain path still hard-caps at 50/500MB.
   Note tests/test_media_edit.py:353 patches me_tool.MAX_IMAGE_BYTES.
3. social/chat/media_convert.py: `MAX_INPUT_BYTES=200MB` +
   `CONVERT_TIMEOUT_S=120` → env NM_MEDIA_EDIT_* (or chat-specific
   NM_CHAT_CONVERT_*) 0=unlimited; sticker bounds are platform rules,
   keep. Its comment "studio cap stays 500MB" is now stale.
4. Provisioning: add echomimic/api specs from `avatar_backend_specs()`
   to the provisioning registry when drivers are built; opencv-contrib
   (not just headless) unlocks cv2.saliency — optional, Pillow map is
   the honest fallback.
5. Config map (optional): surface NM_MEDIA_EDIT_* env vars in config
   docs; code reads env directly, no config change required to work.

## Honest gaps
- echomimic/api drivers not built (spec only); minimax/kling video
  connectors still absent (video_models, unchanged).
- Local avatar is animated-photo, not lip-sync — labelled everywhere.
- Full test_studio.py/test_media_edit.py suites are slow under
  concurrent workers (49 + 16 passed, 0 failed before 100s timeouts);
  targeted + related suites green — see worker report.
- Provision-time subprocess timeouts in avatar.py (clone/pip/download)
  remain finite install-step bounds, not capability caps.

---

# Voice standalone notes (census #11)

## Census before
- `nomorals/voice/`: 103 files (incl. vits/ + rvc_runtime/), ~36k LOC py.
  TTS backends in UniversalTTS: chatterbox, f5tts, spark, omnivoice,
  qwen3tts, orpheus, dia, zonos, xtts, cosyvoice, kokoro, piper, kitten,
  vits, bark, hf-endpoint, system (+ diffsinger sing, edge-tts via
  bridge/tools only — NOT in UniversalTTS). STT: faster-whisper,
  parakeet, whisper.cpp, whisper, hf-stt, assemblyai, whisper-api.
  Clone: the zero-shot TTS set + rvc + voicestudio. Live: livekit +
  session/realtime. Entry: chat /voice /say /vnote /stt, CLI nm voice,
  brain tools in tools/audio.py + tools/voicestudio.py + voice_live.
- Dead/internal: `prepare_vits.py` zero refs (CLI-only, uncalled);
  `efficiency`/`neural_emotion` only internal imports from tts.py.
- Dishonest status: `available_*_backends()` = package importable.
  Proven live: installing faster-whisper pulled huggingface_hub, so
  `hf-stt` reported available with no token/endpoint probed;
  assemblyai/openai report available without API keys; piper reports
  available with no voice file.
- Caps: cache 200/2GiB defaults, longform 600/1200 chunking,
  LiveKit video queue 8, failure ledger 200, segment cache 500,
  pingpong silent `text[:600]` truncation, piper max_loaded=4,
  model-file ingest 256MiB/2GiB.

## Probe (this env, base)
- Base env: NO TTS/STT backend installed, no espeak; ffmpeg only.
  `available_backends()==[]`, `available_stt_backends()==[]`.
- edge-tts pip-installed to a probe dir: render failed — egress proxy
  breaks TLS to speech.platform.bing.com (SSL WRONG_VERSION_NUMBER).
- Piper (probe install piper-tts 1.9.1 + en_US-lessac-low.onnx from HF):
  repo `PiperBackend` load 2.24s, render of a 68-char sentence 0.67s
  → 67,584 samples @16kHz = 4.22s audio (RTF ~0.16). Works.
- faster-whisper (probe install, tiny.en): exact transcript of the
  Piper wav in 1.7s (4.3s audio), lang en p=1.0. Note: UniversalSTT
  file-path decode hit an av-version skew in the probe env only;
  pyproject already bounds av for faster-whisper 1.2.1. Transcribed
  via numpy samples to bypass the probe-env decode issue.

## Fixes
- `voice/standalone.py`: honest matrix (ready|installed|missing|
  needs_key|needs_model|needs_server + named fix per backend),
  caps table, long-tail actions (efficiency/emotion/prepare_vits/
  failures/cache), format_status. Probes injectable.
- `tools/voice_standalone.py`: brain tool `voice_status` (needs
  registry wiring by integrator — shared file, not edited here).
- `prepare_vits.py`: `prepare_vits()` + `prepare_vits_status()`
  functions; CLI now calls them. Revived from zero refs.
- Caps → NM_VOICE_* env, 0 = unlimited, unlimited default:
  cache entries/bytes, segment cache, failure ledger, longform
  max/target chars (one chunk by default), voice-note chars (no
  silent truncation), LiveKit video queue, piper resident voices
  (+ lifecycle treats max_loaded<=0 as unlimited).
- Model-file ingest bytes: protective finite defaults kept
  (untrusted-file trust boundary), env-configurable, 0 = unlimited.

## Voice-note seam
Exists: chat voice note → social/voice_notes + voice/pingpong
`transcribe_voice_media` → UniversalSTT (voice/bridge
`transcribe_voice`); reply via pingpong `synthesize_voice_reply`.
No seam gap in voice/; quality depends on an STT backend being
installed (none in base env).

## vtuber `say` (outside package — NOT edited)
`nomorals/media/vtuber/player.py`: `say` beats/cues only set a text
overlay (`self._say = {text, until}`) for the rig's text→viseme path;
no TTS call anywhere in media/vtuber/. Exact fix for the media
owner: in `VtuberPlayer._fire` (say branch) and `cue("say", ...)`,
also synthesize via `nomorals.voice.tts.UniversalTTS` (or
voice/pingpong.synthesize_voice_reply) and hand the wav to the
show's audio track, falling back to overlay-only with a named
journal event when no backend is ready (see voice_status matrix).

## Integration needs
1. Register `tools/voice_standalone.register` in the tools registry.
2. Update existing tests asserting old caps:
   `test_voice_failures.test_ledger_bounded_ring` (200),
   `test_voice_lifecycle.TestPiperLifecycleWiring` (max_loaded=4).
3. Pre-existing/concurrent failures seen, not from this package:
   pytest not installed in env (several loader errors +
   test_voice_livekit provision test), error-scan 13 hits in
   untouched lines, test_voice_note_routing return-shape failures
   (chat side, concurrent work).

---

# Visuals standalone — census #11 notes

Branch `feat/media-edit-voice`, base main `4f0beb8`. Package:
`nomorals/visuals/` + new `nomorals/tools/visuals_standalone.py` +
`tests/test_visuals_standalone.py`. No shared files edited; the
integration lines below are for the integrator.

## Census before (verified)

12 files / 2,768 LOC: `spec` (diagram/overlay/scene validation +
auto-layout), `render` (PNG/live-HTML/terminal ladder), `profile`
(target pick), `annotations` (durable board), `tags` ([POINT]…
vocabulary), `flight` (Bezier cursor flight as data), `interactive`
(live page + flight), `bridge` (token-auth localhost control
plane), `idle` (breakpoint trigger + durable job), `impossible`
(dossier diagrams), `codegraph` (call-graph → diagram), `__init__`.

Entry points that existed: brain tools `render_scene` +
`scene_interact` (`nomorals/tools/visuals.py`), chat `/scene`
(runtime_meta), idle job `visual idle tick` (runtime + autonomy
tool), `render_png` reused by paper-graph CLI/runtime,
`render_dossier_png` by `/impossible`. No `nm visuals` CLI.

Dead / brain-unreachable: `codegraph.callgraph_scene` (exported +
tested, zero production callers; also hard-refused depth != 1),
bridge `start_bridge`/`stop_bridge` (only `bridge_fingerprint`
reached chat status), `profile.pick_target` (only internal to
render), `strip_tags`, `render_interactive_page` (internal only).

Hard caps: bridge body 1 MiB, bridge rate 600/60 s, flight
duration ceiling 1.4 s, flight arc ceiling 80 px, codegraph
limit 20 + depth == 1, filename slug 40 chars, dossier label
48 chars, annotation timeout 0 impossible (`or 5000` coercions).

Dishonesty found: package doc implies offline live pages, but the
3D-scene live page needs the three.js CDN at view time; 3D had no
PNG rung then (render refused honestly — good, now surfaced in
status; the headless-3D round added the rung — software rasterizer
by default, headless Chromium for fidelity);
bridge "running" state was unknowable from status (token file ≠
running server).

Imggen seam: visuals draws deterministic scene specs. Raster
generation/editing is `nomorals/media/imggen/` (diffusion, SDXL,
FLUX, edit, upscale…) behind brain tools `image_generate`,
`image_variation`, `image_inpaint`, `image_outpaint`,
`remove_object` (`nomorals/tools/media_gen.py`) plus photo-editor/
artist surfaces. Delegate there; visuals does not duplicate it.
`visuals_status` reports this seam explicitly.

## After

- `nomorals/visuals/limits.py` — every cap is an `NM_VISUALS_*`
  knob; cap-shaped knobs default `0` = unlimited (owner opts into
  a limit). Invalid/negative env is reported, never becomes a cap.
  Knobs: `NM_VISUALS_BRIDGE_MAX_BODY_BYTES`,
  `NM_VISUALS_BRIDGE_RATE_REQUESTS`, `NM_VISUALS_BRIDGE_RATE_WINDOW_S`
  (60; 0 = all-time), `NM_VISUALS_BRIDGE_PORT` (18723),
  `NM_VISUALS_FLIGHT_MAX_DURATION_S`, `NM_VISUALS_FLIGHT_MIN_DURATION_S`
  (0.6; 0 = no floor), `NM_VISUALS_FLIGHT_SPEED_PX_PER_S` (800),
  `NM_VISUALS_FLIGHT_MAX_ARC_PX`, `NM_VISUALS_FLIGHT_ARC_FRACTION`
  (0.2), `NM_VISUALS_CODEGRAPH_LIMIT`, `NM_VISUALS_CODEGRAPH_DEPTH`
  (1; 0 = until exhausted), `NM_VISUALS_ANNOTATION_TIMEOUT_MS`
  (5000; 0 = never expires), `NM_VISUALS_IDLE_SECONDS` (3),
  `NM_VISUALS_SLUG_MAX_CHARS`, `NM_VISUALS_LABEL_MAX_CHARS`.
- `codegraph.py` — real BFS depth (0 = exhaustive), unlimited
  limit by default; unknown symbol still refuses honestly.
- `bridge.py` — caps from env, `bridge_status()` (running ports in
  this process, fingerprint only, never the token), port from env,
  annotation `timeout_ms: 0` respected.
- `flight.py` / `annotations.py` / `idle.py` / `render.py` /
  `interactive.py` / `impossible.py` — caps above wired through;
  explicit args beat env, explicit 0 = unlimited/off.
- `nomorals/visuals/standalone.py` — `visuals_status()` (measured
  modules/renderers/board/idle/bridge/limits/imggen seam),
  `render_probe()` (real scene → PNG bytes/dimensions/ms + HTML +
  terminal), `visuals_action()` dispatch
  (status|probe|render|codegraph|bridge|profile — revives
  codegraph, bridge start/stop, profile pick for the brain),
  `run_visuals_command(argv)` CLI-ready body for
  `nm visuals status|probe|render|codegraph|bridge|profile [--json]`.
- `nomorals/tools/visuals_standalone.py` — brain tools
  `visuals_status` + `visuals_action` (Capability.MEDIA).

Probe (this box): diagram PNG 23,304 bytes, 1280×720, signature
ok; overlay PNG 6,383 bytes 1280×720; live HTML 4,654 bytes;
terminal 267 chars. First-render ms includes imports (~1.9 s);
warm renders are far cheaper — measure on the owner's box.

Tests: new `tests/test_visuals_standalone.py` 16 passed.
Full visuals run: 102 passed, 2 failed — both failures are
pre-existing tests asserting the removed hard caps (see
integration step 4). `test_visuals_scene_organ.py` fully green.

## Integration needs (exact lines, shared files — not edited here)

1. Brain tools — `nomorals/tools/registry.py`, in
   `register_builtins` module tuple, after `"visuals",` add
   `"visuals_standalone",` (same line, e.g.
   `"vision", "visuals", "visuals_standalone", "voice_live",`).
   Optionally also add `"visuals_standalone"` beside `"visuals"`
   in `nomorals/agents/craftanything/toolsets.py:101`.
2. CLI — new `nomorals/cmdline/commands/visuals.py` wrapping
   `run_visuals_command` (body already done; ~15 lines: read
   `args.visuals_query`, home from context, print `text`, return
   `exit_code`); `nomorals/cmdline/parser.py`: add
   `"visuals": [],` to `CLI_ALIASES` and a `visuals` subparser
   with `visuals_query` nargs="*" + `--json` (mirror papergraph);
   `nomorals/cmdline/dispatch.py`: import `_cmd_visuals` and add
   `"visuals": _CommandSpec(_cmd_visuals),`.
3. Chat (optional): `/scene status` could append
   `format_status_text(visuals_status(home))`; `/scene codegraph
   <symbol>` could call `visuals_action("codegraph", …)`.
   Runtime files are shared — integrator's call.
4. Update the two cap-asserting tests in
   `tests/test_visuals_clicky_mech.py` (outside this package):
   - `test_flight_duration_scales_with_distance_and_clamps`:
     `assert long == pytest.approx(1.4)` →
     `assert long > 1.4  # no ceiling by default` and assert the
     opt-in cap via `flight_duration(..., max_duration_s=1.4)`.
   - `test_flight_angle_follows_the_tangent`: arc is uncapped now
     (angle 68.2°, was >70° under the 80 px cap) → widen to
     `60.0 < frames[1]["angle"] < 90.0`, or pass
     `max_arc_px=80` to keep the old geometry.
5. Config map (optional): `NM_VISUALS_*` are read directly from
   env like other `NM_*` knobs; no `core/config.py` section needed
   unless the integrator wants them in `nm config` surfaces.

## Honest gaps

- Brain tools + CLI are not live until integration steps 1–2 land;
  until then `visuals_action`/`run_visuals_command` are reachable
  only from Python/tests.
- A CLI-started bridge dies with the CLI process (the command says
  so); long-lived bridge = start from brain/runtime.
- 3D scene: PNG rung now exists (software rasterizer by default,
  headless Chromium for fidelity); live page still needs three.js
  CDN at view time.
  Both are now stated in status instead of implied away.
- Bridge with default (unlimited) body/rate relies on loopback +
  token auth; owners who want clickyX's numbers set
  `NM_VISUALS_BRIDGE_MAX_BODY_BYTES=1048576` and
  `NM_VISUALS_BRIDGE_RATE_REQUESTS=600`.
- `strip_tags` / `render_interactive_page` remain internal helpers
  (used by tags/interactive paths), not separate brain actions —
  `scene_interact` already covers that surface.
- Live proof on the owner's Windows box (chat `/scene`, bridge
  from a real client, PNG in Telegram) still owed.
