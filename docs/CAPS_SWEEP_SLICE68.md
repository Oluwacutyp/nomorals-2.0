# Slice 68 — `test_history_survives_session_end_and_restart` (slice-54 leftover)

## What the test proves

`tests/test_context_pass56.py::ScopeAttachTests::test_history_survives_session_end_and_restart`
pins that conversation history keyed by the deterministic chat key
(`telegram-bot:123`) survives an OS session ending and a process restart
(new `SessionBridge`, new `ChatGateway`, new `PartnerBrain`): the entries
written before the restart must come back intact, in the same order.

## Baseline failure (pristine base `a8127e5`)

```
$ pytest tests/test_context_pass56.py::ScopeAttachTests::test_history_survives_session_end_and_restart -x -q
FAILED
AssertionError: Lists differ:
  [('user', 'remember the lisbon plan'),
   ('assistant', 'noted, love'),
   ('user', 'and book the train too'),
   ('user', 'what did i ask you to book?')]
  !=
  [('user', 'remember the lisbon plan'),
   ('assistant', 'noted, love'),
   ('user', 'and book the train too')]
First list contains 1 additional elements.
First extra element 3: ('user', 'what did i ask you to book?')
```

The diff is exactly **one extra entry, nothing missing, nothing
reordered**: the probe message itself (`"what did i ask you to book?"`),
which the test feeds through the restarted gateway (`gw2._on_inbound(nxt)`)
before reading history. Full baseline text in
`~/workspace/cap-sweep-scratch/s68/baseline_failure.txt`.

## Root cause — the test was wrong, production was right

The probe is a live turn, and by the time history is read it is already
persisted — by design, at the gateway intake choke point:

- `ChatGateway._on_inbound` calls total-recall `ingest_message` for every
  inbound message *before* rate limiting, so even a message that is never
  answered is remembered (`nomorals/social/chat/gateway.py`, "Total recall:
  remember literally everything ... at this one choke point"). The ingest
  writes the message into the same `messages` table `PartnerBrain._history`
  reads (`nomorals/memory/total_recall.py::_ingest` → `ConversationLog`),
  and stamps `message.meta["total_recall_row_id"]` /
  `["_inbound_row_id"]`. `PartnerBrain._persist_inbound` then dedupes
  against that stamp instead of double-writing.
- `_history`'s own contract says the live turn "is already persisted
  (crash safety), but the generation paths append the live turn
  themselves, so it must not ALSO arrive via history" — callers must pass
  `exclude_id` for the row being answered
  (`nomorals/agents/partner/brain.py::_history`). The neighbouring tests
  pin exactly this: `test_exclusion_is_by_row_not_by_content` and
  `test_current_turn_is_not_duplicated_in_the_prompt`.
- The test was written before total-recall ingest at the gateway existed
  (added in commit `71bdbb6`, 2026-12-11, "Total recall: ingest every
  surface"), when `_on_inbound` only attached scope and the probe left no
  row behind. After that change the test's own probe pollutes its
  measurement: it asks for history *including* the just-arrived live turn
  and expects it absent — a guarantee the system never promised.

Mechanism proven with a probe (`~/workspace/cap-sweep-scratch/s68/probe_mechanism.py`):
before the restart the `messages` table holds exactly the three expected
rows in order; after `gw2._on_inbound(nxt)` the probe carries
`total_recall_row_id` / `_inbound_row_id`, the scope is still
`telegram-bot:123` (the ended session did not orphan history), history
without exclusion has 4 entries, and history with
`exclude_id=<probe row id>` has exactly the 3 pre-restart entries.

No production defect: session-end persistence, history save/load and
ordering all behave correctly — the three pre-restart entries survive
intact and in order, and the new session re-attaches to the same
conversation id. So no production code was changed.

## Fix (test side)

`tests/test_context_pass56.py` — the test now reads history the way the
generation paths do, excluding the live turn by its row id, with a comment
citing the evidence above:

```python
history = brain2._history(
    scope, limit=50,
    exclude_id=str(nxt.meta.get("_inbound_row_id") or ""))
```

The expected list is unchanged — no assertion was deleted or loosened, so
the test is not weakened: it still asserts the exact three pre-restart
entries, in order, and nothing else. No shared helper or cap/limit was
touched; no new limit introduced.

## Verification

Venv: `~/.venv-s10` (pytest 8.4.2). `TMPDIR=~/workspace/cap-sweep-scratch/s68/tmp`
for all runs (`/tmp` is a 512 MB tmpfs).

| Check | Before (base `a8127e5`) | After |
|---|---|---|
| Target test | FAIL (1 extra entry, see above) | PASS, 3/3 runs (flakiness check) |
| Whole file `tests/test_context_pass56.py` | 15 pass / 1 fail (target only) | 16 passed |
| Neighbours `test_session_bridge.py`, `test_memory_total_recall.py`, `test_gapfix_os_sessions.py`, `test_chat_context.py`, `test_social_session.py` | not re-baselined (all pass after; no neighbour code touched — only the one test's history read changed) | 59 passed, 0 failed |
| `ruff check tests/test_context_pass56.py` | — | All checks passed |
| Boot: `python -m nomorals doctor` in a fresh `NM_HOME` (`~/workspace/cap-sweep-scratch/s68/nm_home_boot`) | — | exit 0 (full log: `~/workspace/cap-sweep-scratch/s68/doctor.log`). It does NOT print "Devon: ready". 14 ✓ / 8 ✗ in the log; the ✗ items are pre-existing "not provisioned on this machine yet — provisions on demand" environment gaps (php-web, temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida, gdb), unrelated to this change. Fresh home reports schema v0 (latest v96, 96 pending, read-only — doctor does not migrate), as expected for an empty home. |

## Leftovers

- None from this slice. The test now passes; no production change was
  needed and none was made.
- Live-box proof (Telegram taps, user's Windows box) is still owed for
  this area in general, as for all VM-only work — not claimed here.
