# Wave 34 — Themes/Design Live-Proof Prep + Checklist

Builder C. Wave 33 built Neon Empire / Royal Ledger / Lagos Pop
rotating (Stephanie's pick: all three, by season/tenant) and wired
`/design` over a fake sender; its docs named the debt plainly —
preview cards in a real group, a rotation changeover, SVG/buttons
on Telegram + WhatsApp, live with Stephanie. This wave prepares
that run end to end. **Nothing here is live proof**: the fake
transport proves render/tap *shape*, the endpoint answers an
honest **503** until the deployment is configured, and only the
`--live` run with Stephanie tapping on her phone can claim the
themes render live. No push from this builder; integrator wiring
(one registration call in `api/server`) is listed under Still owed.

## What was built

| Piece | File |
|---|---|
| Checked theme × platform packet + fake transport + bound taps | `nomorals/designux/live_proof.py` |
| `POST /probe/themes-design` endpoint (auth, dedupe, honest 503/502) | `nomorals/api/theme_probe_routes.py` |
| Env-configured deployment runner (pre-send preflight) | `nomorals/api/theme_probe_runners.py` |
| Campaign script (dry-run / `--fake` / `--live`) | `scripts/probe_themes_design.py` |
| Tests (socket-guarded, fake transports only) | `tests/test_wave34_themes_live_proof.py` |

Standalone proof, sends and mints nothing:

```
python3 scripts/probe_themes_design.py --fake --tenant lagos-group
```

renders all six cells (3 themes × WhatsApp/Telegram), drives
sends/taps through the fake transport, and prints the checklist
lines below with a `SHAPE OK` verdict. Dry-run plan (what `--live`
would do, env names only): `python3 scripts/probe_themes_design.py`.

## The packet: what each cell proves in shape

Per theme × platform: themed identity (palette, motif, divider,
pattern), font trio samples with plain twins (header/body/accent
letter-coverage 100%, plain inversion checked — smallcaps inverts
case-insensitively by design), preview text card + SVG
(`role='img'`, title/desc alt) + alt text, rich card
text/HTML/SVG, platform message render with plain twin and chunk
caps, WCAG audit (all three families AAA ink/muted in both
variants), and platform-shaped buttons from one semantic set
(`theme:<name>:keep|next|cancel`):

- **WhatsApp**: NativeFlow quick-reply (≤3, titles ≤20 chars) +
  list rows (≤24-char titles) + numbered-text fallback, all naming
  the same actions. Named gap: no button colours on this route;
  tone rides the label/motif. A live render that degrades to
  numbered text is a fallback verdict, never a native pass.
- **Telegram**: inline keyboard, `callback_data` inside the
  64-byte budget, real `style` tones (cancel = danger).
- **Rotation**: today's `theme_for_day` decision + source, next
  changeover in the future, 21-day schedule covering all three
  families with zero repeats across cadence-block boundaries.
- **Taps (fake)**: send deduped on `op_id`; each button bound to
  the member it was sent to, single-use, expiring; stranger poke
  refused without consuming; replay = duplicate receipt, handler
  never re-run. Ack carries `fake=True, live=False`.

## Expected renders (check against the phone)

Default variants (Neon dark-first, Royal/Lagos light-first);
season bends the accent ≤14° and tenant nudges it, so exact accent
hex varies — motif/fonts/divider/pattern do not.

### ⚡ Neon Empire — electric night-city empire (dark)
Divider `≋≋ ⚡ ≋≋`, pattern `circuit-grid`, fonts
`sans_bold_italic / sans / monospace`
(𝘼𝙧𝙚𝙣𝙖 𝘾𝙝𝙖𝙢𝙥𝙞𝙤𝙣). Deep midnight ground, electric cyan
signal, magenta + lime sparks. Buttons: ⚡ Keep theme /
⚡ Next theme / ⚡ Cancel.

### ♛ Royal Ledger — velvet, gold leaf, ceremony on record (light)
Divider `❖ ───── ❖`, pattern `damask-diamond`, fonts
`serif_bold / serif_italic / script`
(𝐀𝐫𝐞𝐧𝐚 𝐂𝐡𝐚𝐦𝐩𝐢𝐨𝐧). Warm ivory ground, deep violet accent,
antique gold secondary. Buttons: ♛ Keep theme / ♛ Next theme /
♛ Cancel.

### 🌴 Lagos Pop — sun, street colour, celebration (light)
Divider `◆ ☀ ◆ ☀ ◆`, pattern `ankara-geometry`, fonts
`sans_bold / sans / smallcaps`
(𝗔𝗿𝗲𝗻𝗮 𝗖𝗵𝗮𝗺𝗽𝗶𝗼𝗻). Warm sunlit ground, danfo-amber
signal, palm green, hibiscus coral. Buttons: 🌴 Keep theme /
🌴 Next theme / 🌴 Cancel.

On both platforms every card must show: styled title + divider,
theme/season/variant/pattern rows, description naming the font
trio, plain twin readable without the styled alphabet, and the
three buttons. Telegram buttons carry colour tones; WhatsApp
buttons do not (named gap, label carries it).

## Deployment config (env only; body can never name a destination)

| env | meaning |
|---|---|
| `NM_PROBE_THEMES_TENANT` | tenant label whose identity the cards wear (the test group) |
| `NM_PROBE_THEMES_WHATSAPP_CHAT` | WhatsApp destination key/JID for the three WA cards |
| `NM_PROBE_THEMES_TELEGRAM_CHAT` | Telegram destination key/id for the three TG cards |
| `NM_PROBE_THEMES_MEMBER` | member id allowed to tap (Stephanie on both surfaces) |
| `LIVE_PROOF_THEMES_BEARER` | dedicated probe bearer (endpoint + script; never the owner token by necessity) |
| `LIVE_PROOF_THEMES_PROBE_URL` | script-side endpoint URL |
| `NM_PROBE_MIN_INTERVAL_S` | min interval between executed runs (default 5, 0 disables) |

Plus the live seams bound on the runtime by the integrator:
`themes_probe_sender(cell, destination=, member=, timeout_s=)` →
`{sent, render, route}` over the real gateway/adapters, and
`themes_probe_tap_waiter(action, member=, timeout_s=)` →
`{tap_received, dispatched_once, duplicate_dispatches}` over the
bound interactive registry / callback funnel. Missing tenant/chat/
member → no runner → **503 `runner_not_wired`** naming the missing
env. Config present but seams unbound or a requested platform's
destination missing → **503 `probe_unconfigured`** raised in
preflight, *before anything is sent*. The fake transport is never
substituted for a live send.

## The live checklist (with Stephanie)

1. **Preflight (no traffic)**: `python3 scripts/probe_themes_design.py`
   (plan) and `--fake` (shape). Both must be clean; a shape failure
   is fixed in code, never taken live.
2. **Configure** the deployment env above + bind the two seams;
   restart. Confirm `server.theme_probe_wiring` shows
   `configured: true` (booleans/env names only, no destinations).
3. **Run**: `python3 scripts/probe_themes_design.py --live
   --out records.json`. Six cards arrive: Neon/Royal/Lagos Pop on
   WhatsApp, then the same three on Telegram (order may interleave
   by cell).
4. **Stephanie checks each card** against Expected renders above:
   motif, divider, styled fonts, palette family, plain twin, alt/
   caption where the route shows media. Note any cell that looks
   plain, washed out, or wrong-family — that cell fails even if
   the ack passes; her eyes are the human check.
5. **Stephanie taps ⚡/♛/🌴 Keep theme on each of the six cards.**
   Each tap must answer exactly once (no double reply, no silent
   tap). Tapping again must not re-dispatch.
6. **Verdict**: script prints `VERIFIED` only if the ack re-checks
   field by field — `live=true, fake=false`, cells 6/6,
   fonts/cards/buttons/WCAG/rotation ok, sent 6, render `native`
   on both platforms with named routes (baileys/whatsmeow/cloud;
   telegram-bot/userbot/mtproto), taps 6, duplicate dispatches 0,
   rotation covering all three families, next changeover named.
   One `surface` probe record per platform merges into
   `records.json` (fresh 6h).
7. **Rotation changeover**: note `today_theme` + `next_change`
   from the verdict; on/after that date, `/design identity` in the
   test group must show the next family in the block sequence
   (printed by `--fake`). That second observation closes the
   changeover half; until then it is scheduled, not proven.
8. **Variant spot-check (optional, same run shape)**:
   `--live --dark dark` / `--dark light` forces the other variant
   of every family (Royal/Lagos dark, Neon light).

## Failure remedies

- **503 `runner_not_wired` / `probe_unconfigured`** — deployment
  config/seams incomplete; the ack names exactly what is missing.
  Set/bind in the deployment, re-run. Never paste secrets in chat,
  never widen the claim.
- **render = numbered/text on WhatsApp** — that route degraded
  (unacked-interactive learning, bridge verb missing). The ack is
  `ok=false` by design; fix the route, do not claim buttons.
- **Fonts arrive plain** — styled alphabets stripped by client or
  route. Plain twin must still read correctly; record the cell,
  fix root cause (route encoding), re-run that platform only
  (`--platforms whatsapp`).
- **Tap missing / dispatched twice** — binding/dedupe regression;
  stop before menus rely on it (wave-28/32 exactly-once contract).
- **502 runner_error / malformed_runner_ack** — delivery unknown,
  no counts claimed; same idempotency key replays the verdict
  instead of re-sending. Fix the runner/seam, use a fresh key.
- **Wrong family today / changeover missed** — rotation source in
  the ack says pin/override/rotation; a tenant pin outranking
  rotation is sovereignty working, not a bug — check the override
  before touching rotation code.

## Still owed (never claim complete)

- Integrator wiring: register `register_theme_probe_routes` beside
  `register_probe_routes` in `api/server`, bind
  `themes_probe_sender` / `themes_probe_tap_waiter` over the real
  gateway + interactive registry, set deployment env. Untouched
  here per builder ownership (probe/design files only, no push).
- The live run itself with Stephanie (steps 3–7 above), including
  the rotation-changeover observation on the named date.
- SVG-as-media delivery per route (packet SVG is generated and
  hashed; whether WA/TG routes ship it as image vs text card is
  sender-seam behaviour the live run must observe, not assume).
- Motion/sticker/audio expressions per family and per-family A/B
  attractiveness once live exposures exist (wave-33 owed items,
  unchanged).
