# Wave 24 — Tech Radar Watchlist Defaults (Research-Verified)

Builder D. Base main `1e28ce7b`. Fills `default_watchlist()` in
`nomorals/tech_radar/fetchers.py` with entries covering Devon's
departments. **Every URL below was research-verified on
2026-12-23** (`browser.search` + `browser.open` of the actual
page/feed, confirming it exists and is the official
changelog/feed/releases source). No URL was guessed or
constructed from a domain. Entries that could not be verified as
fetchable official feeds ship **disabled with an honest note**.
Network remains **OFF by default** (`enabled=False`,
`NM_TECH_RADAR_LIVE_FETCH=1` opt-in unchanged); no repo code or
test made real network traffic (fake transport only).

Verification caveat, stated plainly: `browser.open` returns
extracted page text, not raw HTML bytes. Heading shapes below are
what the extraction showed; test fixtures are shaped like those
observations. A live fetch cycle on the deployment host is still
owed before claiming raw-HTML parse proof (see "Still owed").

## Enabled feed entries (verified 2026-12-23)

| Entry | URL | Source / officialness | Verified how | Format | Parser route | Trust | Departments |
|---|---|---|---|---|---|---|---|
| telegram-bot-api-changelog | https://core.telegram.org/bots/api-changelog | Telegram official Bot API changelog | opened; dated h4 headings, Bot API 10.5 (2026-11-22) newest | HTML headings (dated) | FeedFetcher dated-heading | 0.95 | community, social |
| discord-developer-change-log | https://docs.discord.com/developers/change-log | Discord official developer docs | opened; undated h2 entry titles ("Overflow Menus…", "Channel Obfuscation is Now Live for All Bots"), h3/h4 subheadings | HTML headings (undated) | FeedFetcher top-level-heading (new) | 0.95 | community, social |
| anthropic-release-notes | https://platform.claude.com/docs/en/release-notes/overview | Anthropic official Claude Platform docs | opened; dated h3 headings newest-first ("December 22, 2026") | HTML headings (dated) | FeedFetcher dated-heading | 0.95 | llm |
| gemini-api-changelog | https://ai.google.dev/gemini-api/docs/changelog | Google official Gemini API docs | opened; dated h2 headings ("December 18, 2026") | HTML headings (dated) | FeedFetcher dated-heading | 0.95 | llm |
| openai-api-changelog | https://platform.openai.com/docs/changelog | OpenAI official API docs ("Updates \| OpenAI API") | opened; undated feature h3s, then "Changelog" with h3 month headings ("December, 2026") and dated entries as section text | HTML headings (month) | FeedFetcher month-date (new) + summary digest (new) | 0.95 | llm |
| openrouter-changelog-rss | https://openrouter.ai/docs/changelog/rss.xml | OpenRouter official docs changelog | search evidence (apibreak.dev fetched it 200, 15 items, 2026-12-01) + opened; dated items with guids | RSS 2.0 | FeedFetcher RSS | 0.90 | llm |
| python-insider-rss | https://blog.python.org/rss.xml | Official Python Insider blog | opened; real RSS with pubDates ("Python 3.16.0 alpha 3", 2026-12-15) | RSS 2.0 | FeedFetcher RSS | 0.95 | core |
| ffmpeg-news-rss | https://ffmpeg.org/main.rss | Official FFmpeg site | ffmpeg.org opened (dated news, ordinal dates); homepage links main.rss; opened, real RSS, same items | RSS 2.0 | FeedFetcher RSS (+ ordinal-date parse, new) | 0.95 | voice, core |
| chrome-releases-atom | https://chromereleases.googleblog.com/feeds/posts/default?redirect=false | Official Chrome Releases blog | opened current (Stable 2026-12-18, Dev 2026-12-21); plain feed URL redirects to a stale Feedburner copy, `?redirect=false` is the documented live route | Atom | FeedFetcher Atom | 0.90 | browser |
| whatsmeow-commits-atom | https://github.com/tulir/whatsmeow/commits.atom | tulir/whatsmeow — real upstream, **unofficial** WhatsApp multidevice library | opened current (proto update 2026-12-22); repo has **0 releases, 0 tags**, so releases route would emit nothing forever | Atom (commits) | FeedFetcher Atom | 0.80 | community, social |
| tdlib-commits-atom | https://github.com/tdlib/td/commits.atom | Official TDLib repo | opened current (2026-12-21 commits); **0 releases**, 1 tag | Atom (commits) | FeedFetcher Atom | 0.85 | community, social |
| discord-py-tags-atom | https://github.com/Rapptz/discord.py/tags.atom | Rapptz/discord.py — real upstream | releases page opened: "There aren't any releases here"; tags.atom opened (v2.7.1 newest) | Atom (tags) | FeedFetcher Atom | 0.85 | community |

## Enabled GitHub repo watches (new `RepoWatch`, verified 2026-12-23)

| Repo | Verified how | Trust | Departments | Note |
|---|---|---|---|---|
| WhiskeySockets/Baileys | releases page opened; active releases (v7.3.0 2026-12-22, v7.2.4 2026-12-17) | 0.80 | community, social | **Unofficial** WhatsApp protocol library — protocol-breakage/account-risk signal, labelled as such in config |
| aiogram/aiogram | releases page opened; Bot API 10.5 support release; 104 releases | 0.90 | community | Not a declared dep; tracks Bot API versions |
| yt-dlp/yt-dlp | releases page opened; monthly stable releases with extractor changes | 0.90 | voice, core | PyPI dep watch covers version; this adds release notes |
| microsoft/playwright | releases page opened; notes name bundled Chromium/Firefox/WebKit versions | 0.90 | browser | PyPI dep watch covers version |
| telegramdesktop/tdesktop | releases page opened; frequent official releases (v7.5.4 2026-12-22), 892 releases | 0.90 | community, social | Carries MTProto layer bumps ahead of layer docs |

`RepoWatch` gives repos departments/capabilities/trust/enabled/
note (previously hardcoded `core`/0.9). Bare `"owner/repo"`
strings and wave-23 JSON still load and normalize; round-trip
equality preserved.

## Disabled entries — honest gaps, never invented

| Entry | State | Evidence (2026-12-23) |
|---|---|---|
| whatsapp-platform-changes | URL set, **disabled** | Official Meta changelog URL `https://developers.facebook.com/documentation/business-messaging/whatsapp/changelog` corroborated verbatim by multiple secondary sources citing Meta (docs moved from `/docs/whatsapp/` to `/documentation/business-messaging/whatsapp/`), **but direct automated fetch returned HTTP 403**. Not claimed as directly verified. Enable only if deployment egress passes; otherwise it errors every cycle. |
| telegram-mtproto-layer-changelog | URL set, **disabled** | `https://core.telegram.org/api/layers` opened and exists (docs layer 225), but extracted shape is prose + huge constructor lists with no dated/layer headings observed — generic-parser shape unproven. Layer signal meanwhile via tdesktop releases + tdlib commits. |
| mt5-platform-updates | no URL, **disabled** | No official MT5/MetaQuotes feed found. Platform updates are MQL5 forum topics (e.g. `https://www.mql5.com/en/forum/523451`, build 6410, 2026-12-11, opened). `mql5.com/en/blogs/rss` is community trading blogs, **not** platform updates — deliberately not used. |
| telethon-upstream | no URL, **disabled** | LonamiWebs/Telethon **archived on GitHub 2026-02-21, moved to Codeberg** (`codeberg.org/Lonami/Telethon`); no verified releases feed there (URL not guessed). Release signal covered by PyPI declared-dep watch (telethon is a declared dep). A GitHub repo watch would be stale/misleading, so none was added. |

Also checked, not added: OpenRouter model announcements have no
verified feed beyond the changelog RSS above (provider `/models`
watch already in defaults); Anthropic `feed.xml` was mentioned by
a third party without a verifiable URL — not guessed, the dated
release-notes page covers it.

## Parser changes (generic, shape-based — no site selectors)

- `parse_datetime`: ordinal days ("November 20th, 2026", FFmpeg
  titles) and month-year headings ("December, 2026" → month start,
  OpenAI changelog). No day invented beyond what the heading
  states; "Bot API 10.5" / "Layer 225" still parse to no date.
- HTML/Markdown changelog: when no heading is dated, keep only
  the top heading level present — Discord's undated h2 entries
  survive, their h3/h4 subheadings ("Why Are We Making This
  Change?") no longer become fake entries. Dated pages unchanged.
- `FeedFetcher` digest now includes the summary
  (`guid|title|summary`): month-heading and edited entries
  re-emit when content changes instead of deduping away under a
  stable guid; an identical cycle still dedupes.

## Tests

`tests/test_wave24_radar.py` (15 tests, fake transport only):
default shape (network off → zero requests, every entry tagged
with departments/capabilities/trust/note, enabled ⇒ https URL),
department coverage, exact enabled/disabled entry sets, config
round-trip incl. defaults, legacy string-repo compat, producer
count (12 feeds + 5 repos + 2 providers = 19; disabled build
nothing), ordinal/month-year datetimes, and fixtures shaped like
the real Discord/Anthropic/Gemini/OpenAI/Python/FFmpeg/Chrome/
whatsmeow-commits/discord.py-tags/OpenRouter pages plus GitHub
releases JSON tag flow.

Isolated run (sandbox venv, `env -i`, no cacheprovider):
wave24 15 + wave23 22 + wave22 15 + wave17 13 = **65 passed**.

One minimal wave-23 test pin updated (flagged): the WhatsApp
default now carries the corroborated URL while staying disabled,
so `wa.url == ""` became a `developers.facebook.com` prefix check
in `test_default_watchlist_shape_and_env_opt_in`.

## Still owed (never claim complete)

- Live fetch cycle on the deployment host with the watchlist
  enabled: raw-HTML parse proof for each enabled feed (this wave
  verified extracted text + fixture shapes), real GitHub rate
  limits, provider keys.
- WhatsApp changelog: confirm whether deployment egress passes
  Meta's 403; only then enable.
- MTProto layer page: prove or build a heading shape before
  enabling; until then tdesktop/tdlib carry the layer signal.
- Scheduling of the daily radar cycle (unchanged from wave 23).
