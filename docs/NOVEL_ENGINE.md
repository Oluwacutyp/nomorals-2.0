# Novel engine + literary house

The book side as a literary house: persistent human-like roles
(novelists, poets, short-story writers, playwrights, screenwriters,
essayists, biographers, translators, developmental/line/copy editors,
critics, beta readers, publisher, agent, archivist, librarian,
storyteller) running a novel continuation/original engine. The brief
is the floor: parallel beta-reader panels with drop-off curves,
perfect-memory continuity checks, instant stylometry, house debates,
queued commissions, author growth arcs, per-role model routing
(small/fast where they fit, strong where craft demands), and
self-evaluation scores stored per chapter.

## First run (the proof sequence)

1. `/model house` — provisions every role's model itself (discovers
   providers/local models, assigns by tier, verifies by real
   generation ping before persisting, reports the roster).
   Missing keys: `/keys set groq` / `/provision groq` (also
   openrouter, venice, huggingface).
2. `/novel demo` — one command, end to end: add/import → analyze →
   outline → write → editor/critic/beta panel → sample chapter with
   style/continuity/repetition/tension metrics. Judge the chapter.
3. `/novel add Cultivation Online` — searches archives, shows
   candidates when ambiguous (never blind-picks), pick with the
   copyable command or button. Links work too.
4. `/novel status <slug>`, `/novel analyze <slug>`,
   `/novel directions <slug>`, `/novel continue <slug> 3`.
5. React with the feedback buttons (praise/skip/complaint) — the
   house adapts style/plot preferences. `/novel scores <slug>`
   shows whether chapters are actually improving.
6. `/novel cadence <slug> daily 9` — chapter drops like a webnovel.

## Six classes (modes, switchable per novel)

| Mode | Meaning | Command |
|---|---|---|
| `continue_ongoing` | pick up where the author stopped; reconcile on release | `/novel continue <slug> [n] continue_ongoing` |
| `sequel` | finished novel, develop beyond the ending | `/novel continue <slug> [n] sequel` |
| `original_ending` | own novel, proper ending | `/novel original <premise>` then continue |
| `original_unending` | own novel, never ends, stays gripping | `/novel continue <slug> [n] original_unending` |
| `continue_unending` | finished source, unending continuation | `/novel continue <slug> [n] continue_unending` |
| `extended_ending` | ends, but extended — more drawn out first | `/novel continue <slug> [n] extended_ending` |

Set standing mode: `/novel mode <slug> <mode>` (`/novel mode <slug>`
shows all six with buttons). Whole arc: `/novel arc <slug>` +
`/novel arc write`. Whole novel: `/novel outline <slug>` +
`/novel complete <slug>`.

## How it understands and writes

- Archive search across freewebnovel, novelfull, royalroad,
  gutenberg (verified pool) plus novelbin, wuxiaworld (verified
  live), lightnovelworld, novelfire, scribblehub, ao3, webnovel,
  wattpad (expanded pool: `NM_NOVEL_SOURCES=all`). Ranked,
  deduplicated, disambiguated — never the wrong book blindly.
- Story bible from every fetched chapter, incremental: cast,
  threads, rules, timeline, current situation, voiceprint — plus
  deep analysis: themes, suspense structure, trajectory, setups
  awaiting payoff, motivations, power dynamics. Directions and
  chapter briefs cite that evidence.
- Shared universes: `/novel universe link <slug1> <slug2> as <name>`
  — sibling cast/threads/rules consulted when writing any member.
- QA gates, rework not ship: continuity (incl. universe cast),
  coherence, thread advancement, anti-repetition (a chapter that
  substantially repeats a previous one fails — this was the old
  system's repeat-the-same-chapter bug), human-likeness (AI-tell
  gate, rhythm variance, fingerprint distance vs the author's
  measured stylometry), boredom/tension in unending modes.
- Reconcile: when the author releases real chapters over Devon's
  continuations, `/novel releases <slug>` shows divergence and
  `/novel reconcile <slug> keep_both|adopt_official|merge` archives
  timelines and refolds the canon bible from official chapters only.
- The house studies human writing itself: stylometric profile per
  author (sentence music, dialogue tagging, vocabulary, punctuation,
  openings/cliffhangers, pacing curve), `/novel style <slug>`.

## Seeding the archive (registration only)

`/novel add` ingests the whole story — right for a 200-chapter
novel, far too heavy just to register a 2,759-chapter ongoing one.
`/novel seed <link> [latest <n>] [head <n>] [title <words>]` records
the novel in the archive **without fetching anything**: source URL,
chapter URL pattern (freewebnovel's is deterministic), official
latest, and the head of any unofficial continuation branch written
outside the engine. Re-seeding is idempotent and never wipes reading
or ingestion state. **A seed is registration only, not a shortcut
to writing.** There is no fast mode: a continuation written from
recent chapters + a sketch would not be complete and would not make
sense. The real work is the full digest — see below. `/novel status
<slug>` reports a seed honestly: ingested 0, official latest as
known, continuation head, divergence from the first chapter past
the official end. Full ingest stays available whenever wanted:
`/novel add <same link>` follows the seeded record and ingests to
the official end. Brain tool: `novel_seed_follow`; CLI:
`nm book novel-seed <link> --latest <n> --head <n>`. Seeded so far:
Cultivation Online (freewebnovel, official latest 2759, unofficial
continuation head 2763, divergent branch) and Blood Warlock:
Succubus Partner in the Apocalypse (freewebnovel, latest 1356 —
marked completed because the author died, but the story itself is
unfinished, so it is seeded for continuation too).

## The full digest (background batches, gated writing)

Before Devon writes a continuation, she must read the whole story:
every chapter ingested and folded into the story bible (characters,
threads, arc, continuity). `/novel digest <slug> [chapters]` runs
one background batch (default 24 chapters): ingest the next
un-ingested chapters — resumable, cached chapters never re-fetched
— and digest them into the bible, persisting coverage. Repeat until
complete. `/novel status <slug>` reports digest coverage honestly
(`digested X of 2759`, percent, `continuation_ready`); writing stays
gated until coverage is complete (`_ensure_canon` refuses a partial
library). Brain tool: `novel_digest`; CLI:
`nm book novel-digest --slug <slug> [--chapters <n>]`.

PandaNovel: `pandanovel.co` added to the adapter's domains after
the user sent its browse page — DNS resolves, but the origin
answered HTTP 522 from this VM (2026-12-12), so the adapter stays
honestly `verified=False` and search refuses with an actionable
message until a real fetch succeeds.

## House commands

`/novel house` · `/novel personas [role]` · `/novel persona <name>` ·
`/novel persona create <role> <name> [genre]` · `/novel ask <persona>
<task>` · `/novel convene <task>` · `/novel panel <slug> <chapter>` ·
`/novel queue [add <persona> <task>|run]` · `/novel debate <topic>`

Brain tools mirror all of it (`novel_*`, `literary_*`); CLI:
`nm book novel-status|novel-search|novel-directions|novel-arc|
novel-outline|novel-complete|novel-reconcile|novel-universe|
novel-analyze|novel-original|novel-mode|novel-style|novel-feedback`.

## Honest limits

Heuristic-floor prose (no model answering) is serviceable, not
author-grade — quality lives in the model path, which is why
`/model house` provisioning and a real sample chapter on the owner's
box are the proof. Archive reachability varies by network; sources
report honestly and fail per-source, never silently.
