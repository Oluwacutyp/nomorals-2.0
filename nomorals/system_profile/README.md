# System profile department

What Devon sees when she looks at the machine she runs on — run as
a complete corporation over the one detection truth
(`core.profile`) and profile-aware sizing (`core.runtune`), never a
parallel profile system.

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| detectors | `detect.py` | OS/CPU/boot/disks+SMART/network identity; static identity cached; SMART/interface probes on parallel lanes |
| assembly | `profile.py` | one `SystemProfile`; all sections probe concurrently with per-probe timeout budgets and honest gap fallbacks; `probe_ms` observability; cached stale-while-revalidate snapshot |
| live | `live.py` | watcher + change history; reads never block behind a scan; single-flight refresh; exponential-backoff supervision with automatic recovery |
| apps | `apps.py` | installed-app discovery (registry/Start Menu/winget/.desktop/PATH/.app) on parallel source lanes; non-blocking single-flight scan; stale-while-revalidate listings; access via the computer organ |
| corporation | `department.py` | specialists registry, probe lanes, metrics, health, learning, QA, standalone proof |

## Surfaces

Brain tool `system_profile` (`show line refresh gaps live cached
health stats apps`), `nm sysprofile`, chat `/sysprofile` — same
profile, same honest gaps. `line`/`gaps`/`cached` use the fast
cached snapshot; `health`/`stats` never trigger a scan.

## Speed (never design-down)

Independent probes run concurrently; a slow SMART/STUN/winget
probe degrades to a named gap at its budget instead of serialising
the profile. Lane width is profile-aware; `NM_SYSPROFILE_WORKERS`
overrides without limit (`0` = unlimited),
`NM_SYSPROFILE_PROBE_TIMEOUT_S` sets the probe budget (`0` = none),
`NM_SYSPROFILE_STATIC_TTL_S` the static-identity cache. Every
profile probes everything — only width/budgets adapt.

## Learning

Detect, live refresh, and app scans record success AND failure
into `core.department_learning` under true labels, lazily/fail-open,
plus local metrics (`stats` action).

## Standalone proof

```bash
python -m nomorals.system_profile          # lanes vs serial, non-blocking reads, recovery, real detect
python -m nomorals.system_profile doctor   # QA gate + health
python -m nomorals.system_profile json
```
