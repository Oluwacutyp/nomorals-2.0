# Wave 50 — Suite campaign: named owed root-fixed + resume

Base `ee944e05` (wave 49). Snapshot isolated from concurrent
builders (`git archive HEAD` to `~/workspace/suite-runs-w50/
snapshot` + this builder's five files overlaid), frozen-plan
campaign resumed in place (`~/workspace/suite-runs-w38/campaign`),
`--shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600
--deadline-seconds 480 --resume`, sandbox venv.
**VERDICT INCOMPLETE — NOT GREEN: 63/156 chunks, 918/2,279
files, 19,319 executed, 18,806 passed, 329 failed, 15 errors,
169 skipped, 543s wall** (was 62/156, 903 files, 18,941
executed, 319 failed). Full-suite green remains owed and is
not claimed. New chunk: shard2-chunk015 (317 executed, 12
failed, queue below). `shard0-chunk021` bisected further:
b0 148/148 passed (2 failed in wave 49), b1.b0.b0
(`test_voice_godtier.py` whole) 42/42, b1.b0.b1.b0
(`test_personal_bot.py` whole) 19/19, b1.b0.b1.b1
(gapfix_calib_loop + infrastructure) timed out at the
deadline — the infrastructure meta-suite is still the named
slow root (wave 49), and b1.b1 remains not-run. Post-plan
test files (618 at wave 49, plus wave-50's) belong to the
next campaign.

## Named owed root-fixed (not quarantined)

All three reproduced isolated first (env -i, sandbox venv,
separate NM_HOME), then fixed at the root:

- **gapfix_calib_loop uncertainty pin** (0.398 vs >0.5): the
  pin was written against the raw `failure + gap` formula
  (0.5 + 0.3228); the shipped ranking is deliberately
  evidence-shrunk (Wilson lower bound on the failure rate +
  `n/(n+10)`-scaled gap, so 3/3 failures must not outrank
  60/100) and reads an honest 0.398 at n=10. The product
  law stands; the stale sides were the pin, the module
  docstring (still defining the raw formula), and the
  suggested-action wording ("rarely wrong" for a slice
  failing half its rows). Pin now asserts the exact shrunk
  value, empirical/gap fields, recalibrate action, and the
  clean slice at exactly 0.0; docstring and wording aligned
  to the shrunk scale.
- **voice_godtier fish freeform `[curious]` tag**: root was
  segmentation, not the fish renderer. `"Wait... what?"` is
  one grammatical sentence (the sentence organ correctly
  keeps a lowercase ellipsis continuation whole) but two
  performable beats, and one segment carries one direction —
  the command opener's `[confident]` swallowed the
  question's `[curious]`. `PerformanceTuner.segment` now
  splits after an ellipsis only when the following clause
  carries its own terminal `?`/`!` (`_performable_beats`);
  plain continuations ("He trailed off... and then left.")
  stay one beat. Sibling fixed in the same organ:
  `detect_intent` no longer lets a command opener override
  a terminal `?` ("Wait, what?" performs as a question).
  Campaign proof: `test_voice_godtier.py` whole 42/42 in
  the bisected leaf.
- **personal_bot `test_doc_matches_generator`** (arena help
  drift): the generator's arena description moved to the
  three-arena text; `docs/PERSONAL_BOT_COMMANDS.md` was
  never regenerated. Doc block regenerated from
  `render_botfather_text()` — exactly one line changed
  (the arena line). Verified against the HEAD snapshot
  generator, not just the shared tree. Campaign proof:
  `test_personal_bot.py` whole 19/19 in the bisected leaf.

## Tests

`tests/test_wave50_suite.py` (5 tests) — shrinkage law
(thin 3/3 all-fail does not outrank proven 60/100, proven
clears the 0.8 collect bar, thin does not), performable
beats both sides + fish tags, terminal-`?` precedence both
sides, generated arena line is the three-arena text.
Queue + neighbour files whole, isolated: wave50 +
gapfix_calib_loop + voice_godtier + personal_bot +
gapfix_sentence_c11 + ai_features_missing **183 passed,
16 subtests passed**. Snapshot overlay check (wave50 +
the three named nodes): 8 passed.

## Owed (named, not claimed)

93 chunks remain in the frozen record, including
shard0-chunk021.b1.b1 not-run and the calib+infrastructure
leaf (infrastructure meta-suite cost; partner_runtime
subprocess budget from wave 49 still stands). New queue
from shard2-chunk015 (12, recorded, not fixed this wave —
other surfaces): gapfix_braindispatch3 3 (run-command
bridge / core-mind gate), gapfix_lookup_rebuild 4
(decorative-script name pins, the wave-49 NFKC class),
trial_failures 5 (`FileExistsError` on the shard tmp
`home` path). The recorded 329-failure + 15-error queue
beyond that (most earlier classes root-fixed in waves
41–50, recorded until their chunks re-run); next campaign
must include the post-plan test files; full-suite green.
Nothing here is green at suite scale and nothing is
claimed green.
