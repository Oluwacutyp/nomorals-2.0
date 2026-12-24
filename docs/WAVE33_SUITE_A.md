# Wave 33 — suite queue 52 part 1 (builder A, 2026-12-23)

Base `1ec9855d`. Scope: parity private-lane 21
(parity17_commerce 16 + parity11_search 5) +
presentation_phase3 4. Reproduced first, isolated
(sandbox venv, `env -i`, isolated HOME/NM_HOME/TMPDIR):
exactly 25 failed. After fixes: the three files plus
adjacent presentation_phase3b + parity13_status_depth —
**134 passed, 1 skipped, exit 0**. No product change:
in all 25 the product behavior was the deliberate one
and the pin/harness was stale; no assertion weakened,
several strengthened. No push/commit/census.

## Parity private-lane (21) — harness surface root

Both suites' `_op` defaulted to a CONTACT DM
(`PN_POSTER`) with the owner as sender. Personal-scope
replies there correctly take the private-lane remedy
(wave 19–23 parity funnel): pointer in the room, answer
delivered to the owner's DM/self-chat — so in-room text
pins could never hold. Same family parity13 already
root-fixed; this applies its pattern:

- `_op` now defaults to the owner's SELF-CHAT
  (`SELF_CHAT`, `meta["self_chat"]`), where personal
  replies answer in place. All target-independent pins
  (labels list/new/rename/delete/usage/stop, catalog
  read/foreign/add/edit/bad/stop/refusals,
  broadcast/wpay, findall, find no-words arg gate,
  find bridge refusal) keep their assertions verbatim.
- This-chat verbs stay typed in the contact DM, now
  pinning the real composed contract instead of the
  impossible one: private-lane pointer in the room,
  personal text absent from the room reply, exactly one
  private-lane bridge `send` to the owner carrying the
  full answer (listing text + newest-first order for
  /find; no-match line; label chat on/off and msg
  confirmations), bridge verb traffic unchanged
  (label_chat chat == PN_POSTER, search chat/query).
  Owner-stop /find likewise (query case varied so the
  private delivery is a fresh send, not dedupe replay).
- findall's searched-set pin now slices this call's
  fan-out (earlier pins legitimately searched the
  self-chat); the set assertion itself is unchanged.

Sibling note (not edited, not in queue 52): parity9,
parity10, parity_g1/g2/g3, truthpass_personal and
cross_search harnesses still default `_op`/`_msg` to a
contact DM. If their commands are personal-scope, the
same private-lane diversion awaits them in later
campaign chunks; the parity13 pattern above is the
remedy shape.

## Presentation styled frames (4) — stale pins, product correct

- Status + catalog frame pins used the generic games
  map (`design.header/section/number`, double-struck).
  The surfaces deliberately wear per-surface fonts
  (owner correction 2026-12-06, stated in both
  producers): status = `surface_*("status", …)`,
  catalog = `surface_*("help", …)`. Pins repinned to
  the exact surface frame — same strength.
- Public-catalog owner exclusion: the bare `"/status"`
  substring matched prose inside a public one-liner
  ("Passport issue/renew/status" in /arena_passport2's
  row) — no owner command was advertised
  (`status`/`update`/`exness`/`quit` all personal
  scope, absent from PUBLIC_COMMANDS). Pin now asserts
  no owner-command ROW (`<code>/kind</code>`) and a
  public row present — precise where the substring was
  a false positive.
- Help overview: "**everything else**" section is gone
  because _HELP_GROUPS is derived from LIST_GROUPS —
  every one of the 906 CONTROL_COMMANDS is grouped
  (verified: none missing from the overview). Pin
  replaced with completeness: no everything-else dump,
  every command named in the overview.

## Files changed (builder A)

Tests: `tests/test_parity17_commerce.py`,
`tests/test_parity11_search.py`,
`tests/test_presentation_phase3.py` (no new/removed
test functions). Docs: this file. Product: none.
Integrator: counts unchanged from this builder.
