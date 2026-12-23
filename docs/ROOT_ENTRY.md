# Root entry corporations

The top-level `nomorals/*.py` modules are the front door every
process pays for, so each is a complete corporation that stays
weightless: direction, surface, QA, metrics, recovery, learning,
docs and standalone proof — with lazy everything, so
`import nomorals` stays in the ~14 ms class and importing the
`nomorals.cli` façade imports nothing at all.

## The entry departments

- **`nomorals/__init__.py`** (department `entry`) — the package
  surface. Heavy organs (`family`, `location`, `offline`, the
  organ bus, tier-0 rollback) are PEP 562 lazy attributes:
  identical names, identical objects, paid for only by whoever
  touches them. First-touch loads are double-checked under a
  re-entrant lock, so parallel group/command lanes racing one
  attribute share one load; failures are named, counted and not
  cached (fix the cause, retry cleanly). `entry_status()`,
  `metrics()`, `health()` and `qa_self_check()` expose the
  measured evidence; `preload(parallel=True)` fans eager boot
  over worker lanes instead of serialising it.
  `NM_EAGER_ENTRY=1` is the owner's residency override.
- **`nomorals/__main__.py`** (department `main-entry`) —
  `python -m nomorals`. Exit-code contract: CLI code passes
  through, `KeyboardInterrupt` is 130, `BrokenPipeError` is 0,
  any other failure is one named line and exit 1
  (`NM_TRACEBACK=1` re-raises), a non-integer CLI return is a
  named failure. `NM_BOOT_TIMING=1` prints dispatch wall-time.
  `qa_self_check()` proves the contract against injected
  dispatchers without importing the CLI.
- **`nomorals/cli.py`** (department `cli-entry`) — the lazy
  compatibility façade over `nomorals.cmdline`. Every historical
  `from nomorals.cli import X` returns the identical object;
  first touch imports cmdline once, thread-safely.
  `surface()`, `preload()`, `metrics()`, `health()` and
  `qa_self_check()` complete the corporation.
- **`nomorals/version.py`** (department `version`) — the smallest
  corporation, below L1: stdlib-only, no I/O. One parser
  (`parse_version`) for every surface, correct prerelease
  ordering (`dev < alpha < beta < candidate < final` via
  `VersionInfo.sort_key`), `compare_versions` / `satisfies` for
  upgrade gates, standalone `python -m nomorals.version`.
- **`nomorals/bench.py`** (department `bench`) — `nm bench` /
  `python -m nomorals.bench`: specialist registry, pipeline,
  durable baseline + run history, honesty QA on claimed
  speedups, department speed proofs, standalone CLI.
- **`nomorals/organs.py`** (department `organs`) — the cross-organ
  event bus corporation; `python -m nomorals.organs selftest`.
- `nomorals/tier0_rollback.py` and `nomorals/museum_failures.py`
  are their own departments, documented with their organs.

## Learning, honestly labelled

Every entry outcome records into the shared department-learning
contract with true labels: success only on a clean load/dispatch,
errored on failure, interrupted/broken-pipe as their own slices.
The front door (`__init__`, `__main__`) records only when the
learning stack is already resident — it never imports the stack
just to open. `cli` and `version` record lazily on explicit
first-touch/QA paths. Owner off switches:
`NM_ENTRY_LEARNING=0`, `NM_MAIN_ENTRY_LEARNING=0`,
`NM_CLI_ENTRY_LEARNING=0`, `NM_VERSION_LEARNING=0`. Nothing here
gates, caps or filters anything; residency and verbosity are the
owner's call.

## Speed posture

No serial boot queue: lazy attributes load on first touch,
parallel lanes share one load per name, eager preload can fan
out, and load timings are measured in `lazy_load_stats()` so a
boot regression is evidence, not vibes. Capability never designs
down for speed — every profile gets the identical surface; only
residency and lane width adapt.
