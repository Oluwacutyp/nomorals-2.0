# CAPS SWEEP — Slice 45: slice-12 documents leftovers

Branch: `feat/games-classes-improve-slice45`, base `dc1fa31` (slice 44 head).
Worktree: `~/workspace/nomorals-2.0-gc-s45`. Probes/logs:
`~/workspace/cap-sweep-scratch/s45/` (`probe_base.py`, `probe_base.log`,
`probe_after.log`, `boot.log`, `boot2.log`).

Note on the source doc: `docs/CAPS_SWEEP_SLICE12.md` does not exist —
not in this worktree, not in the main checkout, not in the slice-12
worktree. Slice 12 landed as commit `b0ed40b` ("Documents sweep
(census #11, slice 12): caps registry, versioning, citations, contract
bridge, documents brain tool") with no slice doc. This slice works from
the task spec plus that commit's code (`nomorals/documents/citations.py`,
`nomorals/documents/limits.py`, `nomorals/tools/documents.py`,
`tests/test_documents_slice12.py`).

## 1. Documents `read` truncates at 4,000 chars — FIXED, knobbed

**Reproduced on pristine base first** (`probe_base.py`, `probe_base.log`):
a 9,999-char text file read through the `documents` brain tool came back
as exactly 4,000 chars, with no knob anywhere (`NM_DOCUMENTS_READ_MAX_CHARS`
not in env). The only truncation site is
`nomorals/tools/documents.py:166` (`_full_text(doc)[:4000]`);
`expose.read_document` and `model.full_text` do not truncate. The CLI
previews (`doc.py`: sections `[:20]`, `[:80]`/`[:100]`-char previews) are
display previews, not the read truncation, and were left alone.

**Fix:** new resolver `max_read_chars()` in `nomorals/documents/limits.py`
(env `NM_DOCUMENTS_READ_MAX_CHARS`, registered in the central caps
registry — documents knobs 10 → 11), applied at the read action in
`nomorals/tools/documents.py`. The read reply now also reports `chars`
(full length) and `truncated` (bool), and the tool description documents
the knob.

**Default chosen: 0 = unlimited, NOT 4,000.** Evidence: the 4,000 cut
silently drops user-visible content, and this package's own rule
(`limits.py` docstring, same rule as `nomorals.games.limits`) defaults
exactly such silent-drop bounds to unlimited — the precedent set by
`max_json_depth` / `max_xml_parse_depth` in slice 12 itself. The standing
user rule (any remaining limit user-configurable with unlimited as the
default) points the same way. The old cut is one env var away:
`NM_DOCUMENTS_READ_MAX_CHARS=4000` restores it. It is not a protective
bound: the document is already fully parsed in memory before the read
reply is shaped, so returning it whole adds no new hazard.

**Tests:** `test_read_chars_knob` (default 0, `4000` override, `0`
explicit, unparsable → default), `test_tool_read_full_text_by_default_knob_restores_cap`
(full text by default, `chars`/`truncated` fields, 4,000 cut restored
under the knob). Registry test updated 10 → 11 knobs and the defaults
test pins `max_read_chars() == 0`.

## 2. Footnote bibliography definitions not keyed — FIXED

**Reproduced on pristine base first:** a document with `[^note]` /
`[^1]` references and `[^note]: …` / `[^1]: …` definitions reported
`ok=False, score=0` with `entries: []` — the definitions were not
entries at all, so the document failed with "no References…" even though
its bibliography (the definitions) was present. Worse, the definition
lines themselves were scanned as citations (`[^note]` appeared twice —
once from the text, once from its own definition line). An orphan
definition (`[^orphan]` never cited) was invisible: not an entry, so
never reported uncited.

**Fix** (`nomorals/documents/citations.py`):
- `_extract_footnote_definitions` parses `[^key]: …` lines anywhere in
  the document (usually the end, often with no `References` heading)
  into `BibliographyEntry` objects keyed to the reference marker
  (lowercased, so `[^Note]` matches `[^NOTE]:`), with continuation
  lines up to the next blank line / definition / bibliography-entry
  lead, plus DOI/URL extraction like other entries.
- `_extract_entries` appends those entries after the section entries;
  `_split_bibliography` skips definition lines so a definition under a
  `References` heading does not also become a keyless entry.
- `_strip_footnote_definitions` blanks definition lines (length
  preserved, so offsets hold) before citation extraction, so a
  definition's own `[^key]` is never itself a citation.
- A footnote-only document now verifies against its definitions instead
  of failing with "no References…"; the no-bibliography error message
  keeps its "no References" wording and now also mentions footnote
  definitions.

**Tests:** the slice-12 `test_footnote_style` was rewritten — it pinned
the gap itself ("the entry has no numeric/AY key, so it is unmatched"),
which is the stale/wrong value this fix removes; it now asserts the
reference resolves (score 100). New:
`test_footnote_definition_resolves_both_ways` (reference → definition,
definition → reference via the uncited report, reference-without-
definition → unmatched, case-insensitive keys) and
`test_footnote_only_document_has_a_bibliography`.

**Known limitation:** footnote keys share one namespace with numeric
citation keys — `[^1]` and `[1]` both normalize to key `"1"` and would
cross-resolve in a document that mixes both styles. That ambiguity
predates this slice (slice 12 already keyed footnote refs raw); mixing
the two styles in one document is unusual, so it is documented here
rather than re-keyed.

## 3. Narrative author-year false positives — FIXED

**Reproduced on pristine base first:** the prose "The Mars (2020)
mission was a triumph. Smith (2020) retired after forty years.
Windows (2020) shipped in May. Apollo (2020) landed its crew safely."
produced four author-year citations (`mars2020`, `smith2020`,
`windows2020`, `apollo2020`), all unmatched — mission dates, a
retirement year, a product release and an event year treated as
citations. (The task's example "Smith 2020" without parens never
matched either regex; the real false-positive shape is `Name (Year)`.)

**Fix** (`nomorals/documents/citations.py`): the narrative regex
`Name (Year)` now only counts as a citation when (a) its author-year
key resolves to a bibliography entry, or (b) its sentence carries
citation context — a cue (`according to`, `see`, `cf.`, `as shown …`,
or a citing verb: `argues`, `shows`, `found`, `reports`, `claims`,
`notes`, `suggests`, `demonstrates`, `concludes`, `observes`, `states`,
`proposes`, `describes`, `discusses`, `reviews`, `presents`,
`establishes`, `writes`, …) or another citation marker in the same
sentence. `verify_citations` now extracts entries first and passes the
entry keys to citation extraction. The parenthetical form
`(Smith, 2020)` is a strong enough shape on its own and is not gated.

**Tests:** `test_narrative_author_year_false_positives_dropped` (the
four prose examples above → zero citations, entry `[1]` correctly
uncited) and `test_narrative_true_citations_still_detect` (resolution,
cue verb, `according to`, same-sentence co-citation, and the
parenthetical form all still detect; score 100). The pre-existing
`test_unmatched_and_uncited` still passes unchanged: its
"Jones (2019)" sits in "See [1] and [9]; also Jones (2019)." — cue
plus co-citations — so it is still reported unmatched.

## Test numbers (baseline vs after)

All runs with `TMPDIR=~/workspace/cap-sweep-scratch/s45/tmp`,
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`.

| Suite | Baseline (dc1fa31) | After |
|---|---|---|
| `tests/test_documents_slice12.py` | 28 passed | **34 passed** (28 + 6 new) |
| Affected set: slice12 + `test_citations`, `test_documents_sweep`, `test_gapfix_documents_expose`, `test_documents_bm25`, `test_documents_error_kinds`, `test_documents_k`, `test_documents_parsers_failures`, `test_documents_wave2`, `test_documents_survey`, `test_documents_timeline` | 345 passed | **351 passed** |
| Census/registry: `test_braindispatch_census`, `test_core_caps_round`, `tests/registry_census`, `test_caps_slice44` | — (run after only) | **44 passed** |

Baseline for the affected set was measured in a clean-checkout worktree
at `dc1fa31` (created, run, removed; no `git stash` used). Zero
regressions: every baseline test still passes; the +6 are the new tests
for this slice. The probe script confirms the before/after behaviour
directly (`probe_base.log` vs `probe_after.log`): read 9,999 → 4,000
chars before, full text after; footnote doc `ok=False, score=0,
entries=[]` before, `ok=True, score=100` after; 4 false-positive
citations before, 0 after, with true citations intact.

## Boot check (honest)

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s45/boot-home`), direct run (no pipe):
**exit code 0**, full doctor report printed (`boot2.log`). It does NOT
print "Devon: ready" — doctor never prints that line, so no such claim
is made. Pre-existing environment gaps shown by the report, unrelated
to this slice: no LLM provider configured (scripted mock provider
warning), torch/transformers/huggingface_hub/peft missing, native
accelerators unbuilt (pure-Python fallback), and unprovisioned rungs
(temurin-jdk, ghidra, unblob, binwalk, tshark, frida, gdb, php-web).

## Files changed

- `nomorals/documents/limits.py` — `max_read_chars()` resolver +
  registry (11th documents knob), docstring updated.
- `nomorals/tools/documents.py` — read action applies the knob,
  reports `chars`/`truncated`, documents the knob in the description.
- `nomorals/documents/citations.py` — keyed footnote definitions,
  definition-line masking, narrative author-year gating on resolution
  or citation context, entries-first extraction order.
- `tests/test_documents_slice12.py` — 6 new tests, knob count 10 → 11,
  `test_footnote_style` rewritten (pinned the gap).

## Leftovers

- Footnote numeric keys share a namespace with numeric citation keys
  (`[^1]` vs `[1]` → `"1"`); see item 2. Re-keying (e.g. an `fn:`
  prefix) would change the citation key surface and needs a wider call.
- The narrative cue list is a heuristic word list: a citing verb in
  prose that happens to sit next to `Name (Year)` can still pass the
  gate, and a genuine narrative citation in a sentence with no cue and
  no matching bibliography entry is now dropped (by design — bare
  author-year in prose is indistinguishable from a citation without
  context). If a bibliography exists, resolution covers the genuine
  cases.
- No per-call `max_chars` argument on the `documents` read action —
  the knob is env-only, per the task. A per-call override would be a
  small follow-up if wanted.
- The CLI `nm doc` read path has no truncation and needed no change;
  its `[:80]`/`[:100]` section previews are display previews.
- Live verification on the user's box (real document + Telegram taps)
  is still owed, as with every slice.
