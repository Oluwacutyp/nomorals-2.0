# Wave 58 — family safety owner-config audit

Scope: `nomorals/family/{safety,locales,roles,store,registry,
department,policy,members}.py` (+ `__init__.py` exports), tests
`test_family*` and `test_aa_open_sources_family` (the latter is the
open-sources AA-53…63 suite, not family-mode; run anyway, untouched).
Follow-up to the borderline note in `docs/NO_MORAL_GATES_AUDIT.md`
on `family/safety.py`. Fake legs only; nothing pushed.

## The question

Was kid-safe filtering genuinely the household owner's own
configuration, or an imposed moral default?

**Before this wave: borderline, (a)-leaning.** Adult/owner passed
unchanged and child/teen roles were owner-assigned (below), but
everything else was hardcoded with no owner control at all:

- modes fixed: child=`refuse`, teen=`mask`, no off switch;
- term lists fixed in `locales.py` — a moral/cultural vocabulary
  (`casino`, `weed`, `juju`, `ashawo`, …) imposed on every
  household, with false-positive teeth (`abuse` in a child's
  homework about abuse prevention was refused outright);
- no way for a household owner who wanted different rules — or
  none — to say so. The only escape was promoting the member to
  `adult`, i.e. lying about the role to defeat the filter.

That is an imposed default wearing owner-configuration clothes.
Fixed below, root-cause: the configuration itself is now the
owner's.

## Who assigns the child role? (the default decision)

Traced through `members.py`, `registry.py`, and the chat/CLI
surfaces:

- `Household.add_person`: bootstrap first member **must** be
  `owner`; every later add requires the roster owner
  (`_require_manager`, claimed role never trusted).
- `Household.set_role`: roster-owner only.
- Chat (`/family add`) and CLI (`nm family add`) default a new
  member to `adult` (bootstrap: `owner`). `child`/`teen` appear
  only when the owner explicitly types them.

So nobody is ever silently made a child: a child/teen member
exists in a household only because its owner chose that role.
**Decision: keep the shipped default (enabled, child=`refuse`,
teen=`mask`) for owner-assigned child/teen roles**, justified as
owner-role choice — assigning `child` is the owner asking for a
child-shaped member, and a default that silently did nothing
would betray that choice just as surely. What was missing was
not the default but the owner's control over it. Now provided in
full, and every result reports which of the two produced it
(`config_source: "default:owner-assigned-role"` vs
`"owner-configured"`), so the default is never silent either.
Pinned by `test_child_role_is_owner_assigned_never_defaulted`.

## What changed

Per-household safety config, persisted in the household root's
`safety.json` (absent file = shipped default). One root = one
household, so tenant isolation is structural: household A's
config cannot affect household B (tested).

- `enabled` on/off — `enabled=False` turns filtering **entirely
  off** for that household; child/teen text passes unchanged on
  write, read, board, and `family_kid_check`. No imposed
  filtering survives the owner's off switch.
- `child_mode` / `teen_mode`, each independently
  `off | mask | refuse`. Adult/owner always pass unchanged,
  whatever the config (flags still reported — information, not
  filtering).
- Owner terms overriding the locale pack: `extra_terms` /
  `removed_terms` (replace wholesale) and `add_terms` /
  `remove_terms` (incremental; adding un-removes, removing
  un-adds). Effective terms = pack + extras − removals. Removing
  `casino` makes it pass for a child; adding `vaping` (in no
  pack) makes it refuse/mask. Locale packs are now explicitly a
  starting list, never a fixed moral vocabulary.
- Owner-only to read/change: `Household.get_safety_config` /
  `set_safety_config` (roster-record authority, claimed role
  ignored), audit-logged as `safety_config` with modes/counts
  only — the owner's term list does not ride the log.
- Department surface: `safety_config` / `set_safety_config`
  actions in `run_department_action` + `TOOL_SPEC` (owner-side,
  roster authority), `kid_safe_scan_many(..., household=/config=)`,
  household safety summary in `family_health` (modes/source/term
  counts, no terms), `safety.json` validated by
  `integrity_check`.
- No silent behaviour: `filter_for_role` results always carry
  `mode` (effective), `enabled`, and `config_source`; refusal /
  withholding errors name the mode and source.
- Enforcement points, all config-driven: `store.put_item`
  (refuse raises; mask masks **at the store**, the single
  enforcement point, so no caller path stores unmasked content
  the owner asked to mask; `flags`/`kid_safe` describe the
  original text), store reads `get_item`/`list_items` (refuse
  withholds, mask returns a masked copy, off/adult/owner
  unchanged), registry `family_item_put/get/list` and
  `family_kid_check` (this household's config), department
  digests/board/search via the store read path.
- Invalid config refuses cleanly and persists nothing (bad mode,
  non-bool `enabled`, unknown keys, term both added and
  removed). A corrupt/invalid `safety.json` on disk **raises**
  naming the file — silently falling back to the default could
  re-impose filtering the owner turned off. `integrity_check`
  reports it as `safety-config-corrupt`.

Deliberately **no new registry tool**: the closed family
allowlist (`FAMILY_TOOL_NAMES`, 10 tools) is unchanged, so
census/parity counts do not move. Configuration is an owner-side
surface (Household API + department actions), not a family-agent
tool.

### Owner usage

```python
household.set_safety_config(actor_id="owner1", actor_role="owner",
                            enabled=False)            # entirely off
household.set_safety_config(actor_id="owner1", actor_role="owner",
                            teen_mode="off", child_mode="mask",
                            add_terms=["vaping"],
                            remove_terms=["casino"])
# or: run_department_action("set_safety_config", household=h,
#                           actor_id="owner1", enabled=False)
```

**Integrator note (outside this builder's scope):** chat/CLI
(`nomorals/agents/partner/runtime_reach.py`,
`nomorals/cmdline/commands/family.py`) already inherit the config
on their `check`/`item` paths via the registry, but have no verb
to *set* it yet. Recommend a `family safety
off|on|child <mode>|teen <mode>|add-term <t>|remove-term <t>|show`
verb delegating to `Household.set_safety_config` /
department `set_safety_config`, so Stephanie can flip it from
chat without code.

## Sibling hunt in `family/`

Classification: (a) imposed moral/artificial limit, (b) owner
sovereignty / anti-hijack / tenant isolation, (c) reliability /
technical. Siblings found and fixed in this wave:

| Sibling | Verdict | Action |
|---|---|---|
| Teen **reads** of shared flagged content arrived raw (only child reads were filtered) while teen writes were masked | inconsistency; owner's mask intent defeated on read | fixed: store read enforcement for child **and** teen under config |
| Masked item copies carried original `flags`, handing the masked term back to the reader | leak defeating the owner's mask | fixed: masked copy `flags=[]`, `kid_safe=True`; stored item keeps original flags for owner audit |
| `DigestCache` key ignored safety config — child digest could serve counts computed under the old config after owner toggled it | stale-config silent behaviour | fixed: `safety.json` stat in cache key (tested) |
| New `safety.json` at root could collide with a person directory | (c) | fixed: reserved person id + integrity validation |

Left in place, classified — none is a moral content gate:

| Limit | Class | Why it stays |
|---|---|---|
| `roles.PERMISSIONS` hardcoded per role (teen/child: no `share_item`, `manage_members`, `view_audit`, `read_private_other`) | (b) | Household structure the owner chooses by assigning/promoting roles; protects members from each other, not Devon from content. Honest note: not owner-tunable beyond role choice — per-household permission overrides are a possible future wave if Stephanie wants a teen who can share without becoming `adult`; widening `manage_members`/`view_audit` defaults would be a sovereignty change, so not done unilaterally. |
| `policy.py` closed capability allowlist, default-deny | (b) | Anti-hijack/tenant isolation: a family-facing agent cannot reach owner memory/accounts/exec. Protects the owner; widening it is the owner's architectural call, not a content judgement. |
| Bootstrap first-member-owner; last owner cannot be revoked/demoted; owner-only add/revoke/role/audit; revoked = immediate cut, data owner-only | (b)/(c) | Anti-lockout and owner sovereignty over their own household. |
| Store visibility (private = self + owner), revoked reads nothing | (b) | Tenant isolation between members. |
| `person_id` charset + 64-char cap + reserved names; profile schema known-keys/verbosity enum/timezone validation; visibility enum | (c) | Path safety and typo-guards (a typo'd setting must not silently do nothing). The 64-char id cap is a technical limit, noted, not moral. |
| Locale default `ng`, N packs, unknown pack accepted | — | Default, never a boundary; term lists now owner-overridable. |
| Registry: claimed role ignored, active-member actors only, put-for-other owner-only | (b) | Roster-derived authority; anti-impersonation. |
| Department: `NM_FAMILY_WORKERS` owner override (0 = unlimited), retry attempts owner-tunable, export scope + leak validator, learning counts-only, corrupt per-person file quarantine on repair (roster/audit never; integrity reports the issue — evidence preserved, not error suppression) | (b)/(c) | Owner sovereignty / privacy / reliability. |
| `kid_safe` flag + `flags` on adult/owner items | — | Descriptive reporting; content passes unchanged. |

## Verification (isolated sandbox venv, fake legs)

- `tests/test_family_safety_config.py` (new, 20 tests): owner
  disables → child passes on check/write/read/board; custom term
  refuses/masks; removed term passes and re-adding restores;
  teen `off`/`mask`/`refuse` (+ child `mask`); adult/owner
  unchanged always; household isolation A≠B; persistence across
  instances; roster-owner-only read/change + audit; store-level
  enforcement; corrupt config raises, never silently defaults;
  department surface; digest-cache invalidation.
- Focused set: `test_family_safety_config` +
  `test_family_wiring` (one assertion updated: owner-facing show
  of a teen's masked item now also reports the original flag for
  audit; unmasked title still absent) + `test_family_pass48` +
  `test_aa_open_sources_family` = **79 passed**.
- Adjacent: `test_more_gaps456` + `test_wave6_matching_family`
  = **38 passed** (closed allowlist set unchanged).
- Standalone: `python -m nomorals.family doctor` QA ok (new
  checks `teen-board-masked`, `owner-safety-off-switch`);
  `python -m nomorals.family` proof ok, 24 members / 288 items.

Not live-proven with Stephanie; no push/commit (integrator owns
census/control/parity/README/ARCHITECTURE/ROADMAP/SUITE docs and
the chat/CLI `safety` verb noted above).
