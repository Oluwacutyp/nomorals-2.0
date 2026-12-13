# Media — standalone round (census queue #10)

Base `origin/main 4f0beb8`. Per-subpackage sweep of all 37
subpackages under `nomorals/media/` (~217k LOC) + 95 top-level
modules, in four clusters. Music (`nomorals/music`) is DONE; only
seams touched (lyric-video pipeline).

## Surfaces (new)

- Chat `/media [status|engines|backends|caps|craft <tool> [action]]`
  — framed card, copyable commands, buttons + Home. Owner-only.
- Brain tool `media_status` (`status|engines|backends|caps`).
- CLI `nm media status|engines|backends|caps`, `nm media craft
  [tool] [action]` (craft-organ parity: anicraft, cadcraft, figcraft,
  designcraft, materialcraft, texturecraft, vectorcraft, soundcraft,
  craftfonts — note designcraft=layout organ, figcraft=design organ).
- `nomorals.media.standalone` — live census registry: every
  subpackage, backend truth on this box (present = found now,
  missing names the fix), effective caps. `MediaHub.engine(name)` /
  `media.<subpackage>` lazy façade over all engines (was 4).

## Dead things revived (verified)

- Brain tools defined but never registered, now live: `media_hub`,
  `afrobeats`, `deliverables`, `model_license`, `taste_model`.
  Registry media block is per-module import+register now — one bad
  import no longer deregisters 16 siblings.
- `effects/aep.py` (.aep/.aepx/.ffx probe) → `effectcraft
  action=import_aep` (probe/recovery, no fake conversion).
- `directed/render_critique.py` + `staged_set.py` (test-only) →
  brain tools `directed_critique`, `directed_staged_set`.
- `from nomorals.media import *` raised (`dj_long` in `__all__`,
  never imported) — fixed via lazy façade.

## Bugs fixed

- **Lyric video**: fetched synced lyrics crashed (`synced_words`
  returns dicts, pipeline read attributes) — a render whose lyrics
  came back synced died. QA `size_ok` was computed but excluded
  from `passed`, so oversize shipped. Fast-renderer QA
  `frames_vary` false-failed solid-field+type renders (mean-only
  luminance), forcing a slow rework; within-frame spread is the
  signal now. Caller-supplied lyrics (`lyrics_text=`, plain or LRC)
  supported. Probe here (6s draft): fast 4.5s total QA-pass first
  try (was 29s with false rework), python 12.7s, timings measured
  per department on the record.

- **Lyric-video rebuild (2026-12-13, feat/lyric-video-rebuild)**:
  the pipeline is now a package, one module per department
  (`nomorals/music/lyric_video/`: lyrics, timing, lighting,
  shader, html_canvas, typography, performer, rendering, quality,
  pipeline, config, hyperframes, remotion, benchmark) — each
  importable alone, `nomorals/music/lyric_video.py` removed, all
  public entry points unchanged. Two real bugs fixed at cause:
  `TimingDept.time_script` called `w._replace()` on a dataclass
  `Word` (no such method), so estimated lyrics silently fell back
  to 0.4s/word and ran past the audio; and `TypographyDept`
  used `words.index(wd)` so a repeated word highlighted the wrong
  occurrence. Renderers added: `hyperframes` (HyperFrames 0.10.41,
  HTML compositions, headless Chromium) and `remotion` (Remotion
  4.0.549, React compositions) — both installed, rendered, and
  benchmarked on the same song in `docs/LYRIC_VIDEO_BENCHMARK.md`
  (run 1 clean: hyperframes 36.5s, remotion 23.4s, fast 1.7s,
  python 5.2s, all QA-pass; default stays `auto`). Renderer is
  configurable (`backend=`, `NM_LYRIC_VIDEO_RENDERER`, `nm music
  lyric-video --backend`). Rework is no longer one-shot: QA
  failure cycles lower-tier / brighter lighting+bolder type /
  fallback renderers until the fixes run out (or
  `NM_LYRIC_VIDEO_MAX_REWORK`, unlimited by default); a video
  that fails every fix raises and its file is renamed
  `<out>.qa-failed`, never delivered as finished.
- `upgrade.run_pipeline` fabricated candidates/scores by default
  and "shipped" nonexistent images — now refuses by name without a
  real `generate` hook.
- `scene_intel.analyze_movie`: missing tracking models discarded
  completed segmentation+scoring — now degrades with
  `tracking_available=False` + `tracking_error`; segment signals
  carry `scorer: heuristic|learned-mlp` provenance.
- `facemesh` provision: stat-after-unlink masked the named error.
- Craft parity/attribution `ok: True` even with failures
  (figcraft/texturecraft/soundcraft) — `ok` reflects failures now,
  normalised across craft tools.
- `highlight_model`: empty `__init__`, dead learned path presented
  as live — `status()` says heuristic until weights exist.

## Caps — configurable, unlimited default

Write caps (`media/caps.py`): default unlimited;
`NM_MEDIA_MAX_{AUDIO,VIDEO,IMAGE,}_WRITE_BYTES` sets one.
Also env-configurable (0 = unlimited): animation/textures undo,
material preview/max-size, dj_mixdrop tracks/minutes (truncation
named in result), download swarm workers, pick limit, artist shot
duration, camwall rows, aep file size, lyric-video QA size
(`NM_LYRIC_VIDEO_MAX_BYTES`; set 52428800 for Telegram gate).
Budget-posture defaults kept but env-overridable: explore sweep
caps + sweeps/day, director script/read budgets + shot ceilings.

## Honest gaps

- Live Telegram/WhatsApp tap-through + real-model/Kaggle/GPU paths
  need the owner's Windows box (Kaggle directed pipeline is wired
  and honest on paper; cache/quota state still brain-only).
- Neural backends (torch/diffusers/mediapipe/Blender) absent here —
  `/media backends` reports that with fixes; CPU/code paths proven.
- Remaining known partials for later rounds: directed/scene_intel
  chat+CLI surfaces, sound/artist CLI, motion_studio direct brain
  tool, vtuber `say` TTS wiring, cloudcam idle-placeholder export
  guard, explore store truncation configurability, thin tests
  (film/project/trendclip/director).

Next queue: #11 media_edit + audio + voice + visuals.
