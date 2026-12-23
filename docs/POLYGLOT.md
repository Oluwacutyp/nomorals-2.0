# Polyglot fitness — right language per job

Stephanie's rule: **don't force Python; use whatever language the job
needs.** Rust/Go for hot paths, concurrency and bridges; TypeScript for
web; C/C++/CUDA for media/ML kernels; Python for orchestration. This
department (`nomorals/polyglot/`, wave 18) is the decision + plumbing
layer that makes that auditable and executable — not a rewrite mandate.
Python stays where it wins (orchestration, ML ecosystem, logic); hot
leaves move out behind one contract, with Python reference fallbacks.

Standalone: `python -m nomorals.polyglot [doctor|matrix|bench|json]`

## Audit evidence (base 62a9389d, grep over `nomorals/**/*.py`, 3817 files)

| Signal | Files | Reading |
|---|---|---|
| `json.loads` | 949 | JSON is everywhere; bulk scan is a hot leaf |
| `re.compile/findall` | 615 | text processing hot loops |
| `hashlib` | 417 | already C (OpenSSL) — don't move these calls |
| `numpy/torch` | 315 | ML: Python orchestrates, native executes |
| `subprocess` | 252 | process supervision wants a systems language |
| `ThreadPoolExecutor` | 164 | GIL-bound fan-out; queue slowness already flagged |
| `ffmpeg` | 162 | already native; CUDA filters where GPU exists |
| `sqlite3` | 116 | index scans are CPU leaves |
| `asyncio` | 65 | I/O concurrency present but minority |
| `ProcessPoolExecutor` | 7 | process parallelism barely used |

Existing polyglot reality (not starting from zero): C++ kernels in
`nomorals/native/` (vecsim/bpe/mlptrain/memextract, ctypes + Python
reference parity), Go bridges in `bridge/gobridge` +
`bridge/desktopbridge` (WhatsApp/desktop), JS bridges in `bridge/*.mjs`,
PHP/JS in `web/`. The gap was: no shared contract, no toolchain/
provision honesty layer, no parity matrix, and Python per-byte loops
(tokenize/hash/jsonl census) still running at Python speed.

## The contract: `nomorals.tool/1`

One JSON object per line on stdin → one per line on stdout (or the same
dicts in-process). Request `{contract,id,tool,args,deadline_ms?}`;
response `{contract,id,ok,result|error{code,message},impl{language,name}}`.
Error codes: `bad_request, unknown_tool, timeout, crashed, internal`.
Anonymous helpers are rejected (`impl` required); timeouts/crashes/
garbage become honest `ok=false` results so callers fall back instead
of dying. Schema + validator + subprocess runner: `contract.py`.

Route choice: **in-process** (ctypes C ABI) for per-call hot leaves,
**subprocess-contract** for batch jobs (note: one-shot Node helper
startup measured ~184 ms — batch, don't call per token), **bridge**
(long-lived daemon) for WhatsApp/scheduler fan-out, **service** for web.

## Shipped this wave: real C hot path + Node helper

`hotpath.py` + `native/hotpath.c`: `scan_text` (tokenize `[A-Za-z0-9_]+`,
FNV-1a/64 hash, unique count, checksum) and `scan_jsonl` (line census,
object lines, checksum) — the shape of token/hash/jsonl work repo-wide.
Python reference defines semantics and is the labelled fallback
(`impl="python-fallback"`); C kernel compiles on demand with the
detected `cc`, content-hash cached (source+flags+compiler version,
manifest re-hashed on hit — tamper = honest miss + rebuild).

Benchmark (this host, 4 MB deterministic corpus, best of 3, exact
integer parity re-checked): **Python ~5 MB/s vs C ~495 MB/s = ~95–108× across runs,
parity true.** Reproduce: `python -m nomorals.polyglot bench`.
Speedup is reported as `None`, never invented, when native is absent.

`helpers/scan.mjs` (Node) implements the same contract/tool and is
parity-tested live. `helpers/scan.go` and `helpers/scan.rs` are
source-complete equivalents, explicitly labelled **NOT built/verified**
on hosts without Go/Rust — they become real only when the toolchain
detector proves a compiler and parity tests run against them.

## Toolchains: detect honestly, provision by seam

`toolchain.py`: a language is installed only if the binary resolves
**and** its version probe succeeds. This host: python 3.12.3, cc/c++
13.3.0, node v24.22.1, ffmpeg 9.1 present; **go, rustc/cargo, tsc,
nvcc, java missing**. `provision()` returns a per-OS plan
(apt/brew/winget/rustup/npm) and, without an injected executor, runs
nothing and reports `not_executed` — a plan is never reported as an
install. With an executor, success is claimed only after re-detection
proves the binary works. Owner approval gates the executor; Devon
self-provisioning plugs in there without changing callers.

## Language-parity matrix

Full machine-readable matrix (18 rows: module × current × best-fit ×
route × status × evidence × rationale) in `matrix.py`; print with
`python -m nomorals.polyglot matrix`. Headlines:

- **Done:** native C++ kernels; Go WhatsApp/desktop bridges; this
  wave's C scan kernel.
- **Partial:** JS bridges → type as TS; ffmpeg/CUDA media; ML native
  runtimes under Python orchestration; bulk jsonl census (now) vs full
  parse (profile first); custom hash loops (not OpenSSL calls).
- **Planned (honest backlog, `gaps()`):** scheduler/lanes fan-out →
  Go bridge (many groups, per-conversation ordering, owner lane never
  queued — Python keeps policy); memory index/tokenizer leaves → Rust;
  web → TypeScript service; browser automation → TS; trading math →
  Rust kernels; execbox supervision → Go/Rust.
- **Keep Python:** LLM/agent/cognition orchestration, CLI surface.

`recommend(weights)` scores a workload profile (cpu, concurrency, io,
ecosystem, startup, safety, ml, web) against per-language affinities
and shows ranked arithmetic — e.g. cpu+concurrency+io → Rust/Go,
web+io+ecosystem → TypeScript, ml+ecosystem → Python. Affinities are
deliberate and reviewable in one table, not buried judgement.

## Gates / not claimed

- Go/Rust helpers unbuilt here (no toolchain) — parity unproven until
  provisioned + tested; CUDA unproven (no GPU/nvcc here).
- No registry/runtime wiring this wave (by design): callers adopt
  `scan_text/scan_jsonl`/contract explicitly; scheduler→Go is a plan,
  not a migration. Full-suite green not claimed; isolated tests:
  `tests/test_wave18_polyglot.py` (14 tests).
- Fallback is always available and labelled; native absence degrades
  speed, never correctness.
