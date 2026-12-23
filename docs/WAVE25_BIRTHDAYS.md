# Wave 25 — Birthdays department (`nomorals/birthdays/`)

Builder H. Trigger: WABetaInfo beta-teardown screenshot reportedly showing
WhatsApp birthday reminders rolling out Dec 2026, with the group banner
limited to groups of **≤32 members**. That evidence is a screenshot report,
not a fetched/verified live feature (see `radar_sources.py` honesty notes).
Devon surpasses it regardless of WhatsApp's final shape.

## WhatsApp (reported) vs Devon (shipped here)

| Capability | WhatsApp (reported) | Devon |
|---|---|---|
| Group birthday banner | groups ≤32 members only | **all group sizes** (tested at 5,000 members); privacy via consent, not a size cap |
| Consent | platform contact graph | per-tenant opt-in (`unknown/pending/opted_in/opted_out/revoked`) + granular group-share / show-age / receive-wishes grants |
| Age display | — | only with explicit age consent **and** a known birth year; milestones (18/21/30…) only when age is public |
| Reminders | day-of reminder | advance + day-of per subscriber (default 7/1/0), each subscriber's own timezone + send time, exactly-once durable ledger |
| Wishes | manual | scheduled wishes, durable sqlite, exactly-once per sender→person→occurrence→channel, consent re-checked at send time |
| Leap day | unspecified | per-person policy: Feb 28 / Mar 1 / leap-years-only |
| Celebration hooks | — | 🎂 cake-reaction + cake-sticker **intent payloads** for the surface/sticker department, with text fallback |
| Provenance | — | every date records source (`self_declared`, `contact_import`, `vcard_import`, `group_admin`, …), detail, recorder, evidence ref |
| Import/export | — | vCard-ish dicts (`FN`/`UID`/`BDAY` + `X-NOMORALS-*`); external cards land `pending` — consent is never fabricated |
| Tenancy | single account | multi-tenant isolation: every table/query keyed by `tenant_id`; consent in one tenant never leaks to another |

## Package map

- `models.py` — `BirthdayDate` (optional year, leap-day occurrence math),
  `BirthdayContact` (consent + provenance), `ReminderPreference`,
  `Reminder`, `GroupBanner`/`BannerEntry`, `ScheduledWish`.
- `store.py` — durable sqlite (`$NM_HOME/birthdays.db` by default):
  contacts, reminder prefs, reminder ledger, wishes. Claim-before-send
  transactions make reminders/wishes exactly-once across restarts. A wish
  left in `dispatching` after a crash is **never auto-resent**; resolve it
  with `store.reconcile_dispatching(..., was_sent=...)` — guessing "not
  sent" is how exactly-once becomes twice.
- `service.py` — `BirthdayService`: contacts/consent, `upcoming`,
  `group_banner` + `banner_intents`, `due_reminders`/`send_due_reminders`,
  `schedule_wish`/`schedule_wish_for_next_birthday`/`dispatch_due_wishes`,
  vCard-ish import/export.
- `intents.py` — declared commands `birthday` / `birthdays` (name, aliases,
  intent id, arg schema, subcommands) + `parse_command`, and the
  `cake_reaction_intent` / `cake_sticker_intent` payload builders. Surfaces
  render/route these identically (surface parity); execution is the
  service's job.
- `transport.py` — `BirthdayTransport` protocol + `FakeTransport` (records
  sends, can simulate failures). No platform SDK imports in the department.
- `radar_sources.py` — tech-radar source descriptors for the integrator:
  WABetaInfo (`https://wabetainfo.com/`, beta teardown), WhatsApp Help
  Center (`https://faq.whatsapp.com/`), WhatsApp beta changelogs (no URL
  guessed). All labelled **unverified fetch** with the screenshot-evidence
  note. Wired by the wave-25 integrator into `tech_radar`'s
  `default_watchlist()` as disabled `FeedWatch` entries
  (`wabetainfo-whatsapp-beta`, `whatsapp-help-center`,
  `whatsapp-beta-changelogs` with no URL), unverified until
  fetch/parse shape is verified on the deployment host, per
  wave-24 radar honesty rules.

## Consent rules (the core invariant)

1. Default state is `pending`: a known date is invisible — no banner, no
   reminders, no wishes — until the person opts in **for that tenant**.
2. Granular grants (`share_in_groups`, `show_age`, `receive_wishes`) only
   take effect while `opted_in`; opting out/revoking clears them all, so a
   later re-opt-in starts explicit and clean.
3. A withdrawal beats a re-import: re-adding a contact can never silently
   upgrade `opted_out`/`revoked` back to `opted_in`.
4. Imports never fabricate consent. `X-NOMORALS-CONSENT` assertions are
   honoured only with `trust_consent_assertions=True` (e.g. re-importing
   our own export), and rule 3 still applies.
5. Wish consent is re-checked at dispatch time; a wish scheduled before a
   withdrawal is cancelled, not sent.
6. `forget_contact` erases the record from the tenant entirely.

## Commands

```
/birthday add <contact_id> <YYYY-MM-DD|--MM-DD> [display name]
/birthday show|forget <contact_id>
/birthday opt-in|opt-out <contact_id> [--age] [--groups] [--wishes]
/birthday wish <contact_id> <message...>
/birthdays [upcoming [days]] | today | banner
```

## Still owed (honest gates)

- Integrator wiring: command routing on real surfaces, banner rendering
  per platform route, sticker department consuming the cake intent,
  scheduler tick calling `send_due_reminders`/`dispatch_due_wishes`.
- Tech-radar: sources wired disabled/unverified (above); still owed —
  fetch-verify each on the deployment host before enabling, and confirm
  the WhatsApp feature + ≤32 rule from the Help Center once published.
- Live proof with Stephanie on a real group (banner + reminder + wish).
