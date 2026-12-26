# System profile department

Devon's live machine profile (`nomorals/system_profile/`): one
assembled view of the host she runs on over the single detection
truth in `core.profile` — detected kind vs config pin, OS/distro,
CPU, RAM, disks + SMART, uptime, network, battery/thermal, GPU,
antivirus (`profile.py` + `detect.py`, parallel probe lanes with
per-probe budgets, honest gaps never faked), a cached
stale-while-revalidate snapshot and live watcher whose reads never
block behind a scan (`live.py`), installed-app inventory across
platform sources (`apps.py`), and the corporation around them
(`department.py`: specialists/pipeline, metrics/health/learning
with true labels, QA, standalone proof) over a durable ledger
(`state.py`: metrics, audit trail, privacy-minimal snapshot
history under `$NM_HOME/system_profile/`). Capability is
identical across profiles; only lane width and budgets adapt
(workers 0 = owner-unlimited).

## Parity surface (wave 268)

`GET/POST /v1/devon/system-profile`,
`python -m nomorals.system_profile <action>`, the existing
`/sysprofile` chat surface and the `system_profile` /
`system_profile_department` brain tools delegate to
`nomorals.system_profile.query` — catalog reads paged,
create-nothing and detect/scan-free (counts only), profile
content, filters and writes POST-only behind tenant+owner,
garbage/`"false"`/bare-string/falsy-zero types named (workers 0
= owner-unlimited, max_age_s 0 = always revalidate,
probe_timeout_s 0 = no budget), offline by default (public-IP
STUN only on explicit `public_ip` true), hostname/IP/resolver/
serial/path identity stripped, symlinked/corrupt ledger
refused/unavailable and never emptied or overwritten (scoped
`store` names the damage). Legacy CLI verbs demo/doctor/health/
json and legacy brain-tool shapes are preserved; brain-tool
refresh/invalidate writes stay owner-surface only.

Tests: `tests/test_system_profile_query.py` (wave 268) plus the
system-profile, department and apps suites.
