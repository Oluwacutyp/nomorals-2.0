# Health + life + family + household + identity + people + preferences — standalone (census queue #15)

Base `origin/main 4f0beb8`, branch `feat/health-life-people`. All wiring below is APPLIED on this branch (registry, config map, CLI parser/dispatch, chat catalog/dispatch, identity expiry boot job, health chat new verbs). Fragment docs merged here.


---

# Health standalone (census #15, health cluster)

## Census before

- `nomorals/health/` — 13 files, 9,767 LOC, PARTIAL.
- Chat: `/health` (log/timeline/summary/ask/readiness/week/patterns/
  route/costs/prep/visited/meal/exercise), `/train`, `/form`,
  `/challenge` — dispatch in `agents/partner/runtime_memory.py` +
  `runtime.py` (owner-gated), engines in the health package.
- Drift job: daily (`health/drift.py:ensure_health_drift_job`, wired in
  `runtime.py`), morning-briefing providers (coach/patterns/drift).
- NO CLI (`nm health` absent), NO brain tool (no `health` tool module).
- `health/expose.py` (340 LOC) was **not** fully dead: chat costs/meal
  already routed through it (`runtime_memory.py:633,652`); the rest
  (gate/burnout/proof/family/prices/`health_commands`) was test-only,
  and `health_commands()` advertised a CLI that did not exist.
- Hard caps, none configurable: drift `MAX_PINGS_PER_DAY=1`,
  form `_MAX_FRAMES=3`, challenges `_MAX_FREEZES=3` + `SQUAD_MAX=8`,
  failures `_MAX_FAILURES=200`, nutrition follow-ups `[:2]`,
  timeline default limits, chat summary clamped to 365 days (runtime).
- Form vision: `form.analyze_form` already defaulted to the real Seer
  (`vision.seer.get_seer().see`), so chat `/form` was wired; only
  `expose.analyze_lifting_form` refused without an injected callable.

## What landed (this branch, health-owned files only)

- `health/limits.py` — every cap is an `NM_HEALTH_*` knob read at call
  time; `0` = unlimited. Protective finite defaults (documented,
  removable with `0`): pings/day 1, form frames 3, meal questions 2,
  squad 3-8, failure ledger 200. Unlimited by default: streak freezes.
  Plus `NM_HEALTH_FORM_VISION=auto|injected|off`, `NM_HEALTH_DB`.
  Wired into drift, form, challenges, failures, nutrition, timeline
  (`limit<=0` = all, `summary(days<=0)` = all time).
- `health/service.py` — `health_action(action, …)` + `control_health(tail)`
  + `health_buttons(action)`: status/caps/log/timeline/summary/search/
  ask/readiness/week/patterns/route/costs/prep/visited/exercise/meal/
  form/gait/gate/burnout/proof/family/failures/help, all delegating to
  the existing engines. Designed framed messages, each command
  individually copyable (`<code>/health status</code>`), buttons that
  correspond to the displayed surface.
- `health/expose.py` — `analyze_lifting_form(vision_mode=…)`: `auto`
  uses the real Seer seam with honest unavailable; `injected` keeps the
  legacy contract (default when knob unset); `off` never runs vision.
  `health_commands()` now lists the real `nm health` actions.
- `tools/health_standalone.py` — brain tool `health` (one action enum,
  Capability.DB_WRITE) over the same service layer.
- `cmdline/commands/health.py` — `_cmd_health` + `add_health_parser(sub)`
  (`nm health … [--days N] [--limit N] [--json]`, exit 1 on not-ok).
- `tests/test_health_standalone.py` — limits, service, vision modes,
  brain-tool registration+call, CLI handler+parser.

## Integration wiring still needed (shared files, not edited here)

1. Brain tool — `nomorals/tools/registry.py`, in the
   `register_builtins` module tuple add:
   ```python
   "health_standalone",  # health organ: timeline/readiness/form/caps
   ```
2. Config map — `nomorals/core/config.py` `_ENV_MAP` direct entries:
   ```python
   "NM_HEALTH_MAX_PINGS_PER_DAY": "direct:nomorals/health/limits.py",
   "NM_HEALTH_FORM_MAX_FRAMES": "direct:nomorals/health/limits.py",
   "NM_HEALTH_MAX_FREEZES": "direct:nomorals/health/limits.py",
   "NM_HEALTH_FAILURE_LEDGER_MAX": "direct:nomorals/health/limits.py",
   "NM_HEALTH_SQUAD_MAX": "direct:nomorals/health/limits.py",
   "NM_HEALTH_SQUAD_MIN": "direct:nomorals/health/limits.py",
   "NM_HEALTH_MEAL_MAX_QUESTIONS": "direct:nomorals/health/limits.py",
   "NM_HEALTH_FORM_VISION": "direct:nomorals/health/limits.py",
   "NM_HEALTH_DB": "direct:nomorals/health/limits.py",
   ```
   (The AST direct-reader scan in config.py may already accept these;
   explicit entries make them first-class in `nm config`.)
3. CLI — `nomorals/cmdline/parser.py`: add `"health": [],` to
   `CLI_ALIASES` and, beside the other `add_parser` blocks:
   ```python
   from .commands.health import add_health_parser
   add_health_parser(sub, CLI_ALIASES["health"])
   ```
   `nomorals/cmdline/dispatch.py`: import + table entry:
   ```python
   from .commands.health import _cmd_health
   "health": _CommandSpec(_cmd_health),
   ```
4. Chat — `agents/partner/runtime_memory.py::_control_health`: delegate
   to the service layer (adds `status`/`caps`/`search`/`form`/`gait`/
   `gate`/`burnout`/`proof`/`family`/`failures` verbs + designed help;
   drops the 365-day summary clamp):
   ```python
   from ...health.service import control_health
   return control_health(tail, chat_key=chat_key)
   ```
   Buttons: `health_action(...)["buttons"]` / `health_buttons(verb)`
   give `{label, command}` specs for the send path to render.
5. Help catalog — add `/health status`, `/health caps` (and the verb
   list from `health.service.render_help`) wherever `/health` is listed.

## Honest gaps

- Until wiring 1–4 lands, `nm health`, the brain tool, and chat
  `status`/`caps` are implemented + tested but not reachable from the
  running bot/console.
- Readiness/week/ask need synced biometrics (health-cli); without them
  the surfaces say so instead of inventing numbers.
- Form/gait `auto` vision needs a usable vision provider (Groq vision
  or local GGUF via Seer); unavailable → `available=False` + reason.
- Family mode remains a documented blueprint (per-member timelines not
  built); the privacy refusal is real and tested upstream.
- Meal follow-up answers/complete flow stays chat-stateful
  (`nutrition.arm_meal_flow`); CLI/brain meal is one-shot photo logging.

---

# Household + family — census #15 fragment

Base `origin/main 4f0beb8`, branch `feat/health-life-people`.
Conflict rule honoured: only `nomorals/household/**`, new tool/CLI
files, tests, and this doc were touched. Shared-file wiring below is
**not yet applied** — snippets are exact and mechanical.

## Census (before)

### Household — NOT-YET, entirely unreachable (verified)
- Sole module `nomorals/household/household.py` (366 LOC): shared
  commitments/calendar/assets in SQLite (`household_shared.db`),
  role-gated visibility delegated to family, append-only owner-only
  audit, optional storage-seam `port=`.
- Zero production importers (grep over `nomorals/`): only
  `storage/sidecars.py` names it in a porting manifest; tests import it.
- `runtime_reach._control_family` docstring: household shared layer
  "is NOT exposed here; it stays import-only".
- `household/library.json`: `library: true`, wiring follow-up,
  `owner_decision_needed`.
- Gap inside the store too: commitments could be added/listed but
  never completed (no status transition existed).

### Family — PARTIAL (isolation intentional)
- `nomorals/family/` (members/registry/roles/policy/safety/store/
  locales): private multi-person household, per-person state under
  `~/.devon/family/` (chat: `<home>/family/`), roles
  owner>adult>teen>child, closed allowlist dispatcher
  `FamilyRegistry` (10 tools), kid-safe filtering, audit.
- Reachable: chat `/family …` via `runtime_reach._control_family`
  (owner-gated, absent from `PUBLIC_COMMANDS`, speaks as first
  active roster owner) + control table/help/catalog entries.
- No CLI. No main-brain tool — **by isolation design**, kept that way.
- Tests substantive (`test_family_wiring`, `test_family_pass48`,
  `test_more_gaps456`).

## Built (this fragment)

| Piece | File |
|---|---|
| Commitment lifecycle `set_commitment_status`/`complete_shared_commitment` (owner/creator/household-owner only, prefix ids, audit, port+SQLite) | `nomorals/household/household.py` |
| `HouseholdService` (status/list/add/complete/audit/members/visible, actor-explicit, honest empty status), designed `/household` chat handler, `buttons_for_household`, framed/copyable helpers | `nomorals/household/service.py` |
| Brain tool `household` (owner-context only; non-owner `actor` refused; family allowlist untouched) | `nomorals/tools/household_standalone.py` |
| `nm household` handler (`--root/--json`, text = designed chat render) | `nomorals/cmdline/commands/household.py` |
| `nm family` handler (full `/family` verb parity over `family_registry`) | `nomorals/cmdline/commands/family.py` |
| `library.json` → `library: false`, decision recorded | `nomorals/household/library.json` |
| E2E probe + denials + parity + caps | `tests/test_household_standalone.py` |

Design choices: chat has no per-member identity, so `/household`
mirrors `/family` — owner-gated surface speaking as the roster
owner, role visibility enforced inside every operation, plus
`as <person_id> <verb>` owner viewpoint preview. Service API takes
an explicit actor, so a future member-authenticated surface needs
no redesign. Caps: none by default; `NM_HOUSEHOLD_MAX_LIST`,
`NM_HOUSEHOLD_MAX_AUDIT`, `NM_FAMILY_MAX_LIST`, `NM_FAMILY_MAX_AUDIT`
positive int bounds rendering, `0`/unset = unlimited, truncation
always reported. Roots: `--root` > `NM_HOUSEHOLD_ROOT`/`NM_FAMILY_ROOT`
> context `<home>/family` > family default.

## Wiring snippets (shared files — apply at merge)

### 1. Chat command table — `nomorals/social/chat/control.py`
After the `"family": (0, None),` entry (~line 520):
```python
    "household": (0, None),  # /household status|commitments|calendar|assets|add commitment|calendar|asset …|done|reopen|cancel <id>|audit [n]|members|visible <person_id>|as <person_id> <verb> (owner-only, shared household layer)
```
Do **not** add to `PUBLIC_COMMANDS` (owner-only, like family).
Help list (~line 1291, after `/family …` line) and catalog dict
(~line 5414, after `"family": {…}`) and `LIST_ONELINERS` (~6390):
```python
        "  /household status | commitments | calendar | assets | add commitment <what> [| owner | due] | add calendar <title> | <when> | add asset <name> | done|reopen|cancel <id> | audit [n] | members | visible <person_id>",
```
```python
    "household": {"what": "Household — the shared layer over family state: shared commitments, calendar and assets visible to every active member, owner-only audit. Owner-only.",
                "usage": "/household status | commitments | calendar | assets | add commitment <what> [| owner_person | due YYYY-MM-DD] | add calendar <title> | <YYYY-MM-DD[ HH:MM]> [| person_id] | add asset <name> [| owner_person] | done|reopen|cancel <id> | audit [n] | members | visible <person_id> | as <person_id> <verb>",
                "example": "/household add commitment Pay the rent | ada | 2030-01-02",
                "related": "/family · /commitments · /assets"},
```
```python
    "household": "household — shared commitments/calendar/assets: /household status | commitments | calendar | assets | add … | done <id> | audit (owner-only)",
```

### 2. Runtime dispatch — `nomorals/agents/partner/runtime.py`
After the `kind == "family"` branch (~line 14732):
```python
        if kind == "household":
            return self._control_household(command.tail or arg, chat_key=chat_key)
```

### 3. Runtime handler — `nomorals/agents/partner/runtime_reach.py`
Add next to `_control_family`; also update its docstring sentence
"is NOT exposed here; it stays import-only" → "is exposed as
/household (see _control_household)":
```python
    def _control_household(self, tail: str, *, chat_key: str = "") -> str:
        """Household shared layer: /household status|commitments|….

        Owner-only like /family (absent from PUBLIC_COMMANDS); speaks
        as the roster owner, role visibility enforced in the service.
        """
        from ...household.service import HouseholdService, handle_household_command

        svc = HouseholdService(registry=self._family_registry())
        try:
            return handle_household_command(tail or "", svc)
        finally:
            svc.close()
```
Buttons (optional, where the gateway attaches keyboards):
`buttons_for_household(view, rows)` from
`nomorals.household.service` returns `(label, callback)` rows in
`tgbot_buttons` convention (callback = command minus slash).

### 4. Brain tool registry — `nomorals/tools/registry.py`
Add `"household_standalone",` to the tool-module list (~line 3395,
next to `"show",`). Tool name registered: `household`
(capability `FS_WRITE`). No collision existed.

### 5. CLI parser — `nomorals/cmdline/parser.py`
`CLI_ALIASES` entries (near `"show": [],`):
```python
    "household": ["hh"],
    "family": ["fam"],
```
Parser blocks (anywhere after `sub = parser.add_subparsers(...)`):
```python
    household_p = sub.add_parser(
        "household", aliases=CLI_ALIASES["household"],
        help="shared household: commitments/calendar/assets/audit")
    household_p.add_argument("household_args", nargs="*", default=[],
                             help="verb and arguments (status|commitments|calendar|assets|add …|done <id>|audit|members)")
    household_p.add_argument("--root", default="", help="family root override")
    household_p.add_argument("--json", action="store_true", help="Output as JSON")

    family_p = sub.add_parser(
        "family", aliases=CLI_ALIASES["family"],
        help="private household members/items (CLI parity for /family)")
    family_p.add_argument("family_args", nargs="*", default=[],
                          help="verb and arguments (list|add|revoke|role|item|items|show|share|delete|audit|check|policy)")
    family_p.add_argument("--root", default="", help="family root override")
    family_p.add_argument("--json", action="store_true", help="Output as JSON")
```
Note: `--json/--root` after the verb land in `*_args` (nargs="*"
greedy) — put flags before the verb, or accept and strip in handler.

### 6. CLI dispatch — `nomorals/cmdline/dispatch.py`
Imports (near `from .commands.show import _cmd_show`):
```python
from .commands.household import _cmd_household
from .commands.family import _cmd_family
```
Command table (near `"show": _CommandSpec(_cmd_show),`):
```python
    "household": _CommandSpec(_cmd_household),
    "family": _CommandSpec(_cmd_family),
```

## Tests
```
PYTHONPATH=. python -m pytest tests/test_household_standalone.py tests/test_household.py -q   # 16 passed
PYTHONPATH=. python -m pytest tests/test_family_wiring.py tests/test_family_pass48.py -q      # 34 passed
```
(/tmp was full from sibling workers; ran with `--basetemp` under
`~/workspace/suite-runs/tmp-household`.)

## Gaps / honest status
- Shared-file wiring above not applied (conflict rule) — until then
  `/household`, `nm household/family`, and the brain tool are
  reachable only by direct import (proven by tests), not from chat/
  CLI/brain dispatch. That is the one remaining mechanical step.
- No member-authenticated chat identity exists system-wide; member
  self-service waits on that (service API is ready for it).
- Family brain tool: deliberately still absent (isolation).
- Live boot/tap-through on the user's Windows box still to prove
  after wiring, per house rule.

---

# Identity + life + people — standalone fragment (census queue #15)

Branch `feat/health-life-people`, base `origin/main` 4f0beb8.
Conflict rule honoured: no shared file was edited. Everything below
in §3 is the exact wiring the integrator must apply to shared files
for the new surfaces to go live; until then the service/tool/CLI
code is complete and tested but unregistered.

## 1. Census (verified by tracing call paths, not name search)

### identity — PARTIAL → service/tool/CLI/job built
- Works: `nomorals/identity/documents.py` `IdentityTracker` —
  SQLite (or injected sidecar port), vault-reference-only
  (`validate_number_ref` rejects raw numbers), owner-only
  (`owner=True` required), `add/get/list/expiring_within/overdue/
  renewal_checklist`, renewal checklists as data.
- Works: chat `/iddocs list|add|expiring|overdue|renew`
  (`nomorals/identity/chat.py:control_iddocs`, dispatched in
  `agents/partner/runtime.py`, catalogued in
  `social/chat/control.py`), store
  `<home>/data/identity_documents.sqlite`.
- Was absent: CLI, brain tool, expiry-reminder job (nothing ever
  pinged before expiry), status surface. `library.json` was stale
  ("CLI/chat wiring is follow-up" — chat was already wired).
- Caps found: none in the organ. Chat `expiring` defaults to a
  90-day window (a default, kept configurable).

### life — PARTIAL → service/tool/CLI built
- Works: `nomorals/life/archive.py` `LifeArchive` — append-only
  SQLite (or sidecar port), owner-only, provenance kept, no
  publish/delete by design.
- Works: chat `/life list|add|show|search`
  (`agents/partner/runtime_reach.py:_control_life`), store
  `<home>/data/life.sqlite`.
- Was absent: CLI, brain tool, status surface.
- Caps found: `LifeArchive.timeline(limit=50)` is a caller default,
  not an organ cap; chat search rendered `rows[:10]` and list
  defaulted to 10. The service passes an unbounded limit unless a
  cap is configured/requested (proven with 60 events in tests).

### people — PARTIAL → service/tool/CLI built
- Works: `nomorals/people/store.py` `PersonStore` — SQLite identity
  spine (persons/notes/links/gifts/obligations, derived closeness,
  append-only notes, sidecar port), `nomorals/people/migrate.py`
  `migrate_from_relationships`.
- Works: chat `/people list|show|add|note|migrate`
  (`agents/partner/runtime_reach.py:_control_people` +
  `_sync_people_from_tracker`, the single importer, run at boot and
  via `/people migrate`), store `<home>/data/people.sqlite`.
- Was absent: CLI, brain tool, closeness/reconnect surface, status.
  `library.json` was stale ("callers migrate as follow-up" — chat +
  importer were already wired).
- Caps found: chat `list` clamps `max(1, min(limit, 50))`, `show`
  prints `notes[-10:]`, `needs_reconnect` bakes in closeness ≥ 0.4.
  All three are configurable in the service, unlimited by default
  (proven with 55 people / 15 notes in tests). Closeness formula
  saturation (min(1.0, …)) is the score's definition, not a cap on
  the owner — left untouched.

### runtime_reach controls (read, not edited)
`_control_people`, `_people_store`, `_sync_people_from_tracker`,
`_control_life`, `_life_archive`, `_resolve_life_event` — all live
chat surfaces over the same durable paths the new services use, so
chat/brain/CLI/job share one store per organ. No duplication: the
services delegate to `IdentityTracker` / `LifeArchive` /
`PersonStore`; chat was not rewritten (shared-file rule), and its
two display caps (people 50/10, life search 10) remain chat-only
until the integrator points chat at the services.

## 2. What was built

| File | What |
|---|---|
| `nomorals/identity/service.py` | `IdentityService` (list/add/expiring/overdue/renew/show/status), designed renderers + per-document buttons, expiry-reminder payload with repeat-window dedupe (state beside the DB), `ensure_identity_expiry_job`, `run_identity_expiry_tick_once` |
| `nomorals/life/service.py` | `LifeService` (list/add/show/search/status), designed renderers + buttons |
| `nomorals/people/service.py` | `PeopleService` (list/show/add/note/search/closeness/status), designed renderers + buttons |
| `nomorals/tools/identity_standalone.py` | brain tool `iddocs` + scheduler-internal `__identity_expiry_tick__` |
| `nomorals/tools/life_standalone.py` | brain tool `life` |
| `nomorals/tools/people_standalone.py` | brain tool `people` |
| `nomorals/cmdline/commands/iddocs.py` | `nm iddocs` handler `_cmd_iddocs` |
| `nomorals/cmdline/commands/life.py` | `nm life` handler `_cmd_life` |
| `nomorals/cmdline/commands/people.py` | `nm people` handler `_cmd_people` |
| `nomorals/{identity,life,people}/__init__.py` | service exports |
| `nomorals/{identity,life,people}/library.json` | de-staled (marker kept: `tests/test_package_data_smoke.py` + `test_reachability.py` require it) |
| `tests/test_identity_life_people_standalone.py` | 14 tests |

Designed output: framed blocks, one individually copyable command
per line (backticked), and a `buttons` list in every tool payload
where each button corresponds to a displayed item (per-document
renew, per-event show, per-person show) plus family actions.

### Configuration (all env, caps 0 = unlimited, unlimited default)
- `NM_IDENTITY_MAX_RESULTS=0`, `NM_IDENTITY_REMINDER_LEAD_DAYS=90`,
  `NM_IDENTITY_REMINDER_SPEC="daily 08:00"`,
  `NM_IDENTITY_REMINDER_ENABLED=1`,
  `NM_IDENTITY_REMINDER_REPEAT_DAYS=7` (0 = remind every tick;
  becoming overdue or a changed expiry always re-reminds).
- `NM_LIFE_MAX_RESULTS=0`, `NM_LIFE_DEFAULT_KIND=event`,
  `NM_LIFE_DEFAULT_SOURCE=chat`.
- `NM_PEOPLE_MAX_RESULTS=0`, `NM_PEOPLE_MAX_NOTES=0`,
  `NM_PEOPLE_RECONNECT_DAYS=30`,
  `NM_PEOPLE_RECONNECT_MIN_CLOSENESS=0.4`.

### Expiry-reminder job
`ensure_identity_expiry_job(scheduler)` mirrors
`health.drift.ensure_health_drift_job`: one routine tool job
(`identity expiry reminder` → `__identity_expiry_tick__`),
churn-free (same name+spec returns the existing job untouched,
stale spec replaced, disabled removes it, never raises). Both
scheduler shapes in the tree are supported: the agent scheduler
(`add/list_jobs/remove`, dict or object jobs — the boot shape) and
the unified scheduler (`add_job/list_jobs/remove_job`, spec
translated `daily 08:00` → cron `0 8 * * *`).
`run_identity_expiry_tick_once` publishes via `Notifier.publish(
"identity-expiry", …, output_kind="iddocs", output_meta={doc_ids,
buttons})` only when something is due and outside the repeat
window; with no notifier the payload carries message + buttons.

## 3. Wiring the integrator must apply (shared files, not edited here)

### 3a. Brain tools — `nomorals/tools/registry.py`
In `register_builtins`, add to the module-name tuple (e.g. after
`"radio",`):
```python
            "identity_standalone",  # iddocs brain tool + expiry tick
            "life_standalone",  # life archive brain tool
            "people_standalone",  # people spine brain tool
```
(No name collisions: no existing `iddocs`/`life`/`people` brain
tool. The tick tool `__identity_expiry_tick__` registers from
`identity_standalone.register`, so no `tools/autonomy.py` entry is
needed — do not add a second one.)

### 3b. Partner boot — `nomorals/agents/partner/runtime.py`
Beside the health-drift registrar (search
`ensure_health_drift_job(self._scheduler)`):
```python
                # Identity expiry reminder: one durable
                # "identity expiry reminder" job (daily 08:00,
                # NM_IDENTITY_REMINDER_SPEC) pinging the owner
                # about documents overdue / expiring within
                # NM_IDENTITY_REMINDER_LEAD_DAYS. Idempotent;
                # best-effort.
                try:
                    from ...identity.service import (
                        ensure_identity_expiry_job)

                    ensure_identity_expiry_job(self._scheduler)
                except Exception as exc:  # noqa: BLE001 - optional
                    _log.warning(
                        "identity expiry reminder job not "
                        "registered: %s", exc)
```

### 3c. CLI parser — `nomorals/cmdline/parser.py`
Add to `CLI_ALIASES`:
```python
    "iddocs": [],
    "life": [],
    "people": [],
```
Add subparsers (e.g. after the `decisions` parser):
```python
    iddocs_p = sub.add_parser("iddocs", aliases=CLI_ALIASES["iddocs"],
        help="identity documents: list, add, expiring, overdue, renew, show, status, remind (vault refs only)",
        description=("nm iddocs [list]\n"
                     "nm iddocs add <type> <expiry YYYY-MM-DD> <vault:reference> [country]\n"
                     "nm iddocs expiring [days] · nm iddocs overdue\n"
                     "nm iddocs renew <id> · nm iddocs show <id>\n"
                     "nm iddocs status · nm iddocs remind [days]\n"
                     "The same tracker as chat /iddocs"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    iddocs_p.add_argument("iddocs_action", nargs="?", default="list",
                          choices=["list", "add", "expiring", "overdue",
                                   "renew", "show", "status", "remind"],
                          help="Action to perform")
    iddocs_p.add_argument("iddocs_rest", nargs="*", default=[],
                          help="action arguments")
    iddocs_p.add_argument("--json", action="store_true",
                          help="Output as JSON")

    life_p = sub.add_parser("life", aliases=CLI_ALIASES["life"],
        help="life archive: list, add, show, search, status (append-only)",
        description=("nm life [list [kind] [n]]\n"
                     "nm life add <kind> | <text> [| source | provenance | YYYY-MM-DD]\n"
                     "nm life show <id> · nm life search <query> · nm life status\n"
                     "The same archive as chat /life"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    life_p.add_argument("life_action", nargs="?", default="list",
                        choices=["list", "add", "show", "search", "status"],
                        help="Action to perform")
    life_p.add_argument("life_rest", nargs="*", default=[],
                        help="action arguments")
    life_p.add_argument("--json", action="store_true",
                        help="Output as JSON")

    people_p = sub.add_parser("people", aliases=CLI_ALIASES["people"],
        help="people spine: list, show, add, note, search, closeness, status",
        description=("nm people [list [n]]\n"
                     "nm people show <name> · nm people add <name>\n"
                     "nm people note <name> <text> · nm people search <query>\n"
                     "nm people closeness [name] · nm people status\n"
                     "The same spine as chat /people"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    people_p.add_argument("people_action", nargs="?", default="list",
                          choices=["list", "show", "add", "note",
                                   "search", "closeness", "status"],
                          help="Action to perform")
    people_p.add_argument("people_rest", nargs="*", default=[],
                          help="action arguments")
    people_p.add_argument("--json", action="store_true",
                          help="Output as JSON")
```

### 3d. CLI dispatch — `nomorals/cmdline/dispatch.py`
Imports (with the other command imports):
```python
from .commands.iddocs import _cmd_iddocs
from .commands.life import _cmd_life
from .commands.people import _cmd_people
```
Entries in `_COMMANDS`:
```python
    "iddocs": _CommandSpec(_cmd_iddocs),
    "life": _CommandSpec(_cmd_life),
    "people": _CommandSpec(_cmd_people),
```

### 3e. CLI commands package — `nomorals/cmdline/commands/__init__.py`
```python
from .iddocs import _cmd_iddocs
from .life import _cmd_life
from .people import _cmd_people
```
plus `"_cmd_iddocs"`, `"_cmd_life"`, `"_cmd_people"` in `__all__`.

### 3f. Optional follow-ups (not required for the surfaces to work)
- Point chat `_control_people` / `_control_life` at the services to
  drop chat's display caps (50/10/10) and gain designed rendering.
- Config-map entries for the `NM_IDENTITY_*` / `NM_LIFE_*` /
  `NM_PEOPLE_*` env vars if the integrator wants them in
  `core/config.py`'s env map (services read `os.environ` directly,
  so they work without it).
- Migrate commitments/gifts/groups/family callers onto the people
  spine (pre-existing follow-up, unchanged by this round).

## 4. Tests
`tests/test_identity_life_people_standalone.py` — 14 passed:
identity add/list/expiring/overdue/renew/status, raw-number
rejection, tool round-trip, reminder payload + tick firing +
repeat-window suppression + overdue re-remind, repeat=0, job
registrar churn-free/configurable/disabled on the agent shape and
churn-free on the unified shape, env caps, life add/search/show/
list/status via tool handler, 60-event no-hidden-cap probe, people
add/note/show/closeness via tool handler, 55-people/15-notes
no-hidden-cap probe, reconnect thresholds, CLI handlers round-trip
on the durable home paths.

Still to prove on the owner's box after wiring: boot registers the
reminder job, a real document inside the lead window pings once,
`nm iddocs|life|people` and the brain tools answer live.

---

# Preferences + readers — census queue #15 fragment

Cross-domain learned taste (`nomorals/preferences/`), now with real
downstream readers: what the owner teaches Devon via `/prefs` visibly
moves music version choice and federated search ranking.

## Census (base `origin/main` 4f0beb8, before this round)

| Piece | State | Evidence |
|---|---|---|
| `preferences/store.py` PreferenceStore (SQLite/JSON/port), DOMAIN_DESCRIPTORS (media/music/food/travel/games/books/news) | works | weights+signals persist; descriptors are axes, no baked taste |
| `preferences/feedback.py` record_signal (+1.0 / −1.5), suggest, learn_from_representation | works | `tests/test_preferences.py` |
| `preferences/adapters.py` registry | partial/dead | passthroughs only; zero consumers outside the package |
| Chat `/prefs list\|show\|like\|dislike\|rank\|signals\|learn` (runtime_reach `_control_prefs`, owner-only) | works | sole importer of the package |
| Downstream readers (music/media/search reading learned taste) | **absent** | no consumer read weights; taste changed nothing |
| Brain tool / CLI | absent | — |
| Sync of `devon:preferences` | on an unmerged branch | compose, don't depend: this round only uses the store file |

Reader seams chosen: music **ambiguous** `_ranked` (bare-title version
choice — genre/era taste; identity matching in `music/match.py`
deliberately untouched, taste must never pick the wrong song) and
**federated search** merged ranking (source/type/language/era taste).
Media `taste_model.py` is a separate accept/reject model for song
specs; the media adapter here lets preference taste rank media picks
when a surface adopts the hook.

## What landed

- `preferences/config.py` — all knobs `NM_PREFS_*`, live-read, no caps
  (limits default unlimited).
- `preferences/domain_adapters.py` — real adapters translating
  consumer shapes → axes: `MusicAdapter` (Track/ambiguous row:
  genre/language/mood, era from year, energy/tempo banded),
  `MediaAdapter`, `SearchAdapter` (SearchResult: source/type/
  language, era from timestamp), `BooksAdapter` (length banded from
  pages). Superset of the passthrough; registered into the existing
  registry by `ensure_domain_adapters()` at service/reader init;
  custom adapters are respected unless `force=True`.
- `preferences/reader.py` — `rank_candidates(domain, candidates,
  key_fn=None, base_score_fn=None)`, `score_adjustment(domain, item)`
  (`None` = filter-drop), `preference_score`. Failure-isolated (any
  error → original order / 0.0), no side effects when no store exists
  yet, cached store keyed by path+mtime so new learning applies
  without restart.
- `preferences/service.py` — `PreferencesService`:
  status/list/show/like/dislike/record/rank/signals/learn/clear,
  designed framed text, individually copyable commands, buttons
  matching what is shown. One surface for chat/CLI/brain.
- `store.py`: new `search` descriptor (source/type/language/era) +
  `clear_domain()`. `feedback.py`: signal weights now live-config.
- `tools/preferences_standalone.py` — brain tool `preferences`
  (Capability.MEM_WRITE), actions mirror the service.
- `cmdline/commands/prefs.py` — `nm prefs …` handler (`run_prefs`
  token core + `_cmd_prefs`), same store as chat `/prefs`.
- Consumer hooks (tiny, lazy-import, failure-isolated):
  `music/ambiguous.py::_ranked`, `search/federated.py` tail before
  the limit cut.

## Config keys (`NM_PREFS_*`)

| Key | Default | Meaning |
|---|---|---|
| `NM_PREFS_STORE` | `$NM_HOME/data/preferences.sqlite` (`NM_HOME`→`~/.nomorals`) | shared store path |
| `NM_PREFS_READER_MODE` | `boost` | `boost` \| `filter` \| `off` |
| `NM_PREFS_READER_WEIGHT` | `0.15` | consumer-score units per learned weight point |
| `NM_PREFS_READER_MAX_ADJ` | `0` = unlimited | optional adjustment clamp |
| `NM_PREFS_FILTER_THRESHOLD` | `-1.5` | filter-mode learned-score floor (never empties a list) |
| `NM_PREFS_APPROVE_WEIGHT` | `1.0` | like delta |
| `NM_PREFS_DISAPPROVE_WEIGHT` | `1.5` | dislike magnitude (applied negative) |
| `NM_PREFS_SIGNALS_LIMIT` / `NM_PREFS_RANK_LIMIT` | `0` = unlimited | display limits |

Integrator: add these to the config map / env template if desired;
they are read directly from the environment, so they work unwired.

## Wiring snippets (shared files — integrator applies)

Brain tool, in `nomorals/tools/registry.py` beside the other deferred
`register(self)` blocks:

```python
try:
    from . import preferences_standalone as _prefs_tool
    _prefs_tool.register(self)
except Exception as exc:  # noqa: BLE001 — module-level opt-out
    _log.warning("preferences tool failed to register: %s: %s",
                 type(exc).__name__, exc)
    self._failed_modules.append({
        "module": "nomorals.tools.preferences_standalone",
        "error": f"{type(exc).__name__}: {exc}"})
```

CLI, in `nomorals/cmdline/parser.py` (subparsers) +
`nomorals/cmdline/dispatch.py` (+ commands `__init__` re-export):

```python
prefs = sub.add_parser("prefs", help="learned cross-domain taste "
                       "(same store as chat /prefs)")
prefs.add_argument("prefs_args", nargs=argparse.REMAINDER,
                   help="status|list|show|like|dislike|rank|signals|"
                        "learn|clear ...")
```

```python
from .commands.prefs import _cmd_prefs
# in the dispatch table:
"prefs": _CommandSpec(_cmd_prefs),
```

Chat `/prefs` already works unchanged; optionally re-point
`runtime_reach._control_prefs` at `PreferencesService` later for the
designed rendering + `clear` verb (not required — same store, same
weights; the service and chat read/write one file).

## Adopting the reader elsewhere (one call)

```python
from ..preferences.reader import rank_candidates
rows = rank_candidates("media", rows, base_score_fn=lambda r: r.score)
```

## Honest gaps

- `learn` reads the representation ledger with the historic bounded
  `recent(limit=1000)` unless the ledger opts into
  `recent_limit_zero_is_unlimited`; nothing teaches it until actions
  carry `metadata.domain` + owner feedback.
- `clear_domain` on the Mongo sidecar port backend is duck-typed
  (`delete` by composite id) and unproven until the port cutover.
- Food/travel/games/news keep passthrough adapters (no consumer shape
  to translate yet); media/books adapters exist but no media/books
  ranking surface calls the reader yet.
- Reader store path follows settings home (`NM_HOME`/`~/.nomorals`);
  `music/ambiguous.RecentPlays` uses `NM_HOME`/`~` — pre-existing
  inconsistency, untouched.
