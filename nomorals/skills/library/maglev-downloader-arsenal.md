---
id: maglev-downloader-arsenal
title: Maglev downloader arsenal — any-link downloads, routed
summary: Routing registry from Kaos599/Maglev (GPL-3.0, 2,074 stars, v1.8 2026-12-28, verified 2026-12-30 via Android Police Dec 30): Devon already has yt-dlp + segmented swarm + resume + HLS; gaps earning rungs are yt-dlp/filter-list self-update, download rules (wifi/vpn/charging/schedule/battery), RSS/watched-search auto-download, subtitle post-fetch, torrent/magnet with stream-while-downloading, and Canary browser adblock (adblock-rust + EasyList/uBlock lists). Boost dual-network is Android-only shape. No pirated source wiring: torrent/subtitle search providers are never bundled; user-supplied magnet/RSS/subtitle files only.
topics: maglev, downloader, yt-dlp, torrent, magnet, rss auto-download, subtitles, adblock, easylist, ublock, multi-part, segmented download, download rules, boost mode, librqbit, hls, resume
triggers: maglev, download anything, torrent download, magnet link, rss auto download, subtitle download, adblock browser, wifi only download, download schedule, yt-dlp update, multi-part download
layer: media
version: 1
---

# Maglev downloader arsenal — any-link downloads, routed

Source: Android Police 2026-12-30 "Maglev downloads almost
anything"; repo Kaos599/Maglev verified same day: GPL-3.0-only,
2,074 stars / 115 forks, created 2026-11-01, pushed 2026-12-30,
v1.8 released 2026-12-28 (v1.7 Dec 20, v1.6 Dec 16 — weekly
cadence, 48 open issues). Expo/React Native UI, Kotlin layer,
Rust engine on librqbit (Apache-2.0), yt-dlp extraction,
adblock-rust (MPL-2.0) + EasyList/EasyPrivacy/uBlock lists
(GPL-3.0), Bazarr+ subtitle provider ports (MIT). Android 7+,
GitHub/Obtainium/Orion only, no Play/F-Droid yet. AP error:
"Obsidian" should read Obtainium.

## Claims verified in code, not just README

- Permissions (engine manifest): INTERNET, ACCESS/CHANGE_NETWORK_
  STATE, ACCESS_WIFI_STATE, WAKE_LOCK, FOREGROUND_SERVICE (+dataSync/
  specialUse for torrent), RECEIVE_BOOT_COMPLETED, POST_NOTIFICATIONS,
  REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, WRITE_EXTERNAL_STORAGE
  maxSdk29. No location/contacts/camera/mic. CHANGE_NETWORK_STATE +
  wifi state is the Boost/rules surface — powerful, named honestly.
- Telemetry: no analytics SDK in package.json (no firebase/sentry/
  posthog/mixpanel/amplitude). "Telemetry" in code is the local
  Kotlin->JS download-list event queue (TelemetryGate, seq-acked,
  TLA+ spec) — never leaves device. No ads/no account claim holds
  at dependency level; network egress is user sites + filter-list
  hosts + optional OpenSubtitles (filename + 64KB fingerprint) +
  optional BYOK assistant provider, all disclosed in README.
- Self-updating parts are real modules: YtDlpInstall/YtDlpRelease,
  filter lists, trackers, sources, each with TLA+ specs. The whole
  repo is spec-heavy (8,514 files) — state machines modelled before
  code, a shape worth copying for download lifecycle.

## Already landed in Devon — do not re-add

- yt-dlp extraction ladder + direct HTTP fallback, HLS segment walk,
  cookie/session handling (nomorals/media/downloader.py).
- Multi-part: parallel segmented swarm fetch with journaling/resume
  (download_swarm.py) + validator-verified ResumeDownloader kit.
  Maglev multi-part is not a gap; range-refusal fallback already in.
- Queue/orchestration, failure taxonomy, size caps, provenance stamps.

## Gaps that earn a rung (build on demand, in this order)

1. **Self-update organ**: yt-dlp, filter lists, tracker lists age
   weekly; Devon pins and rots. Scheduled check -> staged update ->
   smoke extract on a known URL -> rollback on failure, version
   stamped in download provenance. Same organ serves Peace
   downloaders (yt-dlp/ffmpeg presence honest on panel hosts).
2. **Download rules engine**: wifi-only, vpn-only, charging-only,
   low-battery pause, speed limit, schedule window — evaluated as
   admission gate before swarm/yt-dlp starts, re-evaluated on
   network/power change, held downloads explain which rule holds
   them. Termux profile reads Android state where available;
   server profile rules reduce to schedule + speed + vpn-interface.
3. **RSS / watched-search auto-download**: feed poll -> rule match
   (title pattern, quality, size cap) -> enqueue with dedupe by
   guid/infohash -> notify. User-supplied feeds only.
4. **Subtitle post-fetch**: after video lands, optional subtitle
   fetch by filename/fingerprint from user-configured provider
   (OpenSubtitles BYOK shape), language preference, sidecar .srt
   next to file, never burned in silently. Peace: .subtitle reply
   command shape on downloaded media.
5. **Torrent/magnet rung**: librqbit shape (Rust, Apache-2.0) or
   aria2 external process; file selection, sequential piece priority
   for stream-while-downloading (local HTTP range server), seed
   ratio/time caps, DHT/PEX toggles. User-supplied magnet/.torrent
   only — see rejected below. Profile gate: workstation/server;
   Termux only with storage + battery rules from rung 2.
6. **Canary browser adblock**: adblock-rust engine shape +
   EasyList/EasyPrivacy/uBlock lists, per-site toggle, cosmetic
   filtering, GPC signal, list self-update via rung 1. Canary
   browser already drives pages; blocking is the missing layer
   before it is a daily browser. Peace/Devon link preview reuses
   the same lists to strip tracker params.

## Registry only / rejected

- **Boost dual-network** (wifi+mobile bonded multi-part): Android
  ConnectivityManager shape, cannot port to server/Termux Devon;
  registry note for a future Devon Android shell. Data-cap guard
  in Maglev (off by default, mobile limit) is the right default.
- **Torrent search 40+/50+ sources and subtitle 21 sources**:
  NOT wired. Bundling pirated-content search providers is rejected;
  Devon/Peace take user-supplied magnet, .torrent, RSS, subtitle
  file/provider key. Search shape (one box, many providers, dedupe
  by infohash) may serve lawful sources (archive.org, distro ISOs,
  public-domain) if ever needed.
- **Debrid integration**: experimental upstream, account/paid;
  registry only, BYOK if owner ever asks.
- **In-app browser as primary**: AP itself warns not feature-rich
  vs Brave; Canary takes adblock layer only, not WebView shell.
- GPL-3.0: shapes and architecture port freely per owner law;
  code copy would carry GPL into Devon — prefer clean-room shapes
  (librqbit/adblock-rust are Apache/MPL and safe to depend on).

## Profile gates

Termux phone: rules engine + self-update first (battery/data are
the constraint), torrent only with caps. Workstation/server:
full ladder incl. torrent stream server. Canary: adblock +
RSS auto-download into library. Peace panel host: yt-dlp
self-update + subtitle sidecar, ffmpeg absence stays honest.
Registry is not wiring; each rung ships with its failure tests.
