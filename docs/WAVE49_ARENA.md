# Wave 49 — Arena Empire Wiring (builder B)

The 19 wave-48 Empire commands (`arena_empire*`, from
`empire_integrator_bundle()`) are now wired into every shared
registry, following the wave-30 department / wave-33 Lagos Life
patterns. No `bridge/**`, census or README edits (integrator's);
no push (builder slice). Fake legs only; the Paystack leg is
fake/sandbox and labelled `fake` in every reply/payload.

## What shipped

- `nomorals/arena/departments.py` — `SEPTORCH_INTENTS/KINDS/
  VERBS/MENU_KINDS` (19, separate tuple; department 58 and life
  13 stay pinned as their own surfaces),
  `empire_catalog_entries()`, `all_catalog_entries()` now
  151, empire home menu (wave-48 `w48_*` action ids, WA list
  cap 10), quest explore feeding, and
  `DepartmentHub._empire`: one persisted `EmpireWorld` per
  arena store (`_departments/empire.json`, receipt menu
  renders stripped), tenant/member/role/op_id dispatch for all
  19 primaries with subverbs (land buy, auction open/bid/settle,
  checkout confirm, bunker stash/retrieve, safe upgrade/deposit,
  council appoint, decree propose/vote, bail/pardon/jail, quest
  claim). Every reply opens the empire menu — WA buttons/list
  + TG inline keyboard (64-byte callback budget) + numbered
  fallback in the reply body, tenant+member-bound hub session —
  and checkout/pass replies open dynamic menus (pay-fake/cancel
  with the checkout ref in the action args; tier picks).
  Usage/refusals answer in words with the menu; never silent.
- `nomorals/arena/binding.py` — `SEPTORCH_KINDS/MENU_KINDS`
  literals, `ALL_ARENA_KINDS`/`ARENA_MENU_KINDS` include them,
  `/arena empire*` verb namespace (bare `/work`, `/land`,
  `/pass` never stolen), hub dispatch route, `empire:` native
  payload prefix. Numbered/label/`arena:w48_*` taps dispatch
  the same leaf, exactly once per message id.
- `nomorals/social/chat/control.py` — `ARENA_SEPTORCH_COMMANDS`,
  arity + `COMMAND_DETAILS` + `LIST_GROUPS`/`LIST_ONELINERS`
  catalog entries, `PUBLIC_COMMANDS` (public-first: strangers
  in groups run them; council/admin/checkout-owner law enforces
  in-room), `NON_STACKABLE_COMMANDS`, menu kinds, and
  `callback_may_run` now resolves `arena:<action>` payloads to
  their leaf command's scope (unknown ids fail closed) so a
  stranger's TG tap is not killed at the adapter gate.
- `nomorals/social/chat/parity.py` — `ARENA_SEPTORCH_KINDS`
  folded into `ARENA_ALL_KINDS`; matrix covers all 19 on all
  13 surfaces, `missing = 0`, every non-works cell remedied
  (numbered fallback named; live button tap not probed).
- `nomorals/social/chat/wa_routes.py` —
  `ARENA_WA_SEPTORCH_COMMANDS`, menu render
  `buttons_or_list+numbered` for all 19, `arena_wa_empire_cells()`.
- `nomorals/agents/partner/runtime.py` — the 19 kinds in the
  literal arena dispatch set (registry-coverage extractor) and
  `empire:` in the menu-hook department prefixes.
- `nomorals/arena/__init__.py` — Empire exports.
- Neighbour pins moved with the wiring: wave-30/wave-33 arena
  totals 114/132 → 151 (wave-30's 114 was already stale at
  HEAD; root-fixed to the same truth).
- `tests/test_wave49_arena_wiring.py` — 15 tests, fake legs.
- This doc.

## Authority (tenant/member, public scope)

- Public scope for all 19 (`command_scope == "public"`,
  `caller_may_run(kind, is_owner=False)`, room replies) —
  strangers in groups included, not Stephanie-only; the system
  owner is a member in someone else's group (binding role law).
- Council appointment: group owner/admin in-room only (DM
  sender owns their tenant); refusal answers in words.
- Jail/pardon/decree propose+vote: council law inside the
  world; outsiders refused in words.
- Fake checkout confirm: only the checkout's own member
  (world `pass_confirm` does not check this — the hub does);
  replays idempotent (`duplicate_confirm`).
- Exactly-once: hub receipt + world receipt on the scoped
  message-id op_id; redelivered commands/menu picks stand
  down with empty reply (already answered). No message id =
  distinct operation under a fresh id, never false-deduped.
- Tenant isolation inside the world; global land pool is the
  one shared surface, by wave-48 design.

## Counts (before → after)

| surface | before | after |
|---|---|---|
| arena catalog (`all_catalog_entries`) | 132 | 151 |
| control arena (`ARENA_ALL_COMMANDS`) | 132 | 151 |
| control total (`CONTROL_COMMANDS`) | 943 | 962 |
| public (`PUBLIC_COMMANDS`) | 495 | 514 |
| binding `ALL_ARENA_KINDS` | 132 | 151 |
| WA arena (`ARENA_WA_ALL_COMMANDS`) | 132 | 151 |
| WA cells (all arena × 4 routes) | 528 | 604 |
| parity matrix | 943×13 = 12,259 | 962×13 = 12,506 |
| parity missing | 0 | 0 |

Empire parity cells: 19×13 = 247 (works 76, degraded 133,
platform-limited 38, missing 0); WA empire cells 19×4 = 76.

## Verification (isolated)

`env -i`, sandbox venv (pytest 9.2.0 + pillow), workspace
TMPDIR, `PYTHONDONTWRITEBYTECODE=1`:

- wave49 wiring + wave48 arena + wave30 + wave33 + wave47
  arena + public menu: **93 passed**.
- wave26/27/28 arena + group player + ship: **114 passed**.
- `test_command_surface_matrix.py` full file on the shared
  tree: 3 confirm/personal-ephemeral failures (forget-confirm
  prompt), callback-scope subset green; not in this slice's
  paths — named, not claimed. Concurrent builders' bridge/
  whatsapp changes were in the tree during verification.

## Owed (named, not claimed)

- Live proof with Stephanie: WA/TG taps on empire menus,
  numbered picks in a real group, fake-checkout tap flow.
  Buttons are code-rendered; parity marks them degraded.
- Real Paystack only behind explicit owner setup; the fake
  leg stays labelled until then.
- Census/README counts are the integrator's at merge.
- Full-suite green remains owed at suite scale.
