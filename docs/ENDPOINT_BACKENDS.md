# Endpoint Backends — Devon's external endpoints as environmental fallback

Devon does these things herself natively where the system she runs on
can do them. Where it cannot — a phone where the native tools do not
run, a box with no GPU, no models, no binaries — she falls back to the
same endpoints the other WhatsApp bots call, and still delivers. The
fallback is **environmental**: it is decided by probing *this system*,
not by whether native could do it in theory. Both paths always exist
and stay reachable; native is the default where the system can do it.

Module: `nomorals/core/endpoint_backends.py`
Tests: `tests/test_endpoint_backends.py` (29 tests) and
`tests/test_browser_fallback.py` (38 unit tests + 5 live tests, the
live ones gated on `NM_BROWSER_FALLBACK_LIVE=1`)
Status: `python -m nomorals.core.endpoint_backends status`
(a per-call receipt is also logged on every call — see below)

## Design decision (user-confirmed 2026-12-13)

| Question | Answer |
|---|---|
| When is native used? | `auto` mode (the default): when the system probe says this machine has every native prerequisite for that capability — profile kind, GPU/VRAM, local LLM server, torch/diffusers + a local image model, Pillow, ffmpeg, rembg, edge-tts, faster-whisper. |
| When is an external endpoint used? | `auto` mode: when the probe says native cannot run here. The receipt names what the system lacks (e.g. `no on-box LLM server reachable`, `torch not installed`). A phone profile (`termux`/`mobile`/`embedded`) sends the heavy rungs (image gen, video gen, removebg) external even if a stray binary exists. |
| When is the browser used? | `auto` mode: **only** for capabilities with no API route at all — `threads_dm` (no public Threads API for DMs), `jiji_publish` (no Jiji seller API), `konga_publish` (no Konga seller API), and one-off `web_action` tasks. Auto ordering is native → external → browser → unavailable: a working API is never bypassed for the browser. The receipt carries `path=browser`, `provider=browser/<site>` (e.g. `browser/threads.com`), and a `reason` naming the missing API. The browser rung lives in `nomorals/browser/fallback.py` (DomDriver recipes); see `docs/BROWSER_FALLBACK_RECIPES.md` for the exact per-site steps and what is proven live vs login-gated. |
| Are endpoints ever hidden/disabled because native works? | **No.** Both paths coexist and stay reachable everywhere. |
| How does the user override it? | Per capability: `NM_BACKENDS_<CAP>_MODE=native\|external\|auto` (e.g. `NM_BACKENDS_VIDEO_GEN_MODE=external`); all capabilities at once: `NM_BACKENDS_MODE=...`; per call: `call(cap, ..., mode="external")`. `native` forces native even if the probe says it cannot run — honoured honestly: it raises `NativeUnavailable` instead of silently going external. `external` forces the endpoint even where native works. The browser-only capabilities (`threads_dm`, `jiji_publish`, `konga_publish`, `web_action`) also accept `browser` as a mode (`NM_BACKENDS_THREADS_DM_MODE=browser`); forcing `native` on one of them raises `NativeUnavailable` naming the missing API, and forcing `external` raises `ExternalUnavailable` (no external endpoint exists for them). |
| How do you see which path a call took? | Every `call()` returns `(result, receipt)`; the receipt has `path`, `provider`, `reason`, `missing`, `profile_kind`, `mode`, `latency_ms`, `degraded`, and a one-line form (`receipt.line()`, also logged): `[chat] path=external provider=openai profile=termux mode=auto — native unavailable on this system: no on-box LLM server reachable — falling back to the openai endpoint`. `status` / `status_report()` shows the decision for all eleven capabilities at once. |
| Where do keys come from? | Env first (`OPENAI_API_KEY`, `POLLINATIONS_API_KEY`, `REMOVE_BG_API_KEY`, plus `NM_*` variants), then the credential vault (`nm connectors connect --name openai` / `pollinations` / `remove.bg`). Never hardcoded. An unkeyed endpoint raises `ExternalUnavailable` naming the missing variable; if native is also missing, `BackendUnavailable` names both sides. |
| Limits? | None hard-coded. Timeouts are configurable (`NM_BACKENDS_TIMEOUT_S`, default 120 s). No rate limit, no job cap, no call cap. |

The probe composes with the system-profile runtime instead of
duplicating it: profile kind from `nomorals.core.profiles`
(`get_profile_kind` — `NM_PROFILE`, Termux/Android heuristics),
GPU/VRAM from `nomorals.core.gpu` (`detect_gpu`), per-capability
prerequisites probed here (module presence, binaries, local-server
reachability, local checkpoint presence) and cached for 60 s.
Test/system simulation: `probe_system(overrides={...})` pins flags, and
`NM_BACKENDS_PROBE_<FLAG>=0/1` pins one flag from the environment.

## Endpoint inventory — what the bots call, what Devon calls, what stays native

Researched 2026-12-13 (web). Prices are list prices at that date;
check the provider's own page before budgeting.

| Capability | What the WhatsApp bots call | What Devon calls as fallback | What stays native (primary) |
|---|---|---|---|
| ChatGPT-style chat | `POST https://api.openai.com/v1/chat/completions`, keyed, usually `gpt-4o-mini` | Same endpoint (`openai_chat`, base overridable via `NM_OPENAI_BASE_URL`, model via `NM_OPENAI_CHAT_MODEL`, default `gpt-4o-mini`) | On-box llama.cpp server, then Ollama (`nomorals.llm.local_server`) |
| Sora-style video | `POST https://api.openai.com/v1/videos` (`sora-2` / `sora-2-pro`) | **Nothing from Sora — it is retired.** OpenAI shut the Videos API and every `sora-*` model down on 2026-09-24 (calls now return 410 Gone); no OpenAI successor exists. The wired external video backend is Pollinations video, `GET https://gen.pollinations.ai/video/{prompt}` (keyed, Wan 2.2 from ~$0.01/s). Known next rung, not wired (REST shape unverified): Gemini Omni Flash `gemini-omni-1.2-flash`, ~$0.07/s at 720p via a Gemini API key — Veo 3.1 preview IDs on the Gemini API were shut down 2026-10-22; GA Veo 3.1 (`veo-3.1-generate-001`, $0.40/s) lives on Google Cloud's enterprise platform, not a plain API key. | `nomorals.media.videogen.pipeline.generate` — neural (LTX ≥ 8 GB VRAM / Wan ≥ 16 GB) when the VRAM is there, motion studio otherwise |
| Image generation | `POST https://api.openai.com/v1/images/generations` (keyed) or `GET https://gen.pollinations.ai/image/{prompt}` (Pollinations now requires a key) | OpenAI images (keyed; model via `NM_OPENAI_IMAGE_MODEL`), else Pollinations keyed (`gen.pollinations.ai`, FLUX Schnell from $0.002/image), else keyless classic `image.pollinations.ai` as a *degraded* rung (1 req/IP/45 s, 768 px, logo) — the receipt marks `degraded: true` | `nomorals.media_edit.generate.get_backend("native")` — local diffusion |
| Image editing | remove.bg / DeepAI / hosted editors (all keyed) or local Pillow/Sharp | OpenAI `POST /v1/images/edits` (keyed, multipart) | `nomorals.media_edit` Pillow ops — `intent.parse_instruction` + `apply_chain` (the same ops behind `/imgedit`) |
| Background removal | remove.bg API (keyed) | `POST https://api.remove.bg/v1.0/removebg` (keyed) | `nomorals.media_edit.segment.remove_background` (rembg) |
| TTS | edge-tts / Google TTS | OpenAI `POST /v1/audio/speech` (keyed) | edge-tts |
| STT | OpenAI `whisper-1` (keyed) | OpenAI `POST /v1/audio/transcriptions` (keyed) | faster-whisper via `nomorals.integrations.stt.SpeechToText` |
| OCR, QR, currency, lyrics, downloads, translate, weather, Wikipedia, units, short URLs, bible | tesseract, qrcode/jsQR, open.er-api, lrclib, yt-dlp, LibreTranslate, wttr.in/open-meteo, Wikipedia REST, is.gd, bible-api.com | Not wired here — these are already native-or-free in NoMorals (local binaries or free public APIs) and need no keyed fallback; the outward-facing endpoint surface for them lives on branch `feat/devon-endpoints` (`nomorals/api/devon_endpoints.py`, unmerged at the time of writing) | As on main |
| Threads DMs | No public API for DMs | **Browser** (`browser/threads.com`, DomDriver recipe in `nomorals/browser/fallback.py`) — the adapter override lives in `nomorals/social/adapters/threads.py`; see `docs/BROWSER_FALLBACK_RECIPES.md` §1 | Nothing — no API route exists |
| Jiji publish | No Jiji seller API | **Browser** (`browser/jiji.ng`) — fills the ad form from the listing pack; owner checkpoint kept as the manual-only option | Nothing — no API route exists |
| Konga publish | No Konga seller API | **Browser** (`browser/konga.com`) — fills the Seller HQ product form from the listing pack; owner checkpoint kept as the manual-only option | Nothing — no API route exists |
| One-off web tasks | — | **Browser** (`browser/web`) — generic `web_action` verbs over the DomDriver | — |

## Verification (2026-12-13, this VM)

Tests (`tests/test_endpoint_backends.py`, 29 passing):

* `decide()` on a simulated full system → `native` for all 7 capabilities.
* `decide()` on a simulated bare/phone system → `external` for all 7,
  with the receipt naming what the system lacks.
* `call()` with injected implementations: full system → native runs,
  external never attempted; bare system → external runs and delivers;
  `mode=external` on a full system → external runs (both paths stay
  reachable); `mode=native` on a bare system → native attempted and
  fails honestly; bare + unkeyed → `BackendUnavailable` naming the
  missing key *and* the missing native pieces.
* External clients against a local mock OpenAI server (real HTTP):
  chat, image gen (b64), image edit (multipart), TTS, STT — auth
  header and payload verified. Pollinations keyed/keyless and
  remove.bg verified by request capture; unkeyed clients raise
  naming the missing key. A source check asserts Sora's endpoint is
  never called.
* Live probe + status on this box: image edit native (Pillow),
  video native (motion), STT native (faster-whisper present);
  chat / image gen / removebg / TTS `unavailable` here — no local LLM,
  no torch/diffusers, no rembg/edge-tts, no keys set — with both sides
  named. Status output never contains key values.

Live end-to-end (`/tmp/eb_live_verify.py`, isolated `NM_HOME`):

* Native call: image edit `crop square` on a real PNG → native,
  real PNG bytes back.
* Fallback call: simulated termux/bare system, chat via the real
  OpenAI client against a mock server → external, mock reply
  delivered, receipt: `path=external provider=openai profile=termux …
  native unavailable on this system: no on-box LLM server reachable
  — falling back to the openai endpoint`.
* Boot check: `Devon: ready` printed in the isolated home.

Not yet verified live: any external call with a real paid key (no
keys exist on this box) — the clients are verified against mocks;
the first real-key call should be watched once (it will appear in
the receipt log with its provider and latency). Real neural video /
diffusion on a GPU box is also unverified here — this box has no
NVIDIA GPU, which is exactly the case the fallback exists for.

## Browser rung (2026-12-14, this VM)

`tests/test_browser_fallback.py` (38 unit tests, all passing) plus the
live tests gated on `NM_BROWSER_FALLBACK_LIVE=1`:

* `decide()` routes `threads_dm` / `jiji_publish` / `konga_publish` /
  `web_action` to `browser` on a full system and on a bare system
  (no key needed — the browser needs no API key); `mode=browser` on
  `chat` (which has a native rung) is `unavailable`; `mode=native` on
  `threads_dm` raises `NativeUnavailable` naming the missing API.
* `call()` returns the standard receipt with `path=browser`,
  `provider=browser/threads.com`, the reason naming the missing API,
  `latency_ms`, and `degraded: false`.
* API-first ordering: a working API never routes to the browser.
* Fake-DomDriver tests: Threads DM send (incl. direct-navigate and
  Enter-key fallbacks) and read; Jiji/Konga form-fill sequences
  asserting exact field values (price `12345.00` from `price_minor`);
  breaker opens after 3 site failures; manual-only keeps the owner
  checkpoint; `ERROR_BROWSER` is never auto-retried.
* Live mapping (logged-out, real DomDriver, sandbox relay): threads.com
  home / login / inbox-redirect, the Arkose `challenge_wall` false
  positive, the Messages-nav overlay block; jiji.ng Cloudflare
  challenge (does not clear in 60 s on a fresh driver);
  konga.com homepage with the `Sell on Konga` link,
  `konga.com/seller-center` 404, Seller HQ at `shq.konga.com` with the
  full register-form map. Full detail:
  `docs/BROWSER_FALLBACK_RECIPES.md`.

Not yet verified live: any login-gated step (no credentials exist on
this box) — the DM compose/send and the Jiji/Konga form fills are
DOCUMENTED-ONLY until the owner runs them on a signed-in session.
