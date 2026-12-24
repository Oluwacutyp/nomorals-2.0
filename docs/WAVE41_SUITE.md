# Wave 41 — Suite campaign: songrecon timeout root-fixed, queue classes closed

Base `e1bb75c0` (wave 40). Campaign state inherited:
**INCOMPLETE: 26/156 chunks, 374/2,279 files, 7,750 executed,
7,597 passed, 124 failed, 0 errors, 29 skipped**; timeout
`shard0-chunk008` (3 dots in 600s under parallel contention;
isolated bisect: chat_jobs 17/7s, maps_agent 28/45s,
songrecon_bench >90s at 8 dots — the root). Full-suite green
remains owed and is not claimed; this wave root-fixes the
timeout file and named queue classes so the next resume can
pass chunk008 instead of timing out on it.

## Songrecon: measured root, exactness-preserving speed

Component timing before: synth 18s 0.53s, add-track ~1s,
clean match 0.17s, **negative match 5.28s, sped-up match
5.10s**. Profile: rate retry ran `consider` 30 times (adjacent
coarse centres share refine rates — 0.91 probed from both
0.90 and 0.92); Hann window recomputed per frame (4096 cos);
numpy probe imported per frame; per-frame rfft; pure-Python
resample/peaks/pairing; per-hash SQL (32k queries per match);
bench re-fingerprinted the query for rank and match.

Fixes (`nomorals/audio/fingerprint.py`,
`nomorals/audio/songrecon_bench.py`), all exactness-checked
against the scalar law before landing:

- Rate-retry dedupe: 22 unique rates, not 30 considers.
- Cached numpy probe + Hann windows; batched STFT (one rfft
  over sliding-window frames); `_frames_array` avoids the
  list round-trip.
- Vectorized resample (same per-element formula, cached
  index), constellation peaks (same first-local-maximum law:
  772 peaks identical, magnitude diff 0.0), hash pairing
  (5,190 / 1,722 hashes identical), bench render + WAV write
  (RNG draw order and trunc/clip preserved; noise fixture
  realization unchanged — calibration statement untouched).
- Batched hash-occurrence SQL (`IN (...)` chunks, rowid
  order, identical per-hash lists); numpy voting twin with
  scalar fallback (exact dict equality on clean/negative/
  sped/full-track queries); query fingerprinted once, shared
  between rank and match (`_hashes=`).

Result: negative match **5.28s → 0.71s**, sped match
**5.10s → 0.69s**; `test_d24sr2_songrecon_bench.py` 10
passed, slowest quick-benchmark test **94.84s → 54.30s**
(final verification run; whole songrecon file green with
cmdsilence in 103.8s combined) (was >90s at 8 dots isolated, and
the chunk timed out at 600s under contention). Remaining
hot spot is the fixture's `random.gauss` noise — deliberately
not changed, because the measured calibration statement is
tied to that realization.

## Queue classes root-fixed (not quarantined)

- **cmdsilence** (`test_cmdsilence_owner_commands.py`, 10/10):
  scratch verify dir now created by the fixture; recording
  adapter records chats; peer-deferral window syncs when set
  after registry creation. Two real roots: (1) parity private
  delivery left the `ephemeral_reply` stamp on the message,
  so the room pointer was DM-routed and the group stayed
  silent — stamp now cleared when `private_delivered`, pointer
  lands in the room, full answer stays private, exactly once
  each; (2) S6 dead-sweeper cycle sweep was blocked by the
  proven-down gate with no evidence established — the test
  now establishes proven-down explicitly (the gate itself is
  correct: a merely-unproven bot re-arms, never doubles).
- **materialcraft**: upstream clone absent on this box —
  attribution pins skip by name instead of failing; tool
  registry context carries capabilities (deny-closed registry
  was refusing before action validation); attribution
  assertion honest about absence (verified 0 / skipped ≥22).
- **slice7 error ledgers**: maps `failures.py` is a delegating
  seam (journals into core, binds no Store) — census/hard-cap
  scans skip delegating seams by their import shape; museum
  ledger lives in `museum_failures/ledger.py` — scan now
  includes `*_failures/ledger.py` packages.
- **gapfix trade/gstatus**: no failures on re-run.

## Tests

`tests/test_wave41_suite.py` — 22-unique-rate law,
numpy/scalar peaks+hashes exactness, numpy/scalar ranking
exact equality + shared-fingerprint rank/match. Plus the
queue files above green (cmdsilence full file; slice7 +
materialcraft with 1 named skip).

## Owed (named, not claimed)

Campaign resume on the wave-41 tree (chunk008 must pass
under contention, not just isolated), remaining ~124-failure
queue beyond the classes above, full-suite green. Nothing
here is green at suite scale and nothing is claimed green.
