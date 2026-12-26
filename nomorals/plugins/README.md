# Plugins department

Complete corporation: manifest/loader/registry/bridge/marketplace/
shipping/wiring/render/errors, registered in `department.py`
(every module, capability matrix).

- Standalone proof: `python -m nomorals.plugins.department doctor|capabilities|stats|self-test|demo|speed-proof|status|qa` (synthetic plugins only; no network/credentials).
- Tool surface: `nomorals/tools/plugins_department.py` (`plugins_department`, coordinator registers).
- Learning: true labels via `core.department_learning`; success AND failure on real paths (bridge/registry/marketplace), denied/stale/permission never success.
- Posture: cooperative in-process sandbox honestly labelled (not a security boundary); consent is the owner's knob (`NM_PLUGIN_CONSENT`), owner install = consent by default. Nothing filters what the owner installs.
- Parity surface (wave 284): `nomorals.plugins.query` one validated composition \u2014 catalog reads create nothing and load no plugin code, manifest content/writes tenant+owner scoped POST-only at `GET|POST /v1/devon/plugins`, `python -m nomorals.plugins` CLI (legacy department verbs preserved), plain `plugins <verb>`, brain `plugins_department` parity delegation. Install/enable/remove stay on `nm plugin ...`. Tap walk: `python -m nomorals.plugins status` \u2192 `python -m nomorals.plugins version-check --version 1.2.0 --spec ">=1.0"` \u2192 `python -m nomorals.plugins specialists --limit 2`. Tested+pushed, not live-proven.
