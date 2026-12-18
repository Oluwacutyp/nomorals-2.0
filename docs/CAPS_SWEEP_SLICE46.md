# CAPS sweep — slice 46: slice-11 media leftovers

Branch: `feat/games-classes-improve-slice46`, base `5e21cde` (slice 45 head).
Slice 11's own doc (`docs/CAPS_SWEEP_SLICE11.md`) is not in the tree, so
this slice worked from the slice-11 commit message (`b670042`) plus the
code: its stated leftovers were "sound/artist CLI, directed
expression_edit (LivePortrait+torch), imggen torch gates". The SDXL
`controlnets == {}` item came from this slice's spec. All four items
were reproduced on the pristine base first (probe:
`~/workspace/cap-sweep-scratch/s46/probes/baseline_probe.py`,
results in `probes/baseline.txt`).

## 1. Artist craft tool / CLI — DONE

**Baseline gap (reproduced).** The `artist` brain tool
(`nomorals/tools/artist.py`, registered, 17 actions) and the `/artist`
chat verb (`runtime_meta.py:_control_artist`) both existed and worked,
but there was no CLI at all:

- `nm media artist status` → argparse `invalid choice: 'artist'`
  (choices: edit, probe, jobs, convert, craft, scene-intel, motion,
  status, engines, backends, caps)
- `nm artist status` → argparse `invalid choice: 'artist'`

**Fix.** One shared surface, three spellings of it:

- `nomorals/cmdline/commands/media.py`: `_artist_action_parsers()` +
  `_cmd_artist()` — a thin dispatch over the `artist` tool (same
  pattern as slice 11's `nm media motion`). It calls the registry
  directly, not via `_media_call()`: that helper takes the tool name
  as `name`, and the artist tool's own kwargs include `name`
  (layer/pose/stage) — a real collision found by the tests.
- `nomorals/cmdline/parser.py`: top-level `nm artist <action> ...`
  and `nm media artist <action> ...` (both use the one parser
  builder, so they cannot drift); `artist` added to `CLI_ALIASES`.
- `nomorals/cmdline/dispatch.py`, `commands/__init__.py`,
  `cmdline/__init__.py`: wired.
- **Found while proving it end to end:** `pose` needs a character,
  but no surface could add one — `Scene.add_character()` existed in
  the engine with no tool, CLI, or chat action reaching it, so
  `pose` and `stage … character=` were unreachable. Added a
  `character` action to all three surfaces (tool `action=character`
  with `name=, ref_image=, lora=, pose=`; CLI
  `nm artist character <id> <name> [--ref-image --lora --pose …]`;
  chat `/artist character <id> <name> …`). The CLI also defaults an
  unnamed layer's name to its kind, matching chat.

**Proof.** Live CLI run in an isolated `NM_HOME`:
`nm artist create "Rooftop at dusk"` → `scene created:
48aac23d3fc4 — Rooftop at dusk (1280x720)`, exit 0. Tests
(`tests/test_media_slice46.py::ArtistCliTests`, 9 tests): parse of
both spellings, create/list/show/compose end to end (staged PNG
lands in `artist/renders/`), layer/character/pose/camera/location/
stage/shot, status rung report, unknown scene → exit 1, bad
`--joints` JSON → exit 2, `nm media artist` routing, and the
`/artist character` chat verb.

## 2. Directed `expression_edit` (LivePortrait + torch) — DONE

**Baseline gap (reproduced).** `expression_status()` said
`"No CPU fallback exists — expression editing requires a
face-reenactment model."` and `expression_edit()` raised
`ModelUnavailable` on this torch-less box. Worse, even a host WITH
torch + the repo got the same refusal — the neural wrapper was never
wired ("LivePortrait repo present but the inference wrapper isn't
wired yet").

**Fix** (`nomorals/media/directed/ai_edit.py`).

- `expression_edit_param(target, expression, *, intensity=1.0,
  face_box=None)`: a real parametric CPU fallback — numpy + PIL
  region reshaping in the same pattern as the lip-sync viseme warp
  (`lipsync._warp_mouth`): the mouth band is resized by
  (jaw_open, lip_width, lip_round), the brow band is shifted, the
  eye band is vertically scaled. Eight named expressions
  (`EXPRESSIONS`: smile, grin, laugh, frown, sad, surprise, anger,
  disgust, neutral) plus aliases (`happy`→smile,
  `shocked`→surprise, …). Backend label is honestly
  `param-expression(<name>)` — a geometric approximation, never
  claimed to be neural reenactment. `intensity=0` returns the image
  unchanged and says so in the label.
- `expression_edit(target, source=None, *, expression=None,
  intensity=1.0, face_box=None)`: neural first when available
  (still honestly refused — the wrapper is unwired, unchanged);
  otherwise the parametric path. `expression=` names it directly;
  otherwise the expression is read off the source image via the
  existing FaceMesh landmarks→blendshape mapping (geometry, not
  identity). The face box is explicit (`face_box=`, normalized or
  pixels), else OpenCV Haar (`vision.native.detect_faces`), else
  MediaPipe FaceMesh — and when none can run, a `ModelUnavailable`
  naming `face_box=` instead of a guessed warp. Unknown expression,
  missing expression, and missing face detection are all named
  refusals, never silent no-ops.
- `expression_status()` now reports the neural state plus a
  `parametric` block (available, reason, expression list).
- `nomorals/tools/directed.py`: the `edit_image` `expression` op
  takes `expression=` and `face_box='x0,y0,x1,y1'`; `source_path`
  is optional when `expression=` is given; the tool description
  documents the fallback.

**Proof.** Probe on this box (no torch, no cv2, no mediapipe):
all 8 expressions change pixels (smile 91,414; surprise 277,959;
laugh 270,018; … summed abs pixel diff on a synthetic face),
intensity 0 is byte-identical, unknown expression / missing
expression / missing face-box all raise named `ModelUnavailable`.
Tests: 9 tests in `ExpressionFallbackTests`, including the directed
tool op end to end. **Owed on a torch box:** the LivePortrait
neural wrapper itself is still unwired (pre-existing honest gap) —
this slice did not claim a neural proof.

## 3. Imggen torch-gated modules — DONE (census + 2 real holes + deferred path)

**Census (reproduced on the base).** Every torch-gated module was
already honest except two:

| module | no-torch behaviour | verdict |
|---|---|---|
| `unet`, `lora`, `train`, `sdcompat`, `sdxl`, `flux` | import-time `ImgGenError` naming `pip install torch` | honest, kept |
| `pipeline.generate` | `ImgGenError("generation needs torch")` | honest, kept |
| `edit` (`img2img`/inpaint), `upscale_diffusion`, `dtype` quantize | `ImgGenError` at call | honest, kept |
| `document` render | CPU tiers (`inpaint_auto`, `outpaint_cpu`, classical upscale, bgremove ladder) | real fallback, kept |
| `Studio.generate` | honest `ImgGenError`, plus the attested-forwarded-GPU route when one exists | honest, kept |
| `data.ImageFolderDataset` | **`None` → `TypeError: 'NoneType' object is not callable`** | **FIXED** |
| generate as a whole | no non-torch path at all: no record, no queue, just the refusal | **FIXED (deferred jobs)** |

**Fixes.**

- `nomorals/media/imggen/data.py`: `ImageFolderDataset` is now a
  stub class whose `__init__` raises `ImgGenError` naming torch
  (the manifest helpers `build_dataset_manifest` /
  `load_manifest` still work without torch — pinned by test).
- `nomorals/media/imggen/studio.py`: `Studio.defer_generate(prompt,
  **kwargs)` records a durable JSON job under
  `checkpoint_dir()/deferred/` (never /tmp — a deferred job is a
  promise that must survive a reboot; tests inject
  `studio.deferred_dir`); `deferred_jobs(status=)` lists,
  `run_deferred(job_id=None)` renders pending jobs when the box
  can, `cancel_deferred(job_id)` drops a pending job (done jobs
  are refused — their record is the render receipt). A job that
  cannot render yet stays `pending` with `attempts` + 1 and
  `last_error` set — recorded, retryable, never swallowed; one bad
  job never blocks the rest. Unknown kwargs are refused at defer
  time, not silently dropped at run time.
- CLI: `nm imggen defer "prompt" [--steps …] [--seed …]` and
  `nm imggen deferred [list|run [JOB]|cancel JOB]`
  (`commands/imggen.py` handlers + parser).

**Proof.** Probe: defer → pending job on disk; `run_deferred` on
this box → still pending, attempts 1, last error naming torch/no
checkpoint; cancel works; unknown job → named refusal. Tests: 3
census tests + 8 deferred tests (incl. the CLI handlers through
`DEVON_IMGGEN_DIR`).

## 4. SDXL `controlnets == {}` — DONE

**Baseline gap (reproduced).** Three adapters, three answers to the
same question, and two of them collided:

- `SDXLStudioAdapter.controlnets` → `{}` (unconditional)
- `SD15StudioAdapter.controlnets` → `{}` (unconditional)
- `FLUXStudioAdapter` → no `controlnets` at all (`AttributeError`)
- `NativePipeline.controlnets` → `{}` meaning "supported, none
  attached yet" (attach works, conditioning works)

So a caller reading `{}` could not tell "no controlnets
requested" from "this adapter cannot carry controlnets at all" —
and `attach_controlnet` on the SDXL/SD15 adapters raised while the
`{}` suggested there was simply nothing attached yet. The adapter
modules cannot even be imported without torch, so the collision was
shown with a stub-torch import (see tests) plus source reading.

**Fix — explicit `None` vs `{}` semantics plus a flag.**

- `NativePipeline`: `controlnets_supported` → `True`; `{}` keeps
  meaning "supported, none attached yet" (documented on the
  attribute). `from_components` maps a `None` controlnets entry
  (from an adapter) to `{}` with a comment.
- `SDXLStudioAdapter`, `SD15StudioAdapter`, `FLUXStudioAdapter`:
  `controlnets` → `None` ("control is not supported by this
  pipeline"), `controlnets_supported` → `False`. FLUX also gains
  the missing `attach_controlnet` /
  `attach_diffusers_controlnet` (named `ImgGenError`, not
  `AttributeError`).
- `conditioning=None` (or `[]`) on `generate` still means "no
  control requested" and renders normally on every adapter; any
  real conditioning is refused rather than silently ignored
  (unchanged behaviour, now distinguishable).

**Proof.** Tests (`ControlnetSemanticsTests`, 5 tests + subtests)
import the real adapter modules under a minimal torch stub
(`nn.Module`, dual context-manager/decorator `no_grad`): all three
adapters answer `None` / `False`, refuse attach by name, refuse
real conditioning, accept `None`/`[]`; the native pipeline answers
`{}` / `True`, accepts an attach, and `from_components` maps
`None` → `{}` and carries a real entry over.

## Tests

New: `tests/test_media_slice46.py` — **34 passed, 15 subtests passed**.

Baselines (pristine base, same files) vs after:

| suite | baseline | after |
|---|---|---|
| `test_media_slice11.py` + `test_directed.py` | 58 passed | 58 passed |
| `test_imggen.py` + `test_imggen_sd15.py` + `test_gapfix_imggen.py` + `test_gpu_imggen_route.py` | 85 passed, 20 skipped | 85 passed, 20 skipped |
| `test_media_slice46.py` (new) | n/a (file did not exist) | 34 passed, 15 subtests passed |
| neighbours: `test_gapfix_filmsurface.py`, `test_directed_failures.py`, `test_cmdline_commands_imggen_failures.py`, `test_expression_f2_media.py`, `test_imgedit_godtier.py`, `test_imggen_train.py`, `test_imggen_failures.py` | **8 failed, 104 passed, 2 skipped** (baseline checkout, same 8 tests) | 8 failed, 104 passed, 2 skipped — the identical 8 failures on the pristine base (see below) |

The 8 neighbour failures are pre-existing on the pristine base
(verified by running exactly those 8 tests on a clean
`git archive 5e21cde` checkout): 3 `VerbRuntimeTests` in
`test_gapfix_filmsurface.py` (artist compose gets no reply — the
test adapter's `file_send` fails with "media not supported";
effect/filmcraft renders go to a background job), 2 failure-ledger
ring-cap tests (`test_ledger_bounded_ring`,
`test_ledger_basics_and_bound` — they encode a 200-entry ring cap
the ledger no longer has), and 2 `test_imgedit_godtier.py`
auto-mask box-tier tests, plus `test_error_scan_subsystem_clean`.
None touches slice-46 code paths; none was fixed here (out of
slice scope — the ledger-cap tests encode a stale value and need
their owner's call on whether the ring cap is meant to be gone).

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s46/tmp/nmhome-doctor`): **exit 0**
(full output in `~/workspace/cap-sweep-scratch/s46/doctor.txt`).
It prints `NoMorals Core 0.1.0 profile=workstation`, database
integrity ok, 104.6 GB free; torch is reported `[ no]` (expected —
this box has none), no LLM provider is configured (scripted mock
provider warning), and the isolated home's schema is v0 with 96
pending migrations (read-only — `nm doctor --migrate` applies).
The ✗ lines are all provision-on-demand rungs (php-web, JDK/Ghidra,
unblob, binwalk, tshark, frida, gdb), not failures. "Devon: ready"
does not appear anywhere in the output — `doctor` does not print
that line, so it is not claimed here.

## Leftovers

- LivePortrait neural `expression_edit` wrapper: still unwired
  (pre-existing). The parametric fallback covers the no-torch box;
  the neural path needs the wrapper built and proven on a
  torch + LivePortrait box.
- Live proofs owed on a torch box: SDXL/SD15/FLUX adapter
  `controlnets` semantics against real weights (wiring proven
  here with a torch stub only); deferred jobs rendering for real
  once torch + a checkpoint exist (the pending→done transition is
  proven here with a mocked `Studio.generate`).
- The 8 pre-existing neighbour failures above (ledger ring cap,
  filmsurface verb-runtime file-send/background-job behaviour,
  god-tier auto-mask box tier) are not slice-46 regressions and
  were left alone.
- `nm artist generate/edit/cutout/upscale/video` on this box
  report the honest torch/model refusals from the rungs (same as
  the tool does) — the CLI surfaces them, it does not fix the
  missing models.
