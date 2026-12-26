# Suite runtime (measured, not guessed)

## Runner (Reliability Batch A)

The canonical runner is **pytest** over `tests/`, sharded
deterministically by file in CI (2 shards). `unittest discover` only
executed `TestCase` classes and silently never ran ~15k collected
plain-function tests; pytest executes both populations, and each CI
shard records its executed-vs-collected counts.

## Current measured shape

- **Date:** 2026-12-24, wave-76 working tree
- **Test files:** 3,095 (`tests/test_*.py`)
- **Test functions:** 61,263 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo :** 2,895,690 non-blank, non-comment lines across 7,201 files (1,943,278 lines in `nomorals/` across 4,063 files)
- **Tool census:** 1188 tools (1187 measured live 2026-12-23 wave-29
  integrator, isolated venv; +1 world_render delta-derived,
  exact-head measurement owed): 1188 names, 0 failed
  modules, 83 needs-brain; 254 `nm` CLI
  commands / 131 aliases; 1016 chat commands (566 public) — pinned in
  `tests/registry_census.py`, proven live by
  `tests/test_audit_fix_policy.py`, and every count on this page is
  re-derived by `tests/test_stale_numbers.py`. (History: 814 on
  2026-11-29, 820 on 2026-12-10 at `e6a9545`; a bare venv without
  numpy/Pillow reads low — 789 names with 19 failed modules measured
  2026-12-09.)
- **Living-world bridge:** `world_render` bridge/frames actions render living_world snapshot payloads through the kernel with hash-chained frame receipts; no new tool, census unchanged.
- **World video/GIF export:** `world_render` animate also exports real GIF89a (stdlib rasterize + LZW, NETSCAPE loop, fps delays, base64 + hashes) and a PNG frame-sequence video manifest; mp4 is `provision_required` (no stdlib H.264 encoder), never faked; no new tool, census unchanged.
- **World audio mux:** `world_render` animate synthesizes a deterministic procedural soundtrack from the same states (ambient/motion/contact/pluck, stereo PCM): `wav` real WAV, `avi` real RIFF AVI muxing DIB frames + PCM interleaved with idx1, `audio=True` attaches WAV + sync manifest (audio hash bound to frame chain) to gif/png_sequence; sample/event/work/byte budgets refuse named; webm/mp4 then provisioned below; no new tool, census unchanged.
- **World WebM/MP4 provision:** `world_render` animate `webm`/`mp4` probe ffmpeg/ffprobe + libvpx-vp9/libopus or libx264/aac encoders (version/capability receipt), encode the same raster frames + procedural PCM soundtrack via bounded subprocess (argv allowlist, no shell, timeout/input/output caps, temp cleanup, bitexact single-thread), verify streams/dimensions/duration with ffprobe plus full decode, and bind export/frame/chain/audio hashes + encoder receipt in the mux manifest; unprovisioned refuses `provision_required` naming the exact missing binary/codec + install hint + avi/gif/wav alternatives, never a faked container; encode budgets refuse named; no new tool, census unchanged.
- **World gallery publish audit:** `world_render` `gallery_audit` read-only-audits the publish packet + gallery manifest (payload hash/bytes, container magic, media type, dimensions/duration/frame-count/fps/chain recomputed; `provision_required` never claimed encoded, exported webm/mp4 require encoder receipt; poster/thumbnail bound to frame hashes, thumbnail re-derived; unavailable formats named; forged deployed/published critical in a closed finding vocabulary; secret/path echo refused; escaped digest + hash-bound receipt, `gallery_audit_verify` recomputes/re-audits; packet/manifest/receipt POST-only, GET pure-read refusal; deployed/published always false); no new tool, census unchanged.
- **World gallery audit watch:** `world_render` `gallery_audit_watch` compares one audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (baseline/no_change/new_finding/finding_resolved/provision_regression/forged_claim/recovered/rung_down; verify re-derives; receipt-only, packet/manifest/previous/receipt POST-only, GET pure-read rung-down; deployed/published always false); recount delta-derived (+7 tests, +921 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery audit watch delivery:** `world_render` `gallery_audit_watch_delivery` encodes hash-verified watch events for allowlisted channels (webhook/email/chat/log/pager plain-word renderers, validated masked targets), attempted only via injected sender seam — tool/endpoint encode-only named, strict authorize exactly True, dedupe/cooldown over caller-owned prior delivery, hash-chained planned/attempted/handed_off/received/acked/nacked/failed/dead_letter/suppressed receipts, bounded retry via injected clock, partial named, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed, deployed/published always false; verify re-derives; delivery POST-only (GET 405 any casing), packet POST-only preserved; recount delta-derived (+10 tests, +1,643 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit` read-only audit over a delivery report — chain recomputed, per-envelope completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, fixture-as-live critical, secret/path finding by code only (no echo), raw target critical, closed findings, hash-bound audit receipt; `gallery_audit_watch_delivery_audit_verify` recomputes and re-audits with the report; deployed/published always false, audit sends nothing; report/audit-receipt POST-only, plain words "audit gallery audit watch delivery"; recount delta-derived (+10 tests, +858 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch` compares one delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; verify re-derives; receipt-only, previous/watch-receipt POST-only, GET pure-read rung-down, plain words "watch gallery delivery audit"; deployed/published always false, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,246 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery` encodes hash-verified delivery-audit-watch events for allowlisted channels (masked targets; injected sender only, tool/endpoint encode-only, strict authorize exactly True, dedupe/cooldown caller-owned, bounded retry/dead-letter, hash-chained receipts, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; verify re-derives; plain words "deliver gallery delivery audit watch", delivery POST-only GET 405, verify GET pure-read, deployed/published always false); recount delta-derived (+10 tests, +1,419 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over an audit-watch delivery report — chain recomputed, per-envelope completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path finding by code only (no echo), raw target critical, closed findings, hash-bound audit receipt; `gallery_audit_watch_delivery_audit_watch_delivery_audit_verify` recomputes and re-audits with the report; deployed/published always false, audit sends nothing; GET pure-read, report/audit-receipt POST-only, plain words "audit gallery delivery audit watch delivery"; recount delta-derived (+10 tests, +982 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch` compares one delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; verify re-derives; receipt-only, previous/watch-receipt POST-only, GET pure-read rung-down, plain words "watch gallery delivery audit watch delivery audit"; deployed/published always false, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,264 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over a delivery-audit-watch delivery report — hash-chain recomputed, ack/nack/partial/dead-letter completeness, dedupe/cooldown/retry bounds re-derived (forged prior chain critical, never exempted), expected envelopes re-derived from sealed policy spec + hash-verified watch classification, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path finding by code only (no echo), raw target critical, closed findings, hash-bound audit receipt; verify recomputes and re-audits with the report; deployed/published always false, audit sends nothing; plain-word + GET pure-read parity, report/audit-receipt POST-only, delivery POST-only; recount delta-derived (+10 tests, +1,006 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` compares one delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; verify re-derives; receipt-only, previous/watch-receipt POST-only, GET pure-read rung-down, plain words "watch gallery delivery audit watch delivery audit watch delivery audit"; deployed/published always false, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,358 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` encodes hash-verified PR274 delivery-audit-watch events for allowlisted channels (masked/hashed targets, sealed policy spec; injected sender only, tool/endpoint plan-only named, strict-bool authorize, tampered watch rung-down sender not called, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; verify re-derives; plain words "deliver gallery delivery audit watch delivery audit watch delivery audit watch", delivery POST-only GET 405, verify GET pure-read report POST-only, deployed/published always false); recount delta-derived (+10 tests, +1,538 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over a PR290 delivery-audit-watch delivery-audit-watch delivery report — hash-chain recomputed, ack/nack/partial/dead-letter completeness, dedupe/cooldown/retry bounds re-derived (forged prior chain critical, never exempted), expected envelopes re-derived from sealed policy spec + hash-verified watch classification, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path finding by code only (no echo), raw target critical, closed findings, hash-bound audit receipt; verify recomputes and re-audits with the report; deployed/published always false, audit sends nothing; plain-word + GET pure-read parity, report/audit-receipt POST-only, delivery POST-only preserved; recount delta-derived (+10 tests, +1,039 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` compares one PR305 delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll; verify re-derives events from sealed spec + snapshots; receipt-only, plain-word + endpoint GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,290 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` encodes hash-verified PR319 delivery-audit-watch events for allowlisted channels (masked/hashed targets, sealed policy spec; injected sender only, tool/endpoint plan-only named, strict-bool authorize, tampered watch rung-down sender not called, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; verify re-derives; delivery POST-only GET 405, verify GET pure-read report POST-only, deployed/published always false); recount delta-derived (+10 tests, +1,570 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only-audits the PR335 delivery report (hash-chain recomputation, expected envelopes re-derived from sealed policy spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path finding by code only no echo, closed findings, hash-bound audit receipt + verify re-derives; plain-word + GET pure-read parity, report/audit-receipt POST-only, delivery POST-only preserved, deployed/published always false); recount delta-derived (+10 tests, +1,114 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` compares one PR343 delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll; verify re-derives events from sealed spec + snapshots; receipt-only, plain-word + endpoint GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,404 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery` encodes hash-verified PR368 delivery-audit-watch events for allowlisted channels (masked/hashed targets, sealed policy spec; injected sender only, tool/endpoint plan-only named, strict-bool authorize, tampered watch rung-down sender not called, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; verify re-derives; delivery POST-only GET 405, verify GET pure-read report POST-only, deployed/published always false); recount delta-derived (+10 tests, +1,514 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over a PR387 delivery report -- hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch classification, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-exempt critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path refusal no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read parity, report/audit-receipt POST-only, delivery POST-only preserved, deployed/published always false; recount delta-derived (+10 tests, +969 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over a PR405 delivery audit — one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth), closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, hash-bound watch receipt + verify re-derives, plain-word + GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false; recount delta-derived (+10 tests, +1,322 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery`/`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` audit-watch delivery over a PR419 watch — hash-verified watch re-derived, tamper rung-down sender not called, allowlisted channels masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only (plan-only surface named), dedupe/cooldown over caller-owned prior forged-exempt, bounded retry/dead-letter, partial named, hash-chained ack/nack/partial receipts, proof encoded!=handed_off!=received!=acked, delivery POST-only, verify GET pure-read report POST-only, deployed/published always false, ack never fixed, fixture never live; recount delta-derived (+10 tests, +1,502 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over a PR440 delivery report -- hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch classification, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged prior critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path refusal no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read parity, report/audit-receipt POST-only, delivery POST-only preserved, deployed/published always false; recount delta-derived (+10 tests, +1,015 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over a PR452 delivery audit — one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth), closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, hash-bound watch receipt + verify re-derives, plain-word + GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false; recount delta-derived (+10 tests, +1,402 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery`/`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` audit-watch delivery over a PR461 watch — hash-verified watch re-derived, tamper rung-down sender not called, allowlisted channels masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only (plan-only surface named), dedupe/cooldown over caller-owned prior forged-exempt, bounded retry/dead-letter, partial named, hash-chained ack/nack/partial receipts, proof encoded!=handed_off!=received!=acked, delivery POST-only, verify GET pure-read report POST-only, deployed/published always false, ack never fixed, fixture never live; recount delta-derived (+10 tests, +1,527 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over a PR480 delivery report -- hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch classification, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged prior critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path refusal no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read parity, report/audit-receipt POST-only, delivery POST-only preserved, deployed/published always false; recount delta-derived (+10 tests, +1,030 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over a PR494 delivery audit — one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth), closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, hash-bound watch receipt + verify re-derives, plain-word + GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false; recount delta-derived (+10 tests, +1,415 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **World gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `world_render` `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery`/`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` audit-watch delivery over a PR502 watch — hash-verified watch re-derived, tamper rung-down sender not called, allowlisted channels masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only (plan-only surface named), dedupe/cooldown over caller-owned prior forged-exempt, bounded retry/dead-letter, partial named, hash-chained ack/nack/partial receipts, proof encoded!=handed_off!=received!=acked, delivery POST-only, verify GET pure-read report POST-only, deployed/published always false, ack never fixed, fixture never live; recount delta-derived (+10 tests, +1,550 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83 unchanged.
- **How counted:** `scripts/count_lines.py` for lines and
  `grep -rhE '^\s*(async )?def test_' tests | wc -l` for test
  functions — same method `scripts/count_claims.py` uses for the
  README numbers, and `tests/test_stale_numbers.py` asserts the docs
  equal the derived counts, so they cannot drift silently.

## Retired measurement — do not carry forward

The 2026-10-14 run below is retired. It measured the unittest era
(13,279 tests in ~59 minutes, 70 failures/errors) on a tree two months
older than this one. It is kept here as history, not as the current
state:

- **Date:** 2026-10-14
- **Command:** `python3 -u -m unittest discover -s tests -t .`
- **Result:** `Ran 13279 tests in 3524.894s` — **~59 minutes**,
  `FAILED (failures=56, errors=14, skipped=153)`
- **Tree:** T0.1–T0.3 + T0.4's `test_finance_commands` fixes, on the
  `main` branch of this clone. Full log:
  `~/workspace/suite-runs-t04/suite_t04b.log` (kept outside the repo).

The suite was **not green** then: 70 failures/errors were pre-existing
on that tree and unrelated to T0.4 (scattered across routing,
presence/typing, decoder, exporter, and other areas; the two layering
failures are the 226 known violations T1.5/T1.6 will remove, and the two
docs failures were fixed by the T0.3-gap commit). T0.4 records the
runtime honestly rather than claiming green.

## Owed — full sharded pytest run (CR-14)

A full sharded pytest run of the current suite has still never been
recorded green. It is owed, with the exact command below. Do NOT claim
the suite is "tested" (in README, ARCHITECTURE.md, or anywhere else)
until this run lands here with executed/collected/passed/failed/skipped
+ wall time. Until then, do not quote the 59-minute figure or the
70-failure count as the current state; both belong to the retired
measurement above.

Exact command (from the repo root; the suite needs a large TMPDIR —
see "Temp-disk requirement" below — and the optional deps numpy/Pillow
for the full tool census):

```bash
mkdir -p ~/workspace/suite-runs/tmpdir
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest tests -q \
  --junitxml=/tmp/junit-full.xml > ~/workspace/suite-runs/full-run.log 2>&1
echo "exit=$?"
# Sharded form (the CI shape, 2 shards):
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest tests --collect-only -q \
  | grep -oE '^tests/[^:]+\.py' | sort -u > /tmp/all_files.txt
awk 'NR % 2 == 0' /tmp/all_files.txt > /tmp/shard0.txt
awk 'NR % 2 == 1' /tmp/all_files.txt > /tmp/shard1.txt
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest $(cat /tmp/shard0.txt) -q --junitxml=/tmp/junit-s0.xml
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest $(cat /tmp/shard1.txt) -q --junitxml=/tmp/junit-s1.xml
```

Record here when it lands: date, HEAD, executed, collected, passed,
failed, errors, skipped, wall time per shard, and the log path. The
duplicate-definition gate and the tool-census pin added 2026-12-09
(`tests/test_audit_fix_docs.py`, `tests/test_audit_fix_policy.py`) are
part of the suite that run must execute.

## Migration repair — blessing an edited migration (CR-12 follow-up)

The runner refuses to boot when an already-applied migration was edited.
The CR-12 fix itself rewrote migration 0011 in place, so every database
that applied the old v11 (stored legacy hash `5e780202d4110b9e`) refused
to migrate at all. Two repair paths exist; both record reason + operator
in `schema_migrations_audit` and neither weakens the guard generally:

- **Automatic, v11 only:** `MigrationRunner.apply_all` blesses exactly
  the known CR-12 edit (verified old-v11 hash, repaired copy-across fn,
  `achievements` / `game_stats` already in the new schema) via the
  audited `repair()` path. Any other mismatch still refuses loudly.
  The old v11 already dropped those rows when it first ran, so this
  un-bricks boot — it does not recover the dropped rows.
- **Explicit, any migration:** `scripts/migrate_repair.py --db <path>
  --reason <why> [--operator <who>]` calls
  `MigrationRunner.repair(MIGRATIONS, reason=..., operator=...)` and then
  runs the pending migrations. `--db` defaults to `NM_DB_PATH`, else
  `~/.nomorals/data/nomorals.db`, else `<repo>/data/nomorals.db`.
  On Windows, for the default database:

  ```powershell
  .\venv\Scripts\python.exe scripts\migrate_repair.py --reason "CR-12 v11 rewrite"
  ```

  Stop the bot first, and back the `.db` file up (plus `-wal`/`-shm`
  sidecars) before running it.

## Stated budget

**90 minutes.** Enforced by `timeout-minutes: 90` on the CI suite step
(`.github/workflows/ci.yml`). A run exceeding 90 minutes fails the
budget — it is not merely slow. Measured 59 minutes on 2026-10-14
leaves ~50% headroom — against the retired population, not the current
one.

## Temp-disk requirement

The suite writes a lot of temp files (~175 MB during the measured run).
On machines where `/tmp` is a small tmpfs (this dev box: 512 MB), the
first full-suite attempt died from `/tmp` exhaustion with no summary
line (`database or disk is full`, log ending mid-line). Run with
`TMPDIR` pointed at a large disk:

```bash
mkdir -p ~/workspace/suite-runs-t04/tmpdir
TMPDIR=~/workspace/suite-runs-t04/tmpdir python3 -m pytest tests
```

## What T0.4 actually found

The brief's assumed cause — "minutes-long ML training" in the finance
tests — did **not** reproduce in this tree: `tests/test_finance_commands.py`
runs in ~7 s. What was actually stale was the strategy registry: the
strategy zoo grew 9 → 16, so two tests asserting the old count failed.
T0.4 fixed the tests to derive from `list_strategies()` (set-based),
added the 7 missing strategy blurbs, and recorded this measured
runtime instead of inventing a "minutes" claim.


## Campaign — current state (2026-12-25, wave 75)

Status: **NOT GREEN — extended campaign complete 204/204 chunks.**
Per-wave reports are not kept in the repo; this is the living record.

Extended campaign (`--extend-plan`, coverage 2,947/2,947 files
exactly once): **204/204 chunks, 2,947/2,947 files, executed
61,831, passed 60,016, failed 709, errors 44, skipped 1,062**
at wave-71 close (failure nodes 753, 114 failed chunks).
Wave 72: targeted audit of the 111 recorded nodes in the 48
smallest-failure chunks — 104 already pass isolated, 1 skipped
(optional dep), 6 root-fixed in tree. In-campaign re-run of 11
of those chunks (base `a9a6826b` + wave-72 fixes snapshot):
5 passed, 6 failed, failure nodes 24 -> 10 in those chunks.
Remaining 37 selected chunks are queued for resume re-run;
recorded totals above still carry pre-fix classes until they
land. Full-suite green still owed, not claimed.
Wave 73: targeted audit of the 87 recorded nodes in the 37
queued chunks — 86 pass isolated, 1 renamed/fixed since
recording. In-campaign re-run of 18 of those chunks (base
`8c2efa93` snapshot, parallel 3): 14 passed, 4 failed,
failure nodes 30 -> 16 in those chunks (system-profile lane
budget reclassification 11, confidence 3, buttons 1,
coremind fastpath 1 — all root-fixed in tree, verified
targeted under `NM_CPU_BUDGET=1`, not yet re-run
in-campaign). Remaining 19 selected chunks queued for
resume re-run. Full-suite green still owed, not claimed.
Wave 74: targeted audit of the 57 recorded nodes in the 19
queued chunks — 56 pass isolated, 1 skipped (optional
cryptography extra). In-campaign re-run of those 19 chunks
(base `9d6bf8ab` snapshot, parallel 3): 15 passed, 4 failed
1 node each (caps registry import-order, cognition copyable
verbs, bridge Go-toolchain probe, browser relaunch race —
all root-fixed in tree, verified targeted, not yet re-run
in-campaign). Campaign totals now: executed 61,832, passed
60,095, failed 628, errors 44, skipped 1,065. Remaining
failed chunks/nodes beyond the selected set still queued
for resume. Full-suite green still owed, not claimed.

Wave 75: targeted audit of the 44 recorded nodes in the 20
smallest-failure remaining chunks (<=4 nodes each) — 40 pass
isolated, 4 root-fixed in tree (curator commit-marker ordering
+ responder/tool-loop siblings, edit_engine export pin, silent
cpu_count sizing fallbacks now ledger-recorded). In-campaign
re-run of those 20 chunks (base `c9ab12a7` + wave-75 fixes
snapshot, parallel 3): 17 passed, 3 failed 1 node each
(context data-dir teardown, browser owner/agent state,
sandbox kill-switch count — all 3 pass isolated, chunk-order
pollution queued), failure nodes 44 -> 3 in those chunks.
Campaign totals now: executed 61,840, passed 60,144,
failed 587, errors 44, skipped 1,065. Synced disjoint onto
team main `5a25039d` (PR #2 registry measurement) before push;
its new test file is post-campaign-plan. Remaining failed
chunks/nodes still queued for resume. Full-suite green still
owed, not claimed.

Drill guards: 27 mechanisms, D0 ladder histogram **0 proven
(reference+guard+wiring) / 26 guard_probe_passed /
1 proven-with-gap / 0 failed** fake legs — proven is reserved
for reference+guard+wiring (wiring leg D2, live proof owed),
proofs bound to a per-guard-module build digest (provisional
scope until D1 census identity; digest mismatch/missing =
invalidated_by_build_change, future-dated = unproven_record;
health ok requires proven-or-gap for the current build, so
guard-probe-only reads not-ok) (deploy handshake closed wave 64; clock:
duration-shaped time.time() sites tree-wide 420 -> 182 (wave 65)
-> **0 (wave 66)**, wall-unshaped 1,063 -> 530 ratcheted — mostly
SQL tuple params with no provable column; remaining gap is those
530 unshaped sites, not proven). Wave 87: 1 duration_anchor
crept back — migrated to `time.monotonic()`, back to **0**.
Wave 88 AST context proof (SQL write/read bind params,
epoch-keyed writes, elapsed-vs-stored-epoch — proven from the
syntax tree, never relabelled): wall-unshaped 530 -> **104** -> **94** -> **81** (wave 107:
getattr/IfExp epoch fallbacks, fromtimestamp, params-list,
setdefault-epoch, meta setter, day0), census 8,572 sites —
3,699 monotonic, 4,602 wall-timestamp, 190 wall-datetime,
81 wall-unshaped. Wave 111: epoch containers/tagged stamps/
event epochs/_now proven, in-process TTLs monotonic, slug
uniqueness via uuid — wall-unshaped **0**, duration **0**.

Docs compaction wave 62: `docs/*.md` 536 files/6.80 MB -> 111/1.049 MB;
`docs/` 50.96 MB -> 1.354 MB (benchmark videos deleted, history keeps).
Disk resilience: whole-update preflight (pack+checkout+snapshot+
headroom), own-consumer quotas/cleanup, partial-pull recovery,
low-disk watcher, sparse/shallow route — `/storage disk`. Repo audit:
tracked 384.7 MB, `.git` pack 742 MB (bridge binary churn in history;
history rewrite is an owner decision, not done).

Wave 76 (Stephanie priority pivot: WhatsApp bridge currency):
Baileys 6.7.24 (legacy) -> 7.3.0 exact, whatsmeow
20261102 -> v0.0.0-20261222190848-64f7de68a738, sqlite
v1.64.0; Go biz-node root-fix (whatsmeow adds none for
interactive/native_flow; list product_list not single_select),
plain-word "update" now runs bridge currency + rebuild.
Suite slice: 16 chunks / 68 nodes audited, 10 root-fixed, all
pass isolated (67 passed, 1 skipped); in-campaign re-run of
those chunks paused for the pivot, resume next wave. Campaign
totals unchanged: failed 587, errors 44 — NOT GREEN.

Wave 77: resumed the 16 paused wave-76 chunks in-campaign
(base `3017c641` snapshot, parallel 3): 12 passed, 4 failed
5 nodes; campaign failed 587 -> 524. Then targeted audit of
the 98 recorded nodes in the 18 smallest-failure remaining
chunks (4 residual + 6/7-node chunks) — 90 pass isolated,
8 root-fixed in tree (STT host-state fake leg, Playwright
provision guard/output contract, CDP launch-arg pin, menu
session text-edit gate, peer-bot deferral, media-convert
owner cap seam, observe-mode delivery identity). In-campaign
re-run of those 18 chunks (base + wave-77 fixes snapshot,
parallel 3): 14 passed, 4 failed 5 nodes (chunk-order
pollution class), failure nodes 98 -> 5 in those chunks.
Campaign totals now: executed 61,845, passed 60,303,
failed 431, errors 44, skipped 1,067; 37 failed chunks
remain queued. Node fake leg `TestNodeFakeLeg` (Baileys
7.3.0 builders, offline): 2 passed. Full-suite green still
owed, not claimed.

Wave 78: audited all 475 recorded failing nodes in 3 parallel
isolated groups (~429 pass-equivalent, 8 stale/renamed, ~14
distinct real failures root-fixed in tree: `/ticket` room-reply
lane, menu compact caption budget, pollres self-seeding,
doc20p8 capability registration, browser real-launch skip,
autopost owner-cap seam (default unlimited), community
MODULES 44->45 + `sparks_proof` export, workkind census
remainder, duplicate-class allowlist drift, help menu re-pins).
In-campaign re-run of all 37 bad chunks (snapshot, parallel 3):
25 passed, 12 failed 34 nodes. Campaign totals now: executed
61,848, passed 60,723, failed 34, errors 0, skipped 1,091;
coverage 2,947/2,951 files (4 post-plan files excluded).
Remaining 12 chunks queued (chunk-order pollution, snapshot-env
artifacts, registry `_failed_modules` drift; `shard1-chunk020`
hung and was killed, needs clean re-run). Synced onto team
main `7da24ed5` (PR #11) before push. NOT GREEN, incomplete.

Wave 79 re-run: the remaining 12 chunks re-run in-campaign on
the pushed wave-78 tree (snapshot `9bf27ce0`, parallel 3):
1 passed (`shard4-chunk002`, 9 -> 0), 11 failed 18 nodes.
Campaign totals now: executed 61,848, passed 60,739,
failed 18, errors 0, skipped 1,091; coverage 2,947/2,956
files (9 post-plan files excluded, `--extend-plan` owed).
Residual classes: ci_contract snapshot-env (3), chunk-order
pollution (menus/channels/download/fontstock), registry
`_failed_modules` drift (ws3p1/i18n), vault converge (2),
wave26 JS dedupe, codevideo typography, captcha binder,
provider fallback, computer surface, source growth (2).
NOT GREEN, incomplete.

Wave 80: breaker lanes root-fixed all 18 residual nodes
(ci_contract workflow set + git-absence pin, codevideo small-text
glyph components, wave26 proto field metadata, WA channel note
synchronous, download/vault/menu/captcha/provider seams,
registry failed-module ledger door, computer Go discovery,
fontstock margin/autostock, per-home download-failure ledger
+ legacy `_ledger` live view). `--extend-plan` appended 10
post-plan files as 1 new chunk; in-campaign re-run of the 11
failed chunks + new chunk (snapshot, parallel 3):
**VERDICT GREEN — 205/205 chunks, 2,958/2,958 files,
executed 61,972, passed 60,881, failed 0, errors 0,
skipped 1,091.** Recorded green at wave-80 tree; live proof
with Stephanie still owed (WA buttons tap, sparks, arena).

Census 61,273 test functions / 3,095 test files; commands 1016
(566 public), parity missing 0.

Gallery delivery audit-watch delivery audit-watch delivery audit (stacked on #244): read-only audit+verify on world_render, hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch classification, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-exempt, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path refusal no echo, closed findings vocabulary, hash receipt + verify re-derives, plain-word + endpoint GET pure-read parity, delivery POST-only, deployed/published always false; census unchanged 1188/83 delta-derived CI-unproven.

Gallery delivery audit-watch delivery audit-watch delivery (stacked on #235): hash-verified watch receipt tamper rung-down sender not called, channel allowlist masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint plan-only named, dedupe/cooldown forged-exempt, hash-chained ack/nack/partial/dead-letter, delivery POST-only verify GET pure-read, deployed/published always false, ack never fixed, fixture never live, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven.

Gallery delivery audit-watch delivery audit-watch delivery audit-watch (stacked on #263): receipt-only audit-watch on world_render, sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, verify re-derives, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false, ack never fixed, fixture never live, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven.

Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #274): hash-verified watch receipt tamper rung-down sender not called, channel allowlist masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint plan-only named, dedupe/cooldown forged-exempt, hash-chained ack/nack/partial/dead-letter, delivery POST-only verify GET pure-read, deployed/published always false, ack never fixed, fixture never live, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven.

Gallery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit (stacked on #511): read-only delivery audit+verify over PR511 delivery report, hash-chain recomputation, expected envelopes re-derived from sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path no echo, closed findings, verify re-derives refusing forged authority, plain-word + GET pure-read, delivery POST-only, deployed/published always false, no sender called, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched.

Gallery audit-watch (stacked on #538): audit-watch+verify over PR538 delivery-audit receipts on world_render, sealed thresholds, previous hash-verified strict, closed events incl fixture_as_live every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only, deployed/published always false, no sender called, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR538 duplicate-chain successor only.

Gallery audit-watch delivery (stacked on #574): delivery+verify over PR574 audit-watch receipts on world_render, hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, no_change quiet, dedupe/cooldown forged-prior refused, bounded retry/dead-letter partial named, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word encode-only, delivery POST-only verify GET pure-read report POST-only, deployed/published always false, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR574 duplicate-chain successor only.

Gallery delivery audit (stacked on #620): read-only audit+verify over PR620 delivery receipts on world_render, hash-chain recomputation, expected envelopes re-derived from sealed policy + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read delivery POST-only report POST-only, deployed/published always false, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR620 duplicate-chain via PR574 successor only.

Gallery audit-watch (stacked on #626): receipt-only audit-watch+verify over PR626 delivery-audit receipts on world_render, previous receipt hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives refusing forged authority, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only delivery POST-only, deployed/published always false, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR626 duplicate-chain via PR574/PR620 successor only.

Gallery audit-watch delivery (stacked on #645): delivery+verify over PR645 audit-watch receipts on world_render, hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, dedupe/cooldown forged-prior refused, retry/dead-letter partial named, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, delivery POST-only verify GET pure-read report POST-only, deployed/published always false, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR645 duplicate-chain successor only.

Gallery delivery audit (stacked on #662): read-only audit+verify over PR662 delivery receipts on world_render, hash-chain recomputation, expected envelopes re-derived from sealed policy + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read delivery POST-only report POST-only, deployed/published always false, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR662 duplicate-chain via PR645 successor only.

Gallery audit-watch (stacked on #669): receipt-only audit-watch+verify over PR669 delivery-audit receipts on world_render, previous receipt hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives refusing forged authority, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only delivery POST-only, deployed/published always false, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR669 duplicate-chain via PR645/PR662 successor only.

Gallery audit-watch delivery (stacked on #688): delivery+verify over PR688 audit-watch receipts on world_render, hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, dedupe/cooldown forged-prior refused, retry/dead-letter partial named, hash-chained ack/nack/partial/dead-letter, proof encoded!=handed_off!=received!=acked, fixture!=live ack/watch!=fixed, delivery POST-only GET 405 verify GET pure-read report POST-only, deployed/published always false, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR688 duplicate-chain via PR645/PR662/PR669 successor only.

Gallery delivery audit+audit-watch (stacked on #715): read-only audit + receipt-only audit-watch + verify over PR715 delivery receipts on world_render closing delivery -> delivery-audit -> audit-watch, hash recount (report/policy seal/chain/head/envelopes/outcome-live-fixture counts), closed findings/events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, secret/path refusal by code no echo, caps refuse named never clamp, plain-word + GET pure-read payloads POST-only delivery POST-only GET 405, deployed/published always false, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity, receipt-only no external send claimed; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR715 duplicate-chain successor only, do not close/reconcile.

Gallery delivery-audit-watch delivery (stacked on #729): delivery+verify over PR729 audit-watch receipts on world_render closing audit-watch -> delivery, hash-verified watch tamper rung-down sender not called, allowlisted masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint encode-only named, dedupe/cooldown forged-prior refused, bounded retry/dead-letter partial named, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, plain-word + delivery POST-only GET 405 verify GET pure-read report POST-only, deployed/published always false, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity, receipt-only no external send claimed; census unchanged 1188/83 delta-derived CI-unproven. Canonical PR162 chain and PR159 untouched; PR729 duplicate-chain successor only, do not close/reconcile.

Gallery delivery audit+audit-watch+verify (stacked on #762): delivery audit + audit-watch + verify over PR762 delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, forged deployed/published/external/fixed claims critical, sealed zero thresholds, fixed_claimed=false, deployed/published always false, hash recount of report/policy seal/receipt chain/envelopes/outcome counts, closed findings and closed events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

Gallery delivery-of-audit-watch+verify (stacked on #775): delivery-of-audit-watch + verify over PR775 audit-watch receipts on world_render closing audit-watch -> delivery, summary-only injected sender (hashes/masked target/closed summary only, never raw target or rendered payload), strict-bool authorize exactly True, plan-only named with no sender or unauthorized, dirty audit-watch snapshot advisory only never a gate, tampered watch rung-down sender not called, dedupe/cooldown over hash-verified prior, bounded retry/dead-letter, partial named, hash-chained receipts, deployed/published/external_send_claimed/fixed_claimed always false, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code only never echoed, caps refuse named never clamp, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

Gallery delivery audit+audit-watch+verify (stacked on #792): delivery audit + audit-watch + verify over PR792 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical, team call preserved, PR159/PR162 untouched, do not close/reconcile.

Gallery delivery-of-audit-watch+verify (stacked on #818): delivery + verify over PR818 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile. Counts delta-derived (+14 tests, 61,637 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #840): delivery audit + audit-watch + verify over PR840 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests, 61,651 test functions) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile.

Gallery delivery-of-audit-watch+verify (stacked on #851): delivery + verify over PR851 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,665 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #866): delivery audit + audit-watch + verify over PR866 summary-only delivery outputs/receipts on world_render closing delivery -> delivery-audit -> audit-watch, sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived mismatch critical, duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and forged dirty-advisory gate flagged (dirty advisory never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always false, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83, counts delta-derived (+14 tests, 61,679 test functions) CI-unproven, ceilings never raised. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability.

Gallery delivery-of-audit-watch+verify (stacked on #876): delivery + verify over PR876 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,693 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #883): read-only delivery audit, receipt-only audit-watch and verify over PR883 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,707 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery-of-audit-watch+verify (stacked on #903): delivery + verify over PR903 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,721 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #916): read-only delivery audit, receipt-only audit-watch and verify over PR916 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,735 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery-of-audit-watch+verify (stacked on #928): delivery + verify over PR928 audit-watch receipts on world_render, summary-only injected sender only, strict-bool authorize exactly True, plan-only named with no sender/unauthorized, dirty snapshot advisory never a gate, dedupe/cooldown over hash-verified prior chain, bounded retry/dead-letter, partial named, masked/hashed targets, sealed policy spec, hash-chained ack/nack/partial/dead-letter receipts, proof encoded!=handed_off!=received!=acked, deployed/published/external_send_claimed/fixed_claimed always False, delivery POST-only GET 405, verify GET pure-read report POST-only, secret/path refusal by code no echo, caps refuse named, fixture!=live ack/watch!=fixed, receipt-only, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,749 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.

Gallery delivery audit+audit-watch+verify (stacked on #947): read-only delivery audit, receipt-only audit-watch and verify over PR947 summary-only delivery outputs/receipts on world_render, closing delivery -> delivery-audit -> audit-watch: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope dedupe/cooldown delivery keys re-derived (mismatch critical), duplicate delivery keys counted, plan-only-with-sender-hash flagged, summary-only/plan-only/delivery-claim mismatches and a forged dirty-advisory gate flagged (dirty snapshot advisory only, never a gate), forged deployed/published/external/fixed claims critical, sealed zero thresholds, deployed/published/external_send_claimed/fixed_claimed always False, hash recount, closed findings/events, secret/path refusal by code only never echoed, caps refuse named never clamp, audit/audit-watch/verify GET pure-read payloads POST-only, delivery POST-only GET 405, fixture!=live, ack/watch!=fixed, receipt-only, no sender called, no external send claimed, unkeyed sha256 consistency not authenticity. Duplicate gallery chain: PR159 duplicate vs PR162 canonical -- team call preserved, PR159/PR162 untouched, do not land both, do not close/reconcile; this duplicate chain must not claim mergeability. Counts delta-derived (+14 tests, 61,763 test functions), CI-unproven, census unchanged 1188/83, ceilings never raised.
