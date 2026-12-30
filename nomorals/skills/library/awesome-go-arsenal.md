---
id: awesome-go-arsenal
title: Awesome-Go arsenal — curated Go libraries by organ
summary: Mined shortlist from avelino/awesome-go (203k stars, MIT, 3,261 entries, 70+ categories) mapped to Devon organs, maturity-checked 2026-12-30 via Go module proxy. Registry only: no library enters bridge/gobridge without a measured need, go test green, and binary-size check.
topics: go, golang, libraries, bridge, whatsmeow, browser, scheduler, workflow, financial, wasm, arsenal
triggers: awesome-go, go library, golang arsenal, go bridge deps
layer: craft
kind: registry
domain: build
version: 1
---

# Awesome-Go arsenal

Source: https://github.com/avelino/awesome-go — curated list, not a
dependency. Mined 2026-12-30. Current bridge truth first:
`bridge/gobridge/go.mod` = whatsmeow + protobuf + modernc.org/sqlite
(pure-Go SQLite, no cgo) and their indirects (zerolog, coder/websocket,
google/uuid). That minimal shape is correct for a Termux/phone bridge:
every addition below must beat it on measured need, not novelty.
Versions/dates are Go-proxy `@latest` at mining time.

## Bridge / messaging (WhatsApp, Telegram, Discord, voice)

- **whatsmeow** (go.mau.fi/whatsmeow) — already the bridge core. Keep.
- **pion/webrtc v4.2.32** (2026-12-27, very active) — pure-Go WebRTC.
  The Go-side answer if Devon voice/video calling moves off the JS
  Baileys voip spike. Sidecar shape, never bloating gobridge binary.
- **telebot v3.3.8** (2024-08, slow) / **discordgo v0.29.0**
  (2025-05) — only if a Go surface replaces the Python/JS ones;
  current Telegram/Discord organs win today. Registry only.
- **watermill** (ThreeDotsLabs) — event-stream/pub-sub shape for
  organ-to-organ messaging if the blackboard outgrows files/SQLite.

## Browser control / scraping (research organ)

- **chromedp v0.25.0** (2026-12-25) — CDP driver, same protocol Devon
  browser organ already speaks (AX tree). Go sidecar candidate for a
  headless research crawler that must run beside the bridge.
- **colly v2.3.0** (2025-12) — fast scraper framework; goquery for
  HTML extraction. Python research stack stays primary; colly is the
  shape for high-volume structured crawls (XMD-style repo mining).

## AI / memory

- **langchaingo v0.1.22** (2026-12-30, active) and **genkit/go
  v1.15.0** (2026-12-08, Google) — Go LLM frameworks. Devon brain is
  Python + Groq/Gemini rungs; these are sidecar shapes only if a Go
  organ needs its own model calls. Do not duplicate the brain.
- **chromem-go v0.7.0** (2024-09, stale-ish) — embeddable vector DB,
  zero deps. Interesting for offline memory on phone; staleness means
  measure before adopting. **bleve v2.6.4** (2026-11-25) — full-text
  index, actively maintained; the safer local-search rung.
- AI-gateway entries (GoModel, ai-gateway) — shape only; Devon model
  routing already exists, a second gateway is duplication.

## Scheduler / workflow / durability

- **gocron v2.23.2** (2026-11-18) — fluent job scheduling, maintained
  fork. Candidate if a Go sidecar needs its own clock.
- **asynq v0.26.0** (2026-02) — Redis task queue. Redis dependency
  fails the phone/Termux profile; registry only.
- **temporal sdk v1.53.0** (2026-12-08) — durable execution gold
  standard, but needs a Temporal server. Shape to learn from
  (checkpoint/replay) for missions, not a dependency.
- **dagu / go-workflow (Azure)** — DAG workflow shapes; Devon's
  /workflow organ already covers this in Python.

## Financial / data (GoldenSwing + Devon trading)

- **gonum v0.18.0** (2026-11-17) — matrices/statistics/optimization.
  The numeric core if a Go measurement sidecar is ever justified;
  Python/numpy remains the measurement home.
- **shopspring/decimal v1.6.0** (2026-10-18) — fixed-point decimal.
  Correct shape for money math in any Go code that touches prices;
  float64 money is a bug.
- **cinar/indicator v1.3.0** (2023-10, stale) — TA indicators +
  backtesting. Rejected as dependency: GoldenSwing indicators are
  measured in-house; importing unmeasured indicator math violates
  measure-before-wire. Shape reference only.
- **bbgo** — crypto trading framework; rejected, GoldenSwing is the
  system, another bot's results are never ours.

## Games / media

- **ebiten v2.10.7** (2026-12-05) — dead-simple 2D engine, WASM
  export. Arena/Jianghu mini-game sidecar candidate.
- **imaging v1.6.2** (2019, unmaintained) — rejected despite fame;
  use gift or stdlib image + ffmpeg path Devon already has.
- **gocv** (OpenCV bindings, cgo) — fails pure-Go/Termux profile.

## Storage / config / CLI (team tools)

- **bbolt v1.5.1** (2026-12-07, etcd) — embedded KV, single file.
  The Go-side store if a sidecar outgrows SQLite; modernc sqlite
  stays bridge default.
- **koanf v2.4.1** (2026-10-18) — config (JSON/TOML/YAML/env),
  lighter than viper. **cobra v1.10.2** + **bubbletea v1.3.11**
  (2026-11-30) + lipgloss — CLI/TUI stack for Devon terminal organ
  sidecars and team tools.

## WASM / sandboxing

- **wazero v1.12.0** (2026-05-28) — pure-Go WASM runtime, no cgo.
  The sandbox rung for running untrusted/plugin code inside a Go
  sidecar on any profile. **wasmtime-go** needs cgo — rejected for
  phone profile. **tinygo** — compiler for WASM/microcontrollers,
  registry only.

## Rules

1. Registry ≠ wiring. A library enters code only with: named organ,
   measured need, `go test` green, binary-size delta recorded.
2. Pure-Go beats cgo on every profile Devon runs (Termux first).
3. Stale (>18 months no release) = shape reference, never dependency,
   unless vendored and owned.
4. License recorded as fact (awesome-go itself MIT); fitness decides.
