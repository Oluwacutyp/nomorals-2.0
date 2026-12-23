# Native Department (`native`)

The `native` department is the C++ accelerator corporation: four
kernels with pure-Python reference fallbacks, biometric approval,
parallel build/provision, parity verification, and recovery — the
owner's override preserved at every layer.

## Specialists (`native` pipeline)

| Specialist | Module | Responsibility |
|---|---|---|
| vecsim | `nomorals.native` | top-k cosine search, runtime SIMD dispatch |
| mlptrain | `nomorals.native` | MLP batch forward/backward + SGD |
| bpe | `nomorals.native` | BPE trainer/encoder, merge-order parity |
| memextract | `nomorals.native` | heuristic memory extraction |
| biometric | `nomorals.native.biometric` | Termux fingerprint, lockout ledger |
| build_provision | `nomorals.native` | parallel compile, compiler provision, backup/restore |
| fallback_reference | `nomorals.native` | pure-Python parity oracle, always answers |
| corporation | `nomorals.native.department` | batch lanes, verification, quarantine, metrics, QA, proof |

Pipeline: detect → build/provision → load → verify → serve →
learning → qa.

## Honest verified / unverified (`native`)

- Loaded is not verified. `verify_kernels()` runs each kernel
  against its Python reference in parallel lanes: measured
  agreement `verified=True, ok=True`; measured disagreement
  `verified=True, ok=False` and quarantines that kernel to the
  reference (owner `reset_kernel` / forced rebuild always wins).
- Missing/quarantined kernel: `verified=False` UNVERIFIED, recorded
  as pending evidence, never as verification, never blocking.
- Benchmark fallback agreement is `unverified`, never flattered.
- No compiler / provision route blocked: `denied` (access path).
  Permission (biometric) is never recorded as success.

## Speed (`native`)

Batch lanes (`topk_batch` with one shared packed matrix,
`dot_batch`, `normalize_batch`, `bpe_encode_batch`, `mem_batch`)
fan out with input-order results; builds, info probes and parity
verification run concurrently. Lane width is profile-aware with
unlimited owner override `NM_NATIVE_WORKERS` (`0` = unlimited).
Capability is invariant across profiles; speed comes from
architecture, never design-down.

## Recovery (`native`)

Failed force-rebuilds restore the previous working library;
partial builds re-probe the targets that did build; quarantine +
reset; `NM_NATIVE_LIB_DIR` alternate library directory for
standalone/recovery builds; atomic provision and metrics records
(durable snapshot under `$NM_HOME/native/`).

## Standalone proof (`native`)

```bash
python -m nomorals.native demo    # QA + isolated build + parity
python -m nomorals.native doctor  # QA + health
python -m nomorals.native health
python -m nomorals.native verify
python -m nomorals.native json
```

Demo builds all four kernels into an isolated temp library dir
(when a compiler exists) and parity-verifies them — no credentials,
no network, package tree untouched. Without a compiler the build
leg is honestly `unverified`.
