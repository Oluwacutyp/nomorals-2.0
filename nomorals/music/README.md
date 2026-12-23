# Music department

Complete corporation: search/sources/download/match/tagging/library/
variants/lyrics/maker/lyric-video/radio/identify/ambiguous/mylist/
themes/settings/learn, registered in `department.py` (every module,
capability matrix, honest backend census).

- Standalone proof: `python -m nomorals.music.department health|qa|speed|parallel|demo|learning|status|capabilities|backends` (hermetic; no network/downloads).
- Tool surface: `nomorals/tools/music_department.py` (`music_department`, coordinator registers).
- Learning: true labels via `core.department_learning`; wired into `music_search` (tracks=success, none=errored) and `music_lyric_video` (done/errored), plus QA/speed/parallel proofs.
- Backends: `backend_status()` reports wired vs configured sources and local tools; it makes no network probe and claims no live verification. Unconfigured gated sources name their setup env.
- Caps/speed: no collection caps by default (`NM_MUSIC_MAX_TRACKS`/`MAX_LIBRARY_ENTRIES` unset/invalid/<=0 = unlimited); download lanes adaptive >=4, owner pin `NM_MUSIC_MAX_CONCURRENT` honoured exactly. Owner-interactive lane never waits behind background (lane executor proof).
