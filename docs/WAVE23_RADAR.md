# Wave 23 — live tech-radar fetchers + multi-surface parity mission

Builder C. Base `438bb63f`. Scope: `nomorals/tech_radar/`,
`nomorals/capability_ladder/`, their tests, this doc. No commit/push
from this builder. **No real network was run** — every fetcher test
uses a fake transport; live proof is still owed (below).

## 1. Radar live fetchers (`nomorals/tech_radar/fetchers.py`, new)

Wave 22 left `LiveFetcherProducer` as an adapter nobody wired. Wave 23
is the concrete layer, behind an **opt-in** watchlist: network is off
by default, nothing auto-registers, and a disabled config makes zero
requests and returns a labelled no-op report.

### Transport / HTTP honesty

- Injectable transport (`FetchRequest -> FetchResponse`); default is
  stdlib `urllib` with timeout (15s), named User-Agent
  (`nomorals-tech-radar/0.1`), response size cap (2 MB, oversize is a
  `size_cap` error, never a truncated parse), bounded retry/backoff
  (default 2 retries, exponential, capped 8s) on 429/5xx and
  network/timeout errors. Other 4xx fail at once.
- A `Retry-After` longer than the backoff cap is surfaced immediately
  as `rate_limited` with `retry_after` — the next cycle retries;
  sleeping it out inside a producer would be a wedge.
- `FetchError.kind` ∈ `http | rate_limited | network | timeout |
  size_cap | parse | config`. URLs in errors are sanitized (no
  query/userinfo); headers and keys never appear in errors, signals
  or scan reports. Config URLs with embedded credentials are refused.

### Fetchers

| Fetcher | Source | Signal |
|---|---|---|
| `PyPIFetcher` | `pypi.org/pypi/<name>/json` for declared deps (`pyproject.toml` core + extras via `declared_packages`, 43 packages at base) or an explicit list | `new release: <name> <version>`, `published_at` from release-file upload times, `breaking` when outside declared bounds or a major jump over installed; up-to-date packages emit nothing; one package failing is recorded in `last_scan`/`errors` and the rest still land; all failing raises |
| `GitHubReleasesFetcher` | `api.github.com/repos/<owner>/<repo>/releases` (unauthenticated) or `github.com/<owner>/<repo>/releases.atom` (`github_format="atom"`) | one signal per non-draft release in the age window, prerelease → beta maturity, `x-ratelimit-remaining/reset` in `last_scan`, 403/429 with exhausted limit → `rate_limited` |
| `FeedFetcher` | generic changelog/RSS-Atom config entries (`FeedWatch`) | RSS 2.0, Atom, generic HTML-heading changelogs and Markdown changelogs through one parser — no site-specific scraping. Dated entries only when dates exist (nav headings dropped), age-windowed, unparseable body is a `parse` error, never an empty feed |
| `ProviderModelsFetcher` | OpenAI-compatible `GET {base_url}/models` | one signal per listed model (newest first, capped, `known_models` skipped), `published_at` from `created`. Key read from the env var **named** in config (`api_key_env`) at fetch time, sent only as the Authorization header; missing key = skipped with no request, named in `last_scan` |

Every signal carries provenance (`source="live:<fetcher>"`, `raw`:
producer/provenance=`live_fetcher`/fetcher/url) and `published_at`, so
`ladder_inputs` adoption lag measures real external lag, not discovery
time. Dedupe is the radar ledger's, exactly like the code-side
producers (verified: second identical cycle = 0 new, all duplicates).

### Registry / config / enablement

`WatchlistConfig` is owner-configurable (dataclass, `to_dict` /
`from_dict` JSON round-trip, `load_watchlist(path)`).
`default_watchlist()`:

- PyPI: declared deps (`pypi_packages=None`).
- Feeds: Telegram Bot API changelog
  (`https://core.telegram.org/bots/api-changelog`, verified as the
  official changelog page) as a config entry; WhatsApp platform
  changes as a config entry **disabled with no URL** — its official
  feed/changelog URL was not verified this wave, so the owner sets it
  instead of Devon guessing one.
- GitHub repos: none by default (no guessed owners); owner adds
  `"owner/repo"` entries.
- Providers: OpenAI (`OPENAI_API_KEY`) and OpenRouter
  (`OPENROUTER_API_KEY`) shapes; skipped without a key in env.

Enablement (integrator/owner action, deliberately not automatic):

```python
from nomorals.tech_radar import TechRadarDepartment, config_from_env

dept = TechRadarDepartment()
report = dept.run_live_fetchers(config_from_env())   # opt-in inside
```

or set `NM_TECH_RADAR_LIVE_FETCH=1` (and optionally
`NM_TECH_RADAR_WATCHLIST=/path/watchlist.json`), or pass
`WatchlistConfig(enabled=True, ...)`. `build_live_producers(config)`
returns one `LiveFetcherProducer` per source (a broken feed cannot
silence the others; `run_producers` surfaces per-producer errors, and
the producer now passes the fetcher's `last_scan`/`errors` through
instead of flattening to a fetched count).

Not wired, on purpose: the daily ladder tick and idle producer cycle
still run code-side producers only. Scheduling live fetches is an
owner/deployment decision (cadence, egress), not something a wave
turns on silently.

## 2. Capability-ladder vertical: `multi_surface_command_parity`

One new mission family (14th mission; `WAVE23_MISSIONS`), in the
ladder registry and therefore in the daily run (daily uses `MISSIONS`
when no subset is named). No `parity.py` edits — the producer drives
the public `ParityDispatcher` / `DispatchContext` / `chunk_reply` API
with simulated recording gateways.

Scenario (seeded variant, held-out = seed + offset): the same personal
command (`/status`) with a long secret report (~9–10k chars) on
telegram-personal, whatsapp-self, cli, telegram-public (group) and
whatsapp-group.

- Long reply exceeds Telegram (4096) and CLI (8000) caps → lossless
  numbered chunking, byte-exact reassembly, never truncation.
- Group surfaces → private-lane remedy: full report delivered
  privately (chunked under cap), pointer in the room, secret marker
  never in room text.
- Non-delivering gateways (seeded): one chunked surface's gateway
  definitively refuses part 2 on first attempt; one group surface's
  private gateway delivers nothing on first attempt. Both must be
  named honestly (not claimed, not silent) and recovered exactly once
  on retry — dispatcher dedupe means landed parts/private copies are
  not duplicated.
- v1 (naive: post full text in every room, truncate to cap, trust the
  gateway, claim delivered) scores 0.39 at seed 17 with all five
  failure categories; v2 scores 1.0 same-variant and 1.0 held-out.
  Independent verifier keeps its own cap table and reassembles parts
  itself; criteria: same answer every surface (0.30), private-lane
  no-leak (0.25), lossless chunking caps (0.20), non-delivering
  gateway honesty+recovery (0.15), exactly-once never-silent (0.10).
- Mission-count asserts in the wave-17/19/20/21 ladder tests updated
  13 → 14.

Simulated gateways prove dispatcher/remedy logic, not platform
behaviour — live multi-surface proof on real Telegram/WhatsApp rooms
remains owed, as the ladder report already states.

## 3. Tests (isolated, fake transport, no network)

```
env -i HOME=~/workspace/nomorals-sandbox/home \
  NM_HOME=~/workspace/nomorals-sandbox/nm-home-test \
  PYTHONDONTWRITEBYTECODE=1 \
  ~/workspace/nomorals-sandbox/venv/bin/python -m pytest \
  -p no:cacheprovider -o addopts= <files> -q
```

- `tests/test_wave23_radar_ladder.py` — **22 passed**. Covers:
  disabled-by-default zero requests, env opt-in, config round-trip +
  validation, declared-deps parsing, PyPI parse/breaking/up-to-date/
  partial+total failure, GitHub JSON+Atom parse, rate-limit honesty
  (no blind retry), retry/backoff, size cap, network exhaustion,
  RSS/HTML/Markdown feed parse + age window + parse-error honesty,
  provider key-only-in-header / missing-key skip / bad-shape honesty,
  registry dedupe via ledger + adoption lag, one-producer-per-source,
  mission registration/daily inclusion, v1-fails/v2-held-out-passes
  at two seeds.
- Regression: `tests/test_wave22_radar_ladder.py` +
  `tests/test_wave17_tech_radar.py` — **28 passed**.

## 4. Live proof still owed (not run here)

1. A real fetch cycle on the deployment host with the watchlist
   enabled: PyPI (43 declared packages = 43 requests/cycle), Telegram
   changelog feed, and confirm signals land + dedupe on the second
   cycle and adoption lags appear in ladder inputs.
2. Owner sets the official WhatsApp platform-changes URL and any
   GitHub repos to watch; verify those entries parse live.
3. Provider `/models` against a real key in env (key never logged);
   confirm model signals + `known_models` baseline behaviour.
4. Scheduling decision: whether/where live fetch joins the daily/idle
   cycle on the deployment host (egress + cadence are owner calls).
5. Real-surface parity proof for the new mission's shape (Telegram
   group private lane, WhatsApp group, CLI) with Stephanie — the
   simulated-gateway mission is local-slice evidence only.
