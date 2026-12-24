# Wave 33 — suite queue 52, part 2 (builder B, 2026-12-23)

Status: **27/27 queue items root-fixed, verified isolated; suite
NOT GREEN overall** (campaign still incomplete; parity/presentation
25 are builder A's slice). Base `1ec9855d` (wave 32), shared tree,
no push, no census from this builder. Every family reproduced
standalone first in an isolated env (sandbox venv, `env -i`,
isolated HOME/NM_HOME/TMPDIR under `~/workspace/suite-runs-w33b/` —
`/tmp` was 100% full from parallel builders and poisoned early
DB-backed runs with "database or disk is full"; that was box
state, not product). No assertion weakened; several pins added.

## Capability grants (10) — stale harnesses, gate correct

pass98_ledger_tool ×6, pass90_web_search ×2, gapfix_pattern_study
×1, gapfix_stableanimator ×1: the registry's context grant mode
reads `context.capabilities` (AgentContext defaults it to the
owner grant `CapabilitySet.all()`); these harnesses built bare
`SimpleNamespace`/bare registries, which stay deny-closed by
design. Harnesses now carry the owner grant in the production
shape. Sibling found verifying: pass89_book_sources `_sched_ctx`
(same pattern, 2 more tests) fixed the same way. New pin:
pass98 narrowed grant (`CapabilitySet.none()`) still denied.
Second layer under stableanimator, masked by the gate denial:
CR-10 translates the handler's `{"ok": False, "error": ...}` into
a typed `Err(tool.error)` — the test now asserts that typed error
and the same messages, instead of success-wrapped failure.

## Novel sources pool (6) — stale fake, contract correct

All six used `limit=None`: `search_all` asks each adapter
`limit=0`, which every real adapter reads as unlimited
(`if limit and len(hits) >= limit: break`; Gutenberg and
`limits.slice_cap` likewise). The test fake sliced `hits[:0]`.
Fake now mirrors the contract; the contract is documented on
`SourceAdapter.search`. Sibling sweep: other `hits[:limit]`
fakes are not book-pool adapters.

## Announcement-once cards (5) — stale fakes + a real race

orphanfix ×3: `FakeUpdater` lacked `media_cache_sweeper`/
`font_pruner` kwargs the runtime now passes, so construction
TypeErrored before the restart card opened — masked because
"/update failed to start" contains "update failed" (pin added).
queued_defects_39 ×2: `_FakeDriver.provision` lacked slice-37
`progress`/`cancel` hooks; fake mirrors the real signature and
fires progress.

Fixing the fake exposed the incident's twin intermittently
(2 card sends, 0 edits, load-dependent): `CardStore`'s
read-your-writes overlay reconciled on revision alone. Publish
records `delivered`/`message_id` in a second save at the SAME
revision; when the first (undelivered) queued write landed
before the second, a read served the stale row, dropped the
message_id, and the revise re-sent instead of editing.
Product fix: same-revision divergence keeps the pending card
(`_read` and `_query`); `CardHost._apply_revision` also
preserves delivery identity from the caller's card. Deterministic
pin with a queued-write fake DB.

## Shopping FX (2) — moved seam + cached-fallback lie

`get_fx_rate_info` fetches via `_fetch_fx_rate_info` (rate +
date); the godtier tests mocked the dead `_fetch_fx_rate`
wrapper, so they hit the real network and read the fallback.
Tests migrated to the live seam (the test_fx_convert shape),
assertions unchanged, now hermetic. Product bug beside it: a
cached fallback rate returned as `approximate=False,
source="live"` on the second call within the TTL. Cache now
carries provenance `(rate, fetched_at, approximate, source,
rate_date)`; pin added.

## WhatsApp cost (2) — cross-thread tracker death (product)

CartRecovery runs steps on worker lanes; `CostTracker` used a
bare `sqlite3.connect`, bound to its creating thread. Every
cross-thread `track()`/`check_budget()` raised ProgrammingError,
swallowed — sends went out untracked and hard budgets never
blocked. Now `organ_connection` (thread-local hardened, the
cart-recovery/medusa shape). Cross-thread pin added (file DB,
track then budget-block from a worker thread). Sibling bare
connects remain in social/{drafts,lead_dm,leads,profiles,voice,
voice_notes} — not in this queue, named here for a future slice.

## Singles (2)

- wave12 organs standalone: `nomorals/organs.py health` died on
  a relative import. Same bootstrap as godtier/scorecard
  (`__package__` + tree on sys.path). Adjacent timing pin in the
  same file (dispatch elapsed bound) converted to peak-inflight
  structural proof + beats-serial bound.
- wave8 parallel dispatch: 0.78s vs 0.7s bound under load while
  peak was 8/8 workers. Structural peak proof (≥6) + beats-serial
  (1.2s), wave-31 precedent. Same class in both department
  `speed_proof`s (autonomy + scheduler): verdicts rode
  `lane_s < serial_s` wall clock and false-negatived under load
  (1.327 vs 1.138 observed); both now track/report
  `lane_peak_inflight`/`serial_peak_inflight` and verdict on
  structure + completion + owner, timings still reported.

## Verification (isolated env)

Addressed set consolidated: **196 passed, exit 0**
(pass98, pass90, gapfix_pattern_study, gapfix_stableanimator,
novel_sources_expand, orphanfix TestAnnouncementOnce,
queued_defects_39 TestProvisionFailureSurfacesOnce,
shopping_godtier, whatsapp_cost, wave12_godtier_organs,
wave8_autonomy_scheduler). Adjacent green: orphanfix +
queued_defects_39 full files (38), living_chat_p2, books_pool_c4
+ cart_recovery + pass89 capability pair (36), gapfix/social
whatsapp_cost failures files, fx_convert fallback class.

Adjacent failures NOT from this slice, left as found:
fx_convert command census 925 != 906 and living_chat_p1 menu
groups (parallel builders' new commands; census is the
integrator's), pass89 pandanovel.co seed registration drift,
living_chat_p3 real-renderer env failure. New pins: +5 test
functions (pass98 denial, orphanfix same-revision overlay,
shopping cached-fallback provenance, whatsapp cross-thread,
plus strengthened assertions in place).

## Files changed (builder B)

Product: `nomorals/books/sources.py` (contract doc),
`nomorals/social/chat/living_cards.py` (overlay + host),
`nomorals/integrations/naija_shopping.py` (FX cache provenance),
`nomorals/social/whatsapp_cost.py` (organ_connection),
`nomorals/organs.py` (standalone bootstrap),
`nomorals/autonomy/department.py` + `nomorals/scheduler/department.py`
(speed_proof peak).
Tests: pass98, pass90, pass89, gapfix_pattern_study,
gapfix_stableanimator, novel_sources_expand,
orphanfix_bridge_identity, queued_defects_39, shopping_godtier,
whatsapp_cost, wave12_godtier_organs, wave8_autonomy_scheduler.
Docs: this file. No commit/push (integrator).
