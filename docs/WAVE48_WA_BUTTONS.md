# Wave 48 — WA buttons root fix (self-chat /help plain list)

## Live bug
Devon WA self-chat `/help` replied a plain list carrying a
`wa_page` token, no buttons.

## Root cause
Not the help rendering, gateway, or parity dispatcher — all
treat WhatsApp self-chat as button-capable
(`parity.py` whatsapp-self caps, `platform_limits` WA
`supports_buttons=True`, `personal_buttons_for` help
categories, adapter derivation in `WhatsAppAdapter.send`).

The adapter's button-form **evidence ladder** did it:
consecutive list sends with no tap back flip the persisted
preference to `"text"` (`_count_unacked_list`), and
`_buttons_requested_form` then returned `"text"` for every
later send — native/list was never attempted again. No tap
is not a route failure (the owner types commands in
self-chat), yet it permanently pre-empted buttons. The nav
page's `Next ›` button (`wa_page <key> 2` data) then degraded
into the body via the bridges' `buttonLines`, leaking the
internal token as user text.

## Fix
- **Pin source tracked** (`_buttons_form_pinned`, persisted):
  owner pin via `/pair buttons` vs evidence-learned. Legacy
  stores with no pin source read as learned, so the live
  stale verdict self-heals without manual intervention.
- **Reprobe**: a learned `"text"` never pre-empts native/list
  on the owner's self-chat (any command) or a
  help/list/menu/commands origin (any chat) —
  `_buttons_reprobe`, threaded through send / outbox flush /
  journal. Text/numbered fallback now happens only when the
  bridge actually degrades that send (and that degradation
  ledgers as a real route failure). An owner-pinned text
  preference is honoured.
- **Tap healing**: a tap proving the reprobed form clears the
  learned text verdict account-wide.
- **`wa_page` never leaks**: `button_pagination`
  `is_nav_data` / `strip_nav_buttons` / `scrub_nav_tokens`;
  adapter strips nav buttons on text-form sends and scrubs
  outbound bodies; nav-page re-renders pin the session form;
  both bridges' `buttonLines` (Node + Go) filter nav data
  from any text degradation.
- **Arena monopoly benchmark**: menu now carries
  🎲 Roll dice / 🏠 Landlord (`arena_property`) /
  💰 Collect rent (`arena_rent`) beside create/join/buy —
  emitted as WA list buttons + numbered fallback, bare
  numbers resolve.

## Tests
`tests/test_wave48_wa_buttons.py` (10, fake transport shaped
like the live report: learned-text store, self-chat `/help`
derivation, help in group, pinned-text nav strip, actual-
failure fallback, legacy store, tap healing, monopoly
buttons+numbered). Neighbouring suites green:
page_nav, pagination, button_forms, render_evidence,
wave28_buttons. Node bridge `node --check` clean; Go bridge
change mirrors it (no Go toolchain in this VM — unverified
by compiler).

## Live proof owed
Stephanie: WA self-chat `/help` shows tappable native
buttons (Next/Back paging), no `wa_page` text; tap a
category + Next/Back; monopoly menu in a WA group shows
roll/landlord/rent tappable. Bridge binaries must be rebuilt
from the updated Node/Go sources for the bridge-side filter.
