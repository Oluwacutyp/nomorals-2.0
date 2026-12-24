# Browser Fleet Department

Parallel headless browsing for the owner's **own** accounts (including
disposable test accounts the owner created), operated the way a human
with many browser windows would: real pages, perceived through the
DOM/accessibility tree, acted on by role + accessible name, verified
after every action. **No vision required** — vision is an optional
fallback seam for canvas-only surfaces, never a dependency.

Package: `nomorals/browser_fleet/` (standalone, stdlib only, no imports
from the rest of Devon). Tests: `tests/test_wave56_browser_fleet.py`.
Self-proof: `python -m nomorals.browser_fleet`.

## Legitimate-use safeguards (enforced in code, `policy.py`)

- Every account needs an owner attestation: kind `own` or
  `disposable_test`, `owner_attested`, and site-terms acknowledgement.
  Anything else is refused before a browser starts.
- Intents asking for fake engagement, engagement/vote/rating
  manipulation, deceptive impersonation, spam, credential stuffing,
  circumvention, or bulk personal-data harvesting are refused with a
  labelled `PolicyError` before any step runs.
- Per-domain rate limiting is fleet-wide: N parallel accounts never hit
  one site faster than the configured spacing.
- Credentials travel only as secret references (`secret://…`,
  `vault:…`). Plaintext is rejected at registration, in proxy config,
  and in password fields; resolved values are redacted from logs,
  results, reprs, and persisted state. Session files are `0600`.

These protect the owner and their accounts from misuse/hijack; they do
not restrict legitimate owner use.

## Architecture

| Module | Responsibility |
|---|---|
| `policy.py` | Attestation, intent screening, secret-ref rules, rate limiter, redaction |
| `fingerprint.py` | Deterministic, coherent per-account device profile (UA, viewport, locale/languages/timezone from one region, hardware, WebGL, seeded canvas/WebGL/audio noise). Same account = same device every run; region pinnable. |
| `proxy_pool.py` | Sticky-per-account proxy assignment, observed-health tracking, cooldown + rotation on failure, least-loaded placement. Empty pool = direct connection, labelled. |
| `perception.py` | DOM parser + CDP/Playwright accessibility-tree ingestion → one `PageSnapshot` model (roles, names, states, outline). `VisionFallback` seam, unavailable unless wired. |
| `drivers.py` | `BrowserDriver` contract; `FakeDriver` (complete in-memory web, proven); `PlaywrightCDPDriver` adapter over an injected page factory (**unverified live**). |
| `accounts.py` | Registry, isolated cookie/storage jars, per-account `0600` session persistence/restore. |
| `planner.py` | NL intent grammar → steps; perceive/act/verify loop; selector-leg recovery in learned order; re-perception on failure; true-label failures; verify-text gates. |
| `scheduler.py` | Per-account FIFO lanes, parallel across accounts, owner lane preempts queued background, instant `stop_account`/`stop_all`, profile-aware sizing. |
| `metrics.py` | Job/step/recovery counts, failures by true label, per-account outcomes; `StrategyLearner` demotes selector legs that observably fail per host+role. |
| `fleet.py` | `BrowserFleet` facade + `run_self_proof()`. |

## Profile-aware sizing

Capability is identical on every profile; only numbers adapt:
`tiny` 1 parallel browser → `server` 16, with step budgets and job
timeouts scaling likewise. `profile="auto"` sizes from CPU/memory.
A small host runs the same fleet more serially, never a lesser fleet.

## Owner sovereignty

`stop_all()` is an instant kill-switch: queued jobs are cancelled,
running jobs are signalled to halt between steps, new submissions are
refused until `resume()`. `stop_account(id)` does the same for one
account. Owner-lane jobs never wait behind queued background work.

## Usage sketch

```python
fleet = BrowserFleet(driver=..., profile="auto",
                     secret_resolver=vault.resolve, rate_limit_s=1.0)
fleet.add_account("owner-main", kind="own", owner_attested=True,
                  site_terms_acknowledged=True,
                  credential_refs={"password": "secret://fleet/main-pw"},
                  region="en-NG")
future = fleet.run_intent("owner-main",
    'go to https://example.com/login; fill "Email" with me@example.com; '
    'fill "Password" with secret://fleet/main-pw; click "Sign in"; '
    'check that "Welcome" appears')
result = future.result()          # PlanResult, ok only if verified
fleet.health()                    # scheduler/proxy/metrics/learning
```

Structured `Step` lists are accepted anywhere NL intent is, for
repeatable flows; an LLM planner can emit the same steps above the
grammar seam.

## Wiring seams for the integrator (not yet wired)

1. **Real driver**: construct `PlaywrightCDPDriver(page_factory=...)`
   where the factory builds a Playwright/CDP context from
   `SessionContext` (fingerprint `launch_overrides()`, proxy server +
   resolved credential ref, restored cookies/storage). Alternatively
   adapt Devon's existing browser daemon to the `BrowserDriver`
   contract. **Live browsing is unverified** until proven on the
   owner's host with a real account — do not claim it before then.
2. **Secret resolver**: pass the vault/secret-store resolver callable;
   the fleet never stores resolved values.
3. **Commands/department registry**: expose `run_intent`, `stop_all`,
   `health` through the usual command surface; map owner-interactive
   commands to `lane="owner"`.
4. **State dir**: pass a per-tenant directory for session persistence;
   keep tenant isolation (one fleet/registry per tenant).
5. **Vision fallback**: optionally pass `vision_provider` for
   canvas-only surfaces; absence is a labelled error, not a failure of
   the primary DOM/AX leg.

## Owed live proof

- Real headless browser launch with fingerprint overrides + sticky
  proxy, login to an owner account, session restore across restarts.
- Accessibility-tree snapshot from a real page (Playwright/CDP shape
  assumed from docs; adapter mapping is test-proven against a fake
  page object only).
- Parallel multi-account run on the owner's host at the chosen profile
  sizing, with rate limits observed against a real site.
