# Profiles department

Switchable per-person profiles: who is speaking, per chat. A
profile carries preferences (locale, timezone, model/provider
override + fallback chain, verbosity) — never a capability cut.
Capability is invariant across profiles; only lane width and
preferences adapt.

## Specialists

- `store.py` — durable profile record (`<home>/data/profiles.json`,
  schema-versioned with v0 migration, atomic fsync writes, `.bak`
  mirror recovery, corrupt-byte quarantine with save-refusal,
  `:memory:` that actually persists, export/import in one
  transaction, search, doctor).
- `service.py` — the one front door chat/CLI/brain share: stored
  owner/devon/custom records + live member views over the family
  roster, active profile per `chat_key`, create/update/delete,
  search, `switch_many` in parallel per-chat lanes, fail-open
  per-turn resolution (a malformed stored id lands on owner, never
  crashes the turn), true-label department learning on
  switch/update/delete.
- `tools.py` — registry tool + CLI surface (`profiles`,
  `profiles_department`; coordinator wires `register`).
- `department.py` — corporation organ: specialists registry,
  PriorityLaneExecutor lanes (per-key FIFO, reserved owner lane,
  aging, backpressure; `NM_PROFILES_WORKERS`, `0` = unlimited),
  metrics/health, learning stats, QA, standalone proof.

## Standalone

```sh
python -m nomorals.profiles demo
python -m nomorals.profiles.tools list --home /tmp/nm-home
```

Owner sovereignty: built-ins always exist and refuse deletion;
custom profiles are the owner's to create, edit and remove without
limit. Switching is owner-gated at surfaces; the service validates
existence and records the outcome.
