# Learned webnav recipes — proof replays (slice D)

Every technique below was **researched from a live source, implemented as a real
browser recipe, and proven by a real run** through the learner's own verifier
(`verify_webnav_skill`): the recipe replays through the real decider + loop +
read-back verifier (`tree_changed_verify`), either live in a real Chromium or
scripted against the recorded page surfaces from
`docs/BROWSER_FALLBACK_RECIPES.md`. A technique with no passing verification is
NOT learned — the learner records it rejected (see `learn-run-report.json`:
27 learned, 8 rejected).

Two verification modes, and the evidence always names which one:

- **LIVE** — the real site, in a real Chromium. The recipe completes its plan
  with every step verified, or it is not learned.
- **SCRIPTED** — the recorded accessibility trees the browser-nav round observed
  live, replayed by `ScriptedDriver` through the identical decider, loop, and
  verifier. The recipe machinery is proven end to end; only the live-site leg is
  still owed. A scripted pass is a real run, not a doc claim — but the record
  says `scripted` so nobody mistakes it for a live proof.

Reproduce every proof with:

```
NM_WEBNAV_PROXY='{"server": "http://127.0.0.1:18080"}' \
NM_WEBNAV_CHROMIUM_PATH="$HOME/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome" \
NM_WEBNAV_IGNORE_HTTPS_ERRORS=1 \
python3 examples/learned-webnav/run_learn_pass.py
```

and the live-only legs with:

```
# same env
python3 examples/learned-webnav/run_live_proofs.py
```

The env vars are this cell's route to the web (the egress proxy closes Chromium's
unauthenticated CONNECT without a 407, so a local relay adds proxy auth
preemptively; the managed Chromium download is blocked here, so the cached build
is named explicitly). On a box with a normal egress, run both scripts with no env
at all. `proofs.json` is the machine-readable live evidence.

## The learn run

`run_learn_pass.py` fed the transcribed research corpus (`research-sources.json`)
through the real `UniversalLearner` pipeline (mechanical extraction, the webnav
implement hook, `verify_webnav_skill`) into a standalone registry
(`learn-registry.db`, gitignored like slices B/C — the JSON report is the
committed evidence). Learned recipes are also published into the same db's
durable recipe store (`browser_recipes`), so `/browser recipe list|replay` and
the next drive can use them. Per-area results:

- Threads DM send: researched=3 extracted=6 learned=6 rejected=0
- Jiji publish: researched=2 extracted=3 learned=3 rejected=0
- Konga publish: researched=2 extracted=3 learned=2 rejected=1
- Selector resilience: researched=2 extracted=6 learned=6 rejected=0
- Session reuse: researched=2 extracted=4 learned=4 rejected=0
- Threads home: researched=2 extracted=4 learned=4 rejected=0
- Threads inbox redirect: researched=1 extracted=2 learned=2 rejected=0
- Konga home: researched=2 extracted=5 learned=0 rejected=5
- Jiji challenge: researched=2 extracted=2 learned=0 rejected=2

## Proof artifacts

| # | Technique | Source | Proof | Measured check result |
|---|-----------|--------|-------|----------------------|
| 01 | Threads DM send (web inbox → conversation → compose → Send → sent text visible) | https://www.lilachbullock.com/how-to-dm-on-threads/ , https://metricool.com/threads-dms/ , https://instaoutreach.com/blog/how-to-dm-on-threads/ | SCRIPTED replay (2 recorded pages) | PASS — plan complete, 4 steps all verified; the sent text appears on the page afterwards, exactly as the doc's step 6 requires. Login-gated: runs behind a session marker (`threads-session.marker.json`, empty JSON — existence is the gate); the live leg needs the owner's real session. |
| 02 | Threads DM read (straight to `/inbox`, never the Messages nav logged-out) | docs/BROWSER_FALLBACK_RECIPES.md §1.5 | SCRIPTED replay | PASS — plan complete, all steps verified. Same session gate as 01. |
| 03 | Jiji publish (Sell → post-ad form → Title/Price/Description → Publish → ad live) | https://joetech360.ng/blog/how-to-sell-on-jiji-nigeria , https://www.mightydemolexpublishers.com/2026/06/05/how-to-sell-on-jiji-nigeria/ | SCRIPTED replay | PASS — plan complete, all steps verified. Login-gated, same session gate. Photos honestly out of scope (the driver has no upload verb). |
| 04 | Konga publish (Sell on Konga → Products → Add Product → form → Save → submitted for review) | https://entrepreneurs.ng/how-to-sell-on-konga/ , https://oyejobiadeola.com/how-to-sell-on-konga/ | SCRIPTED replay | PASS — plan complete, all steps verified. Login-gated, same session gate. |
| 05 | Selector resilience (role + name first, CSS/XPath last; fallback names tried in order) | https://playwright.dev/dotnet/docs/locators , https://app.thetestingacademy.com/blog/playwright-locators-best-practices | SCRIPTED replay | PASS — the compose box is named `Write something`, so the primary `Message` and the doc's other compose names all miss; the run passes ONLY because the alternatives are tried. The control (same recipe, alternatives stripped) fails. |
| 06 | Session reuse (sign in once, save storage state, later contexts start signed in) | https://playwright.dev/dotnet/docs/auth , https://www.web-automations.com/playwright-setup-core-architecture/auth-and-session-state/reusing-login-state-with-storagestate/ | SCRIPTED replay + gate | PASS — the recipe refuses without a session marker and proceeds with one; the gate and the replay are exercised together. |
| 07 | Threads home, logged-out (title `Threads`, nav readable) | docs/BROWSER_FALLBACK_RECIPES.md §1.1, re-proven live 2026-12-15 | **LIVE** replay | PASS — plan complete, 1 step verified; final URL `https://www.threads.com/`. The `arkose` detection on this page is the doc's proven false positive (§1.4 trap 2), tolerated by exactly that name and no other. |
| 08 | Threads inbox redirect (`/inbox` → `/login?next=...`) | docs/BROWSER_FALLBACK_RECIPES.md §1.2, re-proven live 2026-12-15 | **LIVE** probe | PASS — probe stop as expected: `blocked: arkose (no wall handler)`; final URL `https://www.threads.com/login/?next=https%3A%2F%2Fwww.threads.com%2Finbox%2F`. |
| 09 | Konga home → Seller HQ; Seller HQ root; seller-center 404; Jiji Cloudflare challenge | docs/BROWSER_FALLBACK_RECIPES.md §2.1, §3.1–3.3 | **REJECTED, honestly — cell-blocked** | The egress proxy returns 403 for CONNECT to `konga.com` / `shq.konga.com` / `jiji.ng`, so Chromium cannot reach them from this cell at all (`ERR_TUNNEL_CONNECTION_FAILED`). The recipes are NOT claimed learned here; they flip to learned on the user's box with no code change — the same pattern as slice C's Audius. `proofs.json` records all four as `cell_blocked`. |

## What "learned" means here, honestly

- A **live** pass means the recipe ran against the real site, in a real Chromium,
  through the production decider + loop + read-back verifier, and every step
  verified. That is the strongest claim in this slice (02 recipes: 07, 08).
- A **scripted** pass means the recipe ran against the recorded page surfaces
  through the identical machinery. The steps, the matching, the read-back, and
  the failure modes are all real; the live site is the one leg still owed
  (6 recipes: 01–06, all login-gated or mechanism skills).
- A **cell-blocked** rejection means this cell's network refused the site
  (egress 403), not that the recipe is wrong. The evidence names the marker.
- An **unmapped** rejection means the extractor produced a technique the hook
  cannot map to a recipe (`Cloudflare challenge detection` — a generic
  gate-detection skill with no site-parameterized probe recipe yet; `Add a
  product manually` — a section whose text never names its site). The registry
  never claims them. Both are real gaps: a site-parameterized probe recipe is
  the next step for the first, and section-to-article site inheritance for the
  second.
- The implement hook is keyword rules over the technique's own words, and
  substring matching lies: `threads` contains `read`, `variations` contains
  `aria`. The hook matches the short disambiguators as whole words
  (`test_learn_webnav.py` pins both traps). A bare heading with no body
  (`Seller HQ` with an empty section) extracts with no description and cannot
  be mapped — the corpus was restructured so headings carry their bodies.

## Session markers

`threads-session.marker.json`, `jiji-session.marker.json`,
`konga-session.marker.json` are empty JSON objects (`{}`). They are fixtures,
not credentials: the session gate reads existence only, never content, and a
recipe never embeds session material. On the owner's box these are replaced by
the real storage-state files (`$NM_HOME/browser-fallback/<site>-session.json`
or `NM_BROWSER_<SITE>_STATE`); the same skills then re-verify live with no
code change.
