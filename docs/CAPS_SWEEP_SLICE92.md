# CAPS sweep — slice 92: `_ENV_MAP` entries for the `NM_DOCUMENTS_*` caps

Branch: `feat/games-classes-improve-slice92`, base `b3e5d9d` (slice 91
head). Worktree: `~/workspace/nomorals-2.0-gc-s92`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s92/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | 11 registered `NM_DOCUMENTS_*` caps missing from `_ENV_MAP` | Fixed (production) — 11 `direct:` entries, slice-91 pattern (§3) |
| 2 | `test_slice13_keys_in_env_map` passes despite the gap | Analysed — `NM_DOCUMENTS_` is not in its fixed prefix list, so it passed vacuously (§2) |
| 3 | Coverage so the map can't silently lose them again | New focused test file `tests/test_caps_slice92.py` (7 tests), slice-20 style (§4) |
| 4 | End-to-end: env var changes the effective value | Proven per key, in-process and in a fresh interpreter, plus a real consumer leg (§5) |
| 5 | Leftovers | None from this sweep — the full missing sweep is now 0 (§7) |

## 0. Baselines (pristine base `b3e5d9d`, before any edit)

Reproduce (from the worktree root; `TMPDIR` set because /tmp is a
512 MB tmpfs; `-o addopts=` because `-q` swallows the summary line
when output is redirected in this environment — plain `-q` prints the
dots but no `N passed` line, verified twice):
`TMPDIR=~/workspace/cap-sweep-scratch/s92/tmp ~/.venv-s10/bin/python -m pytest -o addopts= tests/test_caps_slice13.py tests/test_caps_slice19.py tests/test_caps_slice91.py`
— **51 passed, 0 failed**. Log:
`~/workspace/cap-sweep-scratch/s92/baseline_13_19_91.log`.

Neighbour baselines (19 files: slices 20–35, 44, 6, plus
`tests/test_documents_slice12.py` — the documents caps file, added
as a neighbour this slice because it owns the knobs):
**582 passed, 0 failed** (548 for slice 91's 18 files, as in slice
91, + 34 for the documents file).
Log: `~/workspace/cap-sweep-scratch/s92/baseline_neighbours.log`.

`ruff check nomorals/core/config.py`: **33 errors before** (pre-existing;
see §6).

## 1. Registration evidence (pristine base)

Probe (`probe_before.py`, via `caps_data()` so the registry is full):
**count 1008, unavailable []**. All eleven keys registered, all
absent from `_ENV_MAP`; the package AST scan (`direct_env_consumer`)
already names `nomorals/documents/limits.py` as the reader for each:

| Key | Default | Area | Protective | Registration site |
|---|---|---|---|---|
| `NM_DOCUMENTS_JSON_MAX_DEPTH` | 0 (unlimited) | documents | No | `nomorals/documents/limits.py:132` (`max_json_depth`) |
| `NM_DOCUMENTS_MAX_GROUP_DEPTH` | 100 | documents | Yes | `nomorals/documents/limits.py:108` (`max_group_depth`) |
| `NM_DOCUMENTS_MAX_ITEM_DEPTH` | 100 | documents | Yes | `nomorals/documents/limits.py:96` (`max_item_depth`) |
| `NM_DOCUMENTS_MAX_PACKAGE_BYTES` | 64 MiB | documents | Yes | `nomorals/documents/limits.py:54` (`max_package_bytes`) |
| `NM_DOCUMENTS_MAX_PART_BYTES` | 32 MiB | documents | Yes | `nomorals/documents/limits.py:64` (`max_part_bytes`) |
| `NM_DOCUMENTS_MAX_SHEET_CELLS` | 1,000,000 | documents | Yes | `nomorals/documents/limits.py:153` (`max_sheet_cells`) |
| `NM_DOCUMENTS_MAX_XML_DEPTH` | 100 | documents | Yes | `nomorals/documents/limits.py:74` (`max_xml_depth`) |
| `NM_DOCUMENTS_MAX_XML_ELEMENTS` | 500,000 | documents | Yes | `nomorals/documents/limits.py:84` (`max_xml_elements`) |
| `NM_DOCUMENTS_OCR_MAX_PAGES` | 25 | documents | Yes | `nomorals/documents/limits.py:120` (`max_ocr_pages`) |
| `NM_DOCUMENTS_READ_MAX_CHARS` | 0 (unlimited) | documents | No | `nomorals/documents/limits.py:170` (`max_read_chars`) |
| `NM_DOCUMENTS_XML_MAX_DEPTH` | 0 (unlimited) | documents | No | `nomorals/documents/limits.py:143` (`max_xml_parse_depth`) |

All eleven resolve in `limits.py::_resolve` (call-time
`register_cap`, `0` = unlimited) and are populated into the registry
at import by the loop at the foot of `limits.py`. No new hard cap is
introduced: defaults are unchanged, and the three 0 defaults are
already unlimited per the unlimited-default convention.

## 2. The coverage-test analysis — why slice 13 passed anyway

`test_slice13_keys_in_env_map` (`tests/test_caps_slice13.py:179`)
asserts every registered cap whose key starts with one of its fixed
prefixes is in `_ENV_MAP` (same list as slice 91 §2:
`NM_BOOKS_`, `NM_BROWSER_`, `NM_COMMERCE_`, `NM_CONNECTOR_`,
`NM_AUDD_`, `NM_LEONARDO_`, `NM_YOUTUBE_`, `NM_AWS_`,
`NM_DROPBOX_`, `NM_MQTT_`, `NM_SLACK_`, `NM_TWILIO_`, `NM_X_`,
`NM_WEBHOOKS_`, `NM_FINANCE_`, `NM_HEALTH_`, `NM_LEGAL_`,
`NM_MARKETING_`, `NM_MAPS_`, `NM_GAMES_`).

`NM_DOCUMENTS_` is not in that list, so the test passed vacuously
on the base while the gap stood — verified: it is green in the §0
baseline and the probe confirms all eleven keys missing from the
map. Extending slice 13's tuple with `NM_DOCUMENTS_` would change
what slice 13 pins (its docstring: "Every registered slice-13 knob
is accounted for in _ENV_MAP"; these eleven are documents-slice-12
knobs, not slice-13 knobs). So, per the slice brief, the coverage
is a focused test instead of an edit to slice 13 (§4).

## 3. The fix (production, `nomorals/core/config.py`)

Eleven `direct:` entries in the alphabetical `direct:` run of
`_ENV_MAP`, after `NM_DAILY_QUIZ_DIR` / before
`NM_FAILURE_STATUS_LIMIT`, exactly the pattern slice 91 used:

```python
"NM_DOCUMENTS_JSON_MAX_DEPTH": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_GROUP_DEPTH": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_ITEM_DEPTH": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_PACKAGE_BYTES": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_PART_BYTES": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_SHEET_CELLS": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_XML_DEPTH": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_MAX_XML_ELEMENTS": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_OCR_MAX_PAGES": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_READ_MAX_CHARS": "direct:nomorals/documents/limits.py",
"NM_DOCUMENTS_XML_MAX_DEPTH": "direct:nomorals/documents/limits.py",
```

### Why `limits.py` for all eleven (consuming-module verification)

The slice brief required verifying each key's consuming module
before choosing the `direct:` target, not assuming they all live
in `limits.py`. Verified, two ways:

1. **Who reads the env var.** In production code the literal key
   strings appear only in `nomorals/documents/limits.py`
   (`git grep` over `*.py`: the only other hits are docstrings in
   `nomorals/documents/ocr.py` and `nomorals/tools/documents.py`,
   which the AST scan ignores, and `tests/test_documents_slice12.py`).
   `direct_env_consumer` — the system's own definition of "the
   module that reads `key` directly" — returns
   `nomorals/documents/limits.py` for every key. The downstream
   modules call the resolvers; they never see the env var.
2. **Behavioural consumers** (modules importing the resolver from
   `nomorals.documents.limits` and calling it):

   | Key | Resolver | Behavioural consumer(s) |
   |---|---|---|
   | `NM_DOCUMENTS_JSON_MAX_DEPTH` | `max_json_depth` | `nomorals/documents/parsers.py:31,947` |
   | `NM_DOCUMENTS_MAX_GROUP_DEPTH` | `max_group_depth` | `nomorals/documents/indd/model.py:22,1223` |
   | `NM_DOCUMENTS_MAX_ITEM_DEPTH` | `max_item_depth` | `nomorals/documents/indd/model.py:22,7801,11160` |
   | `NM_DOCUMENTS_MAX_PACKAGE_BYTES` | `max_package_bytes` | `nomorals/documents/word/ooxml.py:25,195`, `sheets/ooxml.py:31,138`, `decks/ooxml.py:30,176` |
   | `NM_DOCUMENTS_MAX_PART_BYTES` | `max_part_bytes` | same three `ooxml` modules |
   | `NM_DOCUMENTS_MAX_SHEET_CELLS` | `max_sheet_cells` | `nomorals/documents/sheets/calc.py:21,51` |
   | `NM_DOCUMENTS_MAX_XML_DEPTH` | `max_xml_depth` | `nomorals/documents/word/ooxml.py:25,132` |
   | `NM_DOCUMENTS_MAX_XML_ELEMENTS` | `max_xml_elements` | `nomorals/documents/word/ooxml.py:25,133` |
   | `NM_DOCUMENTS_OCR_MAX_PAGES` | `max_ocr_pages` | `nomorals/documents/ocr.py:32` |
   | `NM_DOCUMENTS_READ_MAX_CHARS` | `max_read_chars` | `nomorals/tools/documents.py:17,166` |
   | `NM_DOCUMENTS_XML_MAX_DEPTH` | `max_xml_parse_depth` | `nomorals/documents/parsers.py:31,1031` |

   (`nomorals/documents/__init__.py:37` re-exports ten of the
   resolvers; `max_read_chars` is imported directly by
   `tools/documents.py`.)

   A `direct:` value names exactly one module, and the package/part
   caps have three behavioural consumers, so no single consumer
   module could be named for them; naming e.g. `word/ooxml.py`
   would be wrong/incomplete for the sheets and decks legs. The
   module that actually reads each env var is `limits.py` for all
   eleven, and that is also the existing precedent for
   limits-module caps (`NM_AUDD_*` ->
   `direct:nomorals/connectors/limits.py`,
   `NM_GAMES_ARENA_HOUSE_POWER_CAP` ->
   `direct:nomorals/games/limits.py`, `NM_DROPBOX_*` ->
   `direct:nomorals/connectors/limits.py`).

   Same-named functions elsewhere are unrelated: `craftlibs/limits.py`
   defines its own `max_package_bytes` / `max_json_depth`, and
   `nomorals/api/server.py`, `nomorals/media/caps.py` and the media
   model modules never import from `documents.limits` — verified by
   grep, so they are not consumers of these knobs.

## 4. Coverage test (new file `tests/test_caps_slice92.py`, 7 tests)

Following the slice-20 pattern (`test_slice20_keys_in_env_map`):

- `test_slice92_keys_in_env_map` — each of the eleven keys is in
  `_ENV_MAP` with the exact `direct:` value from §3.
- `test_slice92_keys_registered_with_right_defaults` — each key is a
  registered cap with the §1 default / area / owner module /
  protective flag (8 protective, 3 not), via `caps_data()` +
  `registered_caps()`.
- `test_slice92_cap_values_follow_env` — `cap_value` follows the env
  var per key: default → probe → 0.
- `test_slice92_resolvers_follow_env` — every resolver reads its
  knob live: default → probe → 0.
- `test_slice92_xml_parse_depth_consumer_follows_env` — a real
  consumer leg: `parsers.parse_bytes` on nested XML keeps `deep` by
  default, drops it with `NM_DOCUMENTS_XML_MAX_DEPTH=1`, keeps it
  again with `=0`. (First draft used XML with no surviving sibling
  section; the parser's empty-document fallback then re-added the
  root text and masked the drop — the test now keeps a sibling
  `<a>top</a>` so the drop is observable. Two test bugs fixed during
  the run, both in the test, not production: that fallback, and a
  missing `L.` qualifier in the fresh-interpreter probe.)
- `test_slice92_resolvers_follow_env_fresh_interpreter` — fresh
  interpreter, all eleven env vars set to distinct probes
  (6–16), every resolver returns its probe.
- `test_slice92_config_env_status_reports_direct` — doctor's config
  audit with all eleven set: all land in `set_direct`,
  `ignored: []`.

Unlike slice 91's league caps, these resolvers re-resolve at call
time (already proven by `test_documents_slice12`'s `patch.dict`
legs), so the in-process legs are honest end-to-end proof; the
fresh-interpreter leg is belt and braces against any future
import-time caching.

## 5. End-to-end probe results

- Live resolution with env set (`probe_after.py`, same probe as
  `probe_before.py`): `cap_value` and every resolver return the
  probe per key; `direct_env_consumer` returns
  `nomorals/documents/limits.py` for each key.
- Fresh-interpreter probe (in the test file): resolvers read
  `6 7 8 9 10 11 12 13 14 15 16` for
  JSON / GROUP / ITEM / PACKAGE / PART / SHEET / XML_DEPTH /
  XML_ELEMENTS / OCR / READ / XML_PARSE respectively.
- Consumer leg (in the test file): XML parser drops the depth-2
  element under `NM_DOCUMENTS_XML_MAX_DEPTH=1`, keeps it at
  default and at `=0`.
- Doctor's config audit (`config_env_status` with the eleven keys
  set): all eleven land in `set_direct`, `ignored: []` — an
  operator setting any of them now gets an honest "direct-read"
  answer from the map itself, not only from the package-scan
  fallback.

## 6. After-results

- Affected files (`tests/test_caps_slice13.py`,
  `tests/test_caps_slice19.py`, `tests/test_caps_slice91.py`,
  `tests/test_caps_slice92.py`):
  **58 passed, 0 failed** (baseline 51 + 7 new).
  Log: `~/workspace/cap-sweep-scratch/s92/after_13_19_91_92.log`.
- Neighbour files (same 19 as baseline): **582 passed, 0 failed** —
  identical to baseline. Log:
  `~/workspace/cap-sweep-scratch/s92/after_neighbours.log`.
  (Neighbour after-run took 299 s vs 111 s baseline — slower box
  at the time; same result, no failures.)
- Full missing sweep after the fix (`probe_after_fix.log`):
  **11 → 0** registered caps missing from `_ENV_MAP`. The sweep
  is now clean: no registered cap is unmapped.
- Boot: `python -m nomorals doctor` in an isolated `NM_HOME`
  (fresh temp dir `doctor-home.Qz6Mzw`): **exit 0**. It prints
  `NoMorals Core 0.1.0 profile=workstation` and a fresh empty
  database (`nomorals.db` created, schema v0, 0 tables, integrity
  ok); it does NOT print "Devon: ready" (doctor never does — not
  claimed). No ERROR / Traceback in the log (the one `error`
  grep hit is the INFO line "Error Intelligence System
  initialized"). The 8 ✗ rungs in its output are pre-existing
  environment facts (unprovisioned on-demand engines: php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), same class as slice 91's notes. Log:
  `~/workspace/cap-sweep-scratch/s92/doctor.log`.
- `ruff check` on touched files: `nomorals/core/config.py`
  **33 before, 33 after, same error-code set** (only line numbers
  shifted by the 11 inserted lines; not fixed, out of scope);
  `tests/test_caps_slice92.py`: **clean** ("All checks passed!").

Registry totals are unchanged by this slice (count 1008, no cap
added or removed, no default changed) — only the map gained entries.

## 7. Leftovers

- **None from this sweep.** The full missing sweep after the fix
  reports **0** registered caps missing from `_ENV_MAP` — the
  eleven in-scope keys were the entire missing set (slice 91 left
  11; slice 92 fixed all 11). No other registered cap missing from
  the map was found.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) was
  never claimed — this VM only.
