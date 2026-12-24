# Wave 46 — Boot wiring: wise self-heal + device takeover

Wave 45 built `nomorals/core/wise_selfheal.py` and
`nomorals/device_takeover/play_browse.py` as complete
departments, but nothing constructed them: no boot, no tick,
no chat surface. This wave wires both into the partner
runtime. Fake legs only; no real device or traffic touched.
Live proof with Stephanie is owed.

## What landed

- **`nomorals/agents/wise_selfheal_boot.py`** (new) — the boot
  department:
  - `WiseBootWiring` (one per tenant): constructs the
    `WiseSelfHealer`, loads learned state from
    `NM_HOME/wise-boot/<tenant>/wise-state.json`, registers
    the runtime's own components (`component:partner-runtime`,
    `wise-boot`, `wise-selfheal`, `device-takeover`) and two
    verified root-fix heal actions (`rebind_device_legs`,
    `rescan_system_map`) into the causal graph, scans the
    package incrementally on a daemon thread (AST-only,
    fingerprint cache at `system-map-cache.json`; hourly
    rescan), and runs a labelled tick thread
    (`NM_WISE_BOOT_TICK_S`, default 60s).
  - **Tick/probes**: open probe registry (`register_probe`);
    defaults cover device lane, healer graph, tick thread.
    Each tick feeds probe readings into the graph as signals,
    runs `anticipate()`, and pre-empts only with safe
    registered root-fix actions (verified, rollback
    discipline from wave 45). Every outcome is journalled
    (bounded, in `status()["journal_tail"]`) and logged;
    anticipations notify the owner via gateway owner chats.
    A failing probe/tick is recorded by name and the thread
    lives on — never silent, never fatal to chat.
  - **Device lane**: `DeepTakeover` bound at boot with the
    wave-45 fake legs (fake server device, fake headed
    browser driver, fake page leg, collector game).
    `leg_mode: fake` is stated in every status and chat
    reply. `NM_DEVICE_LEGS=real` is **refused by name**
    (device lane unbound, doctor red) until real legs are
    bound — no silent fallback either way.
  - **Natural-language claim** (`claim_intent`, pure and
    tested): the owner says "take control" (or
    `/takecontrol`, "take over this pc"); once armed,
    sentences route here ("play collector in the browser
    until score 50, carefully", "browse example.com then
    click sign in", "stop", "what's here?"). Before
    permission, only take-control and device-named
    play/browse ("…in the browser", "on this device") are
    claimed — the latter answered with the one permission
    ask. Bare "stop"/"play"/"browse" unarmed fall through to
    their existing surfaces untouched (no hijack of chat
    games/browser). A non-owner "take control" in DM gets a
    named refusal; in a group it is not claimed at all.
    Devon never self-grants.
  - **Owner stop**: "stop" while armed preempts the device
    lane (checkpoint kept, "take control" resumes);
    runtime shutdown owner-stops the lane, halts the tick,
    persists learned state. Grants never silently carry
    over a leg rebind.
  - `WiseBootRegistry`: tenant-isolated wirings (own
    healer/gate/device/journal each).
  - `WiseBootRuntimeMixin`: duck-typed PartnerRuntime hooks.
  - Standalone: `python -m nomorals.agents.wise_selfheal_boot`
    (fake legs, synthetic scan root).
- **`nomorals/agents/partner/runtime.py`** (+29 lines, the
  only boot-file edit): import + mixin base, and three
  failure-isolated one-liners — `_start_wise_boot()` at the
  end of `start()`, `_stop_wise_boot()` at the top of
  `stop()`, `_wise_boot_turn(message)` in `_process_inner`
  after secret intake (after stale-replay/channel/group
  posture, so those laws keep precedence).
- **`tests/test_wave46_boot.py`** — 31 tests: boot
  registration/scan/state persistence, owner off-switch,
  real-legs refusal, tick/probe failure naming,
  anticipation notify, the full claim matrix, take-control →
  play/browse → stop → resume flow, stranger refusal,
  rebind heal, tenant isolation, mixin lifecycle against a
  duck-typed host, and a source check that the runtime
  wiring stays minimal.

## Owner switches

| Env | Effect |
| --- | --- |
| `NM_WISE_BOOT=0` | whole wiring off (named in journal) |
| `NM_DEVICE_TAKEOVER=0` | device lane off, self-heal stays |
| `NM_WISE_BOOT_TICK_S` | tick interval (default 60) |
| `NM_WISE_BOOT_SCAN=0` | skip boot scan |
| `NM_DEVICE_LEGS` | `fake` (default); anything else refused by name |
| `NM_WISE_BOOT_OWNER` / `NM_WISE_BOOT_PROFILE` | owner id / env profile |

## Honest gaps (owed, not claimed)

- **Real legs unbound**: real headed browser (Playwright/CDP
  under synthesised display), real page perception-action,
  real host input. Live proof with Stephanie on a real host
  (take control → headed profile → browser + native game →
  stop) is the gate.
- **Per-group-admin device tenants**: the registry is
  tenant-isolated and ready, but chat currently binds only
  the owner tenant; group owners/admins as device
  principals per group are not yet bound to surfaces.
- **Cross-surface claim**: NL device sentences do not yet
  ride the durable command-claims ledger, so the same
  "take control" delivered by bot + userbot surfaces could
  execute twice (idempotent grant, but two replies). Slash
  commands keep their existing claim law.
- **Probe breadth**: only the three boot probes are
  registered; departments registering their own probes /
  heal actions is the next widening (registry is open).
- Pre-existing: `tests/test_boot_resume.py` has 3 failures
  on base `baafb432` (mission-runner status semantics),
  verified unrelated to this wave by stashing the runtime
  edit and re-running.
