# Skip Register (M-19)

Central register of every skip / xfail marker in the test suite:
file, reason, and date. A skip with no reason is a skip with no
stated purpose — add the reason here and at the marker, or delete
the marker. Generated 2026-12-10 at HEAD `e6a9545` from
`pytest.mark.skip` / `skipif` / `xfail` / `pytest.skip` markers
in `tests/test_*.py`; regenerate with the same scan when markers
change (the scan is a grep over the test tree, not a second source
of truth — the markers in the test files are authoritative).

Totals: **260 markers in 108 files**.

## Owed splits

- `tests/test_mongo_p5.py` (8,332 lines, 166 `def test_` names) is
  owed a split into smaller files; it is outside this worker's
  exclusive file list, so it is recorded here, not done here.
- The four live-tier files (`test_deep_research.py`,
  `test_search_and_model.py`, `test_wave85_core.py`,
  `test_wave85_games.py`) are tracked in `tests/taxonomy.py`;
  `test_deep_research.py` and `test_wave85_core.py` were
  reclassified to unit 2026-12-10 (targeted offline run 35/35);
  the other two stay live (4 failures in the same run).

## Markers by file

### `test_audit_fix_agents.py`

- line 88 — `skipif` — [cond: not os.environ.get("NM_AUDIT_SLOW_TESTS"]
- line 114 — `skipif` — [cond: not os.environ.get("NM_AUDIT_SLOW_TESTS"]

### `test_beat_producer.py`

- line 361 — `skip()` — slice-1 flagship files not on this box

### `test_booksstall_fix.py`

- line 300 — `skip()` — mongod binary not installed

### `test_browser_fallback.py`

- line 54 — `skip()` — live browser-fallback proof needs NM_BROWSER_FALLBACK_LIVE=1
- line 74 — `skip()` — sandbox egress cannot reach the live host right now (retried)

### `test_browser_rendered.py`

- line 37 — `skip()` — playwright installed — honest-error path not testable

### `test_caption_corpus.py`

- line 263 — `skip()` — (no reason given)
- line 266 — `skip()` — (no reason given)

### `test_carry.py`

- line 70 — `skip()` — no mongod binary available for the carry run

### `test_character_video_chain.py`

- line 218 — `skipif` — (no reason given)
- line 228 — `skip()` — no TTS backend on this box — cannot speak
- line 234 — `skip()` — (no reason given)

### `test_codevideo_qa.py`

- NEEDS_OCR (`skipif`, module level) — no OCR engine (rapidocr-onnxruntime or tesseract) — OCR-backed QA reports unmeasured without one
- NEEDS_FFMPEG (`skipif`, module level) — ffmpeg not installed

### `test_computer_loop.py`

- line 35 — `skipif` — (no reason given)

### `test_computer_protocol.py`

- line 24 — `skipif` — (no reason given)

### `test_computer_provision.py`

- line 82 — `skipif` — [cond: shutil.which("Xvfb"]

### `test_computer_sessions.py`

- line 24 — `skipif` — (no reason given)

### `test_computer_surface.py`

- line 93 — `skipif` — [cond: shutil.which("Xvfb"]

### `test_contentops_pipeline.py`

- line 37 — `skipif` — (no reason given)

### `test_core_infra_pass40.py`

- line 139 — `skipif` — fork unavailable [cond: not fork_supported(), reason="fork unavailable"]

### `test_core_own_processes_failures.py`

- line 84 — `skip()` — (no reason given)
- line 90 — `skip()` — (no reason given)

### `test_core_process_isolation_failures.py`

- line 62 — `skipif` — [cond: not pi.fork_supported(]

### `test_cover_video.py`

- line 32 — `skipif` — (no reason given)

### `test_dj_desk.py`

- line 477 — `skip()` — madmom venv not provisioned on this box

### `test_docstore.py`

- line 80 — `skip()` — no mongod binary available for the mongo conformance run

### `test_download_orchestration.py`

- line 145 — `skip()` — ffmpeg absent

### `test_dom_driver.py`

- line 38 — `skip()` — live dom-driver proof needs NM_DOM_DRIVER_LIVE=1
- line 995 — `skip()` — sandbox egress cannot reach the live host right now (retried)
- line 1055 — `skip()` — no Chromium build to launch (live proxy test)

### `test_echelon_effects_port.py`

- line 68 — `skipif` — (no reason given)

### `test_echelon_motion_port.py`

- line 43 — `skipif` — (no reason given)

### `test_echelon_video_port.py`

- line 51 — `skipif` — (no reason given)

### `test_edit_engine.py`

- line 44 — `skipif` — (no reason given)

### `test_edit_engine_golden.py`

- line 35 — `skipif` — (no reason given)

### `test_effects_remainders.py`

- line 55 — `skipif` — (no reason given)

### `test_explainers.py`

- line 44 — `skipif` — (no reason given)

### `test_expression_organ.py`

- line 449 — `skipif` — [cond: not shutil.which("ffmpeg"]

### `test_fix17_weaknesses.py`

- line 562 — `skip()` — (no reason given)
- line 612 — `skip()` — (no reason given)

### `test_font_library.py`

- line 28 — `skipif` — (no reason given)

### `test_font_wiring.py`

- line 41 — `skipif` — (no reason given)

### `test_gapfix_cloudcam.py`

- line 375 — `skip()` — pyzmq is installed — the live ZMQ path needs

### `test_gapfix_explainshell.py`

- line 441 — `skip()` — no tar man page on this host

### `test_gapfix_facemesh.py`

- line 458 — `skip()` — mediapipe is installed in this python

### `test_gapfix_flux_keymap.py`

- line 69 — `skipif` — [cond: torch is None,]
- line 522 — `skipif` — (no reason given)

### `test_gapfix_fontstock.py`

- line 23 — `skipif` — (no reason given)

### `test_gapfix_imgstudio_a2.py`

- line 33 — `skipif` — [cond: torch is None,]
- line 106 — `skipif` — (no reason given)

### `test_gapfix_imgstudio_b.py`

- line 36 — `skipif` — [cond: torch is None,]
- line 113 — `skipif` — (no reason given)
- line 825 — `skipif` — (no reason given)

### `test_gapfix_imgstudio_c.py`

- line 29 — `skipif` — [cond: torch is None,]
- line 248 — `skip()` — no CUDA here
- line 321 — `skip()` — torch is installed here

### `test_gapfix_k4a.py`

- line 431 — `skip()` — SDK transform engine needs a display
- line 443 — `skip()` — SDK transform engine needs a display

### `test_gapfix_k4a_record.py`

- line 654 — `skip()` — gcc not available — cannot build the fake SDK

### `test_gapfix_launcher_assets.py`

- line 186 — `skip()` — pictures repository clone is not on disk
- line 545 — `skipif` — [cond: shutil.which("ffmpeg"]

### `test_gapfix_moneyprinter.py`

- line 53 — `skipif` — (no reason given)

### `test_gapfix_realtime_voice.py`

- line 30 — `skipif` — [cond: not (TORCH and SCIPY]
- line 32 — `skipif` — [cond: not (TORCH and SCIPY and LIBROSA]
- line 34 — `skipif` — needs pyzmq [cond: not PYZMQ, reason="needs pyzmq"]
- line 35 — `skipif` — needs pyzmq absent [cond: PYZMQ, reason="needs pyzmq absent"]
- line 624 — `skipif` — needs the registry module absent [cond: SERVICES, reason="needs the registry module absent"]

### `test_gapfix_show_web.py`

- line 124 — `skip()` — no headless Chromium on this box

### `test_gapfix_sticker_whatsapp.py`

- line 101 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 115 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 187 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 201 — `skipif` — [cond: not shutil.which("ffmpeg"]

### `test_gapfix_torchscript_export.py`

- line 46 — `skipif` — needs torch [cond: not TORCH, reason="needs torch"]

### `test_gapfix_voice_cache.py`

- line 39 — `skipif` — [cond: not (TORCH and SCIPY]

### `test_image_audience_tails.py`

- line 533 — `skipif` — (no reason given)

### `test_imggen_sd15.py`

- line 33 — `skipif` — [cond: torch is None,]
- line 113 — `skipif` — (no reason given)

### `test_imggen_train.py`

- line 23 — `skipif` — torch not installed [cond: torch is None, reason="torch not installed"]

### `test_immune_wiring.py`

- line 370 — `skip()` — no /proc on this platform — no live sample exists

### `test_label_slice5.py`

- line 152 — `skip()` — RVC runtime not provisioned on this box
- line 302 — `skip()` — RVC runtime not provisioned on this box
- line 304 — `skip()` — Miku voice model not installed on this box
- line 428 — `skip()` — RVC runtime not provisioned on this box
- line 430 — `skip()` — Miku voice model not installed on this box

### `test_living_chat_p3.py`

- line 451 — `skipif` — (no reason given)
- line 463 — `skip()` — no scene renderer available on this host
- line 474 — `skipif` — [cond: not shutil.which("ffmpeg"]

### `test_mask_corpus.py`

- line 109 — `skip()` — needs cv2 to exercise the grabcut rung

### `test_media2_packs_conversions.py`

- line 38 — `skipif` — (no reason given)

### `test_media_dj_desk_failures.py`

- line 50 — `skip()` — madmom is installed here; the probe cannot fail
- line 61 — `skip()` — madmom is installed here; the probe cannot fail

### `test_media_sweep.py`

- line 183 — `skip()` — ffmpeg not available
- line 198 — `skip()` — ffmpeg not available
- line 256 — `skip()` — torch not available
- line 267 — `skip()` — torch available — honesty path not exercised

### `test_mock_screens.py`

- line 771 — `skip()` — no ffmpeg on this host

### `test_mongo_p3_conformance.py`

- line 72 — `skip()` — no mongod binary available for the mongo conformance run

### `test_mongo_p4.py`

- line 96 — `skip()` — mongod binary not installed
- line 116 — `skip()` — mongod did not come up
- line 130 — `skip()` — mongod replica set did not elect a primary

### `test_mongo_p5.py`

- line 157 — `skip()` — mongod binary not installed
- line 177 — `skip()` — mongod did not come up
- line 191 — `skip()` — mongod replica set did not elect a primary
- line 417 — `skip()` — native rung has no seam to inspect
- line 501 — `skip()` — native rung has no seam to inspect
- line 578 — `skip()` — native rung has no seam to inspect
- line 638 — `skip()` — native rung has no seam to inspect
- line 713 — `skip()` — native rung has no seam to inspect
- line 780 — `skip()` — native rung has no seam to inspect
- line 845 — `skip()` — native rung has no seam to inspect
- line 909 — `skip()` — native rung has no seam to inspect
- line 1008 — `skip()` — native rung has no seam to inspect
- line 1082 — `skip()` — native rung has no seam to inspect
- line 1157 — `skip()` — native rung has no seam to inspect
- line 1221 — `skip()` — native rung has no seam to inspect
- line 1300 — `skip()` — native rung has no seam to inspect
- line 1374 — `skip()` — native rung has no move to prove
- line 1412 — `skip()` — native rung: ambient stays empty by design
- line 1550 — `skip()` — kv seam shape only exists with a store attached
- line 1628 — `skip()` — native rung has no seam to inspect
- line 1702 — `skip()` — native rung has no seam to inspect
- line 1785 — `skip()` — native rung has no seam to inspect
- line 1844 — `skip()` — native rung has no seam to inspect
- line 1908 — `skip()` — native rung has no seam to inspect
- line 2077 — `skip()` — native rung has no seam to inspect
- line 2140 — `skip()` — native rung has no seam to inspect
- line 2262 — `skip()` — native rung has no seam to inspect
- line 2303 — `skip()` — the native claim is pinned by test_inbox
- line 2364 — `skip()` — native rung has no seam to inspect
- line 2386 — `skip()` — native rung has no seam to inspect
- line 2451 — `skip()` — native rung has no seam to inspect
- line 2559 — `skip()` — native rung has no move to prove
- line 2598 — `skip()` — native rung has no seam to inspect
- line 2654 — `skip()` — native rung has no seam to inspect
- line 2724 — `skip()` — native rung has no seam to inspect
- line 2776 — `skip()` — native rung has no seam to inspect
- line 2864 — `skip()` — native rung has no seam to inspect
- line 2896 — `skip()` — native rung has no seam to inspect
- line 2977 — `skip()` — native rung has no seam to inspect
- line 3010 — `skip()` — native rung has no seam to inspect
- line 3099 — `skip()` — native rung has no seam to inspect
- line 3123 — `skip()` — native rung has no seam to inspect
- line 3229 — `skip()` — native rung has no seam to inspect
- line 3254 — `skip()` — native rung has no seam to inspect
- line 3325 — `skip()` — native rung has no seam to inspect
- line 3454 — `skip()` — native rung has no seam to inspect
- line 3609 — `skip()` — native rung has no seam to inspect
- line 3735 — `skip()` — native rung has no seam to inspect
- line 3822 — `skip()` — native rung has no seam to inspect
- line 3901 — `skip()` — native rung has no seam to inspect
- line 3980 — `skip()` — native rung has no seam to inspect
- line 4064 — `skip()` — native rung has no seam to inspect
- line 4165 — `skip()` — native rung has no seam to inspect
- line 4283 — `skip()` — native rung has no seam to inspect
- line 4436 — `skip()` — native rung has no seam to inspect
- line 4589 — `skip()` — native rung has no seam to inspect
- line 4626 — `skip()` — native rung has no seam to inspect
- line 4779 — `skip()` — native rung has no seam to inspect
- line 4812 — `skip()` — native rung has no seam to inspect
- line 4986 — `skip()` — native rung has no seam to inspect
- line 5108 — `skip()` — native rung has no seam to inspect
- line 5139 — `skip()` — native rung has no seam to inspect
- line 5269 — `skip()` — native rung has no seam to inspect
- line 5322 — `skip()` — native rung has no seam to allocate on
- line 5355 — `skip()` — native rung has no seam to inspect
- line 5471 — `skip()` — native rung has no seam to inspect
- line 5634 — `skip()` — native rung has no seam to inspect
- line 5680 — `skip()` — native rung has no seam to inspect
- line 5914 — `skip()` — native rung has no seam to inspect
- line 6111 — `skip()` — native rung has no seam to inspect
- line 6150 — `skip()` — native rung has no seam to inspect
- line 6324 — `skip()` — native rung has no seam to inspect
- line 6537 — `skip()` — native rung has no seam to inspect
- line 6868 — `skip()` — native rung has no seam to inspect
- line 6973 — `skip()` — native rung resolves no store
- line 6989 — `skip()` — native rung resolves no store
- line 7013 — `skip()` — native rung resolves no store
- line 7028 — `skip()` — native rung resolves no store
- line 7308 — `skip()` — the claim race is a seam property;
- line 7369 — `skip()` — the claim is a seam property; native has
- line 7391 — `skip()` — the claim fence is a seam property
- line 7462 — `skip()` — native rung has no seam to inspect
- line 7924 — `skip()` — native rung has no seam to inspect
- line 8241 — `skip()` — native rung has no seam to inspect

### `test_mongo_p6.py`

- line 91 — `skip()` — no mongod binary available for the P6 rehearsal

### `test_pairing_php_page.py`

- line 40 — `skipif` — (no reason given)

### `test_parity16_pollres.py`

- line 292 — `skipif` — [cond: shutil.which("node"]

### `test_pass73_windows_sampling.py`

- line 74 — `skip()` — no live sample on this platform

### `test_pass78_captcha_estate.py`

- line 814 — `skip()` — no chromium binary present

### `test_phonk_timing.py`

- line 84 — `skip()` — (no reason given)

### `test_play_wrong_artist.py`

- line 215 — `skip()` — ffmpeg absent
- line 574 — `skip()` — ffmpeg absent

### `test_play_wrong_song_identity.py`

- line 57 — `skip()` — ffmpeg absent

### `test_render3d_blender.py`

- line 439 — `skipif` — [cond: rb.find_blender(]

### `test_replied_media_surfaces.py`

- line 243 — `skipif` — [cond: shutil.which("ffmpeg"]

### `test_sandbox_proof.py`

- line 43 — `skipif` — (no reason given)

### `test_security_pass47.py`

- line 104 — `skip()` — no namespace backend on this host

### `test_sound_sticker.py`

- line 298 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 353 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 375 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 548 — `skipif` — [cond: not shutil.which("ffmpeg"]
- line 567 — `skipif` — [cond: not shutil.which("ffmpeg"]

### `test_studio_color.py`

- line 33 — `skipif` — ffmpeg not installed [cond: not FFMPEG, reason="ffmpeg not installed"]

### `test_ten_packages_expose.py`

- line 259 — `skip()` — no live data/nomorals.db in this checkout

### `test_tools_shell_failures.py`

- line 37 — `skipif` — [cond: shell.resource is None,]

### `test_tradepipe_timeout.py`

- line 54 — `skip()` — no CA bundle resolvable on this box

### `test_trendops.py`

- line 24 — `skipif` — (no reason given)

### `test_trendops_cli.py`

- line 28 — `skipif` — (no reason given)

### `test_trendops_drafts.py`

- line 46 — `skipif` — (no reason given)

### `test_trendops_museum.py`

- line 50 — `skipif` — (no reason given)

### `test_trendops_roadster.py`

- line 57 — `skipif` — (no reason given)

### `test_trendops_watchvideo.py`

- line 49 — `skipif` — (no reason given)

### `test_typed_memory.py`

- line 98 — `skip()` — no real people page in this env

### `test_typography_service.py`

- line 256 — `skip()` — host carries no Arabic-covering face
- line 273 — `skip()` — host carries no Devanagari-covering face
- line 287 — `skip()` — host carries no Han-covering face
- line 299 — `skip()` — host carries no Arabic-covering face

### `test_video_download.py`

- line 526 — `skipif` — [cond: not vd.ytdlp_available(]

### `test_videogen.py`

- line 146 — `skip()` — this box has CUDA — fallback path not exercised
- line 157 — `skip()` — this box has CUDA — gate not exercised
- line 169 — `skip()` — this box has CUDA — decline path not exercised
- line 208 — `skip()` — this box has CUDA — decline path not exercised
- line 232 — `skip()` — ffmpeg not available

### `test_videogen_html_commands.py`

- line 172 — `skipif` — [cond: not playwright_usable(]
- line 192 — `skipif` — [cond: not playwright_usable(]
- line 208 — `skipif` — [cond: not playwright_usable(]
- line 237 — `skipif` — [cond: not playwright_usable(]
- line 255 — `skipif` — [cond: not playwright_usable(]
- line 317 — `skipif` — [cond: not playwright_usable(]

### `test_videogen_html_movie.py`

- line 268 — `skipif` — [cond: not playwright_usable(]
- line 291 — `skipif` — [cond: not playwright_usable(]
- line 315 — `skipif` — [cond: not playwright_usable(]
- line 392 — `skipif` — [cond: not playwright_usable(]
- line 425 — `skipif` — [cond: not playwright_usable(]
- line 457 — `skipif` — [cond: not playwright_usable(]

### `test_videogen_html_real.py`

- line 111 — `skipif` — [cond: not playwright_usable(]
- line 133 — `skipif` — [cond: not playwright_usable(]
- line 162 — `skipif` — [cond: not playwright_usable(]

### `test_videogen_v01.py`

- line 27 — `skipif` — ffmpeg needed [cond: not _HAS_FFMPEG, reason="ffmpeg needed"]

### `test_videonote_receive.py`

- line 77 — `skipif` — [cond: shutil.which("node"]

### `test_vocals.py`

- line 291 — `skip()` — demucs actually installed here

### `test_voice_sweep.py`

- line 278 — `skip()` — pyannote installed — can
- line 517 — `skip()` — onnxruntime installed — can

### `test_web_security_headers.py`

- line 85 — `skipif` — node not on PATH [cond: not shutil.which("node"), reason="node not on PATH"]

### `test_webnav_live.py`

- line 48 — `skip()` — live webnav proof needs NM_DOM_DRIVER_LIVE=1
- line 50 — `skip()` — sandbox CONNECT relay 127.0.0.1:18080 is down
- line 52 — `skip()` — egress route to the live host is down in this sandbox
- line 70 — `skip()` — egress route died mid-run (retried once)
- line 106 — `skip()` — httpbin route down in this sandbox
- line 115 — `skip()` — sandbox egress refuses POST right now
- line 142 — `skip()` — egress route to example.com died mid-run

### `test_ws1p2_archive_depth.py`

- line 55 — `skipif` — (no reason given)
- line 365 — `skip()` — 7z installed here — refusal path not exercisable
