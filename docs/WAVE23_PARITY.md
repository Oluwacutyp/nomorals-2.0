# Wave 23 — parity room-lane contract root-fix

Base: main `438bb63f`. Builder A. The 48-failure queue from
`docs/WAVE22_SUITE.md` (artifact 10, goal_class 5, math_game 5,
anime 7, parity9_location_contact 7, gapfix_lookup_pivots 5,
cross_search 4, travel_tracking 4, d15_delivery_records 1) plus
expf1 WhatsApp menu dispatch (3), same surface.

## Root cause

Wave 21 wired a `room_sender` into the runtime parity funnel
(`PartnerRuntime.handle_control`), so the dispatcher self-delivered
the reply as plain text via `gateway.send` and returned `""` — or,
when the gateway could not deliver, replaced the reply with
"part 1/1 of the /… reply couldn't be delivered; the rest is held"
and lost the answer text entirely.

That broke the contract every caller actually uses.
`handle_control` is return-the-reply: `_run_control_command` sends
the return via `_send_control_reply`, and so do card taps, button
picks, pack dispatch, coremind, and `tools/control` (which reported
"its answer was sent directly" for answers nobody sent). The room
lane bypassed the one delivery lane that renders
buttons/actionable payloads, replaces the progress message, honors
the answer claim, and lets the gateway split long answers
losslessly — and flattened actionable replies (the WhatsApp /menu
session frame) to plain text.

Underneath the room mask sat two more layers the campaign
attributed to the same 48:

- **Private lane vs stale assertions.** Personal-scope commands on
  WhatsApp contact-DM/group surfaces (parity9 /sendloc +
  /sendcontact, cross_search /searchall + /findall) already had
  their full reply delivered in the owner's private lane with a
  pointer in the room (wave-20 `private_lane_pointer` remedy, by
  design). The composed tests still asserted the pre-parity
  return-the-full-text contract, and cross_search's rig gateway
  had no WhatsApp adapter for the private send to land on. In
  parity9 the added private send also tripped the Baileys burst
  guard (5 sends/60s) against the fake bridge, turning pointers
  into refusal lines.
- **Next-step footer vs grid pin.** goal_class board replies now
  carry the help next-step footer row (related /help taps + Home)
  appended to actionable replies; the grid-picker pin
  (all rows ≤2) predated it.

## Contract decision

1. **Runtime funnel does not wire `room_sender`.** The caller
   delivers. `handle_control` returns the reply — actionable
   intact — and `_send_control_reply` sends it exactly once with
   buttons, progress replacement, answer claim, and gateway
   chunking. No double-send is possible from the funnel.
2. **Dispatcher room lane stays for explicit opt-in** (callers
   that do not send the return value, e.g. the deployment remedy
   trio), but it can no longer eat a reply:
   - a definitive failure before anything landed returns the full
     original reply for the caller to deliver (parts retained,
     `remedy_applied` not claimed);
   - an actionable reply (buttons / actions / session / media /
     mentions) is never flattened to plain room text — it is
     returned intact for caller delivery;
   - only partial or uncertain delivery swaps in the held-parts
     notice, because re-returning the full text then would
     double-send parts that may have landed. Exactly-once dedupe
     is unchanged.
3. **Lossless chunking stays real and truthful.** The dispatcher
   still computes `outcome.parts` under the surface cap
   (`remedy_kind="lossless_chunking"`, `remedy_applied=False`
   when the caller/gateway owns the send — computed, not
   delivered, never claimed otherwise), and the gateway split on
   the caller path reconstructs the body exactly (pinned).
4. **Private/card remedy lanes unchanged** — mechanism, dedupe,
   pointer shape. Stale composed tests were migrated to the
   designed contract at equal/higher strength: pointer in the
   room, full text verified on the private send, needle asserted
   NOT leaked in the room, pin/card/journal assertions untouched.
   Cross_search's rig gained a recording WhatsApp gateway adapter
   so the private lane can land; parity9's rig lifts the Baileys
   burst cap against its fake bridge (guard pinned in its own
   suites) and both rigs now mint per-run message ids so the
   durable dedupe ledger cannot pollute reruns.
5. **Goal board pin migrated**: picker rows ≤2, next-step footer
   pinned separately.

## Regression pins (`tests/test_wave23_parity.py`, 9 tests)

- Non-delivering room sender returns the full reply (single and
  long/chunked, parts lossless, remedy flags honest, stop at hole).
- Delivering room sender: single delivery, `delivered_room`.
- Actionable reply never flattened by a wired room sender.
- Uncertain delivery holds parts instead of re-returning text
  (exactly-once).
- No room sender (runtime shape): reply intact, parts lossless.
- Gateway split of a long reply reconstructs the body exactly.
- Runtime: `handle_control("/menu")` on WhatsApp returns the
  session frame with buttons, zero gateway sends during dispatch;
  caller `_send_control_reply` sends exactly once, buttons on.
- Runtime: non-delivering gateway still returns the full
  actionable reply, no held-parts notice.

## Verification

Isolated env per batch (fresh `NM_HOME` per batch — the durable
dedupe ledger in a shared home legitimately dedupes/park-uncertains
repeated rig message ids across runs; that is exactly-once working,
not a failure, but it pollutes counts):

- Parity suites wave19 dispatch + wave20 remedies + wave21
  deployment + wave22 parity + wave23 parity: **135 passed**.
- gapfix_lookup_pivots + cross_search + parity9: **69 passed**.
- travel_tracking + d15_delivery_records + expf1_buttons:
  **129 passed**.
- artifact_command + goal_class_surface: **53 passed**.
- math_game + anime_suite: **62 passed, 1 failed** — the math
  outsider-DM claim-gate sibling below, outside Builder A's area.

Total over the 48+3 failure files: **313 passed, 1 failed**
(50 of the original 51 failures fixed; the remaining one is the
claim-gate sibling).

## Still owed / siblings found (not edited — outside Builder A area)

- **math outsider-DM claim gate** (`runtime.py` command claim,
  ~line 3906): the 2026-12-22 command-claim branch claims `/math`
  from a non-operator DM (public scope) and sends the group-game
  redirect, overriding the documented social gate at ~line 3675
  ("/math in an outsider DM is conversation only… falls through to
  the brain") and `test_process_outsider_dm_math_falls_through_to_conversation`
  still fails. One-line sibling fix for the claim-gate owner:
  exclude the `_math_dm_outsider` shape from the claim branch, as
  the game branch already does. This is the last of the original
  48 not green in Builder A's area.
- **Private-lane burst pressure (production note):** the private
  lane adds one WhatsApp send per personal command; under the
  Baileys burst guard a refusal currently surfaces as the honest
  "private lane refused… run it in your DM" line rather than a
  paced retry landing the reply. Gateway transient retry exists
  ("slow down, try again" is classified transient); live proof
  under burst is owed with the deployment proof, not claimed here.
- Live proof (real Telegram/WhatsApp) remains owed as before;
  nothing here was run against real traffic.
