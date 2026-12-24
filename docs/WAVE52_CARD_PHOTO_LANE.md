# Wave 52 — Card PNG photo send lane (builder C)

Wave 51 owed: "the surface send lane must carry the PNG photo
leg (today the reply lane carries caption + buttons + numbered
text)." This slice wires it, fake legs only; no commit/push
from here; suite-queue files and dice/departments catalog
counts untouched (builder B). Domain naming only.

## What shipped

- **`nomorals/arena/card_photo_lane.py`** (new) — the lane:
  packet PNG bytes verified (magic + sha256 pin; corrupt /
  undecodable / mismatched bytes never sent), spooled
  content-addressed (`<sha256>.png`, atomic, same card reuses
  the file), and handed to the surface as an
  `ActionableMessage` media head. `deliver_card_photo` is the
  same leg against an injected route directly:
  `gateway.send_file` (kind=image, caption + buttons,
  `send_id` = dedupe key) > `adapter.send_photo` >
  `adapter.send_media` (MediaRef image/png).
- **Exactly once** — bounded claim ledger keyed by
  (surface, chat, card fingerprint, inbound message id):
  redelivery of the same request = `deduped`, route not
  called again; asking again under a new message id sends a
  new photo. Claim taken before the attempt and kept on
  route failure (the caption + numbered fallback already
  answered that reply — no second photo beside it); a
  never-attempted `pending` (no route injected) releases so
  a later real route can send.
- **Caption + buttons attached** — runtime passes its bound
  `ix:` rows; direct legs default to the packet caption +
  surface-leg button rows. Over the caption cap, the
  existing media-head branch sends the photo with the
  packet's short headline and the full text + buttons follow.
- **Honest fallback** — raster unavailable, SVG packet,
  corrupt PNG, no route, raising/refusing route: leg labelled
  `fallback`/`pending` with the reason named, SVG + numbered
  twin attached, reply note rewritten pre-send so it stays
  true either way ("photo rides where the route carries it —
  if it can't, this caption + numbered picks are the card").
  SVG is never dressed as a photo.
- **Runtime wiring** (`PartnerRuntime._arena_reply` +
  `_arena_card_photo`) — card packet in the result becomes
  the media head before any early return (menu-less and
  bind-failure paths keep the photo; caption + numbered
  ride), spool under `<home>/card-photos`, inbound message
  id threaded from all three call sites. The existing
  `_send_control_reply` lane then sends photo + caption +
  bound buttons via adapter `send_media` (WA image / TG
  photo), quoting the command; send failure falls back to
  the text reply unchanged.
- **Parity honest-degraded** — `card_delivery.parity_cells`,
  `social.chat.parity` arena_card cells, and WA card route
  cells name the wired lane and stay `degraded` until live
  proof; WA card render is now
  `photo+caption+buttons_or_list+numbered` (wave-51
  assertions updated). Numbered cells stay `works`.

## Proof

- `tests/test_wave52_card_photo_lane.py` — 10 tests, isolated
  (tmp spool, fresh lanes, fake gateway/photo/media routes):
  WA gateway leg caption/buttons/send_id/PNG bytes + dedupe
  + re-ask, TG `send_photo` and WA `send_media` verbs,
  raster-unavailable SVG/text fallback with no route call,
  corrupt PNG (sha/magic/b64) never sent, route raise/refuse
  fallback with claim kept, no-route pending then real route
  sends, media-head ready/deduped/surface fallback + notes,
  runtime `_arena_reply` photo head + bound `ix:` buttons +
  note swap + deduped second delivery, parity/WA cells
  degraded with lane named.
- Adjacent: wave-51 dispatch tests re-run green. Wave-51
  catalog total pin (162) currently reads 163 in the shared
  tree from builder B's dice primary landing concurrently —
  left to builder B/integrator, not touched here.

## Owed (named, not claimed)

- **Live proof with Stephanie**: card photo + button taps on
  WhatsApp/Telegram in a real group (bridge `send_media`
  image form, TG photo + keyboard, caption caps on real
  cards). Parity stays degraded until probed.
- **Pillow in deployment** for `png_ready`; without it the
  lane degrades honestly to SVG + text (named in-reply).
- Card-duty settlement and full-suite green remain owed as
  named in wave 51.
