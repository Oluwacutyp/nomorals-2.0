# Wave 44 — Suite campaign: resume + queue root fixes

Base `1df486ef` (wave 43). Campaign resumed on a snapshot
refreshed from git HEAD (isolated from concurrent builders),
`--resume`, deadline 600s, parallel 2, chunk timeout 600s.
**VERDICT INCOMPLETE: 41/156 chunks, 597/2,279 files,
12,522 executed, 12,221 passed, 204 failed, 15 errors,
82 skipped, 639s wall** (was 38/156, 552 files, 11,564
executed, 187 failed). Full-suite green remains owed and
is not claimed. New chunks: shard0-chunk015/016/017
(11+1+2 failures). `shard1-chunk015` again died under
memory pressure and stays not-run in the frozen record
(bisect: 209 executed, 206 passed, 3 failed) — but this
wave isolated its killer leaf and root-fixed it (below);
the chunk's 15 files re-run isolated on the fixed tree:
**285 passed, 1 skipped**, no OOM. 586 test files added
since campaign start are not in the frozen plan; they
belong to the next campaign.

## Queue classes root-fixed (not quarantined)

New-queue failures (17) all addressed, each re-run green
isolated on the snapshot:

- **Unbounded callable unwrap = OOM** (missions runner,
  the shard1-chunk015 killer leaf): lane classification
  runs on every submit; `_unwrap_callable` chased
  `func`/`__wrapped__` with only an id-cycle guard. A
  MagicMock standing in for a patched method mints a fresh
  attribute per access, so the walk never repeats an id
  and OOM-killed the process (reproduced single-test).
  Unwrap is now depth-bounded (16), and non-string
  declarations/module names from auto-vivifying attributes
  declare nothing. Real partial/bound chains still unwrap.
  *Profile-aware invariant:* classification is per-submit
  on every machine profile — a profile that widens lanes
  must never widen per-submit classification work; it is
  O(1)-bounded for any callable shape.
- **Exactly-once vs fan-out premises** (duplicate_sends 4):
  wave-17 law is one surface delivers, the rest
  already-delivered. Tests now pin that plus the surviving
  invariants: bot owns the chat (userbot stood down by
  name), proven-down bots hand the one Telegram send to
  the userbot, identical redelivery suppressed while a
  distinct report sends, bot_first off removes collapse
  but not the election.
- **Capability context** (triage 2, vtuber 1): test
  registries carry `CapabilitySet.all()` explicitly
  (deny-closed law). Triage error paths also normalize
  the result-protocol shape (failed outcome, value None)
  back to the tool's `{ok: False, error}` refusal.
- **Config mapping** (645 "missing"): the pin demanded an
  explicit `_ENV_MAP` entry per template key, counting
  632 working generic-mapped/direct-read keys as missing.
  It now pins the doctor's classification law — mapped or
  direct-read, zero ignored. The 13 truly ignored keys
  resolved honestly: dynamic readers registered direct
  (per-capability `NM_BACKENDS_VIDEO_GEN_MODE`, music
  env-prefix download/Suno keys, `NM_MASTODON_TOKEN`
  env: credential), `NM_PROPERTY_AUDIT_MAX` actually
  wired (positive honoured, 0/garbage = default ring;
  counters stay uncapped — owner knob, not a profile
  cap), and 7 phantom template lines removed (two caps
  docs already said "no such knob", a prefix fragment,
  superseded names, a child-env output, a paired secret
  with no client).
- **Filmsurface** (3): render verbs are long chat jobs —
  tests use the documented `--sync` internal path; the
  fake adapter gains `send_media` (without it file_send
  queues and per-chat ordering queues the compose text
  reply behind it, so the answer never lands).
- **Honest walls / stale premises**: builtin antivirus
  verdict is `unknown` (EICAR-only, unverified — never
  "clean"); madmom reason asserts the named wall with
  its cause (venv interpreter missing); WhatsApp dressed
  audio asserts nav paging (page 1 + Next, rest in the
  page session, caption stays on the document);
  security fake registry accepts the registry's
  `result_protocol` kwarg.

## Tests

`tests/test_wave44_suite.py` — mock-callable
classification bounded, partial-chain declaration still
unwraps, property audit knob, dynamic direct readers,
builtin antivirus never clean. Queue batch re-run green
isolated: missions_runner_failures, duplicate_sends,
security_pass47, core_caps_round, media_dj_desk_failures
(95 passed); triage tool surface + filmsurface (26
passed); triage/vtuber/music/config (config scan
included); shard1-chunk015's 15 files (285 passed,
1 skipped).

## Owed (named, not claimed)

115 chunks remain in the frozen record (shard1-chunk015
must still complete inside the campaign, not only
isolated); the recorded 204-failure + 15-error queue
beyond the classes above (most pre-wave-44 classes were
already root-fixed in waves 41–43 and stay recorded
until their chunks re-run); next campaign must include
the 586 post-plan test files; full-suite green. Nothing
here is green at suite scale and nothing is claimed
green.
