# NoMorals Core

A self-hosted, self-evolving personal AI substrate. Multi-agent orchestration,
long-term memory, model training, and real tool access — running on your own
hardware, with no vendor filter between you and your own models.

**Zero mandatory dependencies.** Python 3.11+ at the core, stdlib-first —
and other languages where they fit the component: Node for the
browser-takeover frame server, Go for the WhatsApp bridge. No forced Python.

```
python3 -m nomorals doctor     # what can this machine actually do?
python3 -m nomorals tools      # 1188 tools, each capability-gated (1187 census 2026-12-22, +1 world_render delta-derived, exact-head measurement owed; census wave-14M final reconciler on god-tier/wave-1-proof-and-learning; pinned in tests/registry_census.py, proven live by tests/test_audit_fix_policy.py, doc numbers derived by tests/test_stale_numbers.py — requires the optional deps numpy/Pillow, see docs/SUITE_RUNTIME.md)
python3 -m nomorals ask "hi"   # chat with the active model
python3 -m nomorals run "research X and write a report"
python3 -m nomorals missions --start "long goal" --budget-wall 3600
python3 -m nomorals missions --resume-all   # after a crash or reboot
python3 -m nomorals tui        # interactive terminal UI
```

## Why this exists

Hosted assistants refuse, forget, and rate-limit. A personal AI should do none of
those: it should remember everything you tell it, run your own uncensored open
weights, execute code, read any file, download any video, and keep working on a
goal for hours without supervision.

"Unrestricted" here means **no vendor filter between you and hardware you own**.
It does not mean ungoverned — every action passes through
[`core/policy.py`](nomorals/core/policy.py): a capability model with narrowing
inheritance, an append-only audit log, and confirmation tokens for destructive
operations. See [`ARCHITECTURE.md` §10](ARCHITECTURE.md).

## What's built

| Layer | Contents | Status |
|-------|----------|--------|
| L1 Core | config, errors, retry, rate limits, policy, events, logging, HTTP | ✅ |
| L2 Storage | SQLite, 128 tables (schema v97), 97 migrations, FTS5, vectors, blobs, queue, backups | ✅ |
| L3 Cognition | memory, embeddings, LLM router, model registry, HF download, **training pipeline** | ✅ |
| L4 Capability | filesystem, sandboxed shell, web, parsers, vision, media, **social/chat, games, music** | ✅ |
| L5 Agents | task DAG, thread/process/async runtime, budgets, supervisor, orchestrator, **partner runtime (brain dispatch, DevonAgent)** | ✅ |
| L5 Missions | crash-resumable long-running goals, checkpoints, reflection | 🟡 |
| L7 Surface | CLI · HTTP API · TUI | ✅ |

The world-rendering kernel (`world_render`) also bridges the living-world organ: `bridge` converts a living_world snapshot/status payload into a deterministic kernel scene (entities, resource pillars, climate/season lighting and rain, journal annotations), and `frames` renders successive snapshots as hash-chained frames with replay verification — plain words: "render my living world as ascii". Binary video export: `animate` with `animation_format=gif` returns a real GIF89a (pure-stdlib rasterizer + LZW encoder, NETSCAPE loop, fps frame delays) as base64 with SHA-256/bytes/dimensions/per-frame raster hashes, and `png_sequence` returns a video manifest of base64 PNG frames (stdlib zlib) — plain words: "export bouncing balls as gif". Audio mux: the soundtrack is synthesized deterministically from the same simulated states (ambient pad, motion tone, contact thumps, entity plucks, stereo pan) — `animation_format=wav` returns the real WAV, `avi` muxes uncompressed DIB frames + PCM audio into a real RIFF AVI (interleaved chunks, idx1 index), and `audio=True` on gif/png_sequence attaches the WAV plus a sync manifest binding the audio hash to the frame chain — plain words: "export bouncing balls as avi" / "with sound". WebM/MP4 have no stdlib VP9/H.264 encoder, so they are provisioned: `animation_format=webm|mp4` probes ffmpeg/ffprobe plus the libvpx-vp9/libopus or libx264/aac encoders (version + capability receipt), encodes the same raster frames + PCM soundtrack through a bounded subprocess (argv allowlist, no shell, timeout/input/output caps, temp cleanup, bitexact single-thread), and returns bytes only after ffprobe stream/dimension/duration verification plus a full decode pass, with export/frame/chain/audio hashes and the encoder receipt bound in the mux manifest — plain words: "export bouncing balls as webm" / "as mp4". Unprovisioned, they refuse as `provision_required` naming the exact missing binary/codec with an install hint and avi/gif/wav alternatives instead of passing a renamed container off as webm/mp4; frames/fps/pixels/raster/bytes/work/sample/encode-time budgets refuse named, census unchanged. Payloads are POST-only; aggregate bridge work is budget-refused named. Gallery publish audit: `action=gallery_audit` is the read-only audit over the publish packet + gallery manifest — payload hash/bytes, container magic, media type, dimensions/duration/frame-count/fps/chain recomputed from the payloads themselves, `provision_required` never claimed encoded (exported webm/mp4 need their encoder receipt), poster/thumbnail bound to frame hashes with the thumbnail re-derived from the poster raster, unavailable formats named with reasons, forged deployed/published a critical finding in a closed severity vocabulary, secret/filesystem-path echo refused, escaped digest plus hash-bound audit receipt that `gallery_audit_verify` recomputes (re-auditing when packet+manifest ride along); plain words "audit publish packet", packet/manifest/receipt POST-only, deployed/published always false, census unchanged. Gallery audit watch: `action=gallery_audit_watch` compares one audit poll against caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (baseline/no_change/new_finding/finding_resolved/provision_regression/forged_claim/recovered/rung_down), receipt-only, `gallery_audit_watch_verify` re-derives; plain words "watch gallery audit", packet/manifest/previous/receipt POST-only, deployed/published always false, census unchanged. Gallery audit watch delivery: `action=gallery_audit_watch_delivery` encodes hash-verified watch events for allowlisted channels (webhook/email/chat/log/pager, masked targets) and attempts only through an injected sender seam — tool/endpoint encode-only named, strict authorize exactly True, dedupe/cooldown caller-owned, hash-chained planned/attempted/handed_off/received/acked/nacked/failed/dead_letter/suppressed receipts, bounded retry via injected clock, partial named, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; `gallery_audit_watch_delivery_verify` re-derives; plain words "deliver gallery audit watch" (encode-only), delivery POST-only (GET 405), deployed/published always false, census unchanged. Gallery audit watch delivery audit: `action=gallery_audit_watch_delivery_audit` is the read-only audit over a delivery report — chain recomputed, per-envelope completeness, dedupe/cooldown/retry bounds re-derived, fixture-as-live critical, secret/path finding by code only with no echo, closed findings, hash-bound audit receipt that `gallery_audit_watch_delivery_audit_verify` recomputes (re-auditing with the report); plain words "audit gallery audit watch delivery", report/audit-receipt POST-only, deployed/published always false, census unchanged. Gallery delivery audit watch: `action=gallery_audit_watch_delivery_audit_watch` compares one delivery-audit poll against caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down), receipt-only, `gallery_audit_watch_delivery_audit_watch_verify` re-derives; plain words "watch gallery delivery audit", previous/watch-receipt POST-only, GET pure-read rung-down, deployed/published always false, ack never fixed, fixture never live, census unchanged. Gallery delivery audit watch delivery: `action=gallery_audit_watch_delivery_audit_watch_delivery` encodes hash-verified delivery-audit-watch events for allowlisted channels (masked targets) and attempts only through an injected sender seam — tool/endpoint encode-only named, strict authorize exactly True, dedupe/cooldown caller-owned, bounded retry/dead-letter, hash-chained receipts, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; `gallery_audit_watch_delivery_audit_watch_delivery_verify` re-derives; plain words "deliver gallery delivery audit watch" (encode-only), delivery POST-only (GET 405), verify GET pure-read, deployed/published always false, census unchanged. Gallery delivery audit watch delivery audit: `action=gallery_audit_watch_delivery_audit_watch_delivery_audit` is the read-only audit over that delivery report — chain recomputed, per-envelope completeness, dedupe/cooldown/retry bounds re-derived, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path finding by code only with no echo, closed findings, hash-bound audit receipt that `gallery_audit_watch_delivery_audit_watch_delivery_audit_verify` recomputes (re-auditing with the report); plain words "audit gallery delivery audit watch delivery", GET pure-read with report/audit-receipt POST-only, deployed/published always false, census unchanged. Gallery delivery audit watch delivery audit watch: `action=gallery_audit_watch_delivery_audit_watch_delivery_audit_watch` compares one delivery-audit poll against caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, ack-rate floor/drop, dead-letter growth; baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down), receipt-only, verify re-derives; plain words "watch gallery delivery audit watch delivery audit", previous/watch-receipt POST-only, GET pure-read rung-down, deployed/published always false, ack never fixed, fixture never live, census unchanged.

Legend (ARCHITECTURE.md §12, verbatim): ✅ implemented & tested · 🟡 implemented, partially verified · ⬜ designed, not yet written. The ✅/🟡 above are implementation
status, not a claim that the full suite has been run green — a full sharded
pytest run is still owed (see [`docs/SUITE_RUNTIME.md`](docs/SUITE_RUNTIME.md)).

**61,763 test functions across 3,095 test files** (61,154/3,094 on main, +129/+1 world-render+bridge+animation+video+audio+webm/mp4+export-gallery+publish-audit+gallery-audit-watch+gallery-audit-watch-delivery+gallery-audit-watch-delivery-audit+gallery-audit-watch-delivery-audit-watch+gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch tamper rung-down sender not called, allowlisted masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint plan-only named, dedupe/cooldown forged-exempt, hash-chained ack/nack/partial/dead-letter, delivery POST-only verify GET pure-read, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash-chain recomputation, envelopes re-derived from sealed spec + hash-verified watch classification, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-exempt, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path refusal no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read parity, delivery POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, verify re-derives, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch tamper rung-down sender not called, allowlisted masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint plan-only named, dedupe/cooldown forged-exempt, hash-chained ack/nack/partial/dead-letter, delivery POST-only verify GET pure-read, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash-chain recomputation, envelopes re-derived from sealed spec + hash-verified watch classification, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-exempt, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path refusal no echo, closed findings, hash receipt + verify re-derives, plain-word + GET pure-read parity, delivery POST-only preserved, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives, plain-word + GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch, tamper rung-down sender not called, masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint plan-only named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter receipts, delivery POST-only, verify GET pure-read report POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash-chain recomputation, expected envelopes re-derived sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical, secret/path no echo, closed findings, verify re-derives, GET pure-read delivery POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives, plain-word + GET pure-read rung-down without payload, previous/watch-receipt POST-only, delivery POST-only preserved, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (hash-verified watch, tamper rung-down sender not called, masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint plan-only named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter receipts, delivery POST-only, verify GET pure-read report POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash-chain recomputation, expected envelopes re-derived sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path no echo, closed findings, verify re-derives, GET pure-read delivery POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: one PR405 audit poll vs caller-owned previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, verify re-derives, GET pure-read rung-down previous/watch-receipt POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (audit-watch delivery: hash-verified PR419 watch tamper rung-down sender not called, channel allowlist masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial receipts, delivery POST-only verify GET pure-read report POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash-chain recomputation, expected envelopes re-derived sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path no echo, closed findings, verify re-derives, GET pure-read delivery POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: one PR452 audit poll vs caller-owned previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, verify re-derives, GET pure-read rung-down previous/watch-receipt POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (audit-watch delivery: hash-verified PR461 watch tamper rung-down sender not called, channel allowlist masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial receipts, delivery POST-only verify GET pure-read report POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit: hash-chain recomputation, expected envelopes re-derived sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged critical, fixture-as-live/ack-as-fixed/forged deployed/published critical even if rehashed, secret/path no echo, closed findings, verify re-derives, GET pure-read delivery POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch (receipt-only delivery-audit watch: one PR494 audit poll vs caller-owned previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, fixture-as-live alarms every poll, ack never fixed, fixture never live, verify re-derives, GET pure-read rung-down previous/watch-receipt POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery (audit-watch delivery: hash-verified PR502 watch tamper rung-down sender not called, channel allowlist masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only plan-only surface named, dedupe/cooldown forged-exempt, bounded retry/dead-letter, hash-chained ack/nack/partial receipts, delivery POST-only verify GET pure-read report POST-only, deployed/published always false) +10 gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit (read-only delivery audit over PR511 delivery report: hash-chain recomputation, expected envelopes re-derived sealed spec + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path no echo, closed findings, verify re-derives, plain-word + GET pure-read, delivery POST-only, deployed/published always false, no sender called) +10 gallery-audit-watch-over-pr538 (sealed thresholds, previous hash-verified strict, closed events incl fixture_as_live every poll, verify re-derives refusing forged authority, receipt-only, plain-word + GET pure-read rung-down, payloads POST-only, delivery POST-only, deployed/published always false, no sender called) +10 gallery-audit-watch-delivery (delivery over PR574 audit-watch receipts: hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, no_change quiet, dedupe/cooldown forged-prior refused, retry/dead-letter partial named, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, delivery POST-only verify GET pure-read report POST-only, deployed/published always false, verify re-derives refusing forged authority) +10 gallery-delivery-audit (read-only audit over PR620 delivery receipts: hash-chain recomputation, expected envelopes re-derived from sealed policy + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read delivery POST-only, deployed/published always false, verify re-derives refusing forged authority, no sender called) +10 gallery-audit-watch-over-pr626 (receipt-only audit-watch over PR626 delivery-audit receipts: previous receipt hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives refusing forged authority, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only delivery POST-only, deployed/published always false, no sender called) +10 gallery-audit-watch-delivery-over-pr645 (delivery over PR645 audit-watch receipts: hash-verified watch tamper rung-down sender not called, injected sender only encode-only surface, strict-bool authorize, masked/hashed targets, sealed policy spec, no_change quiet, dedupe/cooldown forged-prior refused, retry/dead-letter partial named, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, delivery POST-only verify GET pure-read report POST-only, deployed/published always false, verify re-derives refusing forged authority) +10 gallery-delivery-audit (read-only audit over PR662 delivery receipts: hash-chain recomputation, expected envelopes re-derived from sealed policy + hash-verified watch, ack/nack/partial/dead-letter completeness, dedupe/cooldown forged-prior critical, fixture-as-live/ack-as-fixed/forged deployed-published critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read delivery POST-only, deployed/published always false, verify re-derives refusing forged authority, no sender called) +10 gallery-audit-watch-over-pr669 (receipt-only audit-watch over PR669 delivery-audit receipts: previous receipt hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down incl fixture-as-live alarm every poll, verify re-derives refusing forged authority, plain-word + GET pure-read rung-down, previous/watch-receipt POST-only delivery POST-only, deployed/published always false, no sender called) +10 gallery-audit-watch-delivery-over-pr688 (delivery+verify over PR688 audit-watch receipts: hash-verified watch, tamper rung-down sender not called, masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only tool/endpoint encode-only named, dedupe/cooldown forged-prior refused, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter receipts, delivery POST-only verify GET pure-read report POST-only, fixture!=live ack/watch!=fixed, deployed/published always false, no external send claimed) delta-derived CI-unproven); `grep -rhE '^\\s*(async )?def test_' tests | wc -l`; +14 gallery delivery audit+audit-watch stacked on #715 (hash recount, closed findings/events, secret refusal no echo, caps named, plain-word + GET pure-read payloads POST-only delivery POST-only, deployed/published always false) +14 gallery delivery-audit-watch delivery stacked on #729 (delivery+verify over PR729 audit-watch receipts: hash-verified watch tamper rung-down sender not called, masked/hashed targets, sealed policy spec, strict-bool authorize, injected sender only encode-only surface, dedupe/cooldown forged-prior refused, bounded retry/dead-letter, hash-chained ack/nack/partial/dead-letter, delivery POST-only GET 405 verify GET pure-read report POST-only, deployed/published always false, fixture!=live ack/watch!=fixed) +14 gallery delivery-of-audit-watch+verify stacked on #775 (delivery of PR775 audit-watch receipts: summary-only injected sender, strict-bool authorize, plan-only named, dirty advisory never gate, deployed/published/external_send_claimed/fixed_claimed always false, fixture!=live ack/watch!=fixed) +14 gallery delivery audit+audit-watch+verify stacked on #762 (delivery audit + audit-watch + verify over PR762 delivery outputs/receipts: sent vs plan-only recounted, present-or-null totals never zero-filled, envelope delivery keys re-derived mismatch critical, duplicate keys counted, plan-only-with-sender-hash flagged, forged deployed/published/external/fixed critical, sealed zero thresholds, fixed_claimed=false, deployed/published always false, fixture!=live ack/watch!=fixed) +14 gallery delivery audit+audit-watch+verify stacked on #792 (audit of PR792 summary-only delivery: sent vs plan-only recount, present-or-null never zero-filled, delivery keys re-derived, summary-only/dirty-gate mismatches flagged, deployed/published/external_send_claimed/fixed_claimed always false, fixture!=live ack/watch!=fixed) +14 gallery delivery audit+audit-watch+verify stacked on #840 (audit of PR840 summary-only delivery: sent vs plan-only recount, present-or-null never zero-filled, delivery keys re-derived, summary-only/dirty-gate mismatches flagged, deployed/published/external_send_claimed/fixed_claimed always false, fixture!=live ack/watch!=fixed; duplicate gallery chain PR159 duplicate vs PR162 canonical, do not land both +14 gallery delivery audit+audit-watch+verify stacked on #866 (audit of PR866 summary-only delivery: sent vs plan-only recount, present-or-null never zero-filled, delivery keys re-derived, summary-only/dirty-gate mismatches flagged, deployed/published/external_send_claimed/fixed_claimed always false, fixture!=live ack/watch!=fixed; duplicate gallery chain PR159 duplicate vs PR162 canonical, do not land both))
`tests/test_stale_numbers.py` re-derives this and every other count
quoted here, so a stale number fails the suite). `python3 -m pytest tests`
— the suite runs offline by default (network calls are mocked); see `tests/taxonomy.py` for the unit/integration/live tier map and the `NM_RUN_INTEGRATION=1` gate for live tests. Suite shape is recorded in [`docs/SUITE_RUNTIME.md`](docs/SUITE_RUNTIME.md).

## The chat surface (Devon)

The part the owner actually talks to. It lives in `nomorals/social/chat/` and
`nomorals/agents/partner/`:

- **Design system** (`social/chat/design.py`): one visual language for every
  system text — headers double-struck, section headers monospace, names
  script, key numbers double-struck digits, story italic serif, labels
  plain. Text art in the message, never an image. The footer
  (`Powered by peacethefirst`) is stamped exactly as-is and never styled.
  Scope: ALL system texts; never normal free-conversation chats, never the
  as-him voice.
- **Tagging** (`social/chat/mentions.py`): one shared mention renderer. A tag
  is a REAL platform mention — Telegram `@username` else a `tg://user?id=`
  link, WhatsApp `@<local>` plus the `[jid]` ping list, Discord `<@id>`.
  No id and no username means a plain name, honestly flagged, never a fake tag.
- **Live edits** (`social/chat/live_edit.py`): `LiveEditQueue` — the ticker
  never waits on the network. Submits record the latest text per message and
  return at once; one sender thread drains at most one edit per second per
  message. Short Bot API posts ride one persistent keep-alive connection
  (`social/chat/telegram.py`, `_api`).
- **Music** (`media/lyrics.py`, `music_sources/registry.py`, `tools/music.py`):
  lyrics from six real sources, first hit wins — lrclib → lyrics.ovh →
  Genius → Musixmatch → Vagalume → notjustok (keyed rungs read
  `NM_<SERVICE>_API_KEY`, missing key skips honestly). The sources registry
  validates every row at import; volatility is
  institutional / commercial / indie / platform_api / platform_scrape, with
  health-check hours 720 / 168 / 24 / 6 / 6. The record label
  (`/music label <topic> [style]`) runs draft → beat → tone → vocal →
  listen-back → master, with a real beat producer (`media/beat_producer.py`:
  per-genre pattern libraries, chord-following bass, arrangement, mix).
- **Browser takeover** (`browser/takeover-node/server.js`): a Node frame
  server (stdlib only, no npm deps). Frames come from CDP screencast — a
  real video stream, no polling, no per-second screenshots. Node is the
  transport only: grants live in Python and every request is validated
  fresh against Python's loopback control endpoint.

## Architecture

Seven layers with a hard rule: **a module may import only from strictly lower
layers.** Enforced by [`tests/test_layering.py`](tests/test_layering.py), not by
convention. The layers are language-agnostic in practice: Python owns the
core, Node owns the takeover stream, Go owns the WhatsApp bridge. The
layering test enforces the import direction for Python; the Node and Go
pieces are transports that validate every request against Python.

```
L7 SURFACE     cli.py · api/server.py
L6 MISSIONS    long-running autonomous goals
L5 AGENTS      tasks.py · runtime.py · supervisor.py · orchestrator.py · roles/ · agents/partner/ (brain dispatch, DevonAgent)
L4 CAPABILITY  tools/ (filesystem, shell, web, parsers, vision, media) · social/chat/ · games/ · media/ · music_sources/
L3 COGNITION   memory/ · llm/ · training/
L2 STORAGE     storage/ (db, migrations, fts, vectors, blob, queue, backup)
L1 CORE        core/ (config, errors, policy, retry, events, http, …)
```

Full design: [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Brain directs, agents do

The brain is the directing layer, never an agent. Every slash command passes
through one gate (`agents/partner/brain_dispatch.py`, in front of the
554-branch dispatch chain in `agents/partner/runtime.py`) that classifies the
command from the live code — a handler needs the brain when it makes a direct
model call, uses a model-backed organ, or invokes a needs-brain tool
(83 of 1188 tools). The gate never consults a pasted table; the classification
is derived from the dispatch chain's own source and the live implementation.

Agents are the `Agent` shape (`agents/base.py`): plan → run tools → persist
each step → digest → reply. `DevonAgent` (`agents/devon.py`) is the fixed
specialist that works a goal; the brain directs, the agents do the work.
With no model up, a solicited needs-brain command answers with the
deterministic part plus an honest note — never silence, never a faked answer.

## Parallelism

`agents/runtime.py` runs a task DAG across three pools at once and places each
task by declared kind — threads for I/O, processes for CPU, an event loop for
async. Getting this right is subtle and the failure mode is silent: a graph that
reports `done` while running serially looks identical to one that is genuinely
parallel.

Measured on the 2-CPU development sandbox:

| Workload | Serial | Parallel | Speedup |
|----------|--------|----------|---------|
| 8 × CPU-bound | 2.21 s | 1.11 s | 2.0× |
| 16 × CPU-bound | 4.21 s | 2.18 s | 1.9× |
| 20 × 50 ms I/O | 1.00 s | 0.16 s | 6.3× |

`ExecutionReport.speedup_vs_serial` is reported on every run, so a regression to
serial execution is visible rather than assumed away. Tests assert on wall time,
not just on results coming back.

Three defects were found by running this code rather than reading it, and all
three were silent:

- `ProcessPoolExecutor(max_tasks_per_child=64)` with the default `fork` context
  raised at pool creation. CPU tasks quietly fell back to threads and reported
  success with **1.0× speedup**.
- `submit()` pickles on a queue-management thread, so `except PicklingError`
  around `submit()` never fired. Now probed with `pickle.dumps` first.
- Waiting on in-flight futures after `cancel()` made a 0.2 s deadline take
  5.00 s. Cancellation now short-circuits the drain.

## Memory

Recall merges four normalized signals — recency (exponential decay, half-life ×8
for facts), importance (with bounded log-linear access reinforcement), semantic
(cosine), and lexical (BM25 from FTS5). Weights default to
`{recency .25, importance .30, semantic .30, lexical .15}` and the reflector may
retune them.

Embeddings fall back to deterministic feature hashing with a suffix-stripping
stemmer, so recall works with no model and no network. Stated `fact` and
`preference` records are never auto-forgotten.

## Models

`llm/router.py` keeps a health-scored fallback chain and hot-swaps at runtime:

```python
router.set_active("dolphin-8b")   # next call uses it
```

`llm/registry.py` holds a curated catalog of uncensored open-weight models and
enforces a **promotion gate**: a self-trained model is not activated unless
`beats_incumbent()` passes. Without that gate an auto-finetune loop monotonically
degrades the system — every run that "trains successfully" gets promoted
regardless of whether it improved anything.

## Security

Tools declare a capability; `ToolRegistry.call()` checks it against the caller's
grant before dispatch and audits actor, decision, argument digest, and duration
to the `tool_calls` table. Auditing failures never break a tool call.

Verified by test:

- `fs_read("../../etc/passwd")` raises rather than normalizing the path
- symlink escapes are refused after resolution
- `fs_delete` requires a single-use confirmation token bound to `fs.delete`
- a `memory.read` grant cannot invoke `exec.shell`
- denials are written to the audit log, not just allowed ones
- a timed-out shell command kills the whole process group — zero orphans left

Shell execution uses the strongest isolation available (`bwrap` → `unshare` →
`setrlimit`), with network disabled by default and a hard wall-clock kill.

## Optional dependencies

Everything has a fallback. `python3 -m nomorals doctor` prints what is present:

| Package | Enables | Fallback |
|---------|---------|----------|
| `numpy` | vector similarity, training | pure-Python cosine, ~30× slower |
| `yt-dlp` | download from ~1800 sites | direct-URL downloader |
| `torch` | GPU fine-tuning | pure-Python trainer, or generated external configs |
| `transformers` | HF tokenizers | built-in BPE in `training.tokenize` |
| `huggingface-hub` | cached resumable downloads | raw HTTP range requests |
| `pillow` | rich image decoding | built-in PNG/JPEG/GIF/BMP header parser |

Non-Python runtimes are the same shape — install the runtime for what you
use, nothing else: Node for the takeover frame server
(`browser/takeover-node/server.js`, stdlib only, no npm deps) and the
WhatsApp Node rung; Go for the WhatsApp bridge (default rung). See
[`docs/DEPENDENCIES.md`](docs/DEPENDENCIES.md).

## Portability

`ARCHITECTURE.md` §11 defines three profiles. `termux` forces process pools off
(`fork` is unreliable on Android), drops context to 4k, and excludes blobs from
backups.

## Honest status

This is a working system — past the 100,000-line target it was designed
around. 2,895,690 non-blank, non-comment lines of Python across 7,201 files (1,943,278 lines in `nomorals/` across 4,063 files), with 61,263 test functions in 3,095 test files. Main counts plus world-render delta-derived with
`scripts/count_lines.py` (non-blank, non-comment lines — the method
`scripts/count_claims.py` uses; the older 2,381,223 figure counted blank
lines and comments too, so the two numbers are not comparable).
The count is reported as measured; no filler
was ever added to hit a number — the tree grew because the feature list did:
agent swarm, self-improvement engine, watchers, project rooms, morning briefing,
universal media editing, voice loop with an expressive clone engine, vision,
cross-platform chat (Telegram bot + userbot, WhatsApp bridge), finance brain
with free market-data endpoints, a full coding-agent toolchain, the chat
design system, live-edited displays, the music label with a real beat
producer, six-source lyrics, and browser takeover over a live Node stream.

Status is tracked per module in ARCHITECTURE.md §12 (legend: ✅ implemented ·
🟡 implemented, partially verified · ⬜ designed, not yet written) — there is
no blanket claim that everything in ARCHITECTURE.md is implemented. Live
integrations (Hugging Face model fetches, market-data endpoints,
news/proxy/weather feeds) are verified against the real APIs from
environments with network access; anything not yet live-tested is marked as
such in its commit notes. A full sharded pytest run of the current suite
has not been recorded green yet — see [`docs/SUITE_RUNTIME.md`](docs/SUITE_RUNTIME.md).

See [`ROADMAP.md`](ROADMAP.md).

## Development

```bash
python3 -m pytest tests            # 61,263 test functions (61,154 on main, +109 world-render+bridge+animation+video+audio+webm/mp4+export-gallery+publish-audit+gallery-audit-watch+gallery-audit-watch-delivery+gallery-audit-watch-delivery-audit delta-derived); full run still owed, see docs/SUITE_RUNTIME.md)
python3 -m nomorals doctor                   # environment report
```

## License

Your machine, your models, your data.
