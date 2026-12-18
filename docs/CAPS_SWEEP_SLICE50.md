# Slice 50 — VITS/RVC vendored-fork merge (slice-14 leftover)

## What slice 14 left

Slice 14 (`tests/test_slice14_duplicate_class_names.py`) triaged the
repo's duplicate class names and left the VITS/RVC pair **distinct**
("diverged vendored forks of the upstream VITS voice model", recorded
in `tests/data/duplicate_class_names_allowlist.json` with an evidence
note each). The slice-14 doc itself was never written — no
`docs/CAPS_SWEEP_SLICE14.md` exists in this worktree or any sibling
worktree searched; the test file's docstring is the surviving record
of the verdict. This slice re-measured the forks instead of trusting
either the "~20 names" estimate or the "diverged" label: the real
count of **shared names is 45**, and a third of them were still
provably the same implementation.

## Census (measured, not estimated)

Two vendored trees, both documented as forks with provenance:

* `nomorals/voice/vits/` — Bert-VITS2-flavoured VITS fine-tuning port
  (`storytold/vits-finetuning`, MIT), ~40 files, incl. `moji/`
  (TorchMoji), `text/`, `data/configs/*.json`, trainer + inference.
  Provenance + per-file SHA-256 in `vits-attribution.toml`.
* `nomorals/voice/rvc_runtime/` — RVC-Project inference runtime
  (MIT, `LICENSE-RVC`), 12 files: `infer_module/` (the VITS
  generator), `hubert.py`, `pipeline.py`, `vc.py` (this package's
  own driver), `cuda_graph.py`. Docstring records why vendored, not
  installed (`rvc-python` cannot install on Python 3.12).

Call sites that resolve to each tree (verified by grep + the probe):

| Call site | Resolves to |
|---|---|
| `voice/services.py:760` (TTS service), `voice/vits/infer.py`, `voice/vits/train.py` | `vits.models.SynthesizerTrn` (VITS) |
| `voice/rvc_runtime/vc.py:124` (RVC worker) | `rvc_runtime.infer_module.models.SynthesizerTrnMs*` (RVC) |
| `voice/rvc_bridge.py` → `voice/rvc_worker.py` (subprocess) | `rvc_runtime` (`extract_plan`, `synthesize_*`, `convert_wav`) |
| `voice/tts.py`, `voice/standalone.py`, `voice/prepare_vits.py` | `vits.backend.VITSBackend` / `list_vits_models` |
| `characters/provision.py`, `voice/rvc_models.py` | provisioning only (`install_rvc_model`, `install_hubert_asset`) |
| `voice/realtime.py`, `voice/cache.py`, `voice/services.py` | `vits._torch.require_torch` / `torch_available` (torch gate) |

Torch: **absent on this VM** (both system python and
`~/.venv-s10/bin/python` fail `import torch`). All torch-side proof
below is AST identity + stub-torch import identity; live-torch
numerical proof is owed on a torch box (see Leftovers). The probe
(`cap-sweep-scratch/s50/probe_premerge.py`) injects a stub `torch`
package so the torch-half modules can be imported for identity
inspection only — no function is executed under the stub.

### Shared-name table (45 names)

Method: `cap-sweep-scratch/s50/astcmp.py` (per top-level def/class,
AST-normalised: formatting, quotes, comments ignored) +
`astdiff.py` (exact AST diff of the differing ones) +
`methodcmp.py` (per-method comparison of the classes).

**Merged — pure functions, AST-identical (4 + 14 = 18 names):**

| Name | Homes | Evidence | Verdict |
|---|---|---|---|
| `piecewise_rational_quadratic_transform` | `vits/transforms.py` ↔ `rvc/.../transforms.py` | AST-identical | merged → `vits.transforms` |
| `searchsorted` | same pair | AST-identical | merged |
| `unconstrained_rational_quadratic_spline` | same pair | differs only by f-string vs `.format()` in one error message | merged |
| `rational_quadratic_spline` | same pair | AST-identical | merged |
| `init_weights`, `get_padding`, `kl_divergence`, `rand_gumbel`, `rand_gumbel_like`, `slice_segments`, `rand_slice_segments`, `get_timing_signal_1d`, `add_timing_signal_1d`, `cat_timing_signal_1d`, `subsequent_mask`, `sequence_mask`, `shift_1d`, `clip_grad_value_` | `vits/commons.py` ↔ `rvc/.../commons.py` | all 14 AST-identical | merged → `vits.commons` |

**Merged — same behaviour, trivial delta (3 names):**

| Name | Delta | Verdict |
|---|---|---|
| `generate_path` | identical body; RVC copy had one dead line (`device = duration.device`, never used) + docstring indent | merged → `vits.commons` (dead line dropped) |
| `convert_pad_shape` | VITS pure-Python (reverse pair list, flatten) vs RVC torch-tensor (`flip(0).reshape(-1).int().tolist()`); same result on the int-pair inputs every call site passes | merged → VITS pure-Python form; torch-gated test compares both forms on all call-site shapes |
| `fused_add_tanh_sigmoid_multiply` | identical body; VITS copy carries `@torch.jit.script`, RVC copy did not | merged → scripted VITS form (upstream-canonical; same `WN`-forward call shape already uses it in the VITS tree); torch-gated test compares scripted vs a local eager copy |

**Merged — intra-VITS duplicate (1 name):**

| Name | Evidence | Verdict |
|---|---|---|
| `load_filepaths_and_text` | `vits/train_utils.py` copy byte-identical to `vits/data.py`; **zero callers** of the `train_utils` home (all call sites use `data.`) | merged → alias `train_utils.load_filepaths_and_text = data.load_filepaths_and_text`; `vits-attribution.toml` sha256 re-measured + note extended (file was already in the adapted set, count stays 33) |

**Deliberately NOT merged — nn.Module classes (22 names, slice-14 verdict stands):**

| Names | Evidence they really diverged |
|---|---|
| `Encoder`, `Decoder`, `MultiHeadAttention`, `FFN` (`attentions.py`) | every method differs in AST. `Encoder` default `window_size`: VITS 4 vs RVC 10 — and neither `TextEncoder` passes it, so the default *is* the runtime value for RVC checkpoints. RVC `FFN` has an extra `padding` method. |
| `LayerNorm`, `ConvReluNorm`, `DDSConv`, `WN`, `ResBlock1`, `ResBlock2`, `Log`, `Flip`, `ElementwiseAffine`, `ResidualCouplingLayer`, `ConvFlow` (`modules.py`) | `forward` differs for `WN`/`ResBlock1`/`ResBlock2`/`ResidualCouplingLayer`/`Log`/`Flip`; `__init__` differs for the rest (only `ConvFlow`/`ConvReluNorm`/`DDSConv`/`ElementwiseAffine`/`LayerNorm` share an identical `forward`). RVC `Log`/`Flip.forward` take speaker-conditioning `g`; VITS ones do not. VITS-only extras: `TMEncoder`, `CoMBD`, `MDC`, `SubBandDiscriminator`, `PQMF`, `AlignmentEncoder`, `PartialConv1d`, `ConvNorm`, `SelfAttentionModule`, `PositionalEmbedding`, `b_mas`/`mas_width1`/`binarize_attention_parallel` (numba MAS). |
| `TextEncoder`, `ResidualCouplingBlock`, `PosteriorEncoder`, `Generator`, `MultiPeriodDiscriminator`, `DiscriminatorS`, `DiscriminatorP` (`models.py`) | every method differs. RVC `TextEncoder` is phone+pitch (`f0` embedding, 256 pitch classes); VITS `TextEncoder` is vocab + torchmoji (`tm_last`). RVC-only: `SineGen`, `SourceModuleHnNSF`, `GeneratorNSF`, `SynthesizerTrnMs256/768NSFsid[_nono]`, `MultiPeriodDiscriminatorV2`. VITS-only: `SynthesizerTrn`, `DurationPredictor`, `StochasticDurationPredictor`, `MultiScaleDiscriminator`, `MultiCoMBDiscriminator`, `MultiSubBandDiscriminator`. |

**Deliberately NOT merged — distinct by design, not duplicates:**

| Name | Why |
|---|---|
| `mathutils.*` vs `commons.py`/`losses.py` | `mathutils.py` is a documented **numpy mirror** of the torch helpers ("Numpy mirrors of the pure-math helpers… so the preparation path and the parity tests can exercise the exact formulas without torch"). Its AST differences are numpy-vs-torch implementations of the same formulas. Used by `data.py`, `infer.py`, `preprocess.py` (torch-free half). Keep. |
| `TorchMoji` (`moji/moji.py` vs `moji/model_def.py`) | Different layers, same name: `moji.py` is the frontend wrapper (tokenizer + `__call__` → embeddings); `model_def.py` is the `nn.Module`. `moji/__init__.py` lazily exposes the wrapper. Keep; slice-14 allowlist agrees. |
| `audio.py` (numpy STFT/mel) vs `stft.py` (`TorchSTFT`, librosa `STFT`) vs `mel_processing.py` (torch mel) | Three backends for three runtimes (numpy / librosa / torch), same pattern as `mathutils`. Call sites are split by runtime (`models.py`/`train.py` use the torch ones; the prepare path uses `audio.py`). Keep. |
| `prepare_vits.py` vs `vits/prepare.py` | Thin CLI wrapper (`prepare_vits()` → `prepare_run()`), not a duplicate. Keep. |
| `rvc_bridge.py` / `rvc_worker.py` / `rvc_models.py` | Three roles: subprocess driver / subprocess entry / provisioning. Keep. |
| `VITSBackend` (`vits/backend.py`) vs `VITSFrontend` (`vits/infer.py`) | Backend (model dir + `synthesize`) vs frontend (text→sequence + `infer`). Keep. |
| `HParams` (`vits/configs.py`) | Single home; `train_utils.get_hparams_from_dir/file` are thin readers over it, not duplicates. Keep. |

Total: 45 shared names counted (4 transforms + 18 commons incl.
`slice_segments2`/`intersperse` asymmetry + 22 classes + 1
`load_filepaths_and_text`); the "~20 names" estimate in the brief
undercounted by more than half.

## What changed (3 merges, incremental, tested after each)

1. **`nomorals/voice/rvc_runtime/infer_module/transforms.py`** —
   224-line vendored copy replaced by a re-export shim of
   `nomorals.voice.vits.transforms` (4 functions + 3 constants,
   `__all__` preserved). Import path unchanged; RVC provenance note
   kept in the shim + `rvc_runtime/__init__.py`.
2. **`nomorals/voice/rvc_runtime/infer_module/commons.py`** —
   171-line vendored copy replaced by a re-export shim of
   `nomorals.voice.vits.commons` (18 names) + the one local
   function, `slice_segments2` (RVC-only pitch slicing, used by
   `SynthesizerTrnMs*` at `models.py:641`). The two stale
   commented-out `convert_pad_shape` blocks were removed with the
   merge. `intersperse` is restored in the RVC home via the
   re-export (upstream RVC had it commented out).
3. **`nomorals/voice/vits/train_utils.py`** —
   `load_filepaths_and_text` body replaced by
   `from .data import load_filepaths_and_text` (same name, same
   signature, single implementation). `vits-attribution.toml` entry
   updated: sha256 re-measured
   (`7693b0e2…00d1b4`, was `28b3c9a9…75c6eb`), note extended with the
   slice-50 change. Adapted-asset count stays 33.

No call site was edited: all three merges keep the old import paths
working, and the probe confirms the RVC call sites
(`infer_module.modules`/`models`) now resolve to the merged
functions.

## Reproduction (pre-merge baseline)

`cap-sweep-scratch/s50/probe_premerge.py` (stub-torch identity
probe) on the pristine base: all 4 transforms functions and all 12
commons functions probed were **distinct objects** (`is` → False)
across the two trees; `rvc modules.py`/`models.py` resolved to the
RVC copies; `train_utils.load_filepaths_and_text is
data.load_filepaths_and_text` → False. After merges 1–2 the same
probe reports `is` → True for every merged name, `slice_segments2`
still RVC-local, `intersperse` now present in both homes. Probe
logs: `probe_premerge.log`, `probe_merge1.log`, `probe_merge2.log`.

## Tests

Affected files (baseline on pristine base d1b157a, venv python,
`TMPDIR=~/workspace/cap-sweep-scratch/s50/tmp`):

| Run | Passed | Skipped | Failed |
|---|---|---|---|
| Baseline: `test_gapfix_vits` (49) + `test_label_slice5` (18) + `test_slice14_duplicate_class_names` (14) + `test_slice8_duplicate_class_names` (42) = 123 | 102 | 20 | 1 |
| After merge 1 (transforms) | 102 | 20 | 1 |
| After merge 2 (commons) + merge 3 (train_utils, landed mid-run — see note) | 101 | 20 | 2 |
| After all merges + attribution fix + new tests (133 = 123 + 10 new) | 107 | 25 | 1 |

The single remaining failure is the **pre-existing baseline
failure** `test_label_slice5.py::test_sing_reports_rvc_not_applied_when_model_missing`
(`RuntimeError: no DiffSinger voicebank found … ~/.nomorals/svs/`) —
an environment gap on this VM (no DiffSinger voicebank installed),
unrelated to this slice; it failed identically on the pristine base.

The transient second failure in the merge-2 run was
`AttributionTests.test_every_asset_exists_hashes_and_is_mit` (sha256
mismatch for `train_utils.py`) — caused by merge 3 landing during
that run, not by merge 2. Fixed by re-measuring the hash in
`vits-attribution.toml`; the final run is green on that test.

New tests — `tests/test_slice50_vits_rvc_merge.py` (10 tests: 5 pass,
5 skip as torch-gated on this box):

* AST pins (run everywhere): RVC transforms is a pure re-export
  shim; RVC commons re-exports every VITS commons name and defines
  only `slice_segments2`; `train_utils` alias `is` the `data`
  function and still reads `tests/fixtures/vits/test_filelist.txt`;
  model-class divergence pinned (`Encoder` window_size 4 vs 10,
  RVC `Log.forward` takes `g`, RVC `TextEncoder` takes `f0` vs VITS
  `tm_last`).
* Torch-gated pins (skip here, run on a torch box): identity of all
  merged functions, RVC call-site resolution, `convert_pad_shape`
  old-RVC-form parity on all call-site shapes, `fused` scripted-vs-
  eager parity on the WN call shape.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`cap-sweep-scratch/s50/doctor-home`):

* First run: **exit 124 — killed by the 120 s timeout while still
  initialising** (last lines: mock-provider warning, native
  `libvecsim`/`libmlptrain`/`libbpe`/`libmemextract` not built →
  pure-Python fallbacks, `Error Intelligence System initialized`,
  then `interrupted`). No conclusion possible from that run.
* Second run (600 s timeout): **exit 0, completed in ~260 s**
  (`cap-sweep-scratch/s50/doctor2.log`). Headline: mock LLM
  provider warning (no `NM_LLM_PROVIDER` set); `[no] torch`,
  `[no] transformers`, `[no] yt_dlp` (expected on this VM);
  14 ✓ / 8 ✗ rungs, the ✗ being provision-on-demand engines
  (php-web, temurin-jdk, ghidra-headless, unblob, binwalk, tshark,
  frida, gdb). No VITS/RVC-specific section in the doctor output.
  The doctor does not print "Devon: ready", so that line is **not**
  claimed here.

## Leftovers / honest gaps

* **Live-torch proof owed on a torch box.** This VM has no torch,
  so the merged torch paths are proven only by AST identity +
  stub-torch import identity. On a torch box, run
  `tests/test_slice50_vits_rvc_merge.py` un-skipped (the 5
  torch-gated tests: identity, call-site resolution,
  `convert_pad_shape` parity, `fused` scripted-vs-eager parity)
  plus a real RVC conversion and a real VITS synthesis. The
  `fused_add_tanh_sigmoid_multiply` decorator change (eager → 
  `@torch.jit.script` for the RVC path) is the one merge whose
  behaviour change cannot be executed here at all; the parity test
  exists precisely for that box.
* **The 22 nn.Module classes stay unmerged** (table above). Merging
  them would change checkpoint behaviour (different defaults,
  different forward signatures, different architectures — NSF vs
  Bert-VITS2). The slice-14 allowlist entries for those names
  remain valid and untouched.
* **`mathutils` (numpy mirrors), the two `TorchMoji` classes, the
  three STFT/mel backends, and the wrapper/bridge splits stay** —
  distinct by design, documented above.
* **Slice-14 doc missing.** `docs/CAPS_SWEEP_SLICE14.md` does not
  exist in this worktree or any sibling worktree searched; the
  slice-14 verdict survives only in
  `tests/test_slice14_duplicate_class_names.py`'s docstring and the
  allowlist notes. This doc cites those instead.
* **Pre-existing failure** (DiffSinger voicebank) is environmental,
  not caused by this slice.
* Merge 3 was edited into `train_utils.py` while the merge-2 test
  run was still executing (my error — the run's extra failure was
  the attribution hash, fixed afterwards, and the final full run
  re-verifies everything; the merge-2-only numbers are therefore
  not a clean isolation of merge 2, but the probe logs isolate the
  wiring per merge).
