# Wave 24 suite queue A — 32 failures root-fixed

Base `1e28ce7b`, shared uncommitted tree, builder A queue (32 of the
wave-23 campaign's 65). Reproduced first in the isolated env:
**32 failed, 40 passed** across the five queue files. After:
**78 passed, 0 failed** in those files (6 tests added), plus
`tests/test_gapfix_ci_contract.py` 27 passed (1 sibling failure
found and fixed, see CI). Combined run: **105 passed**.

No test was weakened. Every repin is at equal or stronger strength
against the owner-corrected contract; two clusters were real
product bugs and were fixed in product code.

## 1. test_llm_ladderfix2.py — 14 → 0 (25 tests)

Cause: stale pin vs capability honesty. The embed/vision walk pins
rode Groq's chat roster, but Groq has no embeddings endpoint and
its chat models cannot see. Product now correctly refuses to walk
chat models to `/embeddings` or with image payloads
(`declared_capabilities` + pinned `embed_model`/`vision_model`),
and Groq vision rides its pinned multimodal id
(`qwen/qwen3.8-27b`) first and only — the "vision ordering qwen
first" symptom was the correct behavior, not a bug.

Fix (test): walk machinery now pinned on `_RosterProvider`, a
provider that honestly declares an embed+vision roster — every
walk assertion (429 walk, dead-id skip, auth never walks,
short-Retry-After in-leg retry, empty-data walk, partial-count
contract error, single-model terminal shape, vision equivalents)
preserved verbatim. New `CapabilityHonestyTests` (4) pin the other
half: Groq embed refuses with zero POSTs naming the pin, Groq
vision is qwen-only and does not walk to text siblings on 429, a
generic provider without pins refuses both with zero POSTs, and a
pinned `embed_model` is the single chain.

Shared-breaker: `router.embed` never raises (H-15);
`embed_safe` is the typed-error twin. The pin now asserts
`([], error)` naming "embed boom" / "cooling down", the
never-raises wrapper agreeing, and the same breaker/cooldown
counts — stronger than the old `ProviderUnavailable` shape.
The router-walk pin's provider is the roster provider (declared
embed, zero-cost local roster so the required-budget gate does
not block the walk pin).

## 2. test_truthbuild_wire.py — 6 → 0 (product bug + wording)

**Product bug (4):** view-once capture dedupe key was
`(account, message_id)` in `PersonalSurface.observe_message`
(`nomorals/social/personal.py`). Message ids repeat across
chats, so the same id arriving in a second chat was eaten whole
— no save, no trace. This is the capture-side sibling of
Finding E (reply resolution). Fix: key is now
`(account, chat_key, message_id)`; true same-chat redelivery
still dedupes. Saved rows and trace rows now carry `chat_key`
(`PersonalVault.save_media` gained an optional `chat_key`,
additive on the journal row).

Sibling hunted and fixed: in a group, a capture's
`counterpart_id` is the sender, so reply scoping by counterpart
alone could never match the room. `_scoped_reply_target` /
`_reply_fallback_target` (`runtime_chatops.py`, minimal shared
change — flagging for integrator) now match via
`_row_in_chat_scope`: counterpart OR the row's `chat_key` id
half, digit-folded; legacy rows without `chat_key` keep the
counterpart match. New test
`test_vv_group_capture_resolves_by_its_room_not_sender` pins:
same id in group + DM both survive, same-chat redelivery
dedupes, group reply resolves the group's capture.

Diagnostics wording (2): multi-tenant remedy text
("this group's admins have not designated this room yet — any
group admin can switch Devon on here…") replaced the
owner-centric "has not designated". Pins now assert the exact
stronger phrases in both `system_diagnostics` unmet and the
`/gsettings` panel.

## 3. test_characters_failures.py — 5 → 0

- Corrupt-file pins (2): wave-10 hash-suffixed filenames made
  the test corrupt the legacy `{id}.json` name while the real
  saved file loaded fine. Test now corrupts the file the store
  actually wrote (found by the id inside it), asserts
  `get → None` / `all` skips it, the `store.load_file` ledger
  site, and `corrupt_files() == [name]` — stronger.
- `import_all` counts: honest counting (a row counts only after
  its save lands) means `created == 1, failed == 1`; the old
  `created == 2` counted the failed row. Pin also asserts the
  failed character is absent and the safe one present.
- `FakeRegistry.context`: the real `ToolRegistry` always
  carries `.context` (the `register()` convention across
  `nomorals/tools/`); the fake now honours that contract.
- Error-scan E103 (**product fix**): `characters/department.py`
  QA circuit-breaker probe swallowed `ValueError` with bare
  `pass`. Now the probe's own `ValueError("x")` is the expected
  counted failure and anything else lands in QA `problems` —
  handled, not suppressed. `error_scan` over
  `nomorals/characters` is clean.

## 4. test_ci_config.py — 5 → 0 (CI is real; pin was stale)

CI became a thin caller (census §3B.4): `ci.yml` delegates to
`shared-ci.yml` (lint ratchet, layering, error scan, collection
gate, sharded offline suite, secret-scan gate, bench) and the
`ci-setup` composite action owns TMPDIR + the pinned
`ruff==0.17.3` install. The test parsed only `ci.yml` and found
no jobs. It now follows the delegation and asserts every gate
where it lives, plus: caller python-versions AND shared input
default both `["3.11", "3.12"]` with the matrix consuming
`fromJSON(inputs.python-versions)`; the ci job actually invokes
`ci-setup` with `dev-deps: "true"` (pin is not decoration);
TMPDIR exported from `runner.temp`; no faked
Termux/aarch64/arm64 job in either file; and a new
thin-caller pin (`uses:` delegation, no `steps`/`runs-on` in
the caller) so gates cannot drift back into an unchecked body.
No `.github/` product change was needed — the workflow was
already correct and stronger than the pin.

Sibling found in neighbor run: `test_gapfix_ci_contract.py::
test_no_job_body_was_lost_in_the_split` (pre-existing failure
at base, not in the campaign list) demanded every old fat-ci
`run:` string verbatim in the split. Exactly one differs: the
offline-suite step, strengthened after the split (H-36
executed-vs-collected mismatch now fails the step instead of
printing a NOTE). Repinned at line level: every executable old
line still runs verbatim except the heredoc opener (gained
`|| MISMATCH=$?`) and the three retired NOTE lines, with the
new mismatch-gate markers asserted present. File now 27/27.

## 5. test_vv_multi_account.py — 2 → 0

List replies are now `ActionableMessage`: same text plus
tappable open-buttons (WhatsApp ignores the keyboard; the text
stays tappable plain text there). Pins now assert the exact
shipped list text bytes AND the exact button commands —
account-scoped (`viewonce whatsapp:… 1`) in the multi-account
list, plain (`viewonce 1`, `viewonce 2`, museum shelf) in the
single-account list. Scoping/naming assertions unchanged,
read from `.text`.

## Neighbor regression check

`test_llm_ladderfix.py`, `test_characters.py`,
`test_viewonce_diag.py`, `test_truthfix_personal.py` passed in
the neighbor batch (158 passed total in that batch).
`test_parity10_viewonce_videonote.py` had 7 failures in that
batch; verified pre-existing at base `1e28ce7b` in a clean
worktree (fails/errors there too, untouched by this queue —
sendonce private-lane surface, not view-once capture/reveal).
Not fixed here: outside builder A ownership and not in the
campaign 65; flagged for the integrator.

## Files changed (builder A)

Product:
- `nomorals/social/personal.py` — chat-scoped view-once dedupe
  key; `chat_key` on saved/trace rows.
- `nomorals/agents/partner/runtime_chatops.py` — minimal shared
  change: `_row_in_chat_scope` (counterpart or chat_key) in
  reply + fallback resolution. **Flagged: shared chatops code.**
- `nomorals/characters/department.py` — E103 swallowed
  exception handled.

Tests:
- `tests/test_llm_ladderfix2.py`, `tests/test_truthbuild_wire.py`,
  `tests/test_characters_failures.py`, `tests/test_ci_config.py`,
  `tests/test_vv_multi_account.py`,
  `tests/test_gapfix_ci_contract.py` (CI sibling).

Docs: this file. No commit/push (integrator owns delivery).
Other builders' in-tree changes (capability_ladder, tech_radar,
wave24 ladder/radar tests+docs) untouched.

## Honestly remaining

- Builder A queue: 0 of 32 remaining.
- `test_parity10_viewonce_videonote.py` pre-existing failures
  (above) remain for whoever owns that surface.
- Live proof still owed per standing gates (deployment →
  Telegram/WhatsApp surfaces); nothing here was run against
  real traffic, credentials, or network.
