# Wave 32 — Tech Radar: WABetaInfo verified, WhatsApp Help honest gap

Builder E. Scope: `nomorals/tech_radar/` (fetchers + exports), its
tests, this doc. No push from this builder. Network remains **OFF
by default** (`enabled=False`, `NM_TECH_RADAR_LIVE_FETCH=1` opt-in
unchanged); no repo code or test made real network traffic (fake
transport only). The verification below was done with web
search/open evidence on **2026-12-23** (MST; feed/article stamps
UTC), closing the wave-25 "wired disabled/unverified" gate for
exactly the sources that verified — and only those.

Verification caveat, same as wave 24: `browser.open` returns
extracted page text, not raw bytes. Shapes below are what the
extraction showed; fixtures are shaped like those observations. A
live fetch cycle on the deployment host is still owed before
claiming raw-XML parse proof (see "Still owed").

## Evidence

| Source | URL | Verified how (2026-12-23) | Verdict |
|---|---|---|---|
| WABetaInfo RSS | `https://wabetainfo.com/feed` | Search evidence named `wabetainfo.com/feed` as its RSS feed; **opened live**: channel "WhatsApp beta news for Android, iOS, Web, Desktop", WordPress generator, current items 2026-12-15…23 (newest "WhatsApp is rolling out a tool to schedule messages on Android", 2026-12-23T00:00:32Z) each with title, article link, pubDate and `?p=` guid | **Enabled** in `default_watchlist()` with `parser="whatsapp_beta"`, trust 0.7 (unofficial beta teardown, below official sources) |
| WABetaInfo article shape | `https://wabetainfo.com/whatsapp-is-rolling-out-a-tool-to-schedule-messages-on-android/` | **Opened live**: structured Key Points table — Feature: "Scheduled messages shortcut"; Status: "Rolling out"; Compatibility: "WhatsApp beta for Android 2.27.1.6 is a compatible update"; Availability info: "available to some beta testers, rolling out to more users over the coming weeks". Search results showed the same table/status/version shape across current Android/iOS items (e.g. email reminders Android+iOS 2026-12-21, loop short videos 2.27.1.5, call screening 2.26.49.7) | Parser target shape (below) |
| WhatsApp Help Center | `https://faq.whatsapp.com/` | Official domain corroborated; article/category pages exist and are current (search results + opened category page "Device \| WhatsApp Help Center", article list shape, no dates/feed). **Root fetch returned HTTP 403** to automated access. No RSS/sitemap/feed shape found or verified | **Stays disabled**, note updated with the 403 + no-feed evidence. Enabling would error every cycle or require guessing a shape |
| WhatsApp beta changelogs | — | No canonical public store/in-app beta-changelog URL verified | **Stays disabled, no URL** (never guessed); beta signal meanwhile via the verified WABetaInfo feed |

## Beta-feature parser (`parser="whatsapp_beta"`)

`FeedWatch` gains a `parser` field (`""` generic | `"whatsapp_beta"`;
unknown values refused, legacy JSON without the field still loads,
round-trip preserved). `parse_feed` now also captures WordPress
`content:encoded` as item `content` (full body, 8000-char strip)
while `summary` stays the short excerpt — generic improvement, all
existing feeds unaffected.

`parse_whatsapp_beta_feature(title, summary, content)` →
`WhatsAppBetaFeature{feature, status, platforms, versions,
availability}`:

- **Key Points table first** when present in the body
  (Feature/Status/Compatibility/Availability info); otherwise the
  title's own verb phrase ("WhatsApp is rolling out X on Android
  and iOS", "is working on X", "introduces X"). Body prose is
  deliberately *not* status evidence — articles narrate history
  ("was testing, now rolling out").
- **Status taxonomy**: `rolling_out` | `testing` |
  `under_development` | `announced` | `""` (unstated, never
  invented). Maturity maps under-development → `experimental`,
  the rest → `beta` (rolling out *to beta testers* is not stable).
- **Platforms/versions** only from title + compatibility line —
  the places an item scopes itself ("WhatsApp beta for Android
  2.27.1.6", iOS "26.45.10.73" shape) — never from body name-drops.
- Signals carry the structure: `version` = first beta version,
  capabilities gain `whatsapp beta`, `whatsapp <feature>`,
  `whatsapp <platform>`, `beta <status>`; summary is prefixed
  `WhatsApp beta [feature=…; status=…; platforms=…; versions=…;
  availability=…]`; `raw` gains `beta_feature/status/platforms/
  versions/availability`. Status joins the external-id digest, so
  testing → rolling-out re-emits under a stable guid while an
  identical cycle still dedupes.

If a deployment fetch shows the feed's items carry no
`content:encoded`, the parser degrades to title+excerpt extraction
(feature/status/platforms still land; version/availability only
when stated there) — enabling never depended on the full body.

## Default watchlist changes

- `wabetainfo-whatsapp-beta`: `https://wabetainfo.com/` →
  `https://wabetainfo.com/feed`, `enabled=False` → **enabled**
  (within the watchlist; the watchlist itself is still opt-in),
  `parser="whatsapp_beta"`, trust 0.7, note carries the evidence.
- `whatsapp-help-center`: still disabled; note now records the
  2026-12-23 verification attempt (pages exist, root 403, no feed
  shape) instead of "unverified".
- `whatsapp-beta-changelogs`: still disabled, no URL; note points
  at the WABetaInfo feed as the interim beta signal.
- Producer count when enabled: 19 → **20** (13 feeds + 5 repos +
  2 providers). Wave-24 test pins updated accordingly (enabled set
  + count), flagged here.

The wave-25 birthdays descriptor (`nomorals/birthdays/
radar_sources.py`) still describes the pre-verification state and
its tests pin it; the radar watchlist above is now the verified
record. Updating that descriptor is the birthdays owner's call.

## Tests

`tests/test_wave32_radar.py` (11 tests, fake transport only):
enabled-only-because-verified defaults (network off → zero
requests, producer built when opted in, Help/changelogs build
nothing), Help disabled-honestly (403 note, zero requests), parser
config round-trip/legacy/validation, Key Points table extraction,
title fallback multi-platform with no invented version,
under-development/testing + iOS version shapes, body-prose status
non-override, `content:encoded` capture, end-to-end enriched
signals (maturity/version/capabilities/raw), status-change
re-emit vs identical dedupe, generic feeds unchanged.

Isolated run (sandbox venv, `env -i`, no cacheprovider):
wave32 + wave24 + wave23 + wave17 = **61 passed**.

## Still owed (never claim complete)

- Live fetch cycle on the deployment host with the watchlist
  enabled: raw-XML proof for the WABetaInfo feed (does
  `content:encoded` carry the Key Points table there?), real
  dedupe on the second cycle, adoption lags in ladder inputs.
- WhatsApp Help Center: only enable if deployment egress passes
  Meta's 403 *and* a real feed/heading-diff shape is proven;
  a birthday-reminders help article, if/when published, is still
  the official confirmation of that feature + the ≤32 rule.
- Scheduling of the daily radar cycle (unchanged from wave 23/24).
