# Devon Endpoints — Devon's own standalone endpoint surface

One small stdlib-only HTTP service (`nomorals/api/devon_endpoints.py`)
that offers, as HTTP endpoints, the capabilities other systems normally
reach through WhatsApp bots — so a system that cannot run the full
Devon body can still call Devon for them. No framework, no new
dependencies: it wraps the libraries NoMorals already has. Where a
capability needs something the box does not have (a model checkpoint, a
binary, an API key), the endpoint answers `503 unavailable` naming the
missing piece instead of faking a result.

Run it:

```bash
python -m nomorals.api.devon_endpoints [--host 127.0.0.1] [--port 8765]
```

## What the WhatsApp bots use vs what Devon offers

| Capability | What the bots call | Devon's endpoint | Backend on this box |
|---|---|---|---|
| ChatGPT-style chat | `POST https://api.openai.com/v1/chat/completions` (keyed, usually `gpt-4o-mini`) | `POST /v1/chat/completions` (OpenAI shape, incl. `stream`) | Devon's LLM router: Groq / OpenAI / DeepSeek / Gemini / OpenRouter / Venice / Ollama / llama.cpp from env keys |
| Sora-style video | `POST https://api.openai.com/v1/videos`, poll `GET /v1/videos/{id}`, fetch `GET /v1/videos/{id}/content` (models `sora-2` / `sora-2-pro`) | `POST /v1/videos`, `GET /v1/videos/{id}`, `GET /v1/videos/{id}/content`, `DELETE /v1/videos/{id}` (same shape) | OpenAI Videos API when `OPENAI_API_KEY` is set and model is `sora-*`; otherwise Devon's own video pipeline (`nomorals.media.videogen`: neural LTX/Wan when a model is present, motion/code render otherwise). NOTE: OpenAI shut the Sora 2 Videos API down on 2026-09-24, so the local pipeline is the rung that works today. |
| Image generation | `POST https://api.openai.com/v1/images/generations` (keyed) or `GET https://gen.pollinations.ai/image/{prompt}` (Pollinations now requires a key for generation) | `POST /v1/images/generations` (async job) | `nomorals.media_edit.generate` — local native/diffusers/HF rungs; paid Leonardo/Stability/NanoBanana only on explicit opt-in |
| Image editing | remove.bg / DeepAI / hosted editors (all keyed) or local Pillow/Sharp | `POST /v1/images/edits` (multipart `image` + `prompt`, or JSON `image_b64` + `prompt`/`ops`) | Devon's own op library (`nomorals.media_edit`) — the same ops behind `/imgedit`: filter, crop, resize, rotate, flip, blur, sharpen, text, watermark, meme, or free text ("make it black and white and crop square") |
| Background removal | remove.bg API (keyed) | `POST /v1/devon/removebg` | `nomorals.media_edit.segment` (rembg when installed) |
| Stickers | wa-sticker-formatter / sharp + ffmpeg | `POST /v1/devon/sticker` | `image_to_sticker` — photo → 512×512 WebP |
| Memes | text overlay on a template | `POST /v1/devon/meme` | `op_meme` via `/imgedit` verbs |
| OCR | tesseract | `POST /v1/devon/ocr` | vision organ's tesseract (local, no key) |
| QR make/read | qrcode lib / jsQR / zxing | `POST /v1/devon/qr`, `POST /v1/devon/qr/decode` | `qrcode[pil]` / vision organ's decoder |
| Currency | open.er-api / exchangerate-api / fawazahmed0 | `POST /v1/devon/currency/convert` | `get_fx_rate_info` chain (open.er-api first, verified live) |
| TTS | edge-tts / Google TTS (keyed) | `POST /v1/audio/speech` (OpenAI shape) | edge-tts when installed (free Edge voices) |
| STT | OpenAI whisper-1 (keyed) | `POST /v1/audio/transcriptions` (OpenAI shape) | faster-whisper locally when installed, else OpenAI whisper-1 |
| Lyrics | lrclib / lyrics.ovh / Genius (keyed) | `GET /v1/devon/lyrics?title=&artist=` | `nomorals.media.lyrics` (lrclib → lyrics.ovh → Genius) |
| Downloads | yt-dlp + direct scrapers | `POST /v1/devon/download` (async job) | `nomorals.media.downloader.MediaDownloader` (yt-dlp → CLI → direct) |
| Translate | LibreTranslate / keyed APIs | `POST /v1/devon/translate` | Devon's chat router with a translation prompt |
| News | keyed news APIs (headlines by category/country, topic search, sources) | `GET /v1/devon/news?category=tech` · `?action=search&q=<topic>` · `?action=trending` · `?action=sources` | Devon's news composition (`nomorals.agents.news.news_query`): live category RSS in parallel + keyless topic rung + stored ledger, every item labelled with rung, publisher, corroboration across outlets, and freshness; dead feeds named, paging reports total/has_more |
| Radio | radio-browser / Radio.Garden-style station APIs | `GET /v1/devon/radio?place=Lagos` · `?action=search&q=<words>` · `?action=genres` · `?action=places` · `?action=near&lat=&lon=` · `?action=station&q=<name>` | Devon's radio composition (`nomorals.tools.radio.radio_query`) over the station index organ: place/genre/name/language search ranked with honest health labels, genre + country/city catalogs, near-by-distance, paging reports total/has_more |
| Weather | wttr.in / open-meteo | `GET /v1/devon/weather?place=` · `?action=hourly&place=Lagos&hours=12` · `?action=compare&places=Lagos,Accra` · `?action=places&q=Cambridge` · `?action=alerts&place=Miami` · `?action=usa` · `?action=status` | Devon's weather composition (`nomorals.agents.weather.weather_query`): now/forecast/hourly over open-meteo → wttr.in → met.no with the answering rung named, NWS alerts (non-US says coverage is US-only, never a fake 'no alerts'), place disambiguation, side-by-side compare with failed places named; no `action` keeps the legacy shape |
| Wikipedia | Wikipedia REST API | `GET /v1/devon/wikipedia?q=` | Wikipedia REST API directly |
| Units | local tables | `POST /v1/devon/units/convert` | pure-python table (length/mass/temp/volume/area/speed/time/data) |
| Short URLs | is.gd / tinyurl | `POST /v1/devon/shorten`, `POST /v1/devon/unshorten` | `MakerService` (is.gd → v.gd → tinyurl) |
| Bible | bible-api.com / bolls.life | `GET /v1/devon/bible?ref=` | `MakerService` (bible-api.com → bolls.life) |
| Embeddings | `POST /v1/embeddings` (OpenAI shape) | `POST /v1/embeddings` | Devon's LLM router (mock offers hashing embeddings offline) |
| Jobs & files | — | `GET /v1/jobs`, `GET /v1/jobs/{id}`, `DELETE /v1/jobs/{id}`, `GET /v1/devon/media/{file}`, `GET /v1/models`, `GET /health`, `GET /` | on-disk job store under the service home |

## Long jobs

Image generation, video, and downloads are asynchronous: `POST`
returns `202` with a job id and a `poll` URL. Poll `GET /v1/jobs/{id}`
(or `GET /v1/videos/{id}` for video, which returns the OpenAI video
object shape). Fetch finished files at `GET /v1/devon/media/{file}`
(images/downloads) or `GET /v1/videos/{id}/content` (MP4). Jobs do not
resume across a server restart — a job left `queued`/`running` when the
server stops stays there; re-submit it.

## Auth, limits, config

- Default bind is loopback-only (`127.0.0.1:8765`). Set
  `DEVON_ENDPOINTS_TOKEN` to a bearer token to bind another host; a
  non-loopback bind without a token refuses to start. Loopback callers
  never need the token.
- No hard caps by default: `DEVON_ENDPOINTS_MAX_BODY_MB=0` means
  unlimited uploads, and there is no rate limit or job-count cap.
  Set `DEVON_ENDPOINTS_MAX_BODY_MB` / `DEVON_ENDPOINTS_WORKERS` to
  tune, never to shrink below what callers need.
- `DEVON_ENDPOINTS_HOME` — job + media storage (default
  `<NM_HOME or ~/.nomorals>/devon-endpoints`).
- `DEVON_ENDPOINTS_ALLOW_MOCK=1` — let the deterministic offline mock
  provider answer chat/embeddings/translate when every real provider
  fails. For tests and offline boxes only; mock replies are scripted
  and the response names `provider: "mock"` with a `fallback_note`
  listing the providers that failed, so no caller mistakes it for a
  real model. Never on by default.
- Chat providers come from the usual env keys (`GROQ_API_KEY`,
  `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`,
  `OPENROUTER_API_KEY`, `VENICE_API_KEY`, `NM_*` variants) or a local
  Ollama / llama.cpp server.

## Examples

```bash
# chat (OpenAI-compatible)
curl -s localhost:8765/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"devon","messages":[{"role":"user","content":"Hello"}]}'

# image edit, OpenAI-style multipart
curl -s localhost:8765/v1/images/edits -F image=@photo.png -F prompt="filter vintage"

# image edit, JSON
curl -s localhost:8765/v1/images/edits -H 'Content-Type: application/json' \
  -d '{"image_b64":"<base64>","prompt":"crop square"}'

# video (Sora shape) — local motion render, no key needed
curl -s localhost:8765/v1/videos -H 'Content-Type: application/json' \
  -d '{"prompt":"a red ball bouncing","model":"devon-motion","seconds":4}'
curl -s localhost:8765/v1/videos/<id>
curl -s localhost:8765/v1/videos/<id>/content -o clip.mp4

# currency, QR, OCR
curl -s localhost:8765/v1/devon/currency/convert -H 'Content-Type: application/json' \
  -d '{"amount":100,"from":"USD","to":"NGN"}'
curl -s localhost:8765/v1/devon/qr -H 'Content-Type: application/json' \
  -d '{"text":"https://example.com"}' -o qr.png
curl -s localhost:8765/v1/devon/ocr -H 'Content-Type: application/json' \
  -d '{"image_b64":"<base64>"}'
```

## Live verification (2026-12-13, this VM)

Server started with `DEVON_ENDPOINTS_ALLOW_MOCK=1` on loopback :8765;
every route below was called over real HTTP (see
`tests/test_devon_endpoints.py` for the repeatable suite):

| Endpoint | Result |
|---|---|
| `GET /`, `/health`, `/v1/models` | 200 |
| `POST /v1/chat/completions` (+ `stream`) | 200 — mock reply, `degraded: true`, `fallback_note` names ollama + llama_cpp connection-refused |
| `POST /v1/embeddings` | 200 — mock hashing embeddings |
| `POST /v1/images/edits` (filter, free text, ops, multipart) | 200 — real PNG bytes back, verified with Pillow |
| `POST /v1/devon/sticker` | 200 — real 512×512 WebP |
| `POST /v1/devon/meme` | 200 — real PNG |
| `POST /v1/devon/qr` + `/qr/decode` | 200 — round-trip: decode of the made QR returns `https://example.com` |
| `POST /v1/videos` (`devon-motion`) | 202 → `completed`, `GET …/content` returns a real 97 KB MP4 (`ftypisom`) |
| `POST /v1/images/generations` | 202 → job `failed` honestly: `torch not installed` (no checkpoint on the box; nothing downloaded) |
| `POST /v1/devon/currency/convert` | 200 — live rate: 100 USD → ₦138,690.13 (open.er-api, 1386.90) |
| `POST /v1/devon/units/convert` | 200 — 5 km → 3.1069 mi; 100 °C → 212 °F |
| `GET /v1/devon/weather?place=Lagos` | 200 — live open-meteo |
| `GET /v1/devon/wikipedia?q=Nigeria` | 200 — live summary |
| `GET /v1/devon/lyrics?title=Hello&artist=Adele` | 200 — real lyrics |
| `GET /v1/devon/bible?ref=John+3:16` | 200 — real KJV verse |
| `POST /v1/devon/shorten` | 200 — real `https://is.gd/q0jCDH` |
| `POST /v1/devon/translate` | 200 — mock (scripted; names `model: mock-7b`) |
| `POST /v1/devon/download` (bad URL) | 202 → job `failed` honestly (`download_failed`) |
| `POST /v1/devon/ocr` | 503 `ocr_unavailable` — tesseract binary absent |
| `POST /v1/devon/removebg` | 503 `removebg_unavailable` — rembg absent |
| `POST /v1/audio/speech` | 503 `tts_unavailable` — edge-tts absent |
| `POST /v1/audio/transcriptions` | 503 `transcription_unavailable` — faster-whisper absent, no OpenAI key |
| Unknown route / empty chat | 404 / 400 with machine-readable codes |

Not yet verified live on a box that has them: image generation with a
real checkpoint (needs torch + ~4 GB download or HF token), Sora via
OpenAI (API shut down 2026-09-24 — expect failure), OCR/removebg/TTS/
STT once their binaries are installed.
