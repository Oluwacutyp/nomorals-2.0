# CI gates (Echelon Wave 8)

Two checks that used to be advisory are gates now. Both live in
`nomorals.tools` — CI, the pre-commit hooks, and the tool registry all
call the same modules; there is one implementation of each gate.

**The one local gate command** (run before pushing; mirrors CI):

```sh
make gates
# = python3 -m nomorals.tools.ruff_ratchet
#   python3 -m nomorals.tools.error_scan --ratchet
#   python3 -m nomorals.tools.secret_scan
```

Optional: `pre-commit install` once per clone (`.pre-commit-config.yaml`
wires both gates as local hooks).

## 1. The ruff ratchet — lint debt only ever decreases

The repo carries a large standing ruff debt, so a hard `ruff check`
gate would be red forever and teach everyone to ignore CI. Instead,
`ruff-ratchet.json` (repo root) records the current findings **per rule
code**, measured with the ruff version pinned in
`.github/workflows/ci.yml`. The gate (`nomorals.tools.ruff_ratchet`)
fails when:

- any code's live count rises **above** its recorded ceiling (new debt);
- a rule code appears that the ratchet does not record (new debt class);
- a recorded ceiling is **higher** than the live count — debt was paid
  down but the ratchet was not tightened. The record must only ever
  shrink, in the same idiom as the layering test's grandfathered list.

Counts are only comparable for one toolchain (newer ruff adds rules),
so the ratchet records its ruff version; a run under a different
version reports `toolchain_drift` instead of a verdict. If ruff is not
installed the check reports `ruff_installed: false` — an explicit
"cannot measure", never a silent pass.

**Placement (claim #20):** the ratchet runs in its own `lint-ratchet`
job in `shared-ci.yml`, decoupled from the suite shards. It previously
ran as an early step in every shard, so its standing failure skipped
layering/error-scan/collection/suite entirely. The verdict remains
blocking and honest (no `continue-on-error`, ceilings unchanged);
decoupling only stops it from hiding the suite's verdict. The layering
contract is decoupled the same way into its own `layering` gate job
(it was the next in-shard blocker once the ratchet split landed), and
the remaining in-shard gate (collection) carries
`if: !cancelled()` so no gate failure can skip the offline suite; the
shard still fails if any gate fails.

**Paying debt down:** fix findings, then re-record and commit the
tightened ratchet with the fixes:

```sh
python3 -m nomorals.tools.ruff_ratchet --update
```

**Bumping the pinned ruff:** install the new version, run the ratchet —
it will report drift; re-measure deliberately (`--update` refuses under
drift against an existing record: edit the pin and delete/replace the
record in the same commit), and expect counts to move because the rule
set changed, not because the code did.

## 1b. The error-debt ratchet — swallowed exceptions only ever decrease

Standing error-handling debt gets the same treatment as lint debt.
`error-ratchet.json` (repo root) records ceilings for the error rules
of `nomorals.tools.error_scan`: **E101 (bare `except:`) stays 0**,
E102 (`except BaseException`) and E103 (swallowed `except: pass`) sit
at their measured counts, and E103 is additionally ceilinged **per
department** (first path component under `nomorals/`) so debt cannot
migrate between departments under a green total. Vendored voice trees
(`nomorals/voice/rvc_runtime`, `nomorals/voice/vits`) are excluded,
matching the old E101 step. The gate
(`python3 -m nomorals.tools.error_scan --ratchet`, its own
`error-ratchet (gate)` CI job) fails when any rule or department
rises above its ceiling, a department with E103 appears unrecorded, a
ceiling goes stale (paid down but not tightened), a file cannot be
parsed, or the recorded `scanner_version` drifts from the scanner.
Green is `ok_at_ceiling` — debt did not grow — **never "clean"**;
the verdict line always prints the standing debt.

**Paying debt down:** fix sites department by department, then
tighten in the same commit:

```sh
python3 -m nomorals.tools.error_scan --ratchet --update
```

`--update` is tighten-only: it refuses, writing nothing, if any live
count exceeds its ceiling — it can never bless new debt or raise a
ceiling. (A hand-edited raise in the JSON is caught by review, same
as the ruff ratchet; any ceiling increase needs an explicit ruling.)
Per-site shapes, in preference order: handle it (narrow the type, log
with `exc_info=True`, record/classify); `contextlib.suppress(Specific)`
where failure is genuinely expected (`suppress(Exception)` is the
same swallow in disguise — forbidden); a named sentinel the caller
checks; or a justified `# noqa: S110 - <reason>`. Shape-swaps
(`pass` → `...`/docstring/bare `return`) are gaming, not paydown.
E103 fixes also move ruff SIM105, so a tranche runs **both**
ratchets and tightens both records in the same PR, ceilings down
only. End state: E103 = E102 = 0 recorded at 0, and the gate becomes
the hard zero gate.

## 2. The committed-secret gate — and the disclosure playbook

`nomorals.tools.secret_scan` runs the repo's one secret-pattern battery
(`nomorals.security.audit_patterns` — the same patterns the security
auditor and the privacy scanner use) over every tracked file and exits
non-zero on any hit not in `.secret-scan-allowlist.json`.

An allowlist entry excuses **one exact hit** — path + pattern + SHA-256
of the matched value — with a written reason (documentation example,
test fixture, planted canary, format marker). A different value at the
same path still fails. Gate reports carry only the battery's redacted
form of a value, never the value itself.

**If the gate finds a REAL secret, allowlisting is not the response.**
The playbook (from the echelon post-mortem: their repos carried
production secrets for years because the scan was a warning):

1. **Rotate first.** Revoke/reissue the credential at its provider.
   Rotation outranks cleanup — history rewriting does not un-leak a
   value that was ever pushed.
2. **Purge.** Remove the value from the tree; if it reached a shared
   remote, purge it from history (e.g. `git filter-repo`) and
   force-push, knowing step 1 is what actually protects you.
3. **Publish the explanation.** A short note in the repo (and to anyone
   with repo access): what the credential was, when it was exposed,
   what was rotated, and when. Quiet fixes are how the next leak hides.
4. Only then, if the *shape* must remain in the tree (a fixture, an
   example), make it a non-secret — a documentation example value, or a
   probe assembled at runtime from concatenated parts. Test fixtures
   never carry full-format secret literals.

## 3. Landability scoring (advisory tool, comparable data)

`nomorals.tools.landability` scores a diff (`--base/--head`, or
`--patch-file`): 100 minus named deductions (no test file in the diff,
silent-failure shapes in added lines, oversized diff), with **hard
blocks** for touching the frozen `nomorals/storage/migrations.py`, the
owner-owned `nomorals/memory/persona.py`, or adding secret-shaped
lines. Reviewer annotations are echoed in the report and never change
the score — the tool measures the diff, not the commentary.

## 3b. Benchmark evidence — the `bench` job (non-gating)

The HybridExecutor true-speedup benches in `evidence/` run in their
own CI job (`bench` in `.github/workflows/shared-ci.yml`), not inside
the pytest shards — they measure wall clock. `evidence/run_benches.py`
runs `bench_speedup.py` (exit 1 when defaults miss 1.5x true speedup
against a serial baseline) and `bench_control_multiprocessing.py`
(proves the runner itself can parallelize, so a failure is the
executor's, not the hardware's). The job is non-gating: wall-clock
thresholds are host-sensitive. Promote it to a gate only once the
runner baseline is stable; until then a red bench job is a signal to
investigate, not a merge block.

## 4. Verify-then-install

`UpdateManager` verifies what a pull actually landed before the update
proceeds (`nomorals/os/verify_install.py`): HEAD equals the claimed
sha, the landed sha descends from the previous one, every object of
the landed tree is present, every changed file on disk hashes to its
HEAD blob, and no new blob exceeds 64 MiB. A failed verification undoes
the pull and aborts the update — a transport's success line is never
taken as proof of the resulting state. The verifier follows the
health-gate idiom: the production construction gets it by default;
scripted constructions (injected health gates, stubbed git seams) get
one only when they pass it explicitly.

## 5. The braindispatch census — a stale needs-brain flag fails the build

`tests/test_braindispatch_census.py` (slice 5) reproduces the §3
census from the live derivation and pins it: 418 rows from
`tests/fixtures/braindispatch/census_kinds_v4.csv` (380 kinds, the
two GENERIC kinds expanded per sub-verb), 378 matched, and the
mismatch set is exactly the 40 named misses. A new model-backed
organ that lands unflagged — or a walker regression that silently
flips a kind back to STANDALONE — fails the suite in whichever
shard collects the file. The same file pins the F4 job census
(6 needs-brain of the 19 named job tools) and the pulse
correction (the kind derives NEEDS-BRAIN and agrees with the
tool). The comparison is proven live by a tamper test that flips
one pinned expectation and asserts exactly that mismatch is
reported. When a deliberate census move is made, update the CSV
and the pinned set in the same commit, with each moved entry
named in the commit message.

Speed: the census test builds the registry once per process. In
CI the F3 disk cache (`$NM_HOME/cache/needs_brain_v1.json`) is
restored by the "Restore needs-brain derivation cache" step in
`.github/workflows/shared-ci.yml` (actions/cache v4.3.0, keyed on
the Python version + `hashFiles('nomorals/**/*.py')`) — an exact
hit makes the test warm (~10s). A cache miss is safe: the loader
validates the stored fingerprint and re-derives cold. Never set
`NM_NEEDS_BRAIN_CACHE=off` in CI.

## Personal-surface laws gate (2026-11-05)

`tests/test_surface_laws.py` pins the owner's personal-surface laws
as executable tests, after four live violations reached his own
WhatsApp self-chat while the laws existed only as prose (register
#27/#28/#32/#33): no internal narration (route parentheticals,
scaffold acks, report-back promises) crosses a personal-surface
send boundary; control commands never answer empty; an
owner-replied message/thread stays Devon's silence on every
surface; reply copy claims buttons only when buttons ride the
send (or the copy degrades to a working numbered fallback). The
module runs in `make gates`, in the pre-commit hooks, and in CI's
full unittest discovery.
