# Legal + scam + security — standalone (census queue #16)

Base `origin/main` 4f0beb8. Branch `feat/legal-scam-security`.

## Legal
Before: `portfolio.ensure_schedule` + `regulatory.ensure_schedule` had zero
production callers (obligation/regulatory watch never registered; regulatory
could never register from a sync boot), no brain tool, hard caps
(`_MAX_VARIANTS=7`, failure ledger 200, doc text silently truncated 200k).

Now: `legal/jobs.py` registrars speaking both scheduler shapes, churn-free,
routine tick tools in the routine allowlist, boot-wired; brain tool `legal`
(contract|portfolio|regulatory|aid|research|citations|status|caps);
`legal/limits.py` `NM_LEGAL_*` caps unlimited default (failure ledger named
protective 200, 0=unlimited); honest `legal/status.py`; `/legal status|caps`;
legal push kind earns its button strip. Regulatory live fetching stays the
existing opt-in fetcher seam, reported honestly (`fetcher_wired: False`).

## Scam
Before: library-only scoring, indirect via property `/scamcheck`, no own
chat/CLI/brain surface, `assess_listing` test-only, thin signal coverage
(bank impersonation + lookalike URL + OTP scored only "review").

Now: 22 descriptors + structural offline URL scoring (lookalike brands incl.
NG fintechs, punycode, shorteners, credential paths; official domains never
flag); brain tool `scam_assess`, chat `/scam assess|listing|status|caps`
(designed, copyable, corresponding buttons), CLI `nm scam …`;
`assess_listing` revived through all surfaces; group scam-link feed verdicts
merge into the same report (`links=feeds` opt-in); `NM_SCAM_*` caps/threshold
modes unlimited default. Heuristic-vs-verified stated in status. `scamcheck`
added to PUBLIC_COMMANDS, restoring its documented community access.

## Security
Before: arsenal wired but no status surface, 126 hard truncation sites,
stale duplicate modules (`plugins/_init_.py`, `plugins/payloads.py`,
`plugins/session_forge.py`, zero refs), combo/forge plugins + HackerOne only
in sub-registers, long tail without plain-language dispatch.

Now: `security/standalone.py` classifies every module wired (46) /
library-only (30) / dead (0) with evidence and heuristic/verified labels,
backends present/missing with named fixes; `security/limits.py` 16
`NM_SECURITY_*` knobs (unlimited default; named protective defaults);
dead duplicates removed; brain tool `security_status` action dispatch
(status|caps|modules|backends|plugins|hackerone|audit|patterns|payload|
egress); chat `/security …`, CLI `nm security …`. CR-6 bridge auth untouched
(deprioritised by owner).

## Try it
`/legal status` · `/legal caps` · `/scam assess <message>` · `/scam status` ·
`/security status` · `/security modules` · `nm scam status` ·
`nm security caps` · ask Devon for legal status, a scam assessment, or
security status.

## Honest gaps
Live Telegram/WhatsApp tap-through, regulatory fetcher, scam feed mode, and
Tor/AV/keyed security sources need the owner's box/keys; status surfaces name
what is missing rather than faking it.


Scam intel department (`nomorals/scam/intel/`): durable verdict store with owner feedback precision/recall and allow/block lists, identity evidence (homoglyph/typosquat domains, email-header authentication, indicators), and campaign clustering over parallel batch assessment.
