# Browser Fleet Department

Parallel headless browsing on accounts the owner registers, operated
the way a human with many browser windows would: real pages, perceived
through the DOM/accessibility tree, acted on by role + accessible name,
verified after every action. **No vision required** — vision is an
optional fallback seam for canvas-only surfaces, never a dependency.

Package: `nomorals/browser_fleet/` (standalone, stdlib only, no imports
from the rest of Devon). Tests: `tests/test_wave56_browser_fleet.py` (department),
`tests/test_wave57_fleet_command.py` (command wiring).
Self-proof: `python -m nomorals.browser_fleet`.

## No moral gates (wave 57)

Devon is truly free. There is **no intent screening** (no refusal for
fake engagement, impersonation, spam, vote manipulation, credential
stuffing, circumvention, scraping, or any other owner-directed
purpose), **no attestation / site-terms acknowledgement gate**, and
**no account-kind whitelist** — registering an account through the
owner-only command/API is the owner act, and `kind` is a free-form
owner label. See `docs/NO_MORAL_GATES_AUDIT.md`.

Guards that remain protect the owner, never cage Devon:

- Per-domain rate limiting is fleet-wide: N parallel accounts never hit
  one site faster than the configured spacing (reliability / account
  protection; owner-tunable, `rate_limit_s=0` disables).
- Credentials travel only as secret references (`secret://…`,
  `vault:…`). Plaintext is rejected at registration, in proxy config,
  and in password fields; resolved values are redacted from logs,
  results, reprs, and persisted state. Session files are `0600`.
- Tenant isolation and the instant owner stop switch (below).

## Architecture

| Module | Responsibility |
|---|---|
| `policy.py` | Account registration, secret-ref rules, rate limiter, redaction (no moral gates) |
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
fleet.add_account("owner-main", kind="own",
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

## Command wiring (wave 57)

One natural owner-only command on every surface
(`nomorals/social/chat/fleet_command.py`, registered in
`control.py` as personal scope — absent from `PUBLIC_COMMANDS`,
private-routed reply from groups — and pinned in `parity.py`
`FLEET_KINDS` + required cells; tests
`tests/test_wave57_fleet_command.py`):

- `/fleet <url> [intent] [accounts a,b|all] [lane owner|background]`
  — hand Devon a link; it fans out in parallel to the tenant's
  independent registered accounts (owner lane default),
  per-account verified results with true labels.
- `/fleet health|status` · `/fleet stop [all|<account>]` ·
  `/fleet resume` · `/fleet jobs` — owner sovereignty verbs.
- `/fleet accounts` · `/fleet add <id> [kind] [region xx]
  [label=secret://…]` · `/fleet remove <id>` — registration is the
  owner act (no attestation/terms gate; legacy `attest`/`terms`
  tokens accepted and ignored), secret refs only (plaintext refused
  in chat), registry persisted per tenant at
  `<NM_HOME>/browser_fleet/<tenant-hash>/accounts.json` (0600),
  sessions under the same tenant root. One tenant's accounts,
  stop and jobs never touch another's.
- `/fleet demo` — labelled FakeDriver self-proof. Fake is a
  demo/test seam only; an injected fake labels every reply
  "not live browsing", a wired real driver labels itself
  live-unverified until proven.

**Honest setup card:** with no real driver configured (the
default) or no accounts registered, a run answers the setup card
naming exactly what is missing — never a fake live run.

**Integrator steps still owed:**

1. **Runtime dispatch branch** (one literal branch in
   `_handle_control_inner`, beside `webnav`; registry-coverage
   extractor reads the literal):

   ```python
   if kind == "fleet":
       from ...social.chat.fleet_command import (
           FleetContext, handle_fleet_command)
       _chat = getattr(message, "chat", None)
       _ck = str(getattr(_chat, "kind", "") or "").lower()
       _res = handle_fleet_command(
           kind, command.tail or arg,
           FleetContext(
               platform=(chat_key or "").partition(":")[0].lower()
                        or "whatsapp",
               chat_id=str(getattr(_chat, "id", "") or chat_key or ""),
               chat_kind=("group" if "group" in _ck else
                          "channel" if "channel" in _ck else "dm"),
               sender_id=str(getattr(message, "sender_id", "") or ""),
               is_owner=bool(is_owner)))
       if _res is not None:
           return _res.reply
   ```

2. **Real driver + secret resolver at boot**:
   `configure_fleet_runtime(driver=PlaywrightCDPDriver(
   page_factory=...), secret_resolver=<vault resolver>)` where the
   factory builds a Playwright/CDP context from `SessionContext`
   (fingerprint `launch_overrides()`, proxy + resolved credential
   ref, restored cookies/storage) — or adapt Devon's existing
   browser daemon to the `BrowserDriver` contract. **Live browsing
   is unverified** until proven on the owner's host with a real
   account — do not claim it before then.
3. **Vision fallback**: optionally pass `vision_provider` through
   `BrowserFleet` for canvas-only surfaces; absence is a labelled
   error, not a failure of the primary DOM/AX leg.

## Owed live proof

- Real headless browser launch with fingerprint overrides + sticky
  proxy, login to an owner account, session restore across restarts.
- Accessibility-tree snapshot from a real page (Playwright/CDP shape
  assumed from docs; adapter mapping is test-proven against a fake
  page object only).
- Parallel multi-account run on the owner's host at the chosen profile
  sizing, with rate limits observed against a real site.
