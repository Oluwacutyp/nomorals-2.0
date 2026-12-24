# Wave 46 — Suite campaign: resume + queue root fixes

Base `baafb432` (wave 45). Snapshot was stale (wave-44 code,
no `tests/test_wave45_suite.py`); refreshed from git HEAD
(`git archive HEAD` over `~/workspace/suite-runs-w38/snapshot`,
isolated from concurrent boot/arena/design builders), then
`--resume`, deadline 600s, parallel 2, chunk timeout 600s.
**VERDICT INCOMPLETE: 49/156 chunks, 713/2,279 files,
14,767 executed, 14,405 passed, 224 failed, 15 errors,
123 skipped, 708s wall** (was 45/156, 655 files, 13,535
executed, 210 failed). Full-suite green remains owed and is
not claimed. New chunks: shard1-chunk019/020/021
(3+9+2 failures, all root-fixed below), shard1-chunk022
**passed** (316 passed). shard0-chunk018 bisected
(prior timeout → split 15, b0 timeout → split 7) but the
deadline closed it `not-run` with 0 executed this slice —
its wave-45 partial (341 passed) dropped from the record;
`tests/test_braindispatch_census.py` cold-cache cost is
still the named slow root. 599 test files added since
campaign start are not in the frozen plan; next campaign.

## Queue classes root-fixed (not quarantined)

New-queue failures (14) all addressed; 13 reproduced
isolated first (coremind load-only, passes alone), queue
batch re-run green isolated (17 passed incl. wave46 pins):

- **Injected leg bypassed** (delivery_fallback 3, product):
  keep-alive POST bypassed the injected session — a fake
  leg in tests, a custom transport in production — and
  revived (`__new__`/unpickled) adapters had no
  `_api_conn_lock` at all. Injected session is now the
  authoritative leg (`_session_injected`; keep-alive only
  for the default HttpClient session, so no real traffic
  ever rides around a fake), and the connection lock
  lazy-builds race-free via a class guard (`_api_lock()`).
- **Rob take law unenforced** (group_conflict police 1,
  product): docstring caps the take at 10–25% of wallet,
  but the fraction came straight from `rng.uniform` — the
  test stub's flat 1.0 drained the whole wallet, second
  rob read `empty`. Fraction now clamped to [0.10, 0.25]
  in `rob_attempt`; the stub returns the true neutral
  midpoint its docstring always claimed (1.0 for the
  0.85–1.15 power roll, 0.175 for rob), which also keeps
  ordinary peer play under the wanted-index boundary.
- **Unrecorded schedule failure** (skill_evolution 1,
  product): `ensure_improvement_schedule` swallowed job
  errors into the result dict with no ledger entry; now
  records `skill_evolution.ensure_schedule_query`.
- **Stale platform pins** (wave33 2): catalog is 169/8
  since wave-45 promotions (wave40–45 pins already carry
  it); wave-33 count pin flipped, and gap-wiring status
  now asserted against the catalog row per feature
  (dc.voice_stage w42, wa.avatar w45) instead of a
  hardcoded partial list.
- **Decorative headings** (group_conflict 2): cards render
  ℕ𝕀𝔾ℍ𝕋 𝕆𝕎𝕃𝕊 / 𝔻ℝ𝕆ℙ ℂ𝕃𝔸𝕀𝕄𝔼𝔻; content pins now
  read through an NFKC-folding `_plain()` helper —
  meaning asserted, typography free.
- **Persona digest** (group_conflict 1): persona.py moved
  sanctioned in memory-governance/dead-things commits
  (71bdbb6d/5fbfcce6, verified); digest re-pinned
  `31ebeaf4` with the sanctioned-move note extended.
- **Bundle/button vocabulary** (web_presence 2): bundle
  gained `groups/index.html` (11 pages, asserted by name);
  URL buttons carry Bot API `style: "primary"` (pinned,
  URL still never becomes callback_data).
- **Wall-clock premise** (coremind 1): dt<2.0s flaked at
  2.15s under campaign load. Now deterministic: mission
  blocks on a test-held event; handle() returning while
  the mission is still blocked proves off-thread dispatch.
- **Exactly-once premise** (userbot_buttons 1): identical
  unsolicited `output_kind` push is rightly suppressed by
  the wave-17 notification ledger, so the second send
  never reached the adapter. Second price differs; the
  derivation strip is still pinned whole.

## Tests

`tests/test_wave46_suite.py` — rob clamp vs misbehaving
rng, injected-leg authority + lazy lock, schedule-failure
ledger record. Queue batch green isolated (env -i, sandbox
venv, workspace TMPDIR — /tmp tmpfs was 99% full from other
builders' venvs and produced `database or disk is full`
noise): 17 passed. Queue files whole, per-file fresh
NM_HOME: group_conflict 42, wave33_platform 23,
web_presence 18, userbot_buttons_live 10,
coremind_fastpath 29, delivery_fallback+wave46 29 passed.

## Owed (named, not claimed)

107 chunks remain in the frozen record; shard0-chunk018
must complete its bisect on resume (braindispatch census
cold derivation cache under isolated NM_HOME is the root
to attack, not a timeout raise); the recorded 224-failure
+ 15-error queue beyond the classes above (most earlier
classes root-fixed in waves 41–46, recorded until their
chunks re-run); next campaign must include the 599
post-plan test files; full-suite green. Nothing here is
green at suite scale and nothing is claimed green.
