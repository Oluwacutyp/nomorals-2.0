# Wave 25 — Platform feature-parity audit organ (builder C)

`nomorals/tech_radar/platform_parity.py` — Devon vs the platforms
themselves: WhatsApp native / Baileys / whatsmeow / best WhatsApp
bots, Telegram Bot API / MTProto / userbot, and Discord native + bot
platform. This is the **external** catalog (what the platform offers,
whether Devon can do it). It complements, and does not replace:

- `social/chat/parity.py` — the *internal* command × surface matrix
  (no silent no-reply gate, wave 18).
- `tech_radar/producers.py:PlatformMatrixProducer` — heuristic
  capability × surface token scan. This organ is the named,
  evidence-cited catalog that producer's heuristic approximates;
  wiring the producer to consume this catalog is a deliberate
  follow-up, not done here (no auto-registration, `__init__` and
  `default_producers` untouched).

## Counts (at build, grep-verified against the tree)

181 features total.

| Platform | implemented | partial | gap | platform-limited | unverified | total |
|---|---:|---:|---:|---:|---:|---:|
| WhatsApp | 35 | 12 | 14 | 3 | 5 | 69 |
| Telegram | 31 | 17 | 18 | 1 | 3 | 70 |
| Discord | 6 | 12 | 22 | 2 | 0 | 42 |
| **Total** | **72** | **41** | **54** | **6** | **8** | **181** |

Reading: WhatsApp and Telegram adapters are deep (status/channels/
communities/catalog/labels/polls/view-once on WhatsApp; topics/
stories/custom emoji/business intake/ephemeral/drafts on Telegram).
Discord is the thin surface — a user client with send/edit/react/
threads-participate, and most of the bot platform (slash commands,
components, automod, audit log, roles, events, forum/media
channels, voice/stage) absent. The single biggest structural remedy
in the catalog is a Discord **bot-account route** beside the user
client (best-route routing, per Stephanie's multi-route directive);
it lifts `dc.slash_commands` and `dc.autocomplete_context_menu` out
of platform-limited and unblocks roughly a dozen Discord gaps.

## Honesty rules

- Every row: `platform`, `feature`, `routes`, `benchmark`
  (native/library/best-bot reference), `status`
  (`implemented` / `partial` / `gap` / `platform-limited` /
  `unverified`), `evidence` (`module:symbol` from grep, or the
  literal `none found`), `remedy` (next step; for implemented rows,
  live proof still owed), plus a `probe` regex + files.
- `implemented` = adapter code path found by grep. It is **not**
  live proof. `unverified` rows (8: e.g. WhatsApp sticker
  reactions, poll multi-select, HD media, usernames, encrypted
  backup; Telegram two-step, livestreams, passkeys/Cocoon) are
  features grep could not settle — named, never upgraded or dropped.
- `platform-limited` (6) means Devon's current routes cannot
  express it: WhatsApp status 2x playback (viewer-side), template
  messages (Cloud API only), calls (bridges carry no call media);
  Telegram secret chats (not on the Telethon route); Discord slash
  commands + autocomplete/context-menu (bot account only). Each
  remedy names the route change that lifts it.
- False-friend tokens were checked by hand: gateway `chat_lock`
  hits are threading locks (WhatsApp chat lock stays a gap);
  WhatsApp `quick_reply` hits are button forms (business quick
  replies stay a gap); Telegram `can_manage_video_chats` is a
  permission flag (voice chats stay a gap).

## Self-verification (drift)

`verify_evidence(root)` re-greps every probe: an implemented/partial
row whose probe vanished, or a gap row whose probe appeared, is
reported as drift for re-judging — the catalog never auto-upgrades
its own verdicts. At build this caught four wrong first-pass
verdicts, all corrected with evidence: WhatsApp `/tagall`+hidetag
mentions exist (implemented), Telegram invoices are XTR Stars
(Stars partial, fiat partial), Telegram voice chats are only a
permission flag (gap stands, probe tightened), Discord envelope
carries a `forward: None` slot (partial). Final state: **no
evidence drift across 181 features**.

## API / CLI

```python
from nomorals.tech_radar.platform_parity import (
    CATALOG, catalog, catalog_dict, counts, gap_report,
    render_markdown, signals_for_gaps, verify_evidence, audit,
    PlatformParityProducer)

counts()                       # by status, overall + per platform
catalog("discord", "gap")      # filtered rows
catalog_dict()                 # machine-readable catalog + counts
gap_report()                   # open items, priority-ordered
render_markdown()              # human gap report
signals_for_gaps(now=...)      # radar Signals (producer shape)
verify_evidence(".")           # drift list vs the tree
audit(".", now=...)            # counts + open + drift + signals
PlatformParityProducer().produce(ctx)  # duck-typed ProducerContext
```

```bash
python -m nomorals.tech_radar.platform_parity                 # gap report
python -m nomorals.tech_radar.platform_parity --json --gaps
python -m nomorals.tech_radar.platform_parity --platform discord --status gap --json
python -m nomorals.tech_radar.platform_parity --verify-root .  # exit 1 on drift
python -m nomorals.tech_radar.platform_parity --signals
```

Radar emission uses the existing producer signal shape
(`kind=PLATFORM`, `source="producer:platform_parity_audit"`,
`external_id="parity-audit:<feature-id>"` for ledger dedupe,
raw producer/provenance/status/platform pairs, trust 0.7 = grep
evidence). Default emission: gap + partial + unverified (103
signals at build); platform-limited rows are excluded by default
(route decisions, not radar noise) and can be requested explicitly.

## Named top gaps (not faked, remedy in catalog)

- **WhatsApp**: business quick replies, away/greeting automation,
  catalog cart/orders, Flows, sticker annotations, status
  music/collage, voice-note speed (Devon re-encode equivalent),
  live location, group events, chat lock, passkeys, avatar/AI hub,
  channel monetization, click-to-WhatsApp ads.
- **Telegram**: checklists, suggested posts, direct-messages
  channel, paid media/paid reactions, collectible gifts, live
  stories, voice chats, link-preview control, deep links, login
  widget, Passport, games, protected content, message effects,
  affiliate, fact-check, AI editor, MTProto proxy.
- **Discord**: forum/media channels, pinned, voice/stage,
  soundboard, activities, events, automod, audit log, roles/
  permissions, onboarding, discovery, boosts/Nitro, super
  reactions, message effects, avatar-deco shop, quests/Orbs,
  family center, clips/remix, webhooks, invites/slowmode/admin,
  Clyde.

## Tests

`tests/test_wave25_platform_parity.py` — 10 isolated tests (catalog
integrity, task-named feature coverage, counts/filters,
machine-readable shape, gap-report ordering, radar signal shape +
stable dedupe ids, producer duck-typing, synthetic-tree drift
kinds, audit bundle, CLI modes). No network, no adapter imports.
