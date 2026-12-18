# Caps sweep — slice 47: slices 39/40/41 leftovers

Branch: `feat/games-classes-improve-slice47`
Base: `1261828` (slice 46 head, "Slice 46: slice-11 media leftovers")
Date: 2026-12-16. Worktree `~/workspace/nomorals-2.0-gc-s47`, verified
clean at start (`git status --porcelain` empty, log `1261828`).

Six items, in order. Every item was reproduced on the pristine base
first (probes in `~/workspace/cap-sweep-scratch/s47/probes/`), then
fixed in code; a test was changed only where the test itself encoded
the stale/wrong value, with the evidence named each time.

## 1. UNO: race-to-500 + playing the just-drawn card — DONE

**Base repro** (`probes/probe_base.py`): no points target existed —
a hand-out ended the match at once (done=True, 191 pts, match over);
a drawn playable card could only be played on a later turn.

**Built** (`nomorals/games/games/cards.py`):
- Cap `NM_GAMES_UNO_POINTS_TARGET`, default 500, area `games`
  (`register_cap` in `nomorals/core/limits.py`); `0` = no target.
  Read live per table at `new_state` (`uno_points_target()`).
- `new_state` adds `points_target`, `match_scores: {}`, `round_no: 1`,
  `just_drawn: None`. `_finish_hand` adds hand points to the
  cumulative `match_scores`; below target the hand is redealt
  (fresh hands, same match scores, hand-winner leads, `round_no += 1`);
  at/above target — or target `0` — the match ends. Deepening
  markers (rivalry/ladder/jackpot) ride the match end only.
- Just-drawn: a single voluntary draw of a playable card holds the
  turn (`just_drawn`), and `on_move` accepts only that exact card
  (wild colour validated) or `pass` (keeps the card, ends the turn).
  `ai_turn` plays its just-drawn card; `on_timeout`/`on_leave` clear
  the flag. `describe_options` offers `[card, pass]`.
- **Phantom-win guard (real bug found by the tests):** `_do_draw`
  records `held_before`; the just-drawn branch requires
  `held_before >= 1` — a handless AI seat in a rigged table drew one
  playable card and "went out". A hand is never empty at turn start
  in real play (emptying it wins the hand at once).
- One existing test updated, with a slice-47 comment:
  `tests/test_games_slice39.py::test_group_win_sets_deepening_markers_and_pays`
  pins `points_target = 30` — it encoded the old single-hand
  contract; all other assertions intact.

**Tests:** `tests/test_games_slice47.py` — race redeals below target
(10/500, round 2, fresh 7-card hands), target reached mid-match
(490 → 505/500 ends the match), target `0` = first hand-out wins,
scores accumulate across hands (10 → 20), knob defaults 500 / reads
env / `0`; just-drawn plays at once, unplayable draw ends the turn
as before, `pass` keeps the card, another card refused naming the
drawn card, AI plays its just-drawn card, options offer `[card,
pass]`. `tests/test_games_slice39.py` 50/50 after (50/50 on base).

## 2. Clicker/idle: wallet spending mid-game — DONE

**Base repro:** wallet 5000; `buy autoclicker wallet` → `"wallet"
isn't a count` refusal; wallet untouched; no upgrade.

**Built** (`nomorals/games/games/base.py`,
`nomorals/games/engine.py`, `nomorals/games/games/arcade.py`):
- Shared helper `request_wallet_spend(room, player, amount, reason,
  undo=None)` — decrements the wallet *mirror* in `room.state`,
  records `state["wallet_spent"]`; False when the mirror is missing
  or insufficient. `MultiGame.rollback_wallet_spend(room, player,
  record)` hook (default no-op).
- Engine mirrors the real wallet into `room.state["wallet"]` at
  setup (`_mirror_player`) and drains `wallet_spent` right after
  `on_move` (and as a backstop in `_finish_inner`): each spend goes
  through `store.spend_coins` (atomic); on failure the game rolls
  its effect back, the mirror is restored, and a "refunded" line is
  appended. On success the mirror refreshes to the new balance and
  the spend is ledgered (`wallet:<reason>`). `/shop buy` success
  also refreshes the wallet mirror.
- `ClickerGame._buy`: `wallet` accepted anywhere in the buy text
  (`buy autoclicker wallet`, `buy wallet autoclicker`, `buy max
  <slug> wallet`, counts); funds = wallet mirror vs bank; refusals
  name the source ("not enough wallet — …" / "not enough bank —
  …"). No wallet dict on the table (bare rig) → honest refusal.
  Wallet buys apply immediately and name the wallet in the reply.

**Tests:** `tests/test_games_slice47.py` — wallet buy deducts the
real wallet (5000 → 4900) and applies the upgrade (lv 1, earning
live, mirror 4900, no pending spend); count buy (finger ×3 = 258)
and max buy (L3→L5, 742 → 211); insufficient refused with the
wallet untouched; bare-rig refusal; rollback when the wallet moved
(mirror 5000, real wallet 0 → upgrade applied, drain fails,
upgrade taken back, mirror restored, "refunded" line); bank buy
unchanged. Clicker tests in slice39 pass (12/12 by `-k clicker`).

## 3. Guess-the-song: queue-vote battles + standalone audio clips — DONE

**Base repro:** `variant="battle"` and `variant="clip"` were
silently ignored (variant `''`, normal 5-round game, no clip).

**Built** (`nomorals/games/games/easy.py`):
- `GuessSongPartyBridge.resolve_clip_audio(chat_key, clip) -> dict |
  None` (base returns None). The default bridge resolves it through
  the unified music search + downloader (`{path, title, artist,
  duration, source}`) from title/artist alone — no live party
  needed. `_make_clip` gives each song a 15-second slice (section
  from intro/verse/chorus/bridge/outro, `start_s` 0–149).
- Battle: `new_state` → 8 songs, `mode="battle"`, bracket of 8,
  `battles_total = 7`. `_present_battle` pops A/B; votes are `A`/`B`
  (or the title), `pass` abstains, re-votes move; resolution when
  every seat voted/abstained; most votes advances, tie → the
  earlier-queued song; voters for the winner +50 each; the winner
  re-queues at the bracket end; last song standing is the champion
  (`_fold_into_party` still folds scores in). `ai_turn` votes.
- Clip: 5 rounds, each song carries its `clip`; `_present_round`
  resolves the audio once per song (cached as `song["clip_audio"]`)
  and names the path/source, or says honestly "audio not fetched
  on this table, the clip is described below, not faked". Scoring
  unchanged (title/artist/both + speed + streak).
- Variants registered (`game_modes` lists `battle`, `clip`).

**Tests:** `tests/test_games_slice47.py` — battle starts an
8-song bracket (7 battles); a vote resolves a winner and scores
+50; re-vote moves the vote; a full bracket crowns a champion
(final message names it); the party queue seeds the bracket when
live. Clip: a standalone clip plays outside a party (fake bridge
resolves `/tmp/fake-clip.mp3`, the round names the path, the title
identifies and scores ≥ 100); with no audio the clip still
identifies and says so honestly; clip rounds come from the 24-song
bank. `tests/test_games_slice39.py` 50/50 after.

**Live note:** the default bridge resolved a real local file on
this VM during the probe (Water — Tyla, `/home/hatch/data/music/
DJ Trending - Water TylA.mp3`, source mp3pm) — the clip-audio leg
works end to end here. A live party fetch on the user's box is
still unproven (sandbox DNS aside, no live party exists here).

## 4. README doc-count tests ×2 + flood tests ×2 — DONE

Five doc-count tests were failing on the base, not two — all five
fixed by updating the docs (the docs were the wrong side; the tests
re-derive truth from the tree):

| test | claimed (stale) | measured now |
|---|---|---|
| test functions | 52,205 | **52,996** |
| test files | 2,521 | **2,548** |
| non-blank lines | 2,223,601 | **2,251,501** |
| total files | 5,806 | **5,850** |
| `nomorals/` lines / files | 1,457,676 / 3,259 | **1,470,489 / 3,276** |
| tools | 1070 | **1069** (verified live: `len(ToolRegistry().register_builtins()._tools) == 1069`) |
| needs-brain | 81 of 1070 | **81 of 1069** (81 unchanged) |
| dispatch branches | 539-branch | **541-branch** |

Updated `README.md`, `ARCHITECTURE.md`, `docs/SUITE_RUNTIME.md`
(numbers + measurement stamp `2026-12-16 on
feat/games-classes-improve-slice47`). The 52,954 → 52,996 test
delta is exactly this slice's 42 new tests. `tests/
test_docs_consistency.py` 4/4 and `tests/test_stale_numbers.py`
7/7 after (5 failing before). Schema/table/migration/command
censuses (128 tables, schema v96, 96 migrations, 773 control / 338
public commands) were already current and are untouched.

**Flood tests — two named pairs, plus their siblings.**
Both pairs failed on the base as described in the notes, but the
full files held more of the same defect, so the fix covers the
whole file (same verdict, same evidence class):

*rose3* (`tests/test_gapfix_rose3.py`, group-moderation flood):
`test_flood_action_strikes_the_spine` and
`test_flood_tban_executes_a_temp_record` inspected only the last
message's `out["actions"]`; the flood ban fires on message 7 of 9
(proven by probe: `{'kind': 'ban', 'rule': 'flood'}` on msg 7,
msgs 8–9 report rule `"banned"`). **Verdict: tests encoded the
wrong expectation.** Fix: accumulate actions across the burst.
Fixing that exposed a **real code defect**: the surface's sanction
recording (`nomorals/social/chat/group_surface.py`,
`record_action_sanctions`) converted `seconds` → `minutes` for
`tmute` but not for `tban`, so a flood tban's auto-ban landed
permanent (`expires_at=None`). Fixed in code — `tban` now gets the
same `seconds` fallback as `tmute` — and the test's temp-record
expectation (expiry > now+3000) now passes for real.

*removebg* (`tests/test_gapfix_removebg.py`, image flood-fill):
9 tests hardcoded the `flood` (or `box+feather`) rung, but cv2 is
installed on this box, so `grabcut` serves first in the documented
ladder order (rembg → sam → grabcut → flood → box) — measured
IoU 1.0 on both named fixtures (floors 0.9 / 0.65). **Verdict: code
correct; tests environment-stale** (the file's header claimed
"rembg/cv2/SAM absent", which is no longer true of cv2). Fix:
accept the served classical rung (`flood` or `grabcut`) keeping
every quality-floor assertion, with the rung-appropriate detail
check; the ring/twin border-colour guard is now proven by forcing
`tier="flood"` (raises `ImgGenError: … matches the border …`) since
grabcut serves first on auto and the flood rung never runs there.
One knock-on: `test_remove_background_file_writes_png`'s coverage
band was flood-tuned (0.2–0.35); grabcut's JPEG-path mask runs
0.3774, so the band is now rung-aware (flood < 0.35, grabcut <
0.45). Measured on the same JPEG input: flood IoU 0.9784,
grabcut IoU 0.7077 — the ladder order costs quality on lossy
input; that is recorded here as a follow-up, not hidden by the
band. Files: `test_gapfix_rose3.py` 23/23, `test_gapfix_removebg.py`
27/27 after (2 + 2 named failing before; 9 rung-stale in total).

## 5. Live photo attachment plumbing (scavenger, slice 41) — DONE

**The gap (proven by reading):** `/game hunt found <item>
photo:<id>` only accepted a typed id. `_control_async_game` and
`_control_game` received no message, so an attached photo never
reached the hunt handler; and the Telegram envelope built a media
metadata dict without `file_id`.

**Built:**
- `nomorals/games/tournaments_seasons.py`:
  `ScavengerHuntGame.photo_hash_for_bytes(data)` (sha256 of the
  bytes — the strong dedup form: same picture, different file ids,
  still one photo); `_register_find` and the confirm-mode pending
  record now store `photo_file_id` (the retrieval key; the hash is
  the dedup key); `confirm` carries it into the find.
- `nomorals/agents/partner/runtime_games.py`: `_attached_photo
  (message)` — first photo/image `MediaRef` → `(file_id,
  photo_hash)`; bytes hash when the file is on local disk, else the
  file-id hash; fail-soft to the typed token. `_control_game` /
  `_control_async_game` take `message=None`; the hunt `found`
  branch prefers the attachment over a typed `photo:<id>` token
  (real bytes beat a typed handle), and `/game hunt found <item>`
  with an attached photo and no proof text works — the caption
  names the item, the attachment is the evidence. `hunt pending`
  shows the photo hash prefix and file id.
- `nomorals/agents/partner/runtime.py`: both live call sites pass
  `message=message` (the `_on_message` game-command branch and
  `handle_control`'s `kind == "game"` branch; console path passes
  `None`).
- `nomorals/social/chat/telegram.py`: `_bot_message_envelope` now
  carries the biggest photo's `file_id` (and other kinds' /
  sticker `file_id`).

**Proof (no live Telegram/WhatsApp on this VM — no live claim):**
- Harness: a real `ChatMessage` carrying a real 1×1 PNG on disk
  through `_control_game("hunt found cat", …, message=msg)` →
  find counts, proof record holds the bytes hash + `tg-file-1`,
  score 20 (10 + 5 first + 5 photo-verified); same bytes under a
  different file id rejected ("already used"); confirm mode pends,
  `hunt pending` shows the photo + file id, admin confirm counts
  and carries the file id; attachment beats a typed token (bytes
  hash registered, not the token's); file-id-only attachment (no
  local file) still proves via the file-id hash.
- Real local file round-trip: `_inbound_media` with a stubbed
  transport only (`_api` → file path, session → PNG bytes) writes
  a real file to disk; the `MediaRef` carries the file id and the
  real bytes, hashed by the real game-layer hash. (Transport
  stubbed because there is no Telegram here; the download leg
  itself is the real code.)
- Telegram parser: a real update dict with two photo sizes →
  envelope keeps the biggest size's `file_id`.

**Still owed (needs the user's box):** a live tap — attach a real
photo to `/game hunt found <item>` in a real Telegram group and in
a WhatsApp group (WhatsApp has no media id Python-side; the leg
there works only via the bridge's local path → bytes hash) and
confirm the find counts and the admin confirm. The envelope
change also needs a live update to prove the file id survives the
real inbound path.

## 6. Bounty payout on real arena/duel settle — DONE (defect did not reproduce as stated)

**Base repro** (`probes/probe_base.py`, real engine settles with a
bounty seated via the election flow): duel winner coins 180 (no
policy) → 205 (bounty) = +25, "bounty" in the lines; arena 192 →
217 = +25. **The bounty already paid on real arena/duel settles.**
The stated defect did not reproduce. What was actually wrong: the
+25 was hardcoded in the engine (`nomorals/games/engine.py`
`_finish_inner`), disconnected from the live policy
(`POLICIES["bounty"]["bonus"] = 25`), and no positive arena/duel
test existed (slice 41 proved only the negative: not paid on rps).

**Built:**
- `NM_GAMES_BOUNTY_BONUS` cap, default 25, area `games`;
  `bounty_bonus_amount()` reads it live; `bounty_bonus(store,
  group_id, now)` returns the configured bonus when a bounty is
  live, else 0.
- `policy_multipliers_for_chat` now returns `"bounty_bonus": int`
  alongside `"bounty": bool` (slice-41 dial-shape test updated
  with a comment — it encoded the old dict shape).
- The engine adds the live dial amount on arena/duel wins
  (`coin_why` names the amount); a 0 bonus pays nothing.

**Tests:** `tests/test_games_slice47.py` — bounty paid on a real
duel settle (+25 over the no-policy baseline) and on a real arena
settle (+25); not paid when expired (enacted 4 days ago for 3
days); the bonus reads the live amount (knob 40 → dial 40);
knob defaults 25 / reads env. Slice-41's negative (not paid
outside arena/duel) still passes.

## Caps registry

+2 caps this slice, both area `games`, both read live:
`NM_GAMES_UNO_POINTS_TARGET` (default 500, 0 = no target),
`NM_GAMES_BOUNTY_BONUS` (default 25, 0 = bounty pays nothing).
(Verified registered with correct defaults after a games import;
the whole-app census number is not re-derived here.)

## Test numbers (baselines vs after)

| suite | baseline | after |
|---|---|---|
| `tests/test_games_slice39.py` | 50 passed | 50 passed |
| `tests/test_games_slice41.py` | 48 passed | 48 passed |
| `tests/test_games_slice47.py` (new) | — (did not exist) | **42 passed** |
| `tests/test_gapfix_rose3.py` | 2 failing (flood pair) | **23 passed** |
| `tests/test_gapfix_removebg.py` | 2 failing (named pair; 9 rung-stale in file) | **27 passed** |
| `tests/test_docs_consistency.py` | 3 failing | **4 passed** |
| `tests/test_stale_numbers.py` | 2 failing | **7 passed** |
| `tests/test_group_defense_system.py` + `tests/test_group_loglocks.py` (envelope neighbours) | — | **70 passed** |
| broader games sweep (slice40, settle, engine-pass, spine, lifecycle, economy-branch, dm, ai — 202 tests) | 3 failing | 199 passed, **3 failing — all 3 pre-existing on the pristine base** (verified in the slice-46 worktree at `1261828`, read-only run): `test_tournament_tool` (policy denial: actor `owner` lacks `social.play`), `test_gshop_new_items_refuse_without_arg` (gshop custom-item prompt flow), `test_group_start_appends_howto` (mafia lobby seating). None touches this slice's diff. |
| targeted set (slice39 + slice41 + slice47 + rose3 + removebg + both doc suites) | — | **201 passed** |

`tests/test_chat_failures.py` still has its 4 pre-existing failures
(store-cap/concurrent-save); unrelated, untouched, not re-run here.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s47/doctor-home`):
- First attempt: **exit 124 — killed by the 240 s timeout** while
  the broad pytest sweep was running on the same VM; the log shows
  startup progressing (native-extension fallbacks, error
  intelligence initialised) then stalling, no report printed.
- Retry (600 s budget, quiet VM): **exit 0**, full report printed
  (78 lines, `~/workspace/cap-sweep-scratch/s47/doctor2.log`):
  `NoMorals Core 0.1.0 profile=workstation`, fresh isolated DB
  (schema v0, 0 tables, 96 pending, read-only — expected for an
  isolated home), python 3.12.3, numpy/yt-dlp/PIL present,
  torch/transformers/huggingface_hub/peft absent with pure-Python
  fallbacks, ffmpeg/ffprobe/git/bwrap present. **The exact line
  "Devon: ready" does not appear** — doctor does not print it, so
  no such claim is made. The mock-LLM-provider warning appears
  (no provider configured in the isolated home), as expected.

## Leftovers

- Live Telegram/WhatsApp tap on the user's box: attach a real
  photo to `/game hunt found <item>` (Telegram + WhatsApp) and
  confirm the find + admin confirm; live clip-audio fetch in a
  real party; live Konga/Jiji-style legs are not part of this
  slice.
- Grabcut-through-JPEG quality: on the same JPEG input flood IoU
  0.9784 vs grabcut 0.7077 — the documented ladder order (grabcut
  before flood) costs quality on lossy input. A ladder-quality
  follow-up (reorder, or a quality gate that falls through) is
  owed; this slice only recorded it.
- The 3 pre-existing broader-sweep failures (tournament tool
  policy grant, gshop custom-item prompt, mafia lobby seating)
  belong to other slices' queues.
- Live play-throughs still owed on the user's box: UNO race to
  500 in a real group (redeal + just-drawn taps), clicker wallet
  buys in a live chat, a guess-the-song battle + clip round in a
  live group, a bounty-paid arena/duel settle in a live group.
- The suite-green goal stays abandoned per the user's 2026-12-14
  instruction; no full-suite run was attempted.
