# Books standalone

Census queue #12. Base `origin/main 4f0beb8`. Books was PARTIAL: closest
to DONE in its group, but organic generation was hard-clamped
(60 chapters / 200k words) against the unlimited novel engine, ingest
silently truncated, help advertised chat verbs that fell through to
"write a book titled fiction …", and several seams were built but
never invoked.

## Caps: configurable, unlimited by default

`nomorals/books/limits.py` is the one place. Every limit is an
`NM_BOOKS_*` env key, read at call time, **0 / unset / `unlimited` /
`-1` = unlimited** (the novel engine's spelling reconciled). A set cap
that truncates or concludes a book names itself in the result/log —
never silent. All keys are registered `direct:` in
`nomorals/core/config.py` `_ENV_MAP`, including the previously
unregistered `NM_NOVEL_*` keys, so the config doctor accounts for them.

Headlines: `NM_BOOKS_ORGANIC_CHAPTERS`, `NM_BOOKS_ORGANIC_WORDS`
(explicit owner chapter counts honoured whole; model-inferred counts
accepted, clamped only by a set cap), `NM_BOOKS_INGEST_MAX_CHARS`,
`NM_BOOKS_NOTES_CHARS`, `NM_BOOKS_GEN_MAX_TOKENS` (chapter token
ceiling was `min(12000, …)` regardless of requested words),
`NM_BOOKS_PDF_MAX_PAGES` (was a silent 100-page cut),
`NM_BOOKS_CHAPTER_PREVIEW_CHARS` (was 12,000), reader profile caps
only under `NM_BOOKS_READER_PROFILE_CAPS=on`, bible/panel/persist/
publish caps likewise. One protective finite default remains:
`NM_BOOKS_PASSAGE_BYTES=15000000` (Mongo seam document cap; the
native SQLite lane is uncapped).

`/book caps`, `/novel caps`, `nm book caps`, and the `books_status`
brain tool render the effective caps with backend truth.

## Ingest, library, reading

- Formats: txt/md/markdown/text, pdf, epub, docx, html/htm, **odt,
  rtf** (documents engine already parsed them; the library allowlist
  never widened), web URL, RSS/Atom feed. EPUB extraction walks
  div/blockquote/li/pre/verse, not only `<p>`; a malformed spine file
  is skipped with a warning instead of killing the ingest. Re-ingest
  cleans stale chapter files. Truncation under a set cap is reported
  (`truncated`, `original_chars`).
- **Library → novel bridge**: `Library.to_novel(slug)` / brain tool
  `library_to_novel` / `nm books to-novel <slug>` turns an ingested
  book into a continuable novel (full chapter text through
  `NovelEngine.import_text`, mode applicable). Previously ingest was
  a dead end for the novel system.
- **Per-user progress**: library `reading_progress` is keyed
  slug+user (idempotent migration; existing rows become the owner's),
  reader stories carry additive `progress_by_user`. Group readers no
  longer share one position when a user is passed.
- **Read-aloud wired**: `Library.read_aloud`, `StoryReader.read_aloud`,
  brain tool `book_read_aloud`, `nm books read-aloud`. No 3,000-char
  cut; long text chunks through the voice longform engine; honest
  `{ok: False, reason}` when no TTS backend is installed.
- Dead revived: `download_cover` (wired into follow/download),
  `_norm_oclc` (identifier merge), `grown_book_adapters` (delegated
  by `adapter_for_url`), `declassify` surface, `story_download`
  `keep_text` (texts no longer fetched then discarded unnamed).
- Search: per-source 50 ceiling gone, Gutendex pagination walk,
  novel search fetch truly unlimited by default (fake 100000 removed).

## Surfaces

- Chat: `/book search-stories|follow|following|bible|next|prev|
  fiction|fiction-write|fiction-status|serial|caps|status` implemented
  thin over existing engines — help no longer advertises verbs that
  start writing a book. Explicit chapter counts honoured (3–24 clamp
  gone). `books`/`novel` are public commands; book/books/library
  output-style families exist.
- Brain tools: `books_status`, `library_declassify`, `book_read_aloud`,
  `library_to_novel`, `library_cache_sync`, `story_export`,
  `book_review`, `serial_list`, `serial_status`; `library_read` limit
  param (0 = unlimited).
- CLI: `nm book caps|house …`, `nm books declassify|read-aloud|to-novel`.

## Honest gaps

- Live Telegram/WhatsApp tap-through and real-model continuation
  quality need the owner's Windows box; `to_novel` is fake-engine
  tested here (real engine digests a bible).
- mobi/azw3 ingest still absent (no parser in the documents engine).
- Union-catalog holdings still link out only — no lawful
  download→ingest action was invented.
- Prompt-excerpt slices (model context budgets) remain internal
  budgets; they never truncate persisted work.
- Descriptor sources (ScribbleHub/AO3/…) remain unverified/opt-in,
  honestly flagged; verified pool is FreeWebNovel, NovelFull,
  RoyalRoad, Gutenberg.

## Try it

```
/book caps
/book fiction a lighthouse keeper who trades memories
/novel caps
nm book caps
nm books ingest <file.epub>
nm books to-novel <slug>
nm books read-aloud <slug>
```

Ask Devon for `books_status`, or to ingest a book and continue it.
