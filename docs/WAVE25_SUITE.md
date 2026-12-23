# Wave-25 — suite 28-queue root-fix (builder D, 2026-12-23)

Status: **NOT GREEN — full campaign still owed.** This wave worked the
wave-24 campaign queue (28: 13 failed + 15 errors, `docs/SUITE_RUNTIME.md`
wave-24 section) plus the flagged `test_parity10_viewonce_videonote`
neighbor failures. Every item was reproduced isolated first
(`env -i HOME=/tmp/w25d NM_HOME=/tmp/w25d/nm TMPDIR=/tmp/w25d/tmp`,
venv `~/workspace/nomorals-sandbox/venv`, `-o addopts=` so the repo's
`-q` does not stack into `-qq` and hide the summary).

Result: **26 of 28 resolved** (11 now pass, 15 honest named-dep skips);
**2 left for the integrator** (census/count territory, below). No
product code changed — every root cause was a stale test pin, a stale
test double, or a missing optional-dependency gate; no assertion was
weakened and nothing was quarantined.

Verification (all 10 queue files + parity10, isolated env):
**149 passed, 19 skipped, 9 failed** in 70 s — the 9 are exactly the
2 integrator items + 7 parity10 items below; the 19 skips are the
15 apkforge + 4 label_slice5 named-env skips.

## Per-item verdicts

### apkforge_a1 — 15 errors → honest skip (fixed)

`setUpClass` built signed-APK fixtures with `cryptography`, an
optional dependency (pyproject `chat` extra) absent from the venv, so
all 15 tests errored at setup. The class now raises
`unittest.SkipTest` naming the missing dep and extra when
`cryptography` is absent; where present, every test runs for real.
15 skipped here, 0 errors.

### play_download_fallthrough — 3 failed → pass (fixed)

Stale caption pin. The delivered card now renders through the chat
design system (`media/music_card.py`: double-struck header, script
title/artist) and the hint gained the Save/Similar/Preview line.
`_LIFESTYLE_LINE` repinned literally to the shipped caption, styling
included, plus the two substring pins in
`test_fallthrough_tries_all_candidates_in_order` (header + script
title; the title pin was masked behind the header failure).

### partner_failures_144 — 2 failed → pass (fixed)

Stale cap pin. Slice 88 made the 200-entry ledger cap opt-in via
`NM_CORE_FAILURES_MAX_ENTRIES` (unlimited by default — no silent
drop); sibling failure-ledger tests already set the env, this file
missed it. Both cap tests now set it (the subprocess test rides
`_run_sub`'s `os.environ` copy) and pin the capped shape at full
strength; module docstring updated.

### ollama_loopback — 2 failed → pass (fixed)

Two stale contracts: (1) the mock provider is explicit-opt-in —
`build_provider("mock", allow_mock=True)`, matching every other
caller in the suite; (2) an unreachable Ollama now returns a typed
error response (`ok=False`, "Connection refused", failover-eligible)
instead of raising — the test asserts that shape and still asserts
no "SSRF" anywhere in the error.

### Singles

- **api_validation_r7** (1) → pass. Same mock opt-in:
  `build_provider("  mock ", allow_mock=True)`; whitespace tolerance
  of the name parsing is still what is pinned.
- **codebeast_local** (1) → pass. Stale test double:
  `download_repo` returns `list[DownloadResult]` (lifecycle iterates
  it; the old `.files` object shape "always failed" per the product
  comment). The fake now returns a real `DownloadResult` list; the
  token-passing assertion is unchanged.
- **more_gaps710** (1) → pass. `find("mesh")`/`find("hub")` are empty
  on purpose: mesh/hub graduated to wired (CLI/tools/chat) in the
  hardware/mesh round and their dormant-registry entries were removed
  instead of left stale (`meta/expose_dormant.py` NOTE). The test now
  pins the removal (`find(...) == []`) instead of demanding entries.
- **label_slice5** (1) → honest skip. The real-render
  `test_sing_reports_rvc_not_applied_when_model_missing` lacked the
  provisioning guard its siblings have: with no DiffSinger voicebank
  in `SVS_DIR` (isolated HOME) the backend correctly refuses. New
  `_diffsinger_bank_ready()` mirrors the backend's own gate (bank dir
  with `dsconfig.yaml`/`dsdict.yaml` + onnxruntime); the test skips
  by name where unprovisioned and runs the real render where
  provisioned. The same guard was added to the sibling
  `test_sing_reports_rvc_applied_real` (same latent failure).
- **wave14_reconciler** (1) → **integrator.** CLI census pin
  `len(command_index()) == 253`, live count 254 (SUITE_RUNTIME already
  records 254). Census/count reconciliation is the integrator's, and
  wave-25 builders may still add commands — not edited here.
- **audit_fix_docs** (1) → **integrator.** ARCHITECTURE.md §1 layer
  diagram is missing 14 packages that `tests/test_layering.py` LAYERS
  assigns: L3 `godtier`, `verification`; L4 `archives`,
  `builders_proxy`, `execbox`, `exporter`; L5 `anticipation`,
  `learning`, `museum`, `polyglot`, `profiles`, `self_improvement`,
  `tech_radar`; L6 `system_profile`. Diagram/census docs are the
  integrator's, and wave-25 packages may extend LAYERS again — the
  exact diff is recorded here for that pass.

### parity10_viewonce_videonote — 7 neighbor failures → out of scope, root named

Reproduced: 7 failed, all `/sendonce`/`/sendnote` chatop tests. Root
cause: the replies are now diverted to the owner's private lane
(`nomorals/social/chat/parity.py`: "/sendonce answered in your
private lane — check your DM / self-chat", or the refused-delivery
variant), so the content/usage/refusal text the tests assert in the
group reply never appears there. That is the social/chat parity
surface — explicitly outside builder D's files this wave
(`social/chat/wa_*` avoided) — so no edit was made. The owner of that
surface decides: either the private-lane diversion is the intended
contract and the tests move to asserting the DM-lane delivery, or
owner media commands should answer in place. Pre-existing at base,
unchanged by this wave.

## Files changed (tests only)

`test_apkforge_a1.py`, `test_play_download_fallthrough.py`,
`test_partner_failures_144.py`, `test_ollama_loopback.py`,
`test_api_validation_r7.py`, `test_codebeast_local.py`,
`test_more_gaps710.py`, `test_label_slice5.py`, plus this doc.
No census/count docs edited, no commit/push (integrator).
