# Wave 28 — Native WhatsApp interactive buttons (builder F)

Stephanie's report: Septorch-style groups have tappable WhatsApp
buttons; Devon didn't — not on the arena/economy menus members
actually see. Audit finding: both bridges could already send one
shape (NativeFlow `quick_reply` ≤3 + ListMessage ≤10 rows) for
keyboards authored as `(label, command)` pairs, and taps re-entered
as `"/" + id` text with no binding. Missing: CTA url/call/copy,
native-flow single/multi select, date/time, address, payment, a
typed spec layer, and tap safety for public multi-tenant groups.

## What landed

**`nomorals/social/chat/interactive.py`** (new, the department):

- Typed builders with validation: `quick_reply_message` (≤3),
  `cta_message` (quick_reply + cta_url/cta_call/cta_copy, ≤1 url),
  `list_message` (≤10 rows total), `single_select_message`,
  `multi_select_message`, `date_time_message`, `address_message`,
  `payment_message` (integer minor units; a tap routes to a command
  that owns the richmsg guard/confirmation — a button never charges).
- Route renders as pure dicts: `render_baileys` /
  `render_whatsmeow` (`interactiveMessage` + `nativeFlowMessage`
  `name`/`buttonParamsJson`, or `listMessage`), `render_cloud`
  (official `type: interactive` button/list/cta_url payload),
  `render_telegram` (inline-keyboard parity, callback budget
  checked, gaps named), `render_numbered` (always-on fallback),
  `bridge_buttons` (legacy `[[label, command]]` rows both live
  bridges accept today; CTA/flow actions named as degraded there).
- `choose_render(spec, route)`: native when every kind's cell is
  supported/partial (unverified only on explicit opt-in), else the
  numbered fallback with the reason named. Never silent.
- **Binding**: `InteractiveRegistry.register(spec, tenant, room,
  member, scope, ttl, single_use)`; wire id `ix:<token>:<action>`.
  The registry — not tap text — is the authority on command/args.
  Member-scoped by default (another member's tap refused), room
  scope available; cross-tenant/room taps refused; expiry enforced
  at tap time (default 30 min, matching the arena menu session);
  optional sent-message stanza check; single-use consumption.
- **Exactly once**: first delivery atomically claims
  `(tenant, room, tap_message_id)`; redeliveries replay the receipt
  as `duplicate` and never re-dispatch; handler failure settles a
  failed receipt (no double-run on retry); a tap with no message id
  is refused. `dispatch_numbered` gives the fallback the identical
  binding/dedupe path.
- `parse_tap` for every inbound shape: buttonsResponseMessage,
  templateButtonReplyMessage, listResponseMessage,
  interactiveResponseMessage/nativeFlowResponseMessage (incl.
  multi-select `selected_ids` and flow answers routed as args),
  Cloud webhook button_reply/list_reply/nfm_reply, Telegram
  callback_data, and the bridges' flattened `/ix:...` text.
- `FakeTransport` loopback per route (tests only, no live claim).

**Arena/economy menus use them** (`nomorals/arena/menus.py`):
`menu_interactive_spec` (≤3 actions = quick-reply card, wider =
single-select list; wallet/economy menu included), `bind_menu`
(member-scoped registration), `render_whatsapp(menu, bound=...)`
now also returns `interactive` (native render) + `bridge_buttons`
(sendable rows today) beside the legacy keys and numbered text;
`render_telegram(menu, bound=...)` carries bound wire ids as
callback_data. `parse_reply` accepts `/arena:<id>` and bound
`ix:` ids. Engine/binding pass the enriched render through
unchanged; the send-side integrator registers via `bind_menu` at
send time and routes taps through `dispatch_tap` (handler =
`arena:<action>` → existing menu-reply dispatch).

**Integration**: `wa_routes.interactive_cells()` /
`interactive_render()` export the kind×route matrix in parity
shape; `content_spec("interactive", spec=...)` delegates to the
typed layer. `control.py`: `ix:` stamp classifies to the richmsg
surface and `callback_may_run` admits bound taps (continuations;
binding + routed-command grants still enforced downstream).
`parity.py`: arena-menu WhatsApp cell names the native render.
`richmsg.to_interactive_spec` converts studio interactive/list
specs into the typed layer (reply→quick_reply, url→cta_url,
phone→cta_call).

## Honest route cells (no live proof claimed anywhere)

| kind | Baileys | whatsmeow | Cloud | TG bot |
|---|---|---|---|---|
| quick_reply | partial¹ | partial¹ | supported | supported |
| list | partial¹ | partial¹ | supported | supported |
| single_select | unverified² | unverified² | supported (=list) | supported |
| cta_url | unverified² | unverified² | supported | supported |
| cta_call | unverified² | unverified² | unsupported | unsupported |
| cta_copy | unverified² | unverified² | unsupported | partial³ |
| multi_select | unverified² | unverified² | unsupported | partial³ |
| date_time | unverified² | unverified² | unsupported | partial³ |
| address | unverified² | unverified² | unsupported | partial³ |
| payment | unverified² | unverified² | unsupported | partial³ |

¹ Bridge implements quick_reply/ListMessage; personal-account
rendering is flaky and the unacked-interactive learning in
`whatsapp.py` degrades it — partial until a live tap proves render.
² Native-flow params shape known from the Baileys/Septorch
ecosystem, but neither bridge verb accepts typed buttons yet: spec
only until an `interactive` bridge verb lands (Go + mjs) and a live
render is proven on Stephanie's account. `choose_render` sends the
numbered fallback for these unless `allow_unverified=True`.
³ Pattern exists (copy_text button / toggle & calendar keyboards /
request_location / sendInvoice); adapter support owed.
`wa-official` and `telegram-userbot` cannot author buttons at all
(unsupported, numbered fallback) — capability references, not send
routes. Every cell: `probed=False`.

## Tests

`tests/test_wave28_buttons.py` — 27 tests, isolated venv
(`/tmp/w28buttons-venv`): builders/validation, per-route render
shapes, honest degradation, cell completeness, tap parsing (10
shapes), exactly-once + duplicate replay, cross-room/member
refusal, expiry/single-use/missing-id, stanza mismatch, handler
failure receipt, numbered fallback parity, flow-answer args,
multi-select, CTA journal-only, fake-transport loopback on 4
routes, every arena menu rendering native + bound wallet tap,
control gate, wa_routes cells, richmsg conversion.
Adjacent green: wave26 arena + wave25 wa_routes/richmsg + wave28
arena + buttons = 123 passed; wave20 parity remedies + wave26
wa_parity/platform_gaps = 53 passed. (Builder D's suite files
untouched; full suite not run here.)

## Gaps / owed

1. **Bridge `interactive` verb** (gobridge + whatsapp-bridge.mjs)
   accepting typed buttons so CTA/native-flow kinds can ride the
   live send path; until then only quick-reply/list ride
   `bridge_buttons`, the rest degrade to numbered/CTA text lines.
2. **Live proof**: render + tap on Stephanie's WhatsApp (personal
   route) and a Cloud DM when provisioned; promote cells only on
   evidence. Septorch parity claim stays partial/unverified until
   then.
3. ~~Send-side wiring~~ LANDED (wave-28 integrator): partner
   runtime binds arena menus via `bind_menu` at send
   (`_arena_reply`) and routes `ix:` taps through `dispatch_tap`
   (`_arena_menu_hook`, incl. numbered-pick re-entry).
4. Registry is in-memory (menu-session lifetime); a restart drops
   live menus — taps then refuse as unknown token and the member
   reopens. Persist only if live evidence shows restart pain.
