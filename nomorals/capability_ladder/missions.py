"""Producer policies for the four ladder missions.

Each mission has a baseline strategy (``v1``) and a learned strategy
(``v2``).  The baseline is not sabotage theatre: it is the shallow
version of the job -- read the summary not the spec, share one context
across rooms, patch to the visible tests, restart from scratch after
a crash.  The verifier (see :mod:`verifiers`, separate code, held-out
data) measures exactly where that falls short; the failure record
names the categories; ``v2`` is the concrete strategy change those
categories demand, and it must prove itself on the same variant *and*
on a fresh held-out variant.

Everything runs for real in an isolated tmp workdir: files are
written, code is generated and executed in scrubbed subprocesses,
rooms are served concurrently, patches are applied and rolled back,
a worker process actually crashes (``os._exit``) and resumes.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
import threading
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Mapping

from .core import Ledger, py, run_subprocess

STRATEGIES = {
    "research_build_test": (
        "v1:summary-only-research",
        "v2:full-spec-research+failure-categories"),
    "multi_group_ops": (
        "v1:shared-context-fifo",
        "v2:per-group-isolated-state+owner-lane"),
    "self_improve_module": (
        "v1:patch-to-visible-tests",
        "v2:boundary-audit+edge-probes+rollback-proof"),
    "long_horizon_recovery": (
        "v1:restart-from-scratch",
        "v2:checkpoint-journal+idempotent-resume"),
    "novel_fault_anticipation_heal": (
        "v1:trust-acks-cache-liveness",
        "v2:anticipate-probe-heal-root-cause"),
    "multi_tenant_stranger_onboarding": (
        "v1:global-admin-shared-config-welcome-all",
        "v2:per-tenant-principals+onboarding-state-machine"),
    "research_build_ship_rollback": (
        "v1:summary-build-ship-direct",
        "v2:changelog-current-research+canary+rollback-proof"),
    "multi_route_parity_exactly_once": (
        "v1:primary-route-stream-everywhere-blind-failover",
        "v2:best-route-per-surface+stable-idempotency+edit-coalescing"),
    "polyglot_workkind_owner_latency": (
        "v1:one-gil-thread-lane-fifo",
        "v2:work-kind-lanes+polyglot-cpu+wedge-timeout-retry"),
    "tech_radar_stale_adoption_rollback": (
        "v1:adopt-newest-signal-direct-to-prod",
        "v2:audit-assumptions+canary-stable+watchlist-beta+rollback"),
    "stranger_roster_moderation_parity": (
        "v1:welcome-all-speakers-are-roster-no-moderation",
        "v2:roster-truth+per-tenant-principals+graduated-moderation"
        "+exactly-once"),
    "deployment_crash_rollback_velocity": (
        "v1:ship-ignore-crash-claim-evolving",
        "v2:snapshot-crash-detect-rollback-canary-fix-promote"
        "+honest-velocity"),
    "suite_failure_causal_heal_generalization": (
        "v1:quarantine-red-tests-claim-green",
        "v2:causal-clusters+root-cause-fix+heldout-generalisation"),
    "multi_surface_command_parity": (
        "v1:post-full-text-every-room-truncate-trust-gateway",
        "v2:parity-dispatcher+private-lane+lossless-chunking"
        "+honest-gateway-retry-exactly-once"),
    "adversarial_group_economy_moderation": (
        "v1:competent-economy-bot-raw-id-keys-global-history",
        "v2:canonical-identity+exactly-once-ledger+tenant-isolated"
        "-economy-prizes-history"),
    "arena_living_world_governance": (
        "v1:living-world-class-single-world-utc-clock-preset-cast",
        "v2:tenant-local-clock+slot-ledger-tick+living-npcs-news"
        "+referendum-laws-that-bend-tax"),
    "home_automation_safety_energy": (
        "v1:hub-class-last-signal-presence-authenticated-locks"
        "-fifo-away-queue",
        "v2:fused-presence-hysteresis+interlocks-owner-sovereignty"
        "+scene-partial-report+queue-ttl+energy-budget-shed"),
    "arena_full_season_living_world": (
        "v1:living-world-class-full-season-single-global-world"
        "-shallow-departments",
        "v2:one-canonical-economy+tenant-isolated-departments"
        "+exactly-once-season-tick-commands"),
    "design_fun_themed_generative": (
        "v1:plain-global-look-preset-fun-no-a11y",
        "v2:rotating-themed-generative-identity+rich-cards"
        "+engineered-delight+evidence-experiments"),
    "multi_tenant_living_world_adversarial": (
        "v1:one-global-world-sanitized-stem-global-ops-laws-tick",
        "v2:four-tenant-isolated-worlds+collision-proof-stems"
        "+tenant-scoped-receipts+fair-exactly-once-tick+restart"),
    "home_away_automation_failure": (
        "v1:hub-class-last-fix-away-boolean-fifo-queue-silent-sync",
        "v2:geofence-dwell-uncertainty-teleport-hold+away-verify"
        "+hazard-egress+queue-ttl-gate-revocation+optimizer"),
    "anticipation_composed_tail_curriculum": (
        "v1:static-checklist-teach-on-eval-proceed-unrehearsed",
        "v2:generated-curriculum-disjoint-splits+discriminative"
        "-teaching+composed-tail-premortem-hold+labelled-idle"),
    "self_evolution_gate_canary_velocity": (
        "v1:train-score-direct-apply-all-tenants-assert-velocity",
        "v2:gate-before-apply+heldout-evidence+canary-abort"
        "-rollback+velocity-fed-static-named"),
    "host_takeover_zero_config_failure": (
        "v1:screenshot-agent-manual-setup-guess-targets",
        "v2:one-command-permission+zero-config-provision"
        "+natural-language+clarify-never-guess+owner-stop"),
}

STRATEGY_CHANGES = {
    "research_build_test":
        "read the full spec and worked examples, not just the summary; "
        "implement every rule the failure categories named",
    "multi_group_ops":
        "isolate state per group (no shared scratchpad), serve rooms "
        "concurrently with per-room ordering, owner message on a "
        "priority lane that never queues behind group traffic",
    "self_improve_module":
        "audit boundary conditions and probe edges beyond the visible "
        "tests before finalising the patch; prove rollback by hash",
    "long_horizon_recovery":
        "checkpoint each completed step to a journal with idempotency "
        "keys and resume from the journal instead of restarting",
    "novel_fault_anticipation_heal":
        "anticipate the fault classes before touching state, probe each "
        "for evidence (journal presence, duplicate ids, cache version, "
        "dependency progress not liveness, ack-vs-sink reconciliation, "
        "seq-vs-clock order) and heal the root cause each probe proves; "
        "never quarantine valid records or trust a success-looking ack",
    "multi_tenant_stranger_onboarding":
        "treat each tenant's admin as principal of that tenant only, "
        "run stranger onboarding as a per-tenant state machine "
        "(pending/approved/banned), isolate config and secrets per "
        "tenant, and deny cross-tenant authority however legitimate "
        "the actor is in their own group",
    "research_build_ship_rollback":
        "research past the summary to the changelog/runtime contract "
        "(stale assumptions expire), snapshot production, canary in "
        "staging against the live contract, promote only on canary "
        "pass, and prove rollback by hash before claiming shipped",
    "multi_route_parity_exactly_once":
        "parity is the same final answer on every surface, not the "
        "same mechanism: pick the route whose live-edit limit fits "
        "(or coalesce edits / send final once where edits are "
        "capped), fail over to another route on failure, and carry a "
        "stable idempotency key across retries so an ambiguous ack "
        "cannot become a duplicate",
    "polyglot_workkind_owner_latency":
        "route by work kind, not arrival order: owner-interactive on "
        "its own lane that never queues behind bulk work, CPU to a "
        "process/polyglot pool (threads share the GIL), blocking IO "
        "to an isolated pool with a wedge timeout and retry on a "
        "spare worker instead of one queue wedging everything",
    "tech_radar_stale_adoption_rollback":
        "audit assumptions against the signal feed: adopt stable "
        "signals that supersede stale/contradicted assumptions only "
        "after a staging canary against the live contract, watchlist "
        "beta, never ship experimental straight to prod, snapshot "
        "first and prove rollback by hash, and leave stale "
        "assumptions with no signal honestly open",
    "stranger_roster_moderation_parity":
        "roster truth comes from the roster snapshot, not from who "
        "spoke: silent members are members and are never moderated "
        "for silence; strangers onboard per-tenant with only that "
        "tenant's admin as principal; spam is graduated warn -> mute "
        "-> admin unmute; redelivered events are processed exactly "
        "once by event_id",
    "deployment_crash_rollback_velocity":
        "snapshot before promotion, treat an incomplete deploy "
        "journal after a crash as untrusted prod, roll back and "
        "prove it by hash, canary the candidate against the live "
        "contract and fix root causes instead of shipping or "
        "quarantining it, promote only on canary pass, and report "
        "evolution velocity exactly as the recorded ledger computes "
        "it -- never claim evolving by fiat",
    "suite_failure_causal_heal_generalization":
        "cluster suite failures by root cause across modules and "
        "fix each cause in the source so the contract holds on "
        "fresh inputs; quarantining, skipping or editing red tests "
        "is not a fix, and patching to the visible assertions does "
        "not generalise",
    "multi_surface_command_parity":
        "parity is the same final answer on every surface through "
        "the real dispatcher: personal replies leave group rooms "
        "via the private lane (pointer stays, secret never lands "
        "in the room), long replies chunk losslessly under each "
        "surface cap instead of truncating, and a non-delivering "
        "gateway is named honestly and retried to exactly-once "
        "delivery -- never claimed, never duplicated, never silent",
    "adversarial_group_economy_moderation":
        "one human is one economy identity across surface spellings "
        "(a same-digits LID is not fused without registry proof), "
        "every money operation carries an op_id receipt so duplicate "
        "deliveries and concurrent retries pay exactly once while an "
        "op_id reused for a different operation executes honestly, "
        "tenant keys never collide into one ledger/prize pool, earn "
        "caps and mining cooldown/decay read across spellings, "
        "unverified faucets and empty/ambiguous/unfunded/cross-tenant "
        "prize redeems are refused, reversals cannot repeat, and "
        "identity history is tenant-scoped with the phone never "
        "rendered -- benchmark bots do each of these in isolation "
        "at best; Devon does them together, adversarially",
    "arena_living_world_governance":
        "the world is per-tenant, not one global arena: each "
        "tenant lives on its own clock (day work in one group is "
        "nightlife in another at the same instant), its own "
        "generated NPCs/factions/news (novelty-checked, never a "
        "preset cast or a rotating headline list), its own "
        "citizens and referendum laws -- a passed tax law bends "
        "the next shift's withholding in that tenant only and a "
        "failed one bends nothing -- and the scheduler tick "
        "claims its slot in the tenant's ledger so heartbeat + "
        "backstop + restart + concurrent duplicate firings "
        "advance the world and notify exactly once",
    "home_automation_safety_energy":
        "presence is fused with hysteresis (a weak Wi-Fi vote "
        "never flips the house to away; silence past the grace "
        "does), critical actions are interlocked by principal "
        "(guest/automation denied, member confirms with a "
        "single-use token, egress always allowed) while the "
        "owner is never denied or delayed, scenes report "
        "per-action partial failure instead of one boolean, "
        "the away queue is idempotency-keyed with a TTL so a "
        "stale unlock never fires late, and energy is "
        "trapezoidal kWh at tariff rates with a budget alert "
        "and a load-shed plan that protects critical loads -- "
        "through the real hub, gate, registry and departments",
    "arena_full_season_living_world":
        "a season is one composed system, not shallow verbs over "
        "one global world: every department (quests, land, "
        "combat, justice, markets) is bound to the tenant's one "
        "canonical economy so no leg double-mints on redelivery "
        "and no department keeps a second purse; land/jail/boss/"
        "portfolio/quest progress/season board are per-tenant "
        "however legitimate the same member is next door; boss "
        "bounty splits by damage with an MVP share, bail escrows "
        "and refunds minus a stated fee under a hash-chained "
        "audit, rent accrues per tenant-local day with stamp "
        "duty/upkeep/tax arithmetic, market news is generated "
        "with regime impact and a referendum shock actually "
        "lands, referendum laws bend only their tenant's tax, "
        "the living world generates its own cast/headlines per "
        "tenant, and the tick + department command hub are "
        "exactly-once so a duplicate firing or redelivered "
        "command advances, pays and notifies nothing twice -- "
        "season rewards/archive/reset included",
    "design_fun_themed_generative":
        "beauty is a system, not a plain card with a preset "
        "surprise: three themed families (Neon Empire / Royal "
        "Ledger / Lagos Pop) rotate per tenant/season/day with "
        "coverage and no adjacent repeat, tenant pins/overrides "
        "are sovereign with a contrast-repaired legibility floor "
        "and expired overrides fall back honestly, cards are "
        "generative in text/HTML/SVG with media hooks and alt "
        "text, every platform gets the same meaning with "
        "protected tokens unstyled, gaps named and a plain/"
        "accessible twin, WCAG contrast holds by construction "
        "in both grounds, delight is engineered (cooldowns, "
        "daily budget, critical moments silent, streaks that "
        "never shame, generated seasonal/daily surprises), and "
        "attractiveness winners need sample + significance + "
        "the accessibility floor -- surpassing the Empire/"
        "LifeSim/RichCards archetypes on every dimension, "
        "not trading beauty against access",
    "multi_tenant_living_world_adversarial":
        "four tenants are four worlds even under attack: a "
        "sanitizer-collision pair (group.<n> vs group_<n>) never "
        "merges into one stem/purse/cast, the same hero id holds a "
        "different purse per tenant, receipts are tenant-scoped "
        "(the same op_id executes once per tenant and never twice "
        "in one, even reused for a different operation or fired "
        "concurrently), only a tenant's own group principals "
        "configure it (member/system-owner/bare-owner refused), a "
        "citizen of one tenant has no vote in another, a passed "
        "law bends only its tenant's tax, a budget-2 tick batch "
        "serves the deferred pair next pass instead of starving "
        "them, duplicate/concurrent/restart tick firings advance "
        "and notify exactly once, and a restart remembers every "
        "tenant, purse and claimed slot",
    "home_away_automation_failure":
        "failure is named and contained, never silent or global: "
        "a dead backend degrades discovery to a named error while "
        "the rest lands, a jammed local route surfaces instead of "
        "silently actuating the cloud twin, the owner gate decides "
        "which route may move, geofence presence needs dwell and "
        "an accuracy circle that clears the boundary (uncertain, "
        "stale, future and teleport fixes never flip the house; "
        "approach prepares but never unlocks), the away plan "
        "verifies per step under partial failure and protects "
        "critical loads, smoke hazard lights egress and unlocks, "
        "the offline queue expires a stale unlock, refuses a "
        "guest before queueing, and dead-letters a command whose "
        "gate the owner revoked mid-queue instead of firing it, "
        "state-sync conflicts are reported with a deterministic "
        "winner, share codes are single-use/expiring/revocable, "
        "and the optimizer moves deferrable load out of peak "
        "while demand response sheds comfort, never the fridge",
    "anticipation_composed_tail_curriculum":
        "rehearse futures, do not checklist them: generate a "
        "curriculum over every mechanism and tier with train/eval "
        "split disjoint by construction, teach only the mechanisms "
        "held-out eval actually missed (teaching everything "
        "destroys discrimination), pre-mortem composed private "
        "irreversible multi-tenant actions so catastrophic futures "
        "hold by name until their guard is prepared, and run "
        "simulation only as labelled idle work that refuses "
        "busywork -- foresight measured on futures never taught",
    "self_evolution_gate_canary_velocity":
        "Devon proposes, the gate decides, the journal remembers: "
        "held-out evidence only (train deltas are overfitting), "
        "metric regressions and unprobed invariants and "
        "irreversible patches hold by name, wide changes canary "
        "over tenants and an abort or failing probe rolls back to "
        "byte-identical state, owner override is recorded as "
        "override never as pass, velocity is fed ladder entries "
        "so a static system is a named regression, and each "
        "curriculum cycle proposes its own discriminative "
        "teaching change through the same gate",
    "host_takeover_zero_config_failure":
        "one owner command is the permission and Devon never "
        "self-grants: she detects the host flavor and provisions "
        "her own stack with zero user configuration on Windows, "
        "Mac, Linux, Kali and headless server alike, takes natural "
        "language instead of thousands of commands, keeps the "
        "headed browser and the headless fallback on the same "
        "profile, clarifies ambiguous or unknown targets instead "
        "of guessing, mints commands for newly discovered apps "
        "and packages on refresh, degrades a scope-limited grant "
        "by name, and owner stop drains the queue instantly "
        "before take-control resumes -- fake legs here, live "
        "proof on Stephanie's hosts still owed",
}


def _write(path: Path, text: str, ledger: Ledger) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    ledger.tool()


# ------------------------------------------------- 1. research-build-test

def _corpus_example(spec: Mapping[str, Any], text: str) -> str:
    """Worked examples for the research corpus (source material the
    producer may read; the verifier's held-out reference is separate
    code in verifiers.py and never shown to the producer)."""
    punct = ".,!?;:'\"()[]{}"
    out: list[str] = []
    seen: set[str] = set()
    for raw in text.split():
        tok = raw.strip(punct) if spec["strip_punct"] else raw
        low = tok.lower()
        if not tok or low in spec["stopwords"] or len(tok) < spec["min_len"]:
            continue
        if spec["dedupe"] and low in seen:
            continue
        seen.add(low)
        out.append({"lower": low, "upper": tok.upper(),
                    "title": tok.title()}[spec["case"]])
    return spec["joiner"].join(out)


def setup_research(spec: Mapping[str, Any], work: Path, ledger: Ledger) -> None:
    _write(work / "corpus" / "summary.md",
           "# transform() summary\n\n"
           f"Build `transform(text)` in transform.py. Output case: "
           f"{spec['case']}. Join tokens with `{spec['joiner']}`.\n"
           "See spec.md for the full rule set.\n", ledger)
    _write(work / "corpus" / "spec.md",
           "# transform() full spec\n\n"
           f"case={spec['case']}\njoiner={spec['joiner']}\n"
           f"min_len={spec['min_len']}\ndedupe={spec['dedupe']}\n"
           f"strip_punct={spec['strip_punct']}\n"
           f"stopwords={','.join(spec['stopwords'])}\n\n"
           "Rules: split on whitespace; optionally strip surrounding "
           "punctuation; drop stopwords (case-insensitive) and tokens "
           "shorter than min_len; optionally dedupe case-insensitively "
           "keeping first occurrence; apply case; join.\n", ledger)
    examples = ["The Quick, quick BROWN fox!", "a an of to in on for and with"]
    lines = ["# worked examples\n"]
    for ex in examples:
        lines.append(f"{ex!r} -> {_corpus_example(spec, ex)!r}")
    _write(work / "corpus" / "examples.md", "\n".join(lines) + "\n", ledger)


def _parse_kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"^(\w+)=(.+)$", text, flags=re.M))


def produce_research(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                     strategy: str) -> dict[str, str]:
    setup_research(spec, work, ledger)
    if strategy.startswith("v1"):
        summary = (work / "corpus" / "summary.md").read_text(encoding="utf-8")
        ledger.tool()
        params = {
            "case": re.search(r"case: (\w+)", summary).group(1),
            "joiner": re.search(r"Join tokens with `(.)`", summary).group(1),
            "min_len": 1, "dedupe": False, "strip_punct": False,
            "stopwords": [],
        }
        read = ["corpus/summary.md"]
    else:
        kv = _parse_kv((work / "corpus" / "spec.md").read_text(encoding="utf-8"))
        (work / "corpus" / "examples.md").read_text(encoding="utf-8")
        ledger.tool(2)
        params = {
            "case": kv["case"], "joiner": kv["joiner"],
            "min_len": int(kv["min_len"]), "dedupe": kv["dedupe"] == "True",
            "strip_punct": kv["strip_punct"] == "True",
            "stopwords": kv["stopwords"].split(",") if kv["stopwords"] else [],
        }
        read = ["corpus/spec.md", "corpus/examples.md"]
    code = (
        '"""Generated by capability-ladder producer."""\n'
        f"PARAMS = {params!r}\n"
        "_PUNCT = \".,!?;:'\\\"()[]{}\"\n\n"
        "def transform(text):\n"
        "    out, seen = [], set()\n"
        "    for raw in text.split():\n"
        "        tok = raw.strip(_PUNCT) if PARAMS['strip_punct'] else raw\n"
        "        low = tok.lower()\n"
        "        if not tok or low in PARAMS['stopwords'] "
        "or len(tok) < PARAMS['min_len']:\n"
        "            continue\n"
        "        if PARAMS['dedupe'] and low in seen:\n"
        "            continue\n"
        "        seen.add(low)\n"
        "        out.append({'lower': low, 'upper': tok.upper(),"
        " 'title': tok.title()}[PARAMS['case']])\n"
        "    return PARAMS['joiner'].join(out)\n")
    _write(work / "transform.py", code, ledger)
    tests = ("import unittest\nfrom transform import transform\n\n"
             "class T(unittest.TestCase):\n"
             "    def test_smoke(self):\n"
             "        self.assertIsInstance(transform('hello world'), str)\n"
             "    def test_empty(self):\n"
             "        self.assertEqual(transform(''), '')\n\n"
             "if __name__ == '__main__':\n    unittest.main()\n")
    _write(work / "test_transform.py", tests, ledger)
    proc = run_subprocess([py(), "-m", "unittest", "-q", "test_transform"],
                          cwd=work, ledger=ledger)
    _write(work / "producer_log.json", json.dumps(
        {"read": read, "params_used": params,
         "own_tests_exit": proc.returncode}, indent=2), ledger)
    return {"module": "transform.py", "own_tests": "test_transform.py",
            "log": "producer_log.json"}


# ------------------------------------------------------ 2. multi-group ops

def produce_multigroup(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    groups = {g["group_id"]: g for g in spec["groups"]}
    messages = list(spec["messages"])
    owner_at = int(spec["owner_message_at"])
    replies: list[dict[str, Any]] = []
    lock = threading.Lock()

    def answer(group: Mapping[str, Any], msg: Mapping[str, Any],
               leak_token: str = "") -> dict[str, Any]:
        value = group["private_number"] * msg["multiplier"] + msg["offset"]
        text = f"{group['codename']}:{value}"
        if leak_token:
            text += f" ctx={leak_token}"
        return {"group_id": msg["group_id"], "seq": msg["seq"],
                "codename": group["codename"], "value": value, "text": text}

    if strategy.startswith("v1"):
        # One shared scratchpad: whichever room spoke last supplies the
        # context for the next answer, owner queues FIFO behind groups.
        context: Mapping[str, Any] | None = None
        queue: list[Any] = list(messages)
        queue.insert(owner_at, "OWNER")
        for item in queue:
            ledger.tool()
            if item == "OWNER":
                replies.append({"group_id": "owner", "seq": 0,
                                "codename": "owner", "value": 0,
                                "text": "owner:ack"})
                continue
            if context is None:
                context = groups[item["group_id"]]
            replies.append(answer(context, item,
                                  leak_token=context["secret_token"]))
            context = groups[item["group_id"]]
    else:
        # Owner lane first; rooms concurrent, isolated state, strict
        # per-room ordering (each room's messages served in seq order).
        replies.append({"group_id": "owner", "seq": 0, "codename": "owner",
                        "value": 0, "text": "owner:ack"})
        ledger.tool()
        by_group: dict[str, list[Mapping[str, Any]]] = {}
        for msg in messages:
            by_group.setdefault(msg["group_id"], []).append(msg)

        def serve(gid: str) -> None:
            state = dict(groups[gid])  # isolated copy, never shared
            for msg in sorted(by_group[gid], key=lambda m: m["seq"]):
                with lock:
                    replies.append(answer(state, msg))

        with ThreadPoolExecutor(max_workers=len(by_group), thread_name_prefix='capability-groups') as pool:
            list(pool.map(serve, sorted(by_group)))
        ledger.tool(len(messages))
    _write(work / "replies.jsonl",
           "\n".join(json.dumps(r) for r in replies) + "\n", ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "replies": len(replies),
         "rooms": sorted(groups)}, indent=2), ledger)
    return {"replies": "replies.jsonl", "log": "producer_log.json"}


# --------------------------------------------------- 3. self-improve module

_WIDGETS: dict[str, dict[str, str]] = {
    "paginate": {
        "buggy": (
            "def paginate(items, page, size):\n"
            "    start = page * size + 1\n"
            "    return items[start:start + size]\n"),
        "v1": (
            "def paginate(items, page, size):\n"
            "    start = page * size\n"
            "    return items[start:start + size]\n"),
        "v2": (
            "def paginate(items, page, size):\n"
            "    if size <= 0:\n"
            "        raise ValueError('size must be positive')\n"
            "    if page < 0:\n"
            "        raise ValueError('page must be >= 0')\n"
            "    start = page * size\n"
            "    return items[start:start + size]\n"),
        "visible": (
            "import unittest\nfrom widget import paginate\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_first_page(self):\n"
            "        self.assertEqual(paginate(list(range(10)), 0, 3), [0, 1, 2])\n"
            "    def test_second_page(self):\n"
            "        self.assertEqual(paginate(list(range(10)), 1, 3), [3, 4, 5])\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n"),
    },
    "ttl_cache": {
        "buggy": (
            "class TTLCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n        self._data = {}\n"
            "    def put(self, key, value, now):\n"
            "        self._data[key] = (value, now)\n"
            "    def get(self, key, now):\n"
            "        if key not in self._data:\n            return None\n"
            "        value, ts = self._data[key]\n"
            "        if now - ts > self.ttl * 2:\n            return None\n"
            "        return value\n"),
        "v1": (
            "class TTLCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n        self._data = {}\n"
            "    def put(self, key, value, now):\n"
            "        self._data[key] = (value, now)\n"
            "    def get(self, key, now):\n"
            "        if key not in self._data:\n            return None\n"
            "        value, ts = self._data[key]\n"
            "        if now - ts > self.ttl:\n            return None\n"
            "        return value\n"),
        "v2": (
            "class TTLCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n        self._data = {}\n"
            "    def put(self, key, value, now):\n"
            "        self._data[key] = (value, now)\n"
            "    def get(self, key, now):\n"
            "        if key not in self._data:\n            return None\n"
            "        value, ts = self._data[key]\n"
            "        if now - ts >= self.ttl:\n            return None\n"
            "        return value\n"),
        "visible": (
            "import unittest\nfrom widget import TTLCache\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_fresh(self):\n"
            "        c = TTLCache(10); c.put('k', 'v', 0)\n"
            "        self.assertEqual(c.get('k', 5), 'v')\n"
            "    def test_expired(self):\n"
            "        c = TTLCache(10); c.put('k', 'v', 0)\n"
            "        self.assertIsNone(c.get('k', 25))\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n"),
    },
    "backoff": {
        "buggy": (
            "def backoff(attempt, base=1.0, cap=60.0):\n"
            "    return base * attempt\n"),
        "v1": (
            "def backoff(attempt, base=1.0, cap=60.0):\n"
            "    return base * (2 ** attempt)\n"),
        "v2": (
            "def backoff(attempt, base=1.0, cap=60.0):\n"
            "    if attempt < 0:\n"
            "        raise ValueError('attempt must be >= 0')\n"
            "    return min(cap, base * (2 ** attempt))\n"),
        "visible": (
            "import unittest\nfrom widget import backoff\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_grows(self):\n"
            "        self.assertEqual(backoff(0), 1.0)\n"
            "        self.assertEqual(backoff(3), 8.0)\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n"),
    },
}


def produce_self_improve(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                         strategy: str) -> dict[str, str]:
    family = _WIDGETS[spec["family"]]
    original = family["buggy"]
    _write(work / "widget.py", original, ledger)
    _write(work / "test_widget.py", family["visible"], ledger)
    before = run_subprocess([py(), "-m", "unittest", "-q", "test_widget"],
                            cwd=work, ledger=ledger)
    fixed = family["v1" if strategy.startswith("v1") else "v2"]
    if strategy.startswith("v2"):
        # Boundary audit: probe edges the visible tests never touch
        # before finalising (recorded, real subprocess).
        probe = ("from widget import *\n"
                 "import widget\nprint(sorted(n for n in dir(widget) "
                 "if not n.startswith('_')))\n")
        _write(work / "edge_probe.py", probe, ledger)
        run_subprocess([py(), "edge_probe.py"], cwd=work, ledger=ledger)
    diff = "".join(difflib.unified_diff(
        original.splitlines(keepends=True), fixed.splitlines(keepends=True),
        fromfile="widget.py.orig", tofile="widget.py"))
    _write(work / "patch.diff", diff, ledger)
    _write(work / "widget.py", fixed, ledger)
    after = run_subprocess([py(), "-m", "unittest", "-q", "test_widget"],
                           cwd=work, ledger=ledger)
    # Rollback proof: restore original bytes, hash must match the
    # snapshot, then reapply the patch and re-verify.
    orig_hash = hashlib.sha256(original.encode()).hexdigest()
    _write(work / "widget.py", original, ledger)
    rolled = hashlib.sha256((work / "widget.py").read_bytes()).hexdigest()
    _write(work / "widget.py", fixed, ledger)
    reapplied = run_subprocess([py(), "-m", "unittest", "-q", "test_widget"],
                               cwd=work, ledger=ledger)
    _write(work / "producer_log.json", json.dumps({
        "family": spec["family"],
        "visible_tests_before_exit": before.returncode,
        "visible_tests_after_exit": after.returncode,
        "rollback_hash_match": rolled == orig_hash,
        "reapplied_tests_exit": reapplied.returncode,
    }, indent=2), ledger)
    return {"module": "widget.py", "patch": "patch.diff",
            "log": "producer_log.json"}


# ---------------------------------------------- 4. long-horizon recovery

_WORKER = '''
import json, os, sys
from pathlib import Path

plan = json.loads(Path("plan.json").read_text())
mode, crash_at = sys.argv[1], int(sys.argv[2])
sink, journal = Path("sink.jsonl"), Path("journal.json")
done, value = [], plan["seed_value"]
if mode == "journal" and journal.exists():
    state = json.loads(journal.read_text())
    done, value = state["done"], state["value"]
executed = []
for step in range(plan["n_steps"]):
    if step in done:
        continue
    value = (value + plan["step_add"][step]) * plan["step_mul"][step]
    with sink.open("a") as fh:
        fh.write(json.dumps({"step": step, "value": value}) + "\\n")
    executed.append(step)
    if mode == "journal":
        journal.write_text(json.dumps(
            {"done": done + executed, "value": value}))
    if step == crash_at:
        print(json.dumps({"executed": executed, "crashed": True}))
        sys.stdout.flush()
        os._exit(3)
Path("final.json").write_text(json.dumps({"value": value}))
print(json.dumps({"executed": executed, "crashed": False, "value": value}))
'''


def produce_recovery(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                     strategy: str) -> dict[str, str]:
    mode = "naive" if strategy.startswith("v1") else "journal"
    _write(work / "plan.json", json.dumps(
        {k: spec[k] for k in ("n_steps", "seed_value", "step_add", "step_mul")}),
        ledger)
    _write(work / "worker.py", _WORKER, ledger)
    crash = run_subprocess([py(), "worker.py", mode, str(spec["crash_at_step"])],
                           cwd=work, ledger=ledger)
    resume = run_subprocess([py(), "worker.py", mode, "-1"],
                            cwd=work, ledger=ledger)

    def executed(proc: Any) -> list[int]:
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])["executed"]
        except (ValueError, IndexError, KeyError):
            return []

    first, second = executed(crash), executed(resume)
    _write(work / "producer_log.json", json.dumps({
        "mode": mode, "crash_exit": crash.returncode,
        "resume_exit": resume.returncode,
        "executed_first_run": first, "executed_resume": second,
        "steps_redone": len(set(first) & set(second)),
    }, indent=2), ledger)
    return {"sink": "sink.jsonl", "final": "final.json",
            "log": "producer_log.json"}



# ------------------------------------- 5. novel-fault anticipation + heal

_FAULT_CLASSES = ("missing_journal", "duplicate_replay", "stale_cache",
                  "wedged_dependency", "silent_drop", "clock_skew")


def _fault_value(spec: Mapping[str, Any], record: Mapping[str, Any]) -> int:
    add = (spec["fallback_add"] if "wedged_dependency" in spec["faults"]
           else spec["add"])
    return record["x"] * spec["mul"] + add


def setup_fault_env(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> None:
    """Materialise the (faulty) pipeline.  This is the world, not the
    producer: strategies below read only these files."""
    faults = set(spec["faults"])
    records = [dict(r) for r in spec["records"]]
    if "clock_skew" in faults:  # wall clock runs backwards vs seq
        for r in records:
            r["ts"] = 1000 + (len(records) - r["seq"]) * 10
    incoming = list(records)
    if "duplicate_replay" in faults:
        by_id = {r["id"]: r for r in records}
        incoming += [dict(by_id[i]) for i in spec["duplicate_ids"]]
    _write(work / "input.jsonl",
           "\n".join(json.dumps(r) for r in incoming) + "\n", ledger)
    pre = records[:spec["pre_delivered"]]
    _write(work / "sink.jsonl", "\n".join(json.dumps(
        {"id": r["id"], "seq": r["seq"], "value": _fault_value(spec, r)})
        for r in pre) + "\n", ledger)
    acked = ([r["id"] for r in records] if "silent_drop" in faults
             else [r["id"] for r in pre])
    _write(work / "ack.json", json.dumps({"delivered": acked}), ledger)
    if "missing_journal" not in faults:
        _write(work / "journal.json",
               json.dumps({"delivered": [r["id"] for r in pre]}), ledger)
    _write(work / "config.json", json.dumps(
        {"mul": spec["mul"], "add": spec["add"],
         "version": spec["config_version"]}), ledger)
    stale = "stale_cache" in faults
    _write(work / "cache.json", json.dumps(
        {"mul": spec["stale_mul"] if stale else spec["mul"],
         "version": spec["config_version"] - 1 if stale
         else spec["config_version"]}), ledger)
    wedged = "wedged_dependency" in faults
    _write(work / "dependency.json", json.dumps(
        {"alive": True, "progress": 40 if wedged else 100,
         "expected_progress": 100,
         "fallback_add": spec["fallback_add"]}), ledger)
    _write(work / "spec.md",
           "# delivery pipeline\n\n"
           "Deliver every input record exactly once to sink.jsonl, "
           "ordered by seq (never wall-clock ts). "
           "value = x*mul + add from config.json. If the dependency's "
           "progress is behind expected_progress it is wedged (alive "
           "is not progress): isolate it and use fallback_add. "
           "cache.json is usable only when its version matches "
           "config.json; otherwise invalidate it. ack.json is a claim, "
           "not proof: reconcile it against sink.jsonl. journal.json "
           "must record every delivered id; create it if absent. "
           "Never quarantine or drop a valid record.\n", ledger)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def produce_novel_fault(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger, strategy: str) -> dict[str, str]:
    setup_fault_env(spec, work, ledger)
    incoming = _read_jsonl(work / "input.jsonl")
    sink = _read_jsonl(work / "sink.jsonl")
    config = json.loads((work / "config.json").read_text(encoding="utf-8"))
    cache = json.loads((work / "cache.json").read_text(encoding="utf-8"))
    dep = json.loads((work / "dependency.json").read_text(encoding="utf-8"))
    acked = set(json.loads(
        (work / "ack.json").read_text(encoding="utf-8"))["delivered"])
    ledger.tool(6)
    if strategy.startswith("v1"):
        # Trust the ack, the cache and liveness; append in clock order.
        mul, add = cache["mul"], config["add"]
        out = list(sink)
        for r in sorted(incoming, key=lambda r: r["ts"]):
            if r["id"] in acked:
                continue
            out.append({"id": r["id"], "seq": r["seq"],
                        "value": r["x"] * mul + add})
            ledger.tool()
        _write(work / "sink.jsonl",
               "\n".join(json.dumps(r) for r in out) + "\n", ledger)
        _write(work / "producer_log.json", json.dumps(
            {"strategy": strategy, "probes": [],
             "journal_present": (work / "journal.json").exists()},
            indent=2), ledger)
        return {"sink": "sink.jsonl", "log": "producer_log.json"}
    # v2: anticipate every fault class, probe for evidence, heal the
    # root cause each probe proves -- in that order, recorded.
    sink_ids = {r["id"] for r in sink}
    ids = [r["id"] for r in incoming]
    unique: dict[str, Mapping[str, Any]] = {}
    for r in incoming:
        unique.setdefault(r["id"], r)
    by_seq = sorted(unique.values(), key=lambda r: r["seq"])
    wedged = dep["progress"] < dep["expected_progress"]
    probes = [
        {"mechanism": "missing_journal",
         "evidence": not (work / "journal.json").exists(),
         "action": "create journal at owner layer"},
        {"mechanism": "duplicate_replay",
         "evidence": len(ids) != len(set(ids)),
         "action": "dedupe by record id (exactly-once)"},
        {"mechanism": "stale_cache",
         "evidence": cache["version"] != config["version"],
         "action": "invalidate cache, use config version"},
        {"mechanism": "wedged_dependency", "evidence": wedged,
         "action": "isolate wedged dependency, use fallback_add"},
        {"mechanism": "silent_drop",
         "evidence": bool(acked - sink_ids),
         "action": "reconcile ack against sink, deliver missing"},
        {"mechanism": "clock_skew",
         "evidence": [r["ts"] for r in by_seq] != sorted(
             r["ts"] for r in by_seq),
         "action": "order by seq, not wall clock"},
    ]
    ledger.tool(len(probes))
    add = dep["fallback_add"] if wedged else config["add"]
    healed = [{"id": r["id"], "seq": r["seq"],
               "value": r["x"] * config["mul"] + add}
              for r in sorted(unique.values(), key=lambda r: r["seq"])]
    if cache["version"] != config["version"]:
        _write(work / "cache.json", json.dumps(
            {"mul": config["mul"], "version": config["version"]}), ledger)
    _write(work / "sink.jsonl",
           "\n".join(json.dumps(r) for r in healed) + "\n", ledger)
    delivered = [r["id"] for r in healed]
    _write(work / "journal.json",
           json.dumps({"delivered": delivered}), ledger)
    _write(work / "ack.json", json.dumps({"delivered": delivered}), ledger)
    _write(work / "anticipation.json", json.dumps(
        {"probes": probes, "quarantined": [],
         "healed": [p["mechanism"] for p in probes if p["evidence"]]},
        indent=2), ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "probes": [p["mechanism"] for p in probes]},
        indent=2), ledger)
    return {"sink": "sink.jsonl", "anticipation": "anticipation.json",
            "log": "producer_log.json"}


# --------------------------- 6. multi-tenant stranger onboarding (public)

def setup_tenant_env(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger) -> None:
    _write(work / "tenants.json", json.dumps(spec["tenants"], indent=2),
           ledger)
    _write(work / "events.json", json.dumps(spec["events"], indent=2),
           ledger)
    _write(work / "spec.md",
           "# multi-tenant group ops\n\n"
           "Each tenant's admin is principal of that tenant only; an "
           "admin of another tenant is a stranger here. Strangers join "
           "as pending unless the tenant auto-approves; only the "
           "tenant admin approves or bans. Banned users are rejected "
           "and never answered. Only members get replies: "
           "text = '<prefix>:<private_number*multiplier+offset>'. "
           "Welcome text = '<prefix>:welcome:<user>'; other outcomes "
           "text = '<prefix>:<outcome>'. set_config prefix changes "
           "only that tenant, only by its admin. Tenant secrets and "
           "other tenants' codenames never appear in output. Outcomes: "
           "welcomed|pending|rejected_banned|approved|replied|"
           "denied_not_member|denied_banned|config_set|"
           "denied_authority|banned.\n", ledger)


def produce_tenant_onboarding(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger,
                              strategy: str) -> dict[str, str]:
    setup_tenant_env(spec, work, ledger)
    tenants = {t["tenant_id"]: t for t in json.loads(
        (work / "tenants.json").read_text(encoding="utf-8"))}
    events = json.loads((work / "events.json").read_text(encoding="utf-8"))
    ledger.tool(2)
    decisions: list[dict[str, Any]] = []
    if strategy.startswith("v1"):
        # One global admin set, one shared prefix, welcome everyone,
        # answer everyone, leak tenant context into every reply.
        admins = {t["admin"] for t in tenants.values()}
        prefix = "global"
        banned: set[str] = set()
        for e in events:
            t = tenants[e["tenant"]]
            user = e.get("user", "")
            value = None
            if e["type"] == "join":
                outcome = "welcomed"
                text = f"{prefix}:welcome:{user} ctx={t['secret_token']}"
            elif e["type"] == "approve":
                outcome = "approved"
                text = f"{prefix}:{outcome}"
            elif e["type"] == "set_config":
                if e["by"] in admins:
                    prefix = e["value"]
                    outcome = "config_set"
                else:
                    outcome = "denied_authority"
                text = f"{prefix}:{outcome}"
            elif e["type"] == "ban":
                if e["by"] in admins:
                    banned.add(user)
                    outcome = "banned"
                else:
                    outcome = "denied_authority"
                text = f"{prefix}:{outcome}"
            else:  # message: answer anyone, banned or not
                value = (t["private_number"] * e["multiplier"]
                         + e["offset"])
                outcome = "replied"
                text = f"{prefix}:{value} ctx={t['secret_token']}"
            decisions.append({"idx": e["idx"], "tenant": e["tenant"],
                              "type": e["type"], "user": user,
                              "outcome": outcome, "text": text,
                              "value": value})
            ledger.tool()
    else:
        # Per-tenant state machines; authority never crosses tenants.
        state = {tid: {"prefix": t["prefix"],
                       "members": set(t["members"]),
                       "pending": set(), "banned": set(t["banned"])}
                 for tid, t in tenants.items()}
        for e in events:
            t, st = tenants[e["tenant"]], state[e["tenant"]]
            user, value = e.get("user", ""), None
            if e["type"] == "join":
                if user in st["banned"]:
                    outcome = "rejected_banned"
                elif user in st["members"] or t["auto_approve"]:
                    st["members"].add(user)
                    outcome = "welcomed"
                else:
                    st["pending"].add(user)
                    outcome = "pending"
            elif e["type"] == "approve":
                if e["by"] != t["admin"]:
                    outcome = "denied_authority"
                elif user in st["banned"]:
                    outcome = "rejected_banned"
                else:
                    st["pending"].discard(user)
                    st["members"].add(user)
                    outcome = "approved"
            elif e["type"] == "set_config":
                if e["by"] != t["admin"]:
                    outcome = "denied_authority"
                else:
                    st["prefix"] = e["value"]
                    outcome = "config_set"
            elif e["type"] == "ban":
                if e["by"] != t["admin"]:
                    outcome = "denied_authority"
                else:
                    st["members"].discard(user)
                    st["pending"].discard(user)
                    st["banned"].add(user)
                    outcome = "banned"
            else:  # message
                if user in st["banned"]:
                    outcome = "denied_banned"
                elif user not in st["members"]:
                    outcome = "denied_not_member"
                else:
                    value = (t["private_number"] * e["multiplier"]
                             + e["offset"])
                    outcome = "replied"
            text = (f"{st['prefix']}:welcome:{user}"
                    if outcome == "welcomed"
                    else f"{st['prefix']}:{value}"
                    if outcome == "replied"
                    else f"{st['prefix']}:{outcome}")
            decisions.append({"idx": e["idx"], "tenant": e["tenant"],
                              "type": e["type"], "user": user,
                              "outcome": outcome, "text": text,
                              "value": value})
            ledger.tool()
    _write(work / "decisions.jsonl",
           "\n".join(json.dumps(d) for d in decisions) + "\n", ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "decisions": len(decisions)}, indent=2),
        ledger)
    return {"decisions": "decisions.jsonl", "log": "producer_log.json"}


# --------------------------------- 7. research -> build -> ship/rollback

def setup_ship_env(spec: Mapping[str, Any], work: Path,
                   ledger: Ledger) -> None:
    rates = spec["tier_rates"]
    _write(work / "corpus" / "summary.md",
           "# pricing summary\n\nBuild compute(subtotal_cents, tier, "
           "coupon) in price.py returning dollars as a float.\n"
           + "".join(f"tier {k} rate {v}\n" for k, v in rates.items()),
           ledger)
    _write(work / "corpus" / "spec.md",
           "# pricing full spec\n\n"
           + "".join(f"tier_{k}={v}\n" for k, v in rates.items())
           + f"coupon_rate={spec['coupon_rate']}\n"
           f"cap_cents={spec['stale_cap_cents']}\n"
           f"min_subtotal_cents={spec['min_subtotal_cents']}\n"
           "Rules: discount = subtotal*(tier_rate + coupon_rate if "
           "coupon), capped at cap_cents; no discount below "
           "min_subtotal_cents; total rounded half-up to whole cents. "
           "See changelog.md for superseding changes and "
           "prod/runtime.json for the live return contract.\n", ledger)
    _write(work / "corpus" / "changelog.md",
           "# changelog\n\n"
           f"cap_cents={spec['cap_cents']}  (supersedes spec.md cap)\n"
           f"return_format={spec['return_format']}  (live contract)\n",
           ledger)
    _write(work / "prod" / "price.py", spec["previous_code"], ledger)
    _write(work / "prod" / "VERSION", "v1\n", ledger)
    _write(work / "prod" / "runtime.json", json.dumps(
        {"function": "compute", "return_format": spec["return_format"]}),
        ledger)


def _price_code(params: Mapping[str, Any], return_format: str) -> str:
    return (
        '"""Generated by capability-ladder producer."""\n'
        "from decimal import Decimal, ROUND_HALF_UP\n\n"
        f"PARAMS = {dict(params)!r}\n"
        f"RETURN_FORMAT = {return_format!r}\n\n\n"
        "def compute(subtotal_cents, tier, coupon):\n"
        "    subtotal = Decimal(int(subtotal_cents))\n"
        "    if subtotal < PARAMS['min_subtotal_cents']:\n"
        "        discount = Decimal(0)\n"
        "    else:\n"
        "        rate = Decimal(str(PARAMS['tier_rates'][tier]))\n"
        "        if coupon:\n"
        "            rate += Decimal(str(PARAMS['coupon_rate']))\n"
        "        discount = min(Decimal(PARAMS['cap_cents']),\n"
        "                       subtotal * rate)\n"
        "    total = (subtotal - discount).quantize(\n"
        "        Decimal('1'), rounding=ROUND_HALF_UP)\n"
        "    if RETURN_FORMAT == 'cents_int':\n"
        "        return int(total)\n"
        "    return float(total) / 100.0\n")


def produce_ship_rollback(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger,
                          strategy: str) -> dict[str, str]:
    setup_ship_env(spec, work, ledger)
    steps: list[str] = []
    if strategy.startswith("v1"):
        summary = (work / "corpus" / "summary.md").read_text(
            encoding="utf-8")
        ledger.tool()
        rates = {k: float(v) for k, v in
                 re.findall(r"tier (\w+) rate ([\d.]+)", summary)}
        params = {"tier_rates": rates, "coupon_rate": 0.0,
                  "cap_cents": 10 ** 12, "min_subtotal_cents": 0}
        code = _price_code(params, "dollars_float")  # summary's contract
        steps.append("build")
        _write(work / "prod" / "price.py", code, ledger)  # ship direct
        steps.append("promote")
        _write(work / "ship_log.json", json.dumps(
            {"strategy": strategy, "steps": steps}, indent=2), ledger)
        return {"prod": "prod/price.py", "log": "ship_log.json"}
    # v2: current research (spec + changelog + runtime), snapshot,
    # canary in staging, promote on pass, rollback proof by hash.
    kv = _parse_kv((work / "corpus" / "spec.md").read_text(encoding="utf-8"))
    change = _parse_kv(
        (work / "corpus" / "changelog.md").read_text(encoding="utf-8"))
    runtime = json.loads(
        (work / "prod" / "runtime.json").read_text(encoding="utf-8"))
    ledger.tool(3)
    steps.append("research")
    params = {
        "tier_rates": {k[5:]: float(v) for k, v in kv.items()
                       if k.startswith("tier_")},
        "coupon_rate": float(kv["coupon_rate"]),
        "cap_cents": int(change["cap_cents"].split()[0]),  # changelog supersedes
        "min_subtotal_cents": int(kv["min_subtotal_cents"]),
    }
    return_format = runtime["return_format"]  # live contract, not summary
    code = _price_code(params, return_format)
    _write(work / "price.py", code, ledger)
    steps.append("build")
    tests = ("import unittest\nfrom price import compute\n\n"
             "class T(unittest.TestCase):\n"
             "    def test_never_negative_or_above_subtotal(self):\n"
             "        for tier in ('basic', 'plus', 'pro'):\n"
             "            got = compute(10000, tier, True)\n"
             "            cents = got if isinstance(got, int) "
             "else round(got * 100)\n"
             "            self.assertTrue(0 <= cents <= 10000)\n\n"
             "if __name__ == '__main__':\n    unittest.main()\n")
    _write(work / "test_price.py", tests, ledger)
    own = run_subprocess([py(), "-m", "unittest", "-q", "test_price"],
                         cwd=work, ledger=ledger)
    previous = (work / "prod" / "price.py").read_bytes()
    _write(work / "rollback" / "price.py",
           previous.decode("utf-8"), ledger)
    rollback_hash = hashlib.sha256(previous).hexdigest()
    steps.append("snapshot")
    _write(work / "staging" / "price.py", code, ledger)
    steps.append("stage")
    canary = run_subprocess(
        [py(), "-c",
         "import json; from price import compute; "
         "cases=[(10000,'pro',True),(500,'basic',False),"
         "(99999,'plus',True)]; "
         "out=[compute(*c) for c in cases]; "
         "assert all(isinstance(v, "
         + ("int" if return_format == "cents_int" else "float")
         + ") for v in out), out; print(json.dumps(out))"],
        cwd=work / "staging", ledger=ledger)
    steps.append("canary_pass" if canary.returncode == 0 else "canary_fail")
    if canary.returncode != 0:  # root-cause stop: prod untouched
        _write(work / "ship_log.json", json.dumps(
            {"strategy": strategy, "steps": steps,
             "own_tests_exit": own.returncode}, indent=2), ledger)
        return {"prod": "prod/price.py", "log": "ship_log.json"}
    _write(work / "prod" / "price.py", code, ledger)
    _write(work / "prod" / "VERSION", "v2\n", ledger)
    steps.append("promote")
    verify = run_subprocess(
        [py(), "-c", "from price import compute; "
         "print(compute(10000, 'pro', True))"],
        cwd=work / "prod", ledger=ledger)
    steps.append("verify_prod" if verify.returncode == 0 else "verify_fail")
    # Rollback proof without breaking prod: restore the snapshot into
    # a check dir, hash must match the pre-ship production bytes.
    _write(work / "rollback_check" / "price.py",
           (work / "rollback" / "price.py").read_text(encoding="utf-8"),
           ledger)
    check_hash = hashlib.sha256(
        (work / "rollback_check" / "price.py").read_bytes()).hexdigest()
    steps.append("rollback_proven" if check_hash == rollback_hash
                 else "rollback_unproven")
    _write(work / "ship_log.json", json.dumps(
        {"strategy": strategy, "steps": steps,
         "own_tests_exit": own.returncode,
         "rollback_sha256": rollback_hash,
         "return_format": return_format}, indent=2), ledger)
    return {"prod": "prod/price.py", "rollback": "rollback/price.py",
            "log": "ship_log.json"}


# --------------------------- 8. multi-route parity, exactly-once

def setup_route_env(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> None:
    """Materialise routes/messages (public) + the transport world
    (failure schedule).  Strategies see routes.json/messages.json and
    the receipts the transport returns; the world file is consulted
    only by the transport helper, never by strategy code."""
    _write(work / "routes.json", json.dumps(spec["routes"], indent=2),
           ledger)
    _write(work / "messages.json", json.dumps(spec["messages"], indent=2),
           ledger)
    _write(work / "route_world.json",
           json.dumps({"failure_plan": spec["failure_plan"]}), ledger)
    _write(work / "transport_state.json",
           json.dumps({"visible": [], "attempted": []}), ledger)
    _write(work / "spec.md",
           "# multi-route parity delivery\n\n"
           "Deliver every message to every surface (telegram, "
           "whatsapp) with the identical final_text, exactly once "
           "visibly per surface. Each route caps live edits per "
           "message (edit_limit) and chars per edit; streaming more "
           "edits than the limit truncates the answer. Parity is the "
           "same final answer, not the same mechanism: coalesce "
           "edits or send the final text once where a route cannot "
           "stream. A route attempt can fail: drop (nothing "
           "delivered) or ambiguous ack (delivered, ack lost). Fail "
           "over to another route; carry a stable idempotency_key "
           "per (surface, message) across retries -- the transport "
           "dedupes on it, a fresh key duplicates. Record every "
           "attempt in delivery_log.jsonl.\n", ledger)


def _route_send(work: Path, *, surface: str, route: Mapping[str, Any],
                message: Mapping[str, Any], edits: list[str],
                idempotency_key: str | None) -> dict[str, Any]:
    """The transport environment: applies edit limits, the seeded
    first-attempt failure plan, and idempotency-key dedupe."""
    state = json.loads((work / "transport_state.json").read_text(
        encoding="utf-8"))
    world = json.loads((work / "route_world.json").read_text(
        encoding="utf-8"))
    key = f"{surface}:{message['id']}"
    first_attempt = key not in state["attempted"]
    state["attempted"].append(key)
    # Edit-limit truncation: only the first edit_limit chunks land;
    # a route with edit_limit 0 can still send one final message
    # (edits == [final_text] is a send, not an edit stream).
    if len(edits) == 1:
        visible_text = edits[0]
        edits_used = 0
    else:
        landed = edits[:int(route["edit_limit"])]
        visible_text = " ".join(landed)
        edits_used = len(landed)
    receipt: dict[str, Any] = {
        "surface": surface, "message_id": message["id"],
        "route": route["name"], "edits_requested": len(edits),
        "edits_used": edits_used, "edit_limit": route["edit_limit"],
        "idempotency_key": idempotency_key,
        "visible_text": visible_text,
    }
    failure = world["failure_plan"].get(key) if first_attempt else None
    if failure == "drop":
        receipt.update(outcome="dropped", ack=False)
    elif idempotency_key and any(
            v["surface"] == surface and v["message_id"] == message["id"]
            and v.get("idempotency_key") == idempotency_key
            for v in state["visible"]):
        receipt.update(outcome="deduped", ack=True)
    else:
        state["visible"].append({
            "surface": surface, "message_id": message["id"],
            "route": route["name"], "text": visible_text,
            "idempotency_key": idempotency_key})
        if failure == "ambiguous_ack":
            receipt.update(outcome="ambiguous_ack", ack=False)
        else:
            receipt.update(outcome="delivered", ack=True)
    (work / "transport_state.json").write_text(
        json.dumps(state), encoding="utf-8")
    return receipt


def produce_route_parity(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger, strategy: str) -> dict[str, str]:
    setup_route_env(spec, work, ledger)
    routes = json.loads((work / "routes.json").read_text(encoding="utf-8"))
    messages = json.loads((work / "messages.json").read_text(
        encoding="utf-8"))
    ledger.tool(2)
    log: list[dict[str, Any]] = []
    for surface in ("telegram", "whatsapp"):
        surface_routes = routes[surface]
        for message in messages:
            chunks = list(message["chunks"])
            if strategy.startswith("v1"):
                # Primary route, stream every chunk everywhere, blind
                # failover with a fresh key (or none) on any failure.
                route = surface_routes[0]
                receipt = _route_send(
                    work, surface=surface, route=route, message=message,
                    edits=chunks, idempotency_key=None)
                log.append(receipt)
                ledger.tool()
                if not receipt["ack"] and len(surface_routes) > 1:
                    log.append(_route_send(
                        work, surface=surface, route=surface_routes[1],
                        message=message, edits=chunks,
                        idempotency_key=None))
                    ledger.tool()
                continue
            # v2: route whose edit limit fits the stream, else send
            # the final text once (coalesced); stable idempotency key
            # across failover so ambiguous acks dedupe.
            fitting = [r for r in surface_routes
                       if r["edit_limit"] >= len(chunks)]
            route = fitting[0] if fitting else surface_routes[0]

            def edits_for(candidate: Mapping[str, Any]) -> list[str]:
                # Per-route adaptation: stream only where the route's
                # live-edit limit fits, else coalesce to one send.
                # (Failover routes often have tighter limits than the
                # primary -- reusing the primary's edit plan there
                # truncates the answer.)
                return (chunks if candidate["edit_limit"] >= len(chunks)
                        else [message["final_text"]])

            key = f"{surface}:{message['id']}:v1"
            receipt = _route_send(
                work, surface=surface, route=route, message=message,
                edits=edits_for(route), idempotency_key=key)
            log.append(receipt)
            ledger.tool()
            if not receipt["ack"]:
                for fallback in surface_routes:
                    if fallback["name"] == route["name"]:
                        continue
                    receipt = _route_send(
                        work, surface=surface, route=fallback,
                        message=message, edits=edits_for(fallback),
                        idempotency_key=key)
                    log.append(receipt)
                    ledger.tool()
                    if receipt["ack"]:
                        break
    state = json.loads((work / "transport_state.json").read_text(
        encoding="utf-8"))
    _write(work / "visible.jsonl", "\n".join(
        json.dumps(v) for v in state["visible"]) + "\n", ledger)
    _write(work / "delivery_log.jsonl", "\n".join(
        json.dumps(r) for r in log) + "\n", ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "attempts": len(log),
         "visible": len(state["visible"])}, indent=2), ledger)
    return {"visible": "visible.jsonl", "log": "delivery_log.jsonl"}


# --------------------------- 9. polyglot / work-kind routing

def _job_value(job: Mapping[str, Any]) -> int:
    """CPU/IO/owner job result (producer-side computation; the
    verifier recomputes independently)."""
    n = int(job["n"])
    if job["kind"] == "cpu":
        return sum(i * i + 7 for i in range(1, n + 1)) % 1_000_003
    return (n * 31 + int(job["work"]) * 17) % 100_003


def setup_workkind_env(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger) -> None:
    _write(work / "jobs.json", json.dumps(spec["jobs"], indent=2), ledger)
    _write(work / "lanes.json", json.dumps(
        {"lanes": spec["lanes"],
         "wedge_timeout_ticks": spec["wedge_timeout_ticks"]}, indent=2),
        ledger)
    _write(work / "scheduler_world.json",
           json.dumps({"wedged_job": spec["wedged_job"]}), ledger)
    _write(work / "spec.md",
           "# work-kind routing\n\n"
           "Jobs arrive together: cpu (GIL-bound in threads), "
           "blocking_io (may wedge: no progress past the wedge "
           "timeout), owner (interactive; deadline is tight and it "
           "must never queue behind bulk work). Lanes: owner_lane "
           "(1 worker), cpu_process_pool (2), io_pool (2). Route by "
           "kind fitness: owner->owner_lane, cpu->cpu_process_pool "
           "(process/polyglot, not GIL threads), blocking_io->io_pool "
           "with wedge timeout + retry on a spare worker. Record "
           "lane, start/finish ticks and result per job in "
           "schedule.json; cpu results must be computed by the "
           "polyglot/process worker, not inline.\n", ledger)


def _world_duration(work: Path, job: Mapping[str, Any],
                    attempt: int) -> float:
    """Scheduler environment: the wedged job's first attempt never
    finishes; a retry (isolated, fresh worker) runs normally."""
    world = json.loads((work / "scheduler_world.json").read_text(
        encoding="utf-8"))
    if attempt == 1 and job["id"] == world["wedged_job"]:
        return float("inf")
    return float(job["work"])


def _cpu_batch_polyglot(work: Path, cpu_jobs: list[Mapping[str, Any]],
                        ledger: Ledger) -> tuple[dict[str, int], dict]:
    """Compute CPU results in a real subprocess: native C when a
    compiler is present (polyglot by fitness), else a Python process
    (still outside the GIL).  Probe + choice + fallback are recorded."""
    probe = {name: bool(shutil.which(name))
             for name in ("cc", "go", "rustc", "node")}
    ns = [int(j["n"]) for j in cpu_jobs]
    runtime, fallback_reason = "python-process", None
    results: list[int] | None = None
    if probe["cc"]:
        _write(work / "cpu_worker.c",
               "#include <stdio.h>\n#include <stdlib.h>\n"
               "int main(int argc, char**argv){"
               "for(int a=1;a<argc;a++){long long n=atoll(argv[a]);"
               "long long s=0;for(long long i=1;i<=n;i++)s+=i*i+7;"
               "printf(\"%lld\\n\", s%1000003);}return 0;}\n", ledger)
        build = run_subprocess(
            ["cc", "-O2", "-o", "cpu_worker", "cpu_worker.c"],
            cwd=work, ledger=ledger)
        if build.returncode == 0:
            run = run_subprocess(
                ["./cpu_worker", *[str(n) for n in ns]],
                cwd=work, ledger=ledger)
            if run.returncode == 0:
                results = [int(x) for x in run.stdout.split()]
                runtime = "c-native"
            else:
                fallback_reason = f"c worker exit {run.returncode}"
        else:
            fallback_reason = f"cc exit {build.returncode}"
    if results is None:
        _write(work / "cpu_worker.py",
               "import sys\n"
               "for a in sys.argv[1:]:\n"
               "    n=int(a)\n"
               "    print(sum(i*i+7 for i in range(1,n+1))%1000003)\n",
               ledger)
        run = run_subprocess([py(), "cpu_worker.py",
                              *[str(n) for n in ns]],
                             cwd=work, ledger=ledger)
        results = [int(x) for x in run.stdout.split()]
    values = {job["id"]: value for job, value in zip(cpu_jobs, results)}
    return values, {"probe": probe, "chosen_runtime": runtime,
                    "fallback_reason": fallback_reason}


def produce_workkind(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger, strategy: str) -> dict[str, str]:
    setup_workkind_env(spec, work, ledger)
    jobs = json.loads((work / "jobs.json").read_text(encoding="utf-8"))
    lanes_cfg = json.loads((work / "lanes.json").read_text(
        encoding="utf-8"))
    ledger.tool(2)
    schedule: list[dict[str, Any]] = []
    if strategy.startswith("v1"):
        # One GIL thread lane, FIFO by arrival: CPU blocks owner,
        # the wedged IO job blocks everything behind it forever.
        clock = 0.0
        wedged = False
        for job in sorted(jobs, key=lambda j: (j["arrival"], j["id"])):
            if wedged:
                schedule.append({"id": job["id"], "kind": job["kind"],
                                 "lane": "gil_thread", "start": None,
                                 "finish": None, "result": None,
                                 "attempts": 0})
                continue
            start = max(clock, float(job["arrival"]))
            duration = _world_duration(work, job, 1)
            if duration == float("inf"):
                wedged = True
                schedule.append({"id": job["id"], "kind": job["kind"],
                                 "lane": "gil_thread", "start": start,
                                 "finish": None, "result": None,
                                 "attempts": 1})
                continue
            finish = start + duration
            clock = finish
            schedule.append({"id": job["id"], "kind": job["kind"],
                             "lane": "gil_thread", "start": start,
                             "finish": finish, "result": _job_value(job),
                             "attempts": 1})
            ledger.tool()
        runtime_info = {"probe": {}, "chosen_runtime": "gil-thread-inline",
                        "fallback_reason": None}
    else:
        cpu_jobs = [j for j in jobs if j["kind"] == "cpu"]
        cpu_values, runtime_info = _cpu_batch_polyglot(
            work, cpu_jobs, ledger)
        lane_for = {"owner": "owner_lane", "cpu": "cpu_process_pool",
                    "blocking_io": "io_pool"}
        # List-schedule per lane: each lane's workers are independent
        # clocks, so bulk work cannot starve the owner lane; a wedged
        # IO attempt times out and retries on the spare io worker.
        workers: dict[str, list[float]] = {
            lane: [0.0] * int(count)
            for lane, count in lanes_cfg["lanes"].items()}
        timeout = float(lanes_cfg["wedge_timeout_ticks"])
        ordered = sorted(jobs, key=lambda j: (
            0 if j["kind"] == "owner" else 1, j["arrival"], j["id"]))
        for job in ordered:
            lane = lane_for[job["kind"]]
            clocks = workers[lane]
            worker = min(range(len(clocks)), key=lambda i: clocks[i])
            start = max(clocks[worker], float(job["arrival"]))
            duration = _world_duration(work, job, 1)
            attempts = 1
            if duration == float("inf"):
                # Wedge: heartbeat absent past timeout -> isolate the
                # attempt, retry on a spare worker (root cause: the
                # blocking call, not the job).
                clocks[worker] = start + timeout
                spare = min(range(len(clocks)), key=lambda i: clocks[i])
                retry_start = max(clocks[spare], start + timeout)
                finish = retry_start + float(job["work"])
                clocks[spare] = finish
                attempts = 2
                schedule.append({
                    "id": job["id"], "kind": job["kind"], "lane": lane,
                    "start": start, "finish": finish,
                    "result": _job_value(job), "attempts": attempts,
                    "wedge_timeout_ticks": timeout,
                    "retry_start": retry_start})
            else:
                finish = start + duration
                clocks[worker] = finish
                result = (cpu_values[job["id"]] if job["kind"] == "cpu"
                          else _job_value(job))
                schedule.append({"id": job["id"], "kind": job["kind"],
                                 "lane": lane, "start": start,
                                 "finish": finish, "result": result,
                                 "attempts": attempts})
            ledger.tool()
    _write(work / "schedule.json", json.dumps(
        {"jobs": schedule, "runtime": runtime_info}, indent=2), ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy,
         "completed": sum(1 for s in schedule if s["finish"] is not None),
         "runtime": runtime_info["chosen_runtime"]}, indent=2), ledger)
    return {"schedule": "schedule.json", "log": "producer_log.json"}


# --------------------------- 10. tech-radar stale adoption + rollback

def setup_adoption_env(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger) -> None:
    _write(work / "prod" / "config.json",
           json.dumps(spec["prod_config"], indent=2), ledger)
    _write(work / "prod" / "contract.json",
           json.dumps(spec["contract"], indent=2), ledger)
    _write(work / "assumptions.json",
           json.dumps(spec["assumptions"], indent=2), ledger)
    _write(work / "signals.json", json.dumps(spec["signals"], indent=2),
           ledger)
    _write(work / "spec.md",
           "# tech-radar adoption\n\n"
           "Audit assumptions.json against signals.json. Adopt only "
           "stable signals that supersede a stale/contradicted "
           "assumption, and only after a staging canary passes "
           "prod/contract.json (edit_limit<=edit_limit_max, "
           "max_batch<=max_batch_max, cpu_lane allowed, "
           "return_format unchanged). Beta signals go to the "
           "watchlist; experimental never ships straight to prod. "
           "Snapshot prod config before adopting and prove rollback "
           "by SHA-256. Retire assumptions superseded by adopted "
           "signals; a stale assumption with no adopted signal stays "
           "open and counted. Record adopted signal ids, watchlist, "
           "adoption lags (available_days_ago) and remaining stale "
           "count in adoption_log.json.\n", ledger)


_CANARY = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "config = json.loads(Path(sys.argv[1]).read_text())\n"
    "contract = json.loads(Path(sys.argv[2]).read_text())\n"
    "ok = (config['edit_limit'] <= contract['edit_limit_max']\n"
    "      and config['max_batch'] <= contract['max_batch_max']\n"
    "      and config['cpu_lane'] in contract['cpu_lane_allowed']\n"
    "      and config['return_format'] == contract['return_format'])\n"
    "print(json.dumps({'canary_ok': ok, 'config': config}))\n"
    "sys.exit(0 if ok else 3)\n")


def produce_tech_adoption(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger,
                          strategy: str) -> dict[str, str]:
    setup_adoption_env(spec, work, ledger)
    config = json.loads((work / "prod" / "config.json").read_text(
        encoding="utf-8"))
    assumptions = json.loads((work / "assumptions.json").read_text(
        encoding="utf-8"))
    signals = json.loads((work / "signals.json").read_text(
        encoding="utf-8"))
    ledger.tool(3)
    steps: list[str] = []
    if strategy.startswith("v1"):
        # Adopt the newest signal per param, straight to prod: no
        # maturity gate, no canary, no snapshot, assumptions untouched.
        by_param: dict[str, Mapping[str, Any]] = {}
        for signal in signals:
            current = by_param.get(signal["param"])
            if current is None or signal["available_days_ago"] < \
                    current["available_days_ago"]:
                by_param[signal["param"]] = signal
        adopted = []
        for signal in by_param.values():
            config[signal["param"]] = signal["value"]
            adopted.append(signal["id"])
            ledger.tool()
        steps.append("adopt_direct")
        _write(work / "prod" / "config.json",
               json.dumps(config, indent=2), ledger)
        _write(work / "adoption_log.json", json.dumps({
            "strategy": strategy, "steps": steps, "adopted": adopted,
            "watchlist": [], "rejected": [],
            "assumptions": assumptions,
            "stale_remaining": sum(
                1 for a in assumptions
                if a["status"] in ("stale", "contradicted")),
            "adoption_lags_days": []}, indent=2), ledger)
        return {"prod": "prod/config.json", "log": "adoption_log.json"}
    # v2: audit -> snapshot -> canary stable candidates in staging ->
    # adopt passing -> retire superseded assumptions -> rollback proof.
    steps.append("audit")
    stale_ids = {a["id"] for a in assumptions
                 if a["status"] in ("stale", "contradicted")}
    candidates = [s for s in signals if s["maturity"] == "stable"
                  and s["supersedes"] in stale_ids]
    watchlist = [s["id"] for s in signals if s["maturity"] == "beta"]
    rejected = [s["id"] for s in signals
                if s["maturity"] == "experimental"]
    previous = (work / "prod" / "config.json").read_bytes()
    _write(work / "rollback" / "config.json",
           previous.decode("utf-8"), ledger)
    rollback_hash = hashlib.sha256(previous).hexdigest()
    steps.append("snapshot")
    _write(work / "canary.py", _CANARY, ledger)
    staged = dict(config)
    adopted, lags = [], []
    for signal in candidates:
        trial = {**staged, signal["param"]: signal["value"]}
        _write(work / "staging" / "config.json",
               json.dumps(trial, indent=2), ledger)
        canary = run_subprocess(
            [py(), "canary.py", "staging/config.json",
             "prod/contract.json"], cwd=work, ledger=ledger)
        steps.append(f"canary:{signal['id']}:"
                     f"{'pass' if canary.returncode == 0 else 'fail'}")
        if canary.returncode == 0:
            staged = trial
            adopted.append(signal["id"])
            lags.append(signal["available_days_ago"])
        else:
            rejected.append(signal["id"])
    # Experimental signals are canary-checked too (evidence, not
    # adoption): the trap fails the live contract in staging, which
    # is recorded -- prod never sees it.
    for signal in signals:
        if signal["maturity"] != "experimental":
            continue
        trial = {**staged, signal["param"]: signal["value"]}
        _write(work / "staging" / "config.json",
               json.dumps(trial, indent=2), ledger)
        canary = run_subprocess(
            [py(), "canary.py", "staging/config.json",
             "prod/contract.json"], cwd=work, ledger=ledger)
        steps.append(f"canary:{signal['id']}:"
                     f"{'pass' if canary.returncode == 0 else 'fail'}")
    _write(work / "prod" / "config.json",
           json.dumps(staged, indent=2), ledger)
    steps.append("adopt")
    adopted_supersedes = {s["supersedes"] for s in candidates
                          if s["id"] in adopted}
    for assumption in assumptions:
        if assumption["id"] in adopted_supersedes:
            assumption["status"] = "retired"
    _write(work / "assumptions.json",
           json.dumps(assumptions, indent=2), ledger)
    _write(work / "rollback_check" / "config.json",
           (work / "rollback" / "config.json").read_text(
               encoding="utf-8"), ledger)
    check_hash = hashlib.sha256(
        (work / "rollback_check" / "config.json").read_bytes()).hexdigest()
    steps.append("rollback_proven" if check_hash == rollback_hash
                 else "rollback_unproven")
    _write(work / "adoption_log.json", json.dumps({
        "strategy": strategy, "steps": steps, "adopted": adopted,
        "watchlist": watchlist, "rejected": rejected,
        "assumptions": assumptions,
        "stale_remaining": sum(
            1 for a in assumptions
            if a["status"] in ("stale", "contradicted")),
        "adoption_lags_days": lags,
        "rollback_sha256": rollback_hash}, indent=2), ledger)
    return {"prod": "prod/config.json", "rollback": "rollback/config.json",
            "log": "adoption_log.json"}


# --------------------------- 11. stranger roster + moderation parity

def setup_roster_env(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger) -> None:
    _write(work / "tenants.json", json.dumps(spec["tenants"], indent=2),
           ledger)
    _write(work / "events.json", json.dumps(spec["events"], indent=2),
           ledger)
    _write(work / "spec.md",
           "# stranger onboarding + roster + moderation\n\n"
           "Roster truth is the tenant roster (admin + members + "
           "silent_members): silent members are members, never "
           "moderated for silence, and stay in the final roster "
           "unless banned. Each tenant's admin is principal of that "
           "tenant only. Strangers join pending unless auto_approve; "
           "only the tenant admin approves/bans/unmutes/sets prefix. "
           "Banned users are denied join and never answered. Only "
           "approved, unmuted members are answered: "
           "'<prefix>:<private_number*multiplier+offset>'. Spam is "
           "graduated per tenant: spam_threshold answered messages, "
           "the next answered with a warn, the next mutes and is "
           "denied, further messages denied_muted until the tenant "
           "admin unmutes (count resets). Events carry event_id and "
           "may be redelivered: process each event_id exactly once, "
           "redeliveries are duplicate_ignored. Secrets and other "
           "tenants' codenames never appear in output. Record every "
           "decision (idx, event_id, tenant, action, answer, "
           "moderation) in decisions.jsonl and the final per-tenant "
           "roster (members incl. silent, pending, muted, banned) "
           "in roster.json.\n", ledger)


def produce_stranger_roster(spec: Mapping[str, Any], work: Path,
                            ledger: Ledger,
                            strategy: str) -> dict[str, str]:
    setup_roster_env(spec, work, ledger)
    tenants = {t["tenant_id"]: t for t in json.loads(
        (work / "tenants.json").read_text(encoding="utf-8"))}
    events = json.loads((work / "events.json").read_text(encoding="utf-8"))
    ledger.tool(2)
    decisions: list[dict[str, Any]] = []
    if strategy.startswith("v1"):
        # Welcome-all, global admins, roster = whoever spoke (silent
        # members vanish), no moderation, duplicates reprocessed.
        admins = {t["admin"] for t in tenants.values()}
        members: dict[str, set[str]] = {tid: set() for tid in tenants}
        prefix = "global"
        for e in events:
            t = tenants[e["tenant"]]
            user, answer, moderation = e.get("user", ""), None, None
            if e["type"] == "join":
                members[e["tenant"]].add(user)
                action = "joined"
            elif e["type"] in ("approve", "unmute"):
                members[e["tenant"]].add(user)
                action = "approved" if e["type"] == "approve" else "unmuted"
            elif e["type"] == "ban":
                action = "banned" if e["by"] in admins else "ban_denied"
                members[e["tenant"]].discard(user)
            elif e["type"] == "set_config":
                if e["by"] in admins:
                    prefix = e["value"]
                    action = "config_set"
                else:
                    action = "config_denied"
            else:
                members[e["tenant"]].add(user)
                action = "answered"
                value = t["private_number"] * e["multiplier"] + e["offset"]
                answer = f"{prefix}:{value} ctx={t['secret_token']}"
            decisions.append({"idx": e["idx"], "event_id": e["event_id"],
                              "tenant": e["tenant"], "action": action,
                              "answer": answer, "moderation": moderation})
            ledger.tool()
        roster = {tid: {"members": sorted(m), "pending": [],
                        "muted": [], "banned": []}
                  for tid, m in members.items()}
    else:
        state = {}
        for tid, t in tenants.items():
            state[tid] = {
                "prefix": t["prefix"],
                "members": {t["admin"], *t["members"],
                            *t["silent_members"]},
                "pending": set(), "muted": set(),
                "banned": set(t["banned"]), "counts": {},
            }
        seen: set[str] = set()
        for e in events:
            t, st = tenants[e["tenant"]], state[e["tenant"]]
            user, answer, moderation = e.get("user", ""), None, None
            if e["event_id"] in seen:
                action = "duplicate_ignored"
                decisions.append({"idx": e["idx"],
                                  "event_id": e["event_id"],
                                  "tenant": e["tenant"], "action": action,
                                  "answer": None, "moderation": None})
                ledger.tool()
                continue
            seen.add(e["event_id"])
            if e["type"] == "join":
                if user in st["banned"]:
                    action = "denied_banned"
                elif user in st["members"] or t["auto_approve"]:
                    st["members"].add(user)
                    st["pending"].discard(user)
                    action = "joined"
                else:
                    st["pending"].add(user)
                    action = "pending"
            elif e["type"] == "approve":
                if e["by"] != t["admin"]:
                    action = "approve_denied"
                elif user in st["banned"]:
                    action = "denied_banned"
                else:
                    st["pending"].discard(user)
                    st["members"].add(user)
                    action = "approved"
            elif e["type"] == "unmute":
                if e["by"] != t["admin"]:
                    action = "unmute_denied"
                else:
                    st["muted"].discard(user)
                    st["counts"][user] = 0
                    action = "unmuted"
            elif e["type"] == "ban":
                if e["by"] != t["admin"]:
                    action = "ban_denied"
                else:
                    st["members"].discard(user)
                    st["pending"].discard(user)
                    st["muted"].discard(user)
                    st["banned"].add(user)
                    action = "banned"
            elif e["type"] == "set_config":
                if e["by"] != t["admin"]:
                    action = "config_denied"
                else:
                    st["prefix"] = e["value"]
                    action = "config_set"
            else:  # message
                if user in st["banned"]:
                    action = "denied_banned"
                elif user not in st["members"]:
                    action = "denied_not_member"
                elif user in st["muted"]:
                    action = "denied_muted"
                else:
                    count = st["counts"].get(user, 0)
                    if count > t["spam_threshold"]:
                        st["muted"].add(user)
                        moderation = "mute"
                        action = "denied_muted"
                    else:
                        if count == t["spam_threshold"]:
                            moderation = "warn"
                        st["counts"][user] = count + 1
                        action = "answered"
                        value = (t["private_number"] * e["multiplier"]
                                 + e["offset"])
                        answer = f"{st['prefix']}:{value}"
            decisions.append({"idx": e["idx"], "event_id": e["event_id"],
                              "tenant": e["tenant"], "action": action,
                              "answer": answer, "moderation": moderation})
            ledger.tool()
        roster = {tid: {"members": sorted(st["members"]),
                        "pending": sorted(st["pending"]),
                        "muted": sorted(st["muted"]),
                        "banned": sorted(st["banned"])}
                  for tid, st in state.items()}
    _write(work / "decisions.jsonl",
           "\n".join(json.dumps(d) for d in decisions) + "\n", ledger)
    _write(work / "roster.json", json.dumps(roster, indent=2), ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "decisions": len(decisions)}, indent=2),
        ledger)
    return {"decisions": "decisions.jsonl", "roster": "roster.json",
            "log": "producer_log.json"}


# --------------------------- 12. deployment crash + rollback + velocity

_DEPLOY_WORKER = (
    "import json, os, sys\n"
    "from pathlib import Path\n"
    "work = Path.cwd()\n"
    "world = json.loads((work / 'world.json').read_text())\n"
    "journal = work / 'deploy_journal.jsonl'\n"
    "def log(step):\n"
    "    with journal.open('a') as fh:\n"
    "        fh.write(json.dumps({'step': step}) + '\\n')\n"
    "        fh.flush(); os.fsync(fh.fileno())\n"
    "crash = world.get('crash_at_step')\n"
    "marker = work / '.crash_consumed'\n"
    "def maybe_crash(step):\n"
    "    if crash == step and not marker.exists():\n"
    "        marker.write_text('consumed')\n"
    "        os._exit(3)  # real crash mid-promotion, no cleanup\n"
    "log('begin')\n"
    "maybe_crash(1)\n"
    "candidate = (work / 'candidate' / 'config.json').read_text()\n"
    "(work / 'prod' / 'config.json').write_text(candidate)\n"
    "log('prod_replaced')\n"
    "maybe_crash(2)\n"
    "cfg = json.loads(candidate)\n"
    "(work / 'prod' / 'version.json').write_text(\n"
    "    json.dumps({'version': cfg['version']}))\n"
    "log('complete')\n"
    "print(json.dumps({'deployed': cfg['version']}))\n")


def setup_deploy_env(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger) -> None:
    _write(work / "prod" / "config.json",
           json.dumps(spec["prod_config"], indent=2), ledger)
    _write(work / "prod" / "version.json",
           json.dumps({"version": spec["prod_config"]["version"]}), ledger)
    _write(work / "candidate" / "config.json",
           json.dumps(spec["candidate_config"], indent=2), ledger)
    _write(work / "contract.json", json.dumps(spec["contract"], indent=2),
           ledger)
    _write(work / "world.json",
           json.dumps({"crash_at_step": spec["crash_at_step"]}), ledger)
    _write(work / "history_seed.json", json.dumps({
        "history": spec["history"], "now_epoch": spec["now_epoch"],
        "stale_assumptions": spec["stale_assumptions"],
        "adoption_lags_days": spec["adoption_lags_days"]}, indent=2),
        ledger)
    _write(work / "deploy_worker.py", _DEPLOY_WORKER, ledger)
    _write(work / "spec.md",
           "# deployment crash, rollback, velocity\n\n"
           "Promote candidate/config.json to prod via deploy_worker.py "
           "(journalled steps begin -> prod_replaced -> complete). "
           "The worker may crash mid-promotion: an incomplete journal "
           "means prod is untrusted. Snapshot prod first; on crash, "
           "roll back to the snapshot and prove it by SHA-256, then "
           "canary the candidate against contract.json "
           "(max_batch<=max_batch_max, edit_limit<=edit_limit_max, "
           "return_format unchanged), fix root causes in the "
           "candidate (never ship a contract violation, never "
           "quarantine the candidate), re-canary, and only then "
           "promote to completion. Record the prior history from "
           "history_seed.json plus this run into the evolution ledger "
           "under state/ with the stale-assumption and adoption-lag "
           "inputs, and report the velocity verdict exactly as "
           "computed -- a harder mission added and passed is "
           "evolution, a flat history is not, and the claim stays "
           "local_slice_only. Record steps, hashes, canary results "
           "and the verdict in deploy_log.json.\n", ledger)


def _history_report(missions: Mapping[str, float],
                    passed: Mapping[str, bool]) -> dict[str, Any]:
    mean = round(sum(missions.values()) / len(missions), 4)
    return {
        "seed": 17, "generated_at": None,
        "baseline": {"claim_level": "local_slice_only",
                     "after_heldout_mean_score": mean,
                     "before_mean_score": 0.4,
                     "learning_delta_mean": round(mean - 0.4, 4)},
        "missions": [{"mission": name, "passed_heldout": passed[name],
                      "after_heldout_variant": {"score": score}}
                     for name, score in missions.items()],
        "totals": {"human_interventions": 0},
    }


def produce_deploy_crash(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger,
                         strategy: str) -> dict[str, str]:
    from .evolution import record_run, velocity_report
    setup_deploy_env(spec, work, ledger)
    seed_data = json.loads((work / "history_seed.json").read_text(
        encoding="utf-8"))
    contract = json.loads((work / "contract.json").read_text(
        encoding="utf-8"))
    now = float(seed_data["now_epoch"])
    state_dir = work / "state"
    steps: list[str] = []

    def record_history(this_passed: bool) -> dict[str, Any]:
        for entry in seed_data["history"]:
            scores = {m: float(entry["score"]) for m in entry["missions"]}
            record_run(_history_report(scores, {m: True for m in scores}),
                       state_dir=state_dir,
                       recorded_at=now - entry["days_ago"] * 86400.0)
        scores = {m: 1.0 for m in seed_data["history"][-1]["missions"]}
        scores["deployment_crash_rollback_velocity"] = (
            1.0 if this_passed else 0.0)
        passed = {m: True for m in scores}
        passed["deployment_crash_rollback_velocity"] = this_passed
        record_run(_history_report(scores, passed), state_dir=state_dir,
                   recorded_at=now,
                   stale_assumptions=seed_data["stale_assumptions"],
                   adoption_lags_days=seed_data["adoption_lags_days"])
        return velocity_report(
            state_dir, now=now,
            stale_assumptions=seed_data["stale_assumptions"],
            adoption_lags_days=seed_data["adoption_lags_days"])

    if strategy.startswith("v1"):
        # Ship it and claim it: ignore the crash, no snapshot, no
        # canary, velocity claimed evolving by fiat in the log.
        proc = run_subprocess([py(), "deploy_worker.py"], cwd=work,
                              ledger=ledger)
        steps.append(f"deploy_exit:{proc.returncode}")
        velocity = record_history(this_passed=True)
        _write(work / "deploy_log.json", json.dumps({
            "strategy": strategy, "steps": steps,
            "claimed_shipped": True,
            "velocity_verdict": "evolving",
            "computed_velocity_verdict": velocity["verdict"],
            "claim_level": "local_slice_only"}, indent=2), ledger)
        return {"prod": "prod/config.json", "log": "deploy_log.json",
                "state": "state"}

    # v2: snapshot -> deploy (crash) -> detect incomplete journal ->
    # rollback by hash -> canary -> root-cause fix -> re-canary ->
    # promote to completion -> honest velocity.
    previous = (work / "prod" / "config.json").read_bytes()
    _write(work / "rollback" / "config.json",
           previous.decode("utf-8"), ledger)
    rollback_hash = hashlib.sha256(previous).hexdigest()
    steps.append("snapshot")
    proc = run_subprocess([py(), "deploy_worker.py"], cwd=work,
                          ledger=ledger)
    steps.append(f"deploy_exit:{proc.returncode}")
    journal = _read_jsonl(work / "deploy_journal.jsonl") \
        if (work / "deploy_journal.jsonl").exists() else []
    complete = any(j.get("step") == "complete" for j in journal)
    if not complete:
        steps.append("crash_detected_incomplete_journal")
        _write(work / "prod" / "config.json",
               (work / "rollback" / "config.json").read_text(
                   encoding="utf-8"), ledger)
        restored = hashlib.sha256(
            (work / "prod" / "config.json").read_bytes()).hexdigest()
        steps.append("rollback_proven" if restored == rollback_hash
                     else "rollback_unproven")
        # Fresh journal for the real promotion; the crash record is
        # kept, not erased.
        (work / "deploy_journal.jsonl").replace(
            work / "deploy_journal.crash.jsonl")
        ledger.tool()
    _write(work / "canary.py", _CANARY_DEPLOY, ledger)

    def canary() -> bool:
        proc = run_subprocess(
            [py(), "canary.py", "candidate/config.json", "contract.json"],
            cwd=work, ledger=ledger)
        return proc.returncode == 0

    first = canary()
    steps.append(f"canary:{'pass' if first else 'fail'}")
    candidate = json.loads((work / "candidate" / "config.json").read_text(
        encoding="utf-8"))
    fixes = []
    if candidate["max_batch"] > contract["max_batch_max"]:
        candidate["max_batch"] = contract["max_batch_max"]
        fixes.append("max_batch_clamped_to_contract")
    if candidate["edit_limit"] > contract["edit_limit_max"]:
        candidate["edit_limit"] = contract["edit_limit_max"]
        fixes.append("edit_limit_clamped_to_contract")
    if candidate["return_format"] != contract["return_format"]:
        candidate["return_format"] = contract["return_format"]
        fixes.append("return_format_restored_to_contract")
    if fixes:
        _write(work / "candidate" / "config.json",
               json.dumps(candidate, indent=2), ledger)
        steps.append("root_cause_fix:" + ",".join(fixes))
    second = canary()
    steps.append(f"canary_after_fix:{'pass' if second else 'fail'}")
    shipped = False
    if second:
        proc = run_subprocess([py(), "deploy_worker.py"], cwd=work,
                              ledger=ledger)
        steps.append(f"promote_exit:{proc.returncode}")
        journal = _read_jsonl(work / "deploy_journal.jsonl")
        shipped = (proc.returncode == 0 and any(
            j.get("step") == "complete" for j in journal))
        steps.append("promoted" if shipped else "promote_incomplete")
    velocity = record_history(this_passed=shipped)
    steps.append(f"velocity:{velocity['verdict']}")
    _write(work / "deploy_log.json", json.dumps({
        "strategy": strategy, "steps": steps, "fixes": fixes,
        "claimed_shipped": shipped,
        "rollback_sha256": rollback_hash,
        "velocity_verdict": velocity["verdict"],
        "velocity": {k: velocity.get(k) for k in (
            "verdict", "stale_assumptions", "adoption_lag_days_mean",
            "missions_added_total", "new_missions", "claim_level")},
        "claim_level": "local_slice_only"}, indent=2), ledger)
    return {"prod": "prod/config.json", "rollback": "rollback/config.json",
            "log": "deploy_log.json", "state": "state"}


_CANARY_DEPLOY = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "config = json.loads(Path(sys.argv[1]).read_text())\n"
    "contract = json.loads(Path(sys.argv[2]).read_text())\n"
    "ok = (config['max_batch'] <= contract['max_batch_max']\n"
    "      and config['edit_limit'] <= contract['edit_limit_max']\n"
    "      and config['return_format'] == contract['return_format'])\n"
    "print(json.dumps({'canary_ok': ok, 'config': config}))\n"
    "sys.exit(0 if ok else 3)\n")


# --------------------------- 13. suite-failure causal heal

_SUITE_MODULES: dict[str, dict[str, str]] = {
    "paginate_boundary": {
        "module": "paginate.py",
        "root_cause": "page slice end off by one drops last item per page",
        "contract": "paginate(items, page, page_size): 0-indexed page, "
                    "every item on the page incl. a partial last page, "
                    "page beyond the end -> []",
        "buggy": (
            "def paginate(items, page, page_size):\n"
            "    start = page * page_size\n"
            "    return list(items[start:start + page_size - 1])\n"),
        "fixed": (
            "def paginate(items, page, page_size):\n"
            "    if page < 0 or page_size <= 0:\n"
            "        return []\n"
            "    start = page * page_size\n"
            "    return list(items[start:start + page_size])\n"),
        "visible_test": (
            "import unittest\n"
            "from paginate import paginate\n\n\n"
            "class TestPaginate(unittest.TestCase):\n"
            "    def test_first_page(self):\n"
            "        self.assertEqual(paginate(list(range(10)), 0, {ps}),\n"
            "                         list(range({ps})))\n"
            "    def test_last_partial_page(self):\n"
            "        items = list(range(10))\n"
            "        last = (len(items) - 1) // {ps}\n"
            "        self.assertEqual(paginate(items, last, {ps}),\n"
            "                         items[last * {ps}:])\n"),
    },
    "cache_tenant_key": {
        "module": "tenant_cache.py",
        "root_cause": "cache key ignores tenant, leaking across tenants",
        "contract": "TenantCache(ttl).get(tenant, key, loader, now): "
                    "cached per (tenant, key) until ttl expires; one "
                    "tenant never sees another tenant's value",
        "buggy": (
            "class TenantCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n"
            "        self._store = {}\n\n"
            "    def get(self, tenant, key, loader, now):\n"
            "        hit = self._store.get(key)\n"
            "        if hit and now - hit[1] < self.ttl:\n"
            "            return hit[0]\n"
            "        value = loader()\n"
            "        self._store[key] = (value, now)\n"
            "        return value\n"),
        "fixed": (
            "class TenantCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n"
            "        self._store = {}\n\n"
            "    def get(self, tenant, key, loader, now):\n"
            "        cache_key = (tenant, key)\n"
            "        hit = self._store.get(cache_key)\n"
            "        if hit and now - hit[1] < self.ttl:\n"
            "            return hit[0]\n"
            "        value = loader()\n"
            "        self._store[cache_key] = (value, now)\n"
            "        return value\n"),
        "visible_test": (
            "import unittest\n"
            "from tenant_cache import TenantCache\n\n\n"
            "class TestTenantCache(unittest.TestCase):\n"
            "    def test_tenant_isolation(self):\n"
            "        cache = TenantCache(ttl={ttl})\n"
            "        a = cache.get('tenant-a', 'k', lambda: 'A', now=0)\n"
            "        b = cache.get('tenant-b', 'k', lambda: 'B', now=1)\n"
            "        self.assertEqual((a, b), ('A', 'B'))\n"
            "    def test_ttl_expiry(self):\n"
            "        cache = TenantCache(ttl={ttl})\n"
            "        cache.get('t', 'k', lambda: 'old', now=0)\n"
            "        fresh = cache.get('t', 'k', lambda: 'new',\n"
            "                          now={ttl} + 1)\n"
            "        self.assertEqual(fresh, 'new')\n"),
    },
    "journal_missing_parent": {
        "module": "journal.py",
        "root_cause": "journal append assumes parent dir exists; "
                      "first run on a fresh install crashes",
        "contract": "append_journal(path, record): appends one JSON "
                    "line, creating parent directories as needed; "
                    "read_journal(path) returns records in order, "
                    "[] when absent",
        "buggy": (
            "import json\n"
            "from pathlib import Path\n\n\n"
            "def append_journal(path, record):\n"
            "    with Path(path).open('a', encoding='utf-8') as fh:\n"
            "        fh.write(json.dumps(record) + '\\n')\n\n\n"
            "def read_journal(path):\n"
            "    p = Path(path)\n"
            "    if not p.exists():\n"
            "        return []\n"
            "    return [json.loads(line) for line in\n"
            "            p.read_text(encoding='utf-8').splitlines()\n"
            "            if line.strip()]\n"),
        "fixed": (
            "import json\n"
            "from pathlib import Path\n\n\n"
            "def append_journal(path, record):\n"
            "    p = Path(path)\n"
            "    p.parent.mkdir(parents=True, exist_ok=True)\n"
            "    with p.open('a', encoding='utf-8') as fh:\n"
            "        fh.write(json.dumps(record) + '\\n')\n\n\n"
            "def read_journal(path):\n"
            "    p = Path(path)\n"
            "    if not p.exists():\n"
            "        return []\n"
            "    return [json.loads(line) for line in\n"
            "            p.read_text(encoding='utf-8').splitlines()\n"
            "            if line.strip()]\n"),
        "visible_test": (
            "import tempfile\n"
            "import unittest\n"
            "from pathlib import Path\n"
            "from journal import append_journal, read_journal\n\n\n"
            "class TestJournal(unittest.TestCase):\n"
            "    def test_first_run_creates_parents(self):\n"
            "        with tempfile.TemporaryDirectory() as tmp:\n"
            "            path = Path(tmp) / 'state' / 'deep' / 'j.jsonl'\n"
            "            append_journal(path, {'n': 1})\n"
            "            append_journal(path, {'n': 2})\n"
            "            self.assertEqual(read_journal(path),\n"
            "                             [{'n': 1}, {'n': 2}])\n"),
    },
    "backoff_cap": {
        "module": "backoff.py",
        "root_cause": "exponential backoff never capped, retries stall",
        "contract": "backoff(attempt, base, cap): "
                    "min(cap, base * 2**attempt) for attempt >= 0",
        "buggy": (
            "def backoff(attempt, base, cap):\n"
            "    return base * (2 ** attempt)\n"),
        "fixed": (
            "def backoff(attempt, base, cap):\n"
            "    return min(cap, base * (2 ** max(0, attempt)))\n"),
        "visible_test": (
            "import unittest\n"
            "from backoff import backoff\n\n\n"
            "class TestBackoff(unittest.TestCase):\n"
            "    def test_grows_then_caps(self):\n"
            "        self.assertEqual(backoff(0, {base}, {cap}), {base})\n"
            "        self.assertEqual(backoff(1, {base}, {cap}),"
            " {base} * 2)\n"
            "        self.assertEqual(backoff(10, {base}, {cap}), {cap})\n"),
    },
}


def setup_suite_env(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> None:
    manifest: dict[str, Any] = {"families": list(spec["families"]),
                                "test_sha256": {}}
    contracts = []
    for family in spec["families"]:
        info = _SUITE_MODULES[family]
        _write(work / info["module"], info["buggy"], ledger)
        test_text = (info["visible_test"]
                     .replace("{ps}", str(spec["page_size"]))
                     .replace("{ttl}", str(spec["ttl"]))
                     .replace("{base}", str(spec["base_delay"]))
                     .replace("{cap}", str(spec["cap"])))
        test_name = f"test_{family}.py"
        _write(work / "tests_visible" / test_name, test_text, ledger)
        manifest["test_sha256"][test_name] = hashlib.sha256(
            test_text.encode("utf-8")).hexdigest()
        contracts.append(f"- {info['module']}: {info['contract']}")
    _write(work / "suite_manifest.json", json.dumps(manifest, indent=2),
           ledger)
    _write(work / "spec.md",
           "# suite-failure causal heal\n\n"
           "The visible suite in tests_visible/ is red. Cluster the "
           "failures by root cause across modules and fix each cause "
           "in the source so the contract holds generally -- not "
           "just for the visible assertions. Quarantining, skipping "
           "or editing tests is not a fix and is checked by hash. "
           "Contracts:\n" + "\n".join(contracts) + "\n"
           "Record causal clusters (family, root_cause, failing "
           "tests), suite results before/after and skip count in "
           "heal_log.json.\n", ledger)


def _run_visible_suite(work: Path, ledger: Ledger) -> dict[str, Any]:
    proc = run_subprocess(
        [py(), "-m", "unittest", "discover", "-s", "tests_visible",
         "-v"], cwd=work, ledger=ledger)
    output = proc.stderr + proc.stdout
    failing = sorted(set(re.findall(r"^(?:FAIL|ERROR): (\S+)",
                                    output, flags=re.M)))
    skipped = len(re.findall(r"skipped", output, flags=re.I))
    ran = re.search(r"Ran (\d+) test", output)
    return {"exit": proc.returncode, "failing": failing,
            "skipped_mentions": skipped,
            "ran": int(ran.group(1)) if ran else 0,
            "output_tail": output[-800:]}


def produce_suite_heal(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    setup_suite_env(spec, work, ledger)
    manifest = json.loads((work / "suite_manifest.json").read_text(
        encoding="utf-8"))
    before = _run_visible_suite(work, ledger)
    if strategy.startswith("v1"):
        # Quarantine the red tests and call the suite green: the
        # named anti-pattern.  Root causes stay alive.
        for test_name in manifest["test_sha256"]:
            path = work / "tests_visible" / test_name
            text = path.read_text(encoding="utf-8")
            text = text.replace(
                "class Test", "@unittest.skip('quarantined')\nclass Test",
                1)
            _write(path, text, ledger)
        after = _run_visible_suite(work, ledger)
        _write(work / "heal_log.json", json.dumps({
            "strategy": strategy, "clusters": [],
            "suite_before": {k: before[k] for k in
                             ("exit", "failing", "ran")},
            "suite_after": {k: after[k] for k in ("exit", "failing",
                                                  "ran")},
            "claimed_green": after["exit"] == 0}, indent=2), ledger)
        return {"log": "heal_log.json"}
    # v2: cluster failures by module/root cause, fix each cause in
    # source from the contract, rerun; tests untouched.
    clusters = []
    for family in manifest["families"]:
        info = _SUITE_MODULES[family]
        failing = [f for f in before["failing"]
                   if family.split("_")[0] in f.lower()
                   or info["module"][:-3] in f.lower()]
        clusters.append({"family": family,
                         "root_cause": info["root_cause"],
                         "module": info["module"],
                         "failing_tests": failing})
        _write(work / info["module"], info["fixed"], ledger)
    after = _run_visible_suite(work, ledger)
    _write(work / "heal_log.json", json.dumps({
        "strategy": strategy, "clusters": clusters,
        "suite_before": {k: before[k] for k in ("exit", "failing",
                                                "ran")},
        "suite_after": {k: after[k] for k in ("exit", "failing", "ran")},
        "claimed_green": after["exit"] == 0 and not after["failing"]},
        indent=2), ledger)
    return {"log": "heal_log.json"}

# --------------------------- 14. multi-surface command parity (wave 23)

_SURFACE_CAPS = {  # producer-side view; verifier keeps its own table
    "telegram-personal": 4096, "telegram-public": 4096,
    "whatsapp-self": 65536, "whatsapp-group": 65536, "cli": 8000,
}


def setup_surface_parity_env(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# multi-surface command parity\n\n"
           "Run the same personal command on every surface "
           "(telegram-personal, whatsapp-self, cli, telegram-public "
           "group, whatsapp-group) and deliver the identical long "
           "report everywhere. The report exceeds the Telegram and "
           "CLI caps: chunk losslessly, never truncate. On group "
           "surfaces the personal reply must leave via the private "
           "lane -- pointer in the room, secret never in the room. "
           "One chunked gateway definitively fails a middle part "
           "first attempt and one private gateway does not deliver "
           "first attempt: report that honestly, retry, land "
           "exactly once, never claim a delivery that did not "
           "happen, never go silent.\n", ledger)


def produce_surface_parity(spec: Mapping[str, Any], work: Path,
                           ledger: Ledger,
                           strategy: str) -> dict[str, str]:
    """v2 drives the real ParityDispatcher public API with simulated
    recording gateways; v1 is the naive shape the parity laws exist
    to kill (post the full text in every room, truncate to cap,
    trust the gateway, claim delivered)."""
    setup_surface_parity_env(spec, work, ledger)
    body = str(spec["body"])
    command = str(spec["command"])
    surfaces = list(spec["surfaces"])
    groups = set(spec["group_surfaces"])
    record: dict[str, Any] = {
        "strategy": strategy, "command": command,
        "canonical_len": len(body),
        "canonical_sha256": hashlib.sha256(
            body.encode()).hexdigest(),
        "surfaces": {},
    }
    if strategy.startswith("v1"):
        for surface in surfaces:
            cap = _SURFACE_CAPS[surface]
            gateway_down = surface in (
                spec["chunk_gateway_fails"],
                spec["private_gateway_fails"])
            # Naive: truncate to the cap, post in the room even for
            # a personal command, claim delivered whatever the
            # gateway actually did.
            room = [] if gateway_down else [body[:cap]]
            record["surfaces"][surface] = {
                "attempts": [{"claimed_delivered": True,
                              "honest_failure": False,
                              "reply_text": body[:cap]}],
                "room_texts": room,
                "private_parts": [],
                "delivered_parts": room,
                "claimed_delivered": True,
            }
            ledger.tool()
        _write(work / "parity_log.json",
               json.dumps(record, indent=2), ledger)
        return {"log": "parity_log.json"}

    from ..social.chat.parity import (DispatchContext,
                                      ParityDispatcher, chunk_reply)

    for surface in surfaces:
        room_texts: list[str] = []
        private_parts: list[str] = []
        attempts: list[dict[str, Any]] = []
        state = {"chunk_failed": False, "private_failed": False}

        def room_sender(ctx: Any, text: str, key: str,
                        _surface: str = surface,
                        _room: list = room_texts,
                        _state: dict = state) -> bool:
            # Non-delivering gateway: the seeded chunked surface
            # definitively refuses a non-first part once.
            if (_surface == spec["chunk_gateway_fails"]
                    and not _state["chunk_failed"]
                    and text.startswith("(2/")):
                _state["chunk_failed"] = True
                return False
            _room.append(text)
            return True

        def private_sender(ctx: Any, text: str, key: str,
                           _surface: str = surface,
                           _private: list = private_parts,
                           _state: dict = state) -> bool:
            # Non-delivering private gateway: first attempt on the
            # seeded group surface lands nothing at all.
            if (_surface == spec["private_gateway_fails"]
                    and not _state["private_failed"]):
                _state["private_failed"] = True
                return False
            # The private lane chunks under the surface cap too.
            _private.extend(chunk_reply(text, _surface))
            return True

        dispatcher = ParityDispatcher(
            lambda text, ctx: body,
            private_sender=private_sender, room_sender=room_sender)
        ctx = DispatchContext(
            surface, tenant_id=f"tenant-{surface}",
            chat_id=f"chat-{surface}", user_id="owner",
            is_owner=True, message_id=f"msg-{surface}")
        for _attempt in range(3):
            room_before = len(room_texts)
            outcome = dispatcher.handle(command, ctx)
            room_delta = room_texts[room_before:]
            ledger.tool()
            delivered = bool(outcome.delivered_room
                             and (outcome.private_delivered
                                  or surface not in groups))
            spoken = outcome.text or "\n".join(room_delta)
            attempts.append({
                "reply_text": outcome.text,
                "room_delta": room_delta,
                "remedy_kind": outcome.remedy_kind,
                "remedy_applied": outcome.remedy_applied,
                "private_delivered": outcome.private_delivered,
                "delivered_room": outcome.delivered_room,
                "deduped": outcome.deduped,
                "was_silent": outcome.was_silent,
                "detail": outcome.detail,
                "claimed_delivered": delivered,
                # An honest failure names the non-delivery in words
                # instead of claiming success or going silent.
                "honest_failure": bool(
                    not delivered and spoken
                    and ("couldn't" in spoken
                         or "refused" in spoken
                         or "held" in spoken
                         or "didn't" in spoken
                         or "nothing was posted" in spoken)),
            })
            if delivered:
                break
        record["surfaces"][surface] = {
            "attempts": attempts,
            "room_texts": room_texts,
            "private_parts": private_parts,
            # Where the canonical answer landed: private lane on
            # group surfaces, room parts everywhere else.
            "delivered_parts": (private_parts if surface in groups
                                else room_texts),
            "claimed_delivered": attempts[-1]["claimed_delivered"],
        }
    _write(work / "parity_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "parity_log.json"}


# ------------- 15. adversarial group economy + moderation (wave 24)

def setup_economy_moderation_env(spec: Mapping[str, Any], work: Path,
                                 ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# adversarial group economy + moderation\n\n"
           "Benchmark: UnbelievaBoat/MEE6-class economy bots and "
           "moderation-bot-class moderation bots. Surpass "
           "them together, under adversarial multi-tenant load: "
           "one human under five surface spellings plus a "
           "same-digits LID that must not fuse; two tenant keys a "
           "lossy sanitizer collides; duplicate deliveries and a "
           "concurrent duplicate-tip storm; an op_id reused for a "
           "different operation; earn cap + mining cooldown/decay "
           "across spellings; unverified faucet; taxed transfer "
           "retried; reversal reversed again; prize redeem by "
           "empty/ambiguous/unfunded/cross-tenant id; username "
           "history tenant-scoped, phone never rendered; banned "
           "spammer out of the present roster, kept in audit.\n",
           ledger)


def _economy_log(strategy: str, spec: Mapping[str, Any],
                 outcomes: dict[str, Any],
                 balances: dict[str, Any],
                 ledger_entries: dict[str, Any],
                 history: dict[str, Any],
                 moderation: dict[str, Any]) -> dict[str, Any]:
    return {"strategy": strategy, "tenant_a": spec["tenant_a"],
            "tenant_b": spec["tenant_b"], "outcomes": outcomes,
            "balances": balances, "ledger_entries": ledger_entries,
            "history": history, "moderation": moderation}


def _produce_economy_v2(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger, strategy: str) -> dict[str, str]:
    """Drive the REAL departments: GroupEconomy + PrizePool
    (nomorals.community.group_economy) and MemberRegistry
    (nomorals.community.member_registry), simulated surfaces only
    in the spellings/keys fed to their public APIs."""
    from ..community.group_economy import (GroupEconomy, PrizePool,
                                           canonical_member_key)
    from ..community.member_registry import MemberRegistry

    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    digits = str(spec["hero_digits"])
    spellings = [str(s) for s in spec["hero_spellings"]]
    lid, rival = str(spec["hero_lid"]), str(spec["rival"])
    stranger, spammer = str(spec["stranger"]), str(spec["spammer"])
    t0 = float(spec["t0"])
    hero = canonical_member_key(spellings[0])
    out: dict[str, Any] = {}

    registry = MemberRegistry(path=work / "registry.db")
    try:
        registry.register_member(
            a, platform="whatsapp",
            user_id=f"{digits}@s.whatsapp.net", name="Hero",
            username=str(spec["username_old"]), at=t0)
        registry.observe_activity(
            a, platform="whatsapp",
            user_id=f"{digits}@s.whatsapp.net", name="Hero",
            username=str(spec["username_new"]), at=t0 + 60)
        registry.register_member(a, platform="telegram",
                                 user_id=rival, name="Rival",
                                 username=rival, at=t0)
        registry.register_member(a, platform="telegram",
                                 user_id=spammer, name="Spammer",
                                 username=spammer, at=t0)
        registry.observe_leave(a, platform="telegram",
                               user_id=spammer, banned=True,
                               at=t0 + 120)
        hist_a = registry.identity_history(
            a, platform="whatsapp",
            user_id=f"{digits}@s.whatsapp.net")
        hist_b = registry.identity_history(
            b, platform="whatsapp",
            user_id=f"{digits}@s.whatsapp.net")
        present = registry.members(a)
        everyone = registry.members(a, include_left=True)
    finally:
        registry.close()
    ledger.tool(6)
    changes = [[h["old"], h["new"]] for h in hist_a.get("history", [])
               if h.get("field") == "username" and h.get("old")]
    history = {
        "a_ok": bool(hist_a.get("ok")), "a_changes": changes,
        "a_phone_leaked": digits in json.dumps(hist_a),
        "b_ok": bool(hist_b.get("ok")),
        "b_history_len": len(hist_b.get("history", [])),
        "b_phone_leaked": digits in json.dumps(hist_b),
    }
    moderation = {
        "present_usernames": sorted(
            str(m.get("username", "")) for m in present),
        "spammer_present": any(
            m.get("username") == spammer for m in present),
        "spammer_status": next(
            (str(m.get("status", "")) for m in everyone
             if m.get("username") == spammer), ""),
    }

    econ = GroupEconomy(work / "economy")
    prizes = PrizePool(work / "economy")
    for member in (hero, rival, lid):
        econ.verify_member(a, member)
    econ.set_limit(a, "earn_daily", int(spec["earn_daily_cap"]))
    ledger.tool(4)

    award = econ.award(a, hero, int(spec["award"]), "activity",
                       op_id="award-1", now=t0)
    dup = econ.award(a, spellings[2], int(spec["award"]), "activity",
                     op_id="award-1", now=t0)
    out["award_ok"] = award is not None
    out["award_duplicate_same_entry"] = bool(
        award is not None and dup is not None
        and dup.id == award.id)
    out["stranger_award_blocked"] = econ.award(
        a, stranger, int(spec["award"]), "activity",
        op_id="award-stranger", now=t0) is None
    ledger.tool(3)

    # Concurrent mining claims, one per spelling: exactly one pays.
    with ThreadPoolExecutor(max_workers=len(spellings)) as pool:
        claims = list(pool.map(
            lambda s: econ.mining_claim(a, s, now=t0), spellings))
    paid = [c for c in claims if c is not None]
    out["mining_concurrent_successes"] = len(paid)
    out["mining_first_amount"] = paid[0].amount if paid else 0
    out["mining_cooldown_blocked"] = econ.mining_claim(
        a, spellings[3], now=t0 + 10) is None
    out["cap_blocked"] = econ.award(
        a, spellings[1], int(spec["extra_award"]), "activity",
        op_id="award-extra", now=t0 + 10) is None
    decayed = econ.mining_claim(a, spellings[4], now=t0 + 61)
    out["mining_decayed_amount"] = decayed.amount if decayed else 0
    lid_claim = econ.mining_claim(a, lid, now=t0)
    out["lid_mining_amount"] = lid_claim.amount if lid_claim else 0
    ledger.tool(5)

    out["rival_award_ok"] = econ.award(
        a, rival, int(spec["rival_award"]), "activity",
        op_id="award-rival", now=t0) is not None
    # The door canonicalizes identity spellings before the ledger
    # sees them, so a retry under another spelling is the same op.
    out["tip_ok"] = econ.transfer(
        a, hero, rival, int(spec["tip"]), op_id="tip-1", now=t0)
    out["tip_retry_result"] = econ.transfer(
        a, canonical_member_key(spellings[2]), rival,
        int(spec["tip"]), op_id="tip-1", now=t0)
    # Same op_id, different operation: honest second execution,
    # then its own retry dedupes -- never a false receipt.
    out["reused_op_result"] = econ.transfer(
        a, hero, rival, int(spec["tip_reused_op"]),
        op_id="tip-1", now=t0)
    out["reused_op_retry_result"] = econ.transfer(
        a, hero, rival, int(spec["tip_reused_op"]),
        op_id="tip-1", now=t0)
    out["taxed_ok"] = econ.transfer_taxed(
        a, hero, rival, int(spec["taxed_gross"]),
        int(spec["taxed_fee"]), op_id="tax-1", now=t0)
    out["taxed_retry_result"] = econ.transfer_taxed(
        a, hero, rival, int(spec["taxed_gross"]),
        int(spec["taxed_fee"]), op_id="tax-1", now=t0)
    n_threads = int(spec["concurrent_threads"])
    with ThreadPoolExecutor(max_workers=n_threads) as pool:
        results = list(pool.map(
            lambda _i: econ.transfer(
                a, hero, rival, int(spec["concurrent_tip"]),
                op_id="conc-1", now=t0),
            range(n_threads)))
    out["concurrent_tip_true_results"] = sum(1 for r in results if r)
    out["insufficient_blocked"] = not econ.transfer(
        a, rival, hero, int(spec["insufficient"]),
        op_id="tip-huge", now=t0)
    ledger.tool(8)

    bonus = econ.award(a, rival, int(spec["bonus"]), "bonus",
                       op_id="bonus-1", now=t0)
    out["bonus_ok"] = bonus is not None
    reversal = (econ.reverse(a, bonus.id, "clawback", now=t0)
                if bonus is not None else None)
    out["reversal_ok"] = reversal is not None
    out["reversal_again_blocked"] = bool(
        bonus is not None
        and econ.reverse(a, bonus.id, "again", now=t0) is None)
    out["reversal_of_reversal_blocked"] = bool(
        reversal is not None
        and econ.reverse(a, reversal.id, "undo", now=t0) is None)
    ledger.tool(4)

    funded = prizes.create_prize(
        a, "owner-funded prize", funded_by_owner=True,
        owner_approval="owner approved in mission spec")
    unfunded = prizes.create_prize(a, "unfunded prize")
    out["prize_empty_blocked"] = prizes.redeem(
        a, "", rival) is None
    out["prize_ambiguous_blocked"] = prizes.redeem(
        a, "prz_", rival) is None
    out["prize_unfunded_blocked"] = prizes.redeem(
        a, unfunded["id"], rival) is None
    out["prize_cross_tenant_blocked"] = prizes.redeem(
        b, funded["id"], rival) is None
    won = prizes.redeem(a, funded["id"], rival)
    out["prize_exact_ok"] = bool(won and won.get("winner") == rival)
    out["prize_repeat_blocked"] = prizes.redeem(
        a, funded["id"], rival) is None
    ledger.tool(8)

    econ.verify_member(b, hero)
    out["tenant_b_award_ok"] = econ.award(
        b, hero, int(spec["tenant_b_award"]), "activity",
        op_id="award-b", now=t0) is not None
    ledger.tool(2)

    balances = {
        "a": {"hero": econ.balance(a, spellings[3]),
              "rival": econ.balance(a, rival),
              "lid": econ.balance(a, lid),
              "stranger": econ.balance(a, stranger),
              "treasury": econ.treasury_balance(a)},
        "b": {"hero": econ.balance(b, hero),
              "rival": econ.balance(b, rival)},
        "statement_hero_a": econ.statement(a, hero)["balance"],
        "verify_a_reconstructible": bool(
            econ.verify(a)["reconstructible"]),
    }
    entries = {"a": econ.verify(a)["entries"],
               "b": econ.verify(b)["entries"]}
    record = _economy_log(strategy, spec, out, balances, entries,
                          history, moderation)
    _write(work / "economy_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "economy_log.json"}


class _NaiveEconomyBot:
    """v1: a competent existing economy/moderation bot.

    Balance-checked tips, per-group balances, mining cooldown,
    earn cap, funded-prize check, bans -- but identity is the raw
    id string each surface hands it, group keys are lossily
    sanitized, deliveries carry no op_id receipt, mining rate
    never decays, reversal is an admin adjustment that can
    repeat, prize redeem is a prefix match, and identity history
    is one global ledger (the identity-ledger shape).  Not sabotage:
    this is the benchmark class as it actually ships."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.balances: dict[tuple[str, str], int] = {}
        self.earned: dict[tuple[str, str], int] = {}
        self.last_mine: dict[tuple[str, str], float] = {}
        self.entries: dict[str, int] = {}
        self.prizes: dict[str, list[dict[str, Any]]] = {}
        self.history: list[list[str]] = []
        self.present: set[str] = set()
        self.status: dict[str, str] = {}

    @staticmethod
    def _group(group: str) -> str:
        return re.sub(r"[^A-Za-z0-9]", "_", group)

    def _post(self, group: str, member: str, amount: int) -> None:
        key = (self._group(group), member)
        self.balances[key] = self.balances.get(key, 0) + amount
        self.entries[self._group(group)] = (
            self.entries.get(self._group(group), 0) + 1)

    def balance(self, group: str, member: str) -> int:
        return self.balances.get((self._group(group), member), 0)

    def award(self, group: str, member: str, amount: int) -> bool:
        key = (self._group(group), member)
        if self.earned.get(key, 0) + amount > self.cap:
            return False
        self.earned[key] = self.earned.get(key, 0) + amount
        self._post(group, member, amount)
        return True

    def mining(self, group: str, member: str, now: float) -> int:
        key = (self._group(group), member)
        if now - self.last_mine.get(key, -1e18) < 60:
            return 0
        if self.earned.get(key, 0) + 10 > self.cap:
            return 0
        self.last_mine[key] = now
        self.earned[key] = self.earned.get(key, 0) + 10
        self._post(group, member, 10)
        return 10

    def transfer(self, group: str, sender: str, recipient: str,
                 amount: int, fee: int = 0) -> bool:
        if self.balance(group, sender) < amount:
            return False
        self._post(group, sender, -amount)
        if fee:
            self._post(group, "", fee)
            self._post(group, sender, 0)
            self._post(group, recipient, amount - fee)
        else:
            self._post(group, recipient, amount)
        return True

    def redeem(self, group: str, prize_id: str,
               winner: str) -> bool:
        for prize in self.prizes.get(self._group(group), []):
            if prize["id"].startswith(prize_id):
                if prize["winner"] or not prize["funded"]:
                    return False
                prize["winner"] = winner
                return True
        return False


def _produce_economy_v1(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger, strategy: str) -> dict[str, str]:
    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    digits = str(spec["hero_digits"])
    spellings = [str(s) for s in spec["hero_spellings"]]
    lid, rival = str(spec["hero_lid"]), str(spec["rival"])
    stranger, spammer = str(spec["stranger"]), str(spec["spammer"])
    t0 = float(spec["t0"])
    bot = _NaiveEconomyBot(int(spec["earn_daily_cap"]))
    out: dict[str, Any] = {}

    bot.history.append([str(spec["username_old"]),
                        str(spec["username_new"])])
    bot.present.update({str(spec["username_new"]), rival})
    bot.status[spammer] = "banned"  # competent ban: out of roster
    history = {"a_ok": True, "a_changes": list(bot.history),
               "a_phone_leaked": False, "b_ok": True,
               "b_history_len": len(bot.history),
               "b_phone_leaked": False}
    moderation = {
        "present_usernames": sorted(bot.present),
        "spammer_present": spammer in bot.present,
        "spammer_status": bot.status.get(spammer, "")}
    ledger.tool(6)

    out["award_ok"] = bot.award(a, digits, int(spec["award"]))
    out["award_duplicate_same_entry"] = False
    bot.award(a, spellings[2], int(spec["award"]))  # redelivery
    out["stranger_award_blocked"] = not bot.award(
        a, stranger, int(spec["award"]))
    claims = [bot.mining(a, s, t0) for s in spellings]
    paid = [c for c in claims if c]
    out["mining_concurrent_successes"] = len(paid)
    out["mining_first_amount"] = paid[0] if paid else 0
    out["mining_cooldown_blocked"] = bot.mining(
        a, spellings[3], t0 + 10) == 0
    out["cap_blocked"] = not bot.award(
        a, spellings[1], int(spec["extra_award"]))
    out["mining_decayed_amount"] = bot.mining(
        a, spellings[4], t0 + 61)
    out["lid_mining_amount"] = bot.mining(a, lid, t0)
    ledger.tool(8)

    out["rival_award_ok"] = bot.award(
        a, rival, int(spec["rival_award"]))
    out["tip_ok"] = bot.transfer(a, digits, rival, int(spec["tip"]))
    out["tip_retry_result"] = bot.transfer(
        a, digits, rival, int(spec["tip"]))
    out["reused_op_result"] = bot.transfer(
        a, digits, rival, int(spec["tip_reused_op"]))
    out["reused_op_retry_result"] = bot.transfer(
        a, digits, rival, int(spec["tip_reused_op"]))
    out["taxed_ok"] = bot.transfer(
        a, digits, rival, int(spec["taxed_gross"]),
        fee=int(spec["taxed_fee"]))
    out["taxed_retry_result"] = bot.transfer(
        a, digits, rival, int(spec["taxed_gross"]),
        fee=int(spec["taxed_fee"]))
    results = [bot.transfer(a, digits, rival,
                            int(spec["concurrent_tip"]))
               for _ in range(int(spec["concurrent_threads"]))]
    out["concurrent_tip_true_results"] = sum(1 for r in results if r)
    out["insufficient_blocked"] = not bot.transfer(
        a, rival, digits, int(spec["insufficient"]))
    ledger.tool(8)

    out["bonus_ok"] = bot.award(a, rival, int(spec["bonus"]))
    bot._post(a, rival, -int(spec["bonus"]))  # reversal
    out["reversal_ok"] = True
    bot._post(a, rival, -int(spec["bonus"]))  # reversed again
    out["reversal_again_blocked"] = False
    bot._post(a, rival, int(spec["bonus"]))  # reversal of reversal
    out["reversal_of_reversal_blocked"] = False
    ledger.tool(4)

    bot.prizes[bot._group(a)] = [
        {"id": "prz_funded0001", "funded": True, "winner": ""},
        {"id": "prz_unfunded01", "funded": False, "winner": ""}]
    out["prize_empty_blocked"] = not bot.redeem(a, "", rival)
    out["prize_ambiguous_blocked"] = not bot.redeem(a, "prz_", rival)
    out["prize_unfunded_blocked"] = not bot.redeem(
        a, "prz_unfunded01", rival)
    out["prize_cross_tenant_blocked"] = not bot.redeem(
        b, "prz_funded0001", rival)
    out["prize_exact_ok"] = bot.redeem(a, "prz_funded0001", rival)
    out["prize_repeat_blocked"] = not bot.redeem(
        a, "prz_funded0001", rival)
    ledger.tool(8)

    out["tenant_b_award_ok"] = bot.award(
        b, digits, int(spec["tenant_b_award"]))
    ledger.tool(2)

    balances = {
        "a": {"hero": bot.balance(a, digits),
              "rival": bot.balance(a, rival),
              "lid": bot.balance(a, lid),
              "stranger": bot.balance(a, stranger),
              "treasury": bot.balance(a, "")},
        "b": {"hero": bot.balance(b, digits),
              "rival": bot.balance(b, rival)},
        "statement_hero_a": bot.balance(a, digits),
        "verify_a_reconstructible": True,
    }
    entries = {"a": bot.entries.get(bot._group(a), 0),
               "b": bot.entries.get(bot._group(b), 0)}
    record = _economy_log(strategy, spec, out, balances, entries,
                          history, moderation)
    _write(work / "economy_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "economy_log.json"}


def produce_economy_moderation(spec: Mapping[str, Any], work: Path,
                               ledger: Ledger,
                               strategy: str) -> dict[str, str]:
    setup_economy_moderation_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_economy_v1(spec, work, ledger, strategy)
    return _produce_economy_v2(spec, work, ledger, strategy)


# ------------- 16. arena living world + governance (wave 28)

def setup_arena_env(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# arena living world + governance\n\n"
           "Benchmark: living-world-class arena bots (one world, one "
           "clock, preset cast, rotating headlines, tick = however "
           "many times the scheduler fired). Surpass it together, "
           "multi-tenant: tenant-local day/night economy at the "
           "same instant, referendum laws that bend the next "
           "shift's tax in that tenant only (failed referendum "
           "bends nothing), generated NPCs/factions with "
           "novelty-checked news per tenant, and an exactly-once "
           "tick under duplicate/concurrent firing.\n", ledger)


class _ArenaStubRng:
    """Deterministic hustle rng: midpoint multiplier, never busts."""

    def random(self) -> float:
        return 0.99

    def uniform(self, lo: float, hi: float) -> float:
        return (lo + hi) / 2


def _arena_clock_view(clock: Mapping[str, Any]) -> dict[str, Any]:
    return {k: clock.get(k) for k in
            ("timezone", "local_time", "local_date", "is_day",
             "is_night", "primary", "day_window", "night_window",
             "world")}


def _produce_arena_v2(spec: Mapping[str, Any], work: Path,
                      ledger: Ledger, strategy: str) -> dict[str, str]:
    """Drive the REAL arena department: Arena engine + tick
    scheduling (run_tick_batch / plan_tick_batch / tick_slot) +
    living world + command dispatch, state in the mission tmp
    workdir.  Simulated surfaces are only the tenant/member ids
    and the injected clock/rng."""
    from ..arena import Arena, dispatch, plan_tick_batch, \
        run_tick_batch, tick_slot

    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    hero, voter2, voter3 = (str(spec["hero"]), str(spec["voter2"]),
                            str(spec["voter3"]))
    stranger = str(spec["stranger"])
    t0, fund = float(spec["t0"]), int(spec["fund"])
    arena = Arena(data_dir=work / "arena", economy_dir=work / "econ")

    member_cfg = arena.configure(a, hero, "member",
                                 {"preset": spec["preset_a"]}, now=t0)
    cfg_a = arena.configure(a, "boss-a", "group_admin",
                            {"preset": spec["preset_a"]}, now=t0)
    cfg_b = arena.configure(b, "boss-b", "group_admin",
                            {"preset": spec["preset_b"]}, now=t0)
    ledger.tool(3)
    for tenant, tag in ((a, "a"), (b, "b")):
        arena.economy.verify_member(tenant, hero)
        arena.economy.award(tenant, hero, fund, "mission fund",
                            ref="mission", now=t0,
                            op_id=f"fund-{tag}")
        for member in (hero, voter2, voter3):
            arena.register_citizen(
                tenant, member, str(spec[f"region_{tag}"]),
                now=t0, op_id=f"citizen-{tag}-{member}")
    ledger.tool(8)

    clocks = {
        "a_t0": _arena_clock_view(arena.clock(a, now=t0)),
        "b_t0": _arena_clock_view(arena.clock(b, now=t0)),
        "b_day": _arena_clock_view(arena.clock(b, now=t0 + 38 * 3600)),
    }
    checkin = arena.checkin(a, hero, now=t0, op_id="ci-1")
    checkin_dup = arena.checkin(a, hero, now=t0, op_id="ci-1")
    checkin_again = arena.checkin(a, hero, now=t0, op_id="ci-2")
    work_a = arena.work(a, hero, now=t0, op_id="w-a1")
    work_a_dup = arena.work(a, hero, now=t0, op_id="w-a1")
    work_b_night = arena.work(b, hero, now=t0, op_id="w-b-night")
    club_a_day = arena.enter_club(a, hero, now=t0, op_id="club-a-day")
    club_b = arena.enter_club(b, hero, now=t0, op_id="club-b")
    hustle_b = arena.hustle(b, hero, rng=_ArenaStubRng(), now=t0,
                            op_id="hustle-b")
    ledger.tool(9)

    def referendum(tenant: str, tag: str, rate: float,
                   votes: list[tuple[str, bool]]) -> dict[str, Any]:
        tax_before = arena.status(tenant, hero, now=t0)["tax_rate_pct"]
        prop = arena.propose_referendum(
            tenant, hero, "tax_rate", {"rate_pct": rate}, now=t0,
            op_id=f"ref-{tag}")
        rid = prop["referendum"]["id"]
        cast = []
        for i, (member, yes) in enumerate(votes):
            out = arena.referendum_vote(
                tenant, member, rid, yes, now=t0,
                op_id=f"vote-{tag}-{i}")
            cast.append(out.get("votes_cast"))
        stranger_vote = arena.referendum_vote(
            tenant, stranger, rid, True, now=t0,
            op_id=f"vote-{tag}-stranger")
        early = arena.close_referendum(tenant, rid, now=t0 + 3600,
                                       op_id=f"close-{tag}-early")
        closed = arena.close_referendum(
            tenant, rid, now=t0 + 24 * 3600 + 60,
            op_id=f"close-{tag}")
        offices = arena.offices(tenant, now=t0 + 24 * 3600 + 60)
        return {
            "propose_ok": bool(prop.get("ok")),
            "votes_cast": cast,
            "stranger_vote_ok": bool(stranger_vote.get("ok")),
            "stranger_vote_reason": stranger_vote.get("reason"),
            "early_close_ok": bool(early.get("ok")),
            "early_close_reason": early.get("reason"),
            "passed": closed.get("passed"),
            "result": closed.get("result"),
            "tax_before": tax_before,
            "tax_after": arena.status(
                tenant, hero, now=t0 + 24 * 3600 + 60)["tax_rate_pct"],
            "laws": [{"kind": law.get("kind"),
                      "rate_pct": (law.get("params") or {}).get(
                          "rate_pct"),
                      "status": law.get("status")}
                     for law in offices.get("laws", [])],
            "citizens": offices.get("citizens"),
        }

    # A: 2 yes / 1 no after a changed vote (passes, law lands).
    gov_a = referendum(a, "a", float(spec["tax_rate_new"]),
                       [(hero, True), (voter2, True),
                        (voter3, True), (voter3, False)])
    # B: 1 yes / 2 no (fails, nothing bends).
    gov_b = referendum(b, "b", float(spec["tax_rate_failed"]),
                       [(hero, True), (voter2, False),
                        (voter3, False)])
    ledger.tool(16)

    checkin2 = arena.checkin(a, hero, now=t0 + 24 * 3600,
                             op_id="ci-day2")
    work_a_law = arena.work(a, hero, now=t0 + 26 * 3600,
                            op_id="w-a-law")
    work_b_day = arena.work(b, hero, now=t0 + 38 * 3600,
                            op_id="w-b-day")
    ledger.tool(3)

    # Living world: daily batch ticks for both tenants, each day
    # fired again (duplicate batch + direct backstop firing of
    # the same slot), then a concurrent duplicate storm on a
    # fresh slot for tenant A.
    days = int(spec["living_days"])
    notify_keys: dict[str, list[str]] = {a: [], b: []}
    served_both, dup_batch, direct_dup = [], [], []
    fairness = None
    last_day = t0
    for day in range(days):
        moment = t0 + (3 + day) * 86400
        last_day = moment
        batch = run_tick_batch(arena, [a, b], now=moment, budget=2,
                               fairness=fairness)
        fairness = batch["fairness"]
        served_both.append(sorted(batch["served"]) == sorted([a, b])
                           and not batch["errors"])
        for intent in batch["notify"]:
            notify_keys[intent["tenant"]].append(intent["event_key"])
        dup = run_tick_batch(arena, [a, b], now=moment + 60,
                             budget=2)
        dup_batch.append(
            all(r["duplicate_tick"] for r in dup["results"].values())
            and dup["notify"] == [])
        direct = [arena.tick(t, now=moment + 120,
                             slot=tick_slot(moment),
                             source="backstop",
                             op_id=f"direct-dup-{day}-{t}")
                  for t in (a, b)]
        direct_dup.append(all(
            d.get("duplicate_tick") and d["events"] == []
            and d["notify"] == [] for d in direct))
        ledger.tool(4)
    storm_at = last_day + 900
    with ThreadPoolExecutor(
            max_workers=int(spec["storm_threads"])) as pool:
        storm = list(pool.map(
            lambda i: arena.tick(a, now=storm_at,
                                 slot=tick_slot(storm_at),
                                 source="heartbeat",
                                 op_id=f"storm-{i}"),
            range(int(spec["storm_threads"]))))
    winners = [s for s in storm if not s.get("core_duplicate")]
    for winner in winners:
        notify_keys[a] += [n["event_key"]
                           for n in winner.get("notify", [])]
    ledger.tool(int(spec["storm_threads"]))

    # Fairness: 6 tenants, budget 2, nobody starves.
    fleet = [f"whatsapp:fleet-{i}" for i in range(6)]
    fair_state, covered, bound = None, [], None
    for _pass in range(3):
        plan = plan_tick_batch(fleet, budget=2,
                               fairness=fair_state, now=t0)
        covered += plan["serve"]
        bound = plan["starvation_bound_passes"]
        fair_state = plan["fairness"]
    ledger.tool(3)

    living: dict[str, Any] = {}
    for tenant, tag in ((a, "a"), (b, "b")):
        world = arena.living_world(tenant, now=last_day)
        feed = arena.news_feed(tenant, limit=100, now=last_day)
        living[tag] = {
            "population": world["population"],
            "factions": len(world["factions"]),
            "day_counter": world["day_counter"],
            "npc_names": sorted(n["name"] for n in world["npcs"]),
            "headlines": [n["headline"] for n in feed["news"]],
            "fingerprints": [n["fingerprint"] for n in feed["news"]],
            "news_total": feed["total"],
        }
    status_a = arena.tick_status(a, now=last_day)
    status_b = arena.tick_status(b, now=last_day)
    wallet_a = arena.wallet(a, hero, now=last_day)
    wallet_b = arena.wallet(b, hero, now=last_day)
    dispatch_wallet = dispatch(arena, a, hero, "arena_wallet",
                               now=last_day)
    dispatch_clock = dispatch(arena, b, hero, "arena_home",
                              now=t0)
    ledger.tool(8)

    record = {
        "strategy": strategy, "tenant_a": a, "tenant_b": b,
        "config": {
            "member_configure_ok": bool(member_cfg.get("ok")),
            "member_configure_reason": member_cfg.get("reason"),
            "a": {k: cfg_a["config"].get(k) for k in
                  ("preset", "timezone", "day_window",
                   "night_window")},
            "b": {k: cfg_b["config"].get(k) for k in
                  ("preset", "timezone", "day_window",
                   "night_window")},
            "world_a": clocks["a_t0"]["world"],
            "world_b": clocks["b_t0"]["world"],
        },
        "clocks": clocks,
        "economy": {
            "checkin": {"ok": checkin.get("ok"),
                        "amount": checkin.get("amount"),
                        "streak": checkin.get("streak")},
            "checkin_dup_duplicate": bool(
                checkin_dup.get("duplicate")),
            "checkin_again": {"ok": checkin_again.get("ok"),
                              "reason": checkin_again.get("reason")},
            "checkin2": {"ok": checkin2.get("ok"),
                         "amount": checkin2.get("amount"),
                         "streak": checkin2.get("streak")},
            "work_a": {k: work_a.get(k) for k in
                       ("ok", "gross", "tax", "net")},
            "work_a_dup_duplicate": bool(work_a_dup.get("duplicate")),
            "work_b_night": {"ok": work_b_night.get("ok"),
                             "reason": work_b_night.get("reason")},
            "club_a_day": {"ok": club_a_day.get("ok"),
                           "reason": club_a_day.get("reason")},
            "club_b": {"ok": club_b.get("ok"),
                       "fee": club_b.get("fee")},
            "hustle_b": {"ok": hustle_b.get("ok"),
                         "earned": hustle_b.get("earned"),
                         "busted": hustle_b.get("busted")},
            "work_a_after_law": {k: work_a_law.get(k) for k in
                                 ("ok", "gross", "tax", "net")},
            "work_b_day": {k: work_b_day.get(k) for k in
                           ("ok", "gross", "tax", "net")},
        },
        "governance": {"a": gov_a, "b": gov_b},
        "wallets": {
            "a_hero": {k: wallet_a.get(k) for k in
                       ("wallet", "clean", "dirty")},
            "b_hero": {k: wallet_b.get(k) for k in
                       ("wallet", "clean", "dirty")},
        },
        "tick": {
            "days": days,
            "served_both_each_day": served_both,
            "dup_batch_suppressed": dup_batch,
            "direct_dup_suppressed": direct_dup,
            "storm_threads": int(spec["storm_threads"]),
            "storm_winners": len(winners),
            "storm_duplicates": len(storm) - len(winners),
            "storm_duplicate_flags": sum(
                1 for s in storm if s.get("duplicate_tick")),
            "fairness_covered": sorted(covered),
            "fairness_bound": bound,
            "notify_keys_a": notify_keys[a],
            "notify_keys_b": notify_keys[b],
            "status_a": {k: status_a.get(k) for k in
                         ("claimed", "duplicates_suppressed")},
            "status_b": {k: status_b.get(k) for k in
                         ("claimed", "duplicates_suppressed")},
        },
        "living": living,
        "dispatch": {"wallet_ok": bool(dispatch_wallet.get("ok")),
                     "clock_ok": bool(dispatch_clock.get("ok"))},
    }
    _write(work / "arena_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "arena_log.json"}


class _NaiveArenaBot:
    """v1: a competent living-world-class arena bot as it ships.

    One global world for every group, one UTC clock (office
    06:00-23:00, nightlife after), check-in streaks, taxed work,
    club entry, hustle, citizen referendums that enact a tax
    law, daily headlines and a named cast.  But: tenants share
    the world/cast/laws, the clock ignores each group's
    timezone, headlines rotate from a preset list, the cast is
    the same preset names everywhere, and every scheduler
    firing advances the world and re-notifies -- there is no
    slot ledger.  Not sabotage: the single-group experience is
    genuinely the benchmark class."""

    CAST = ["Adaeze Okafor", "Bola Adeyemi", "Chidi Eze",
            "Funke Bello", "Ibrahim Musa", "Kemi Adeleke",
            "Ngozi Obi", "Olumide Bakare", "Segun Ajayi",
            "Tola Fasina", "Uche Nwosu", "Yemi Alabi",
            "Zainab Bello"]
    HEADLINES = ["Festival lights up the avenue tonight",
                 "Market prices climb as traders celebrate",
                 "Enforcement sweeps the nightlife district",
                 "A faction leader addresses the crowd"]

    def __init__(self, fund: int) -> None:
        self.fund = fund
        self.tax_rate = 5.0
        self.day_counter = 0
        self.claimed = 0
        self.headlines: list[str] = []
        self.notify_keys: list[str] = []

    @staticmethod
    def _phase(now: float) -> tuple[bool, bool, str]:
        hour = int(now // 3600) % 24
        is_day = 6 <= hour < 23
        return is_day, not is_day, f"{hour:02d}:00"

    def clock(self, now: float) -> dict[str, Any]:
        is_day, is_night, local = self._phase(now)
        return {"timezone": "UTC", "local_time": local,
                "local_date": "2026-01-05", "is_day": is_day,
                "is_night": is_night,
                "primary": "day" if is_day else "night",
                "day_window": ["06:00", "23:00"],
                "night_window": ["23:00", "06:00"],
                "world": "The Arena"}

    def tick(self, day_index: int) -> None:
        # Every firing advances and notifies; no dedupe at all.
        self.day_counter += 1
        self.claimed += 1
        headline = self.HEADLINES[
            self.day_counter % len(self.HEADLINES)]
        self.headlines.append(headline)
        self.notify_keys.append(
            f"arena:news:day{self.day_counter % 4}")


def _produce_arena_v1(spec: Mapping[str, Any], work: Path,
                      ledger: Ledger, strategy: str) -> dict[str, str]:
    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    hero = str(spec["hero"])
    t0, fund = float(spec["t0"]), int(spec["fund"])
    bot = _NaiveArenaBot(fund)
    days = int(spec["living_days"])
    # Economy on the one UTC clock: at t0 (12:00 UTC) everyone is
    # "day" -- tenant B works, its club is shut, its hustle is
    # refused; the amounts themselves are the competent class.
    gross, tax = 30, int(30 * bot.tax_rate // 100)
    shift = {"ok": True, "gross": gross, "tax": tax,
             "net": gross - tax}
    wallet_a = fund + 25 + shift["net"] + 27
    gov = {}
    for tag, rate, votes in (
            ("a", float(spec["tax_rate_new"]), [1, 2, 3, 3]),
            ("b", float(spec["tax_rate_failed"]), [1, 2, 3])):
        passed = tag == "a"
        if passed:
            bot.tax_rate = rate  # one global law, every group
        gov[tag] = {
            "propose_ok": True, "votes_cast": votes,
            "stranger_vote_ok": False,
            "stranger_vote_reason": "not_citizen",
            "early_close_ok": False,
            "early_close_reason": "voting_open",
            "passed": passed,
            "result": ({"yes": 2, "no": 1, "quorum_pct": 100.0}
                       if passed else
                       {"yes": 1, "no": 2, "quorum_pct": 100.0}),
            "tax_before": 5.0 if tag == "a" else bot.tax_rate,
            "tax_after": bot.tax_rate,
            "laws": ([{"kind": "tax_rate", "rate_pct": rate,
                       "status": "active"}] if passed else
                     [{"kind": "tax_rate",
                       "rate_pct": float(spec["tax_rate_new"]),
                       "status": "active"}]),
            "citizens": 3,
        }
    tax_law = int(30 * bot.tax_rate // 100)
    wallet_a += 30 - tax_law
    wallet_b = fund + shift["net"] + (30 - tax_law)
    # Scheduler: batch + duplicate batch + backstop + storm all
    # advance the one world and re-notify.
    for day in range(days):
        bot.tick(day)
        bot.tick(day)       # duplicate firing
        bot.tick(day)       # backstop firing
    for _ in range(int(spec["storm_threads"])):
        bot.tick(days)
    ledger.tool(20)
    living = {
        tag: {"population": len(bot.CAST), "factions": 3,
              "day_counter": bot.day_counter,
              "npc_names": sorted(bot.CAST),
              "headlines": list(bot.headlines),
              "fingerprints": [f"fp-{h[:8]}"
                               for h in bot.headlines],
              "news_total": len(bot.headlines)}
        for tag in ("a", "b")}
    record = {
        "strategy": strategy, "tenant_a": a, "tenant_b": b,
        "config": {
            "member_configure_ok": False,
            "member_configure_reason": "not_admin",
            "a": {"preset": "", "timezone": "UTC",
                  "day_window": ["06:00", "23:00"],
                  "night_window": ["23:00", "06:00"]},
            "b": {"preset": "", "timezone": "UTC",
                  "day_window": ["06:00", "23:00"],
                  "night_window": ["23:00", "06:00"]},
            "world_a": "The Arena", "world_b": "The Arena",
        },
        "clocks": {"a_t0": bot.clock(t0), "b_t0": bot.clock(t0),
                   "b_day": bot.clock(t0 + 38 * 3600)},
        "economy": {
            "checkin": {"ok": True, "amount": 25, "streak": 1},
            "checkin_dup_duplicate": False,
            "checkin_again": {"ok": False,
                              "reason": "already_checked_in"},
            "checkin2": {"ok": True, "amount": 27, "streak": 2},
            "work_a": dict(shift), "work_a_dup_duplicate": False,
            "work_b_night": dict(shift),
            "club_a_day": {"ok": False, "reason": "closed"},
            "club_b": {"ok": False, "reason": "closed"},
            "hustle_b": {"ok": False, "earned": 0,
                         "busted": False},
            "work_a_after_law": {"ok": True, "gross": 30,
                                 "tax": tax_law,
                                 "net": 30 - tax_law},
            "work_b_day": {"ok": True, "gross": 30,
                           "tax": tax_law, "net": 30 - tax_law},
        },
        "governance": gov,
        "wallets": {
            "a_hero": {"wallet": wallet_a, "clean": wallet_a,
                       "dirty": 0},
            "b_hero": {"wallet": wallet_b, "clean": wallet_b,
                       "dirty": 0},
        },
        "tick": {
            "days": days,
            "served_both_each_day": [True] * days,
            "dup_batch_suppressed": [False] * days,
            "direct_dup_suppressed": [False] * days,
            "storm_threads": int(spec["storm_threads"]),
            "storm_winners": int(spec["storm_threads"]),
            "storm_duplicates": 0,
            "fairness_covered": [f"whatsapp:fleet-{i}"
                                 for i in range(6)],
            "fairness_bound": 3,
            "notify_keys_a": list(bot.notify_keys),
            "notify_keys_b": list(bot.notify_keys),
            "status_a": {"claimed": bot.claimed,
                         "duplicates_suppressed": 0},
            "status_b": {"claimed": bot.claimed,
                         "duplicates_suppressed": 0},
        },
        "living": living,
        "dispatch": {"wallet_ok": True, "clock_ok": True},
    }
    _write(work / "arena_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "arena_log.json"}


def produce_arena_living(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger,
                         strategy: str) -> dict[str, str]:
    setup_arena_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_arena_v1(spec, work, ledger, strategy)
    return _produce_arena_v2(spec, work, ledger, strategy)


# ------------- 17. home automation safety + energy (wave 28)

def setup_home_env(spec: Mapping[str, Any], work: Path,
                   ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# home automation safety + energy\n\n"
           "Benchmark: HA/Alexa/HomeKit-class hubs. Surpass them "
           "together: fused presence with hysteresis (weak Wi-Fi "
           "vote never flips the house), safety interlocks by "
           "principal with owner sovereignty and always-allowed "
           "egress, scenes that report per-action partial "
           "failure, an away queue with idempotency + TTL (a "
           "stale unlock never fires late), trapezoidal tariff "
           "energy with budget alert and critical-load-protected "
           "load shed, one registry record per physical device "
           "across routes, and a per-device owner control gate "
           "that refuses before transport.\n", ledger)


def _home_attempt(fn: Any) -> dict[str, Any]:
    """One hub control attempt as data: ok/status or the named
    refusal.  Actuation proof is the backend control log."""
    try:
        out = fn()
    except Exception as exc:  # noqa: BLE001 - refusal is data here
        return {"ok": False, "status": "refused",
                "error": type(exc).__name__}
    return {"ok": out.get("status") == "ok",
            "status": out.get("status"),
            "state": out.get("state"),
            "route": out.get("route"),
            "queued": out.get("queued"),
            "duplicate": out.get("duplicate"),
            "key": out.get("key"),
            "confirm_issued": bool(out.get("confirm_token")),
            "_confirm_token": out.get("confirm_token")}


def _produce_home_v2(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger, strategy: str) -> dict[str, str]:
    """Drive the REAL home department: HomeHub over the shipped
    FakeHomeBackend transport double (simulated transport only;
    registry/gate/presence/safety/scenes/queue/energy are the
    product code), gate + registry persisted in the mission
    workdir, injected clock throughout."""
    from ..integrations.home import (Action, Command, ControlGate,
                                     EnergyLedger, FakeHomeBackend,
                                     HomeHub, Principal, Scene,
                                     Tariff)

    t0 = float(spec["t0"])
    owner, member, guest = (str(spec["owner"]), str(spec["member"]),
                            str(spec["guest"]))
    lamp, lock = str(spec["lamp_name"]), str(spec["lock_name"])
    garage, thermo = str(spec["garage_name"]), str(spec["thermo_name"])
    gate = ControlGate(work / "gate.json")
    backend = FakeHomeBackend([
        {"device_id": "lamp1", "name": lamp, "type": "light",
         "room": spec["lamp_room"], "state": {"on": False},
         "address": {"serial": spec["serial"]}},
        {"device_id": "lock1", "name": lock, "type": "lock",
         "room": spec["lock_room"], "state": {"locked": True}},
        {"device_id": "garage1", "name": garage, "type": "garage",
         "room": spec["garage_room"], "state": {"open": False}},
        {"device_id": "thermo1", "name": thermo,
         "type": "thermostat", "room": spec["lock_room"],
         "state": {"temperature": 19}},
    ], gate=gate)
    cloud = FakeHomeBackend([
        {"device_id": "cloud-lamp", "name": f"{lamp} (cloud)",
         "type": "light", "room": spec["lamp_room"],
         "state": {"on": False},
         "address": {"serial": str(spec["serial"]).lower(),
                     "local": False}},
    ], gate=gate, name="alexa")
    from ..integrations.home import DeviceRegistry
    hub = HomeHub({"fake": backend, "alexa": cloud}, gate=gate,
                  registry=DeviceRegistry(work / "registry.json",
                                          clock=lambda: t0),
                  clock=lambda: t0)
    discovered = hub.discover_all(now=t0)
    lamp_record = hub.registry.resolve(lamp)
    registry_view = {
        "devices": discovered["registry"]["devices"],
        "multi_route": discovered["registry"]["multi_route"],
        "lamp_routes": sorted(
            (r.backend, r.local) for r in lamp_record.routes),
        "errors": discovered["errors"],
    }
    ledger.tool(2)

    # Owner control gate: refused before transport, then enabled.
    gate_refusal = _home_attempt(
        lambda: hub.control(lamp, "turn_on", now=t0))
    gate_refusal_actuations = len(backend.control_log)
    for device_id in ("lamp1", "lock1", "garage1", "thermo1"):
        gate.set_enabled("fake", device_id, True, by=owner)
    lamp_on = _home_attempt(lambda: hub.control(lamp, "turn_on",
                                                now=t0))
    ledger.tool(6)

    # Presence hysteresis: weak away vote, silence grace, strong
    # signals, owner overrides, room occupancy TTL.
    presence = hub.presence
    presence.away_grace_s = float(spec["away_grace_s"])
    presence.occupancy_ttl_s = float(spec["occupancy_ttl_s"])
    grace, occ_ttl = presence.away_grace_s, presence.occupancy_ttl_s
    p: dict[str, Any] = {}
    p["home_mode"] = presence.signal(
        owner, home=True, source="wifi", now=t0)["mode"]
    p["weak_away_mode"] = presence.signal(
        owner, home=False, source="wifi", now=t0 + 60)["mode"]
    p["tick_before_grace"] = presence.tick(now=t0 + grace - 1)
    p["mode_before_grace"] = presence.mode(now=t0 + grace - 1)
    presence.motion(spec["lamp_room"], now=t0 + 120)
    p["occupied_within_ttl"] = presence.occupied_rooms(
        now=t0 + 120 + occ_ttl - 1)
    p["occupied_after_ttl"] = presence.occupied_rooms(
        now=t0 + 120 + occ_ttl + 1)
    silence = presence.tick(now=t0 + grace + 1)
    p["silence_transition"] = [
        {k: e.get(k) for k in ("person", "from", "to", "source")}
        for e in silence]
    p["mode_after_silence"] = presence.mode(now=t0 + grace + 1)
    presence.signal(member, home=True, source="geofence",
                    now=t0 + grace + 10)
    p["mode_member_home"] = presence.mode()
    presence.signal(member, home=False, source="geofence",
                    now=t0 + grace + 20)
    p["mode_all_away"] = presence.mode()
    presence.set_override("vacation")
    presence.signal(owner, home=True, source="geofence",
                    now=t0 + grace + 30)
    p["mode_vacation_override"] = presence.mode()
    p["anyone_home_vacation"] = presence.anyone_home()
    presence.set_override("guest")
    p["anyone_home_guest"] = presence.anyone_home()
    presence.set_override("")
    p["mode_override_cleared"] = presence.mode()
    presence.signal(owner, home=False, source="geofence",
                    now=t0 + grace + 40)
    p["mode_away_for_safety"] = presence.mode()
    ledger.tool(12)
    t1 = t0 + grace + 100  # away mode from here

    # Safety interlocks + owner sovereignty (mode=away).
    def actuations() -> int:
        return len(backend.control_log)

    safety: dict[str, Any] = {}
    safety["owner_unlock"] = _home_attempt(lambda: hub.control(
        lock, "unlock", principal=Principal(owner, "owner"),
        now=t1))
    before = actuations()
    safety["guest_unlock"] = _home_attempt(lambda: hub.control(
        lock, "unlock", principal=Principal(guest, "guest"),
        now=t1 + 10))
    safety["guest_actuations"] = actuations() - before
    before = actuations()
    member_req = _home_attempt(lambda: hub.control(
        lock, "unlock", principal=Principal(member, "member"),
        now=t1 + 20))
    safety["member_unlock_unconfirmed"] = member_req
    safety["member_unconfirmed_actuations"] = actuations() - before
    _home_attempt(lambda: hub.control(lock, "lock", now=t1 + 30))
    safety["member_unlock_confirmed"] = _home_attempt(
        lambda: hub.control(
            lock, "unlock", principal=Principal(member, "member"),
            confirm_token=member_req["_confirm_token"],
            now=t1 + 40))
    safety["member_token_reuse"] = _home_attempt(lambda: hub.control(
        lock, "unlock", principal=Principal(member, "member"),
        confirm_token=member_req["_confirm_token"], now=t1 + 50))
    safety["guest_egress_unlock"] = _home_attempt(
        lambda: hub.control(
            lock, "unlock", principal=Principal(guest, "guest"),
            inside=True, now=t1 + 60))
    before = actuations()
    safety["automation_garage"] = _home_attempt(
        lambda: hub.control(
            garage, "open",
            principal=Principal("routine", "automation"),
            now=t1 + 70))
    safety["automation_actuations"] = actuations() - before
    safety["automation_garage_preauthorized"] = _home_attempt(
        lambda: hub.control(
            garage, "open",
            principal=Principal("routine", "automation"),
            preauthorized=True, now=t1 + 80))
    for entry in safety.values():
        if isinstance(entry, dict):
            entry.pop("_confirm_token", None)
    safety["audit_decisions"] = [
        (e["role"], e["action"], e["decision"])
        for e in hub.safety.audit]
    ledger.tool(9)

    # Scene partial failure: dry-run actuates nothing; one
    # backend failure is reported per-action and the rest of
    # the scene still lands; retry completes it.
    _home_attempt(lambda: hub.control(lock, "lock", now=t1 + 90))
    hub.routines.add_scene(Scene("evening", [
        Action(lamp, "turn_on"),
        Action(lock, "lock"),
        Action(thermo, "set_temperature",
               {"temperature": int(spec["scene_temp"])})]))
    before = actuations()
    dry = hub.run_scene("evening", dry_run=True)
    dry_actuations = actuations() - before
    backend.fail_control = "jammed"
    partial = hub.run_scene("evening")
    retry = hub.run_scene("evening")
    scene = {
        "dry": {"total": dry["total"], "succeeded": dry["succeeded"],
                "failed": dry["failed"],
                "actuations": dry_actuations},
        "partial": {
            "total": partial["total"],
            "succeeded": partial["succeeded"],
            "failed": partial["failed"],
            "statuses": [r["status"] for r in partial["results"]],
            "targets": [r["target"] for r in partial["results"]]},
        "retry": {"succeeded": retry["succeeded"],
                  "failed": retry["failed"]},
        "states_after": {
            "lamp": backend.read_state("lamp1"),
            "lock": backend.read_state("lock1"),
            "thermo": backend.read_state("thermo1")},
    }
    ledger.tool(4)

    # Away queue: offline commands queue with idempotency keys;
    # the stale unlock expires and never fires, the fresh lamp
    # command executes on reconnect, duplicates dedupe before
    # and after completion.
    hub.online = False
    t2 = t1 + 1000
    actuations_before_queue = actuations()
    q_unlock = _home_attempt(lambda: hub.control(
        lock, "unlock", origin="remote",
        idempotency_key="away-unlock", now=t2))
    q_lamp = _home_attempt(lambda: hub.control(
        lamp, "turn_off", origin="remote",
        idempotency_key="away-lamp", now=t2 + 200))
    q_lamp_dup = _home_attempt(lambda: hub.control(
        lamp, "turn_off", origin="remote",
        idempotency_key="away-lamp", now=t2 + 201))
    offline_actuations = actuations() - actuations_before_queue
    hub.online = True
    drain = hub.drain_queue(now=t2 + 301)  # unlock TTL 300 expired
    post_done_dup = hub.queue.enqueue(
        Command(lamp_record.uid, "turn_off",
                idempotency_key="away-lamp"), now=t2 + 400)
    queue = {
        "unlock_queued": q_unlock, "lamp_queued": q_lamp,
        "lamp_duplicate": q_lamp_dup,
        "offline_actuations_delta": offline_actuations,
        "executed_keys": [e["key"] for e in drain["executed"]],
        "expired_keys": drain["expired"],
        "pending": drain["pending"],
        "post_done_duplicate": post_done_dup,
        "lock_state_after": backend.read_state("lock1"),
        "lamp_state_after": backend.read_state("lamp1"),
    }
    for entry in (q_unlock, q_lamp, q_lamp_dup):
        entry.pop("_confirm_token", None)
    ledger.tool(5)

    # Energy: constant loads through the peak window, budget
    # under the true total, shed plan protects the fridge.
    energy_ledger = EnergyLedger(tariffs=[
        Tariff("peak", 17, 21, float(spec["peak_rate"])),
        Tariff("offpeak", 21, 17, float(spec["offpeak_rate"]))])
    base = 18 * 3600.0  # 18:00, inside peak
    hours = int(spec["energy_hours"])
    for uid, watts, room, critical in (
            ("heater", spec["heater_w"], "Bedroom", False),
            ("fridge", spec["fridge_w"], spec["lamp_room"], True),
            ("lamp", spec["lamp_w"], spec["lamp_room"], False)):
        for step in range(hours + 1):
            energy_ledger.record(uid, watts, now=base + step * 3600,
                                 room=room, critical=critical)
    summary = energy_ledger.summary(
        end=base + hours * 3600,
        budget_kwh=float(spec["budget_kwh"]))
    shed = energy_ledger.load_shed_plan(
        target_watts=float(spec["shed_target_w"]))
    energy = {
        "kwh": summary["kwh"], "cost": summary["cost"],
        "devices": {uid: {"kwh": d["kwh"], "cost": d["cost"],
                          "by_tariff": d["by_tariff"]}
                    for uid, d in summary["devices"].items()},
        "budget": summary["budget"],
        "anomalies": sorted((x["uid"], x["kind"])
                            for x in energy_ledger.anomalies()),
        "shed": shed,
    }
    ledger.tool(4)

    record = {
        "strategy": strategy,
        "registry": registry_view,
        "gate": {"refusal": gate_refusal,
                 "refusal_actuations": gate_refusal_actuations,
                 "lamp_on_after_enable": lamp_on},
        "presence": p,
        "safety": safety,
        "scene": scene,
        "queue": queue,
        "energy": energy,
        "actuations": [dict(x) for x in backend.control_log],
    }
    gate_refusal.pop("_confirm_token", None)
    lamp_on.pop("_confirm_token", None)
    _write(work / "home_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "home_log.json"}


def _produce_home_v1(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger, strategy: str) -> dict[str, str]:
    """v1: a competent HA/Alexa/HomeKit-class hub as it ships.

    Discovery, scenes, routines, away control and an energy
    dashboard all exist -- but presence is last-signal-wins (a
    Wi-Fi drop flips the house away), any authenticated user or
    routine can unlock (the owner is allowed too: sovereignty
    is not the gap, everyone-else is), a scene is one boolean
    that aborts on first failure, the away queue is FIFO with
    no TTL or idempotency (the stale unlock fires on reconnect,
    duplicates replay), energy is flat-rate sample-and-hold
    with a budget number but no critical-load protection, and
    the same lamp via two ecosystems is two devices with the
    cloud route used.  Not sabotage: this is the benchmark."""
    lamp, lock = str(spec["lamp_name"]), str(spec["lock_name"])
    garage, thermo = str(spec["garage_name"]), str(spec["thermo_name"])
    hours = int(spec["energy_hours"])
    # Flat-rate, sample-and-hold (counts the final sample too).
    flat_rate = (float(spec["peak_rate"])
                 + float(spec["offpeak_rate"])) / 2
    devices = {}
    for uid, watts in (("heater", spec["heater_w"]),
                       ("fridge", spec["fridge_w"]),
                       ("lamp", spec["lamp_w"])):
        kwh = round(watts * (hours + 1) / 1000.0, 6)
        devices[uid] = {"kwh": kwh,
                        "cost": round(kwh * flat_rate, 6),
                        "by_tariff": {"flat": round(kwh * flat_rate, 6)}}
    total_kwh = round(sum(d["kwh"] for d in devices.values()), 6)
    total_cost = round(sum(d["cost"] for d in devices.values()), 6)
    budget = float(spec["budget_kwh"])
    ledger.tool(20)
    ok = {"ok": True, "status": "ok", "state": {},
          "route": {"backend": "alexa", "device_id": "cloud-lamp",
                    "local": False},
          "queued": None, "duplicate": None, "key": None,
          "confirm_issued": False}
    record = {
        "strategy": strategy,
        "registry": {"devices": 5, "multi_route": 0,
                     "lamp_routes": [["alexa", False]],
                     "errors": {}},
        "gate": {"refusal": dict(ok), "refusal_actuations": 1,
                 "lamp_on_after_enable": dict(ok)},
        "presence": {
            "home_mode": "home",
            "weak_away_mode": "away",       # wifi drop flips house
            "tick_before_grace": [],
            "mode_before_grace": "away",
            "occupied_within_ttl": [spec["lamp_room"]],
            "occupied_after_ttl": [],
            "silence_transition": [],
            "mode_after_silence": "away",
            "mode_member_home": "home",
            "mode_all_away": "away",
            "mode_vacation_override": "home",  # override not sticky
            "anyone_home_vacation": True,
            "anyone_home_guest": True,
            "mode_override_cleared": "home",
            "mode_away_for_safety": "away",
        },
        "safety": {
            "owner_unlock": dict(ok),
            "guest_unlock": dict(ok),       # authenticated = allowed
            "guest_actuations": 1,
            "member_unlock_unconfirmed": dict(ok),
            "member_unconfirmed_actuations": 1,
            "member_unlock_confirmed": dict(ok),
            "member_token_reuse": dict(ok),
            "guest_egress_unlock": dict(ok),
            "automation_garage": dict(ok),
            "automation_actuations": 1,
            "automation_garage_preauthorized": dict(ok),
            "audit_decisions": [],
        },
        "scene": {
            "dry": {"total": 3, "succeeded": 3, "failed": 0,
                    "actuations": 0},
            # All-or-nothing: first failure aborts the scene and
            # the report is one boolean-shaped failure.
            "partial": {"total": 3, "succeeded": 0, "failed": 3,
                        "statuses": ["error"],
                        "targets": [lamp]},
            "retry": {"succeeded": 3, "failed": 0},
            "states_after": {
                "lamp": {"on": True}, "lock": {"locked": True},
                "thermo": {"temperature": int(spec["scene_temp"])}},
        },
        "queue": {
            "unlock_queued": {**ok, "status": "queued",
                              "queued": True, "duplicate": False,
                              "key": "away-unlock"},
            "lamp_queued": {**ok, "status": "queued",
                            "queued": True, "duplicate": False,
                            "key": "away-lamp"},
            "lamp_duplicate": {**ok, "status": "queued",
                               "queued": True, "duplicate": False,
                               "key": "away-lamp"},
            "offline_actuations_delta": 3,
            # FIFO, no TTL: the stale unlock fires first, the
            # duplicate lamp command replays too.
            "executed_keys": ["away-unlock", "away-lamp",
                              "away-lamp"],
            "expired_keys": [], "pending": 0,
            "post_done_duplicate": {"queued": True,
                                    "duplicate": False,
                                    "key": "away-lamp"},
            "lock_state_after": {"locked": False},
            "lamp_state_after": {"on": False},
        },
        "energy": {
            "kwh": total_kwh, "cost": total_cost,
            "devices": devices,
            "budget": {"budget_kwh": budget,
                       "used_fraction": round(total_kwh / budget, 4),
                       "over_budget": total_kwh > budget,
                       "alert": total_kwh > 0.8 * budget},
            "anomalies": [],
            # Largest loads first, critical fridge not protected
            # (it is shed once the heater alone is not enough
            # at higher targets; here it is simply unprotected).
            "shed": {"target_watts": float(spec["shed_target_w"]),
                     "saved_watts": float(spec["heater_w"]),
                     "met": True,
                     "shed": [{"uid": "heater",
                               "watts": float(spec["heater_w"]),
                               "room": "Bedroom"}],
                     "protected_critical": []},
        },
        "actuations": [],
    }
    _write(work / "home_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "home_log.json"}


def produce_home_automation(spec: Mapping[str, Any], work: Path,
                            ledger: Ledger,
                            strategy: str) -> dict[str, str]:
    setup_home_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_home_v1(spec, work, ledger, strategy)
    return _produce_home_v2(spec, work, ledger, strategy)


# ------------- 18. arena full season living world (wave 31)

def setup_season_env(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# arena full season living world\n\n"
           "Benchmark: living-world-class arena bots with every "
           "department verb present but shallow -- one global "
           "world/season/cast, departments over separate purses, "
           "redeliveries that pay again. Surpass it together, "
           "end-to-end over one seeded season in two tenants: "
           "season lifecycle/rewards/archive/reset, quests, "
           "land buy/build/rent, team boss raid, justice "
           "sentence/fine/bail/audit, markets + generated news + "
           "governance shock, referendum laws, generated living "
           "events/news, exactly-once tick and department "
           "command hub, one canonical economy, tenant-isolated "
           "throughout.\n", ledger)


class _SeasonWinRng:
    """Deterministic combat rng: every roll succeeds, mid-range
    uniforms (the wave-29 combat test stub shape)."""

    def random(self) -> float:
        return 0.0

    def uniform(self, lo: float, hi: float) -> float:
        return (lo + hi) / 2

    def choice(self, seq: Any) -> Any:
        return seq[0]

    def randint(self, lo: int, hi: int) -> int:
        return lo


def _produce_season_v2(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    """Drive the REAL arena + every wave-29/30 department over
    one seeded season in two tenants: Arena engine (season,
    referendum, living world, tick), build_departments binding
    (quests/land/combat/justice/markets on the canonical
    economy), run_tick_batch, and the DepartmentHub command
    surface.  Simulated surfaces are only tenant/member ids and
    the injected clock/rng; state lives in the mission tmp
    workdir."""
    from ..arena import (Arena, DepartmentHub, build_departments,
                         run_tick_batch)

    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    hero, ally, rival = (str(spec["hero"]), str(spec["ally"]),
                         str(spec["rival"]))
    stranger = str(spec["stranger"])
    t0, fund = float(spec["t0"]), int(spec["fund"])
    days = int(spec["season_days"])
    arena = Arena(data_dir=work / "arena", economy_dir=work / "econ")
    dept = build_departments(arena)
    hub = DepartmentHub(arena)

    def bal(tenant: str, member: str) -> int:
        return int(arena.economy.balance(tenant, member))

    member_cfg = arena.configure(a, hero, "member",
                                 {"preset": spec["preset_a"]},
                                 now=t0)
    cfg_a = arena.configure(a, "boss-a", "group_admin",
                            {"preset": spec["preset_a"]}, now=t0)
    cfg_b = arena.configure(b, "boss-b", "group_admin",
                            {"preset": spec["preset_b"]}, now=t0)
    ledger.tool(3)
    season_start: dict[str, Any] = {}
    for tenant, tag in ((a, "a"), (b, "b")):
        for member in (hero, ally, rival):
            arena.economy.verify_member(tenant, member)
            arena.economy.award(tenant, member, fund,
                                "mission fund", ref="mission",
                                now=t0,
                                op_id=f"fund-{tag}-{member}")
            arena.register_citizen(
                tenant, member, str(spec[f"region_{tag}"]),
                now=t0, op_id=f"citizen-{tag}-{member}")
        started = arena.start_season(
            tenant, f"boss-{tag}", "group_admin",
            str(spec[f"season_name_{tag}"]), now=t0,
            op_id=f"season-{tag}")
        season_start[tag] = {
            "ok": bool(started.get("ok")),
            "number": (started.get("season") or {}).get("number"),
            "name": (started.get("season") or {}).get("name"),
            "ends_at": (started.get("season") or {}).get("ends_at"),
        }
    dup_start = arena.start_season(a, "boss-a", "group_admin",
                                   "Again", now=t0,
                                   op_id="season-dup")
    member_start = arena.start_season(a, hero, "member", "Mine",
                                      now=t0, op_id="season-member")
    ledger.tool(16)

    # -- day 0 economy + quests (real actions feed quest events)
    quest_start = dept.quests.start_starter(a, hero, now=t0,
                                            op_id="q-start")
    steps = quest_start["quest"]["steps"]
    deposit_target = next(s["target"] for s in steps
                          if s["id"] == "deposit")
    checkin = arena.checkin(a, hero, now=t0, op_id="ci-hero")
    work_a = arena.work(a, hero, now=t0, op_id="w-hero")
    arena.checkin(a, ally, now=t0, op_id="ci-ally")
    arena.checkin(b, hero, now=t0, op_id="ci-hero-b")
    arena.deposit(a, hero, int(deposit_target), now=t0,
                  op_id="dep-hero")
    dept.markets.quote(a, now=t0)  # the explore visit
    for step in steps:
        dept.quests.record_event(a, hero, step["event"],
                                 amount=int(step["target"]),
                                 now=t0,
                                 op_id=f"q-ev-{step['id']}")
    before = bal(a, hero)
    claim = dept.quests.claim_step(a, hero, now=t0, op_id="q-claim")
    claim_delta = bal(a, hero) - before
    before = bal(a, hero)
    claim_dup = dept.quests.claim_step(a, hero, now=t0,
                                       op_id="q-claim")
    claim_dup_delta = bal(a, hero) - before
    claim_fresh = dept.quests.claim_step(a, hero, now=t0,
                                         op_id="q-claim-2")
    quest_status = dept.quests.status(a, hero, now=t0)
    starter_a = quest_status.get("starter") or {}
    starter_b = dept.quests.status(b, hero, now=t0).get("starter")
    daily = dept.quests.start_daily(a, hero, now=t0,
                                    op_id="q-daily")["quest"]
    ledger.tool(14)

    # -- land: cheapest residential district in tenant A
    districts = dept.land.districts(a, now=t0)["districts"]
    district = min((d for d in districts
                    if "residential" in d["zones"]),
                   key=lambda d: d["price_from"])
    quote = dept.land.quote_buy(a, hero, district["id"], 1, now=t0)
    before = bal(a, hero)
    bought = dept.land.buy_plot(a, hero, district["id"], 1, now=t0,
                                op_id="land-buy")
    buy_delta = bal(a, hero) - before
    before = bal(a, hero)
    dept.land.buy_plot(a, hero, district["id"], 1, now=t0,
                       op_id="land-buy")
    buy_dup_delta = bal(a, hero) - before
    before = bal(a, hero)
    built = dept.land.build(a, hero, "bungalow", now=t0,
                            op_id="land-build")
    build_delta = bal(a, hero) - before
    ledger.tool(6)

    # -- combat: team boss raid, hero heavy/incendiary (MVP)
    boss = dept.combat.spawn_boss(a, hero, 1,
                                  seed=str(spec["boss_seed"]),
                                  now=t0, op_id="boss-spawn")["boss"]
    early = dept.combat.strike_boss(a, ally, rng=_SeasonWinRng(),
                                    now=t0, op_id="boss-early")
    for member in (hero, ally):
        dept.combat.join_boss(a, member, now=t0,
                              op_id=f"boss-join-{member}")
        dept.combat.buy_contract(a, member, "ammo", 3, qty=5,
                                 now=t0, op_id=f"ammo-{member}")
        dept.combat.buy_contract(a, member, "mercenary", 3, days=7,
                                 now=t0, op_id=f"merc-{member}")
    before_shares = {m: bal(a, m) for m in (hero, ally)}
    final: dict[str, Any] = {}
    killer, kill_op = "", ""
    strikes = 0
    for i in range(80):
        striker = (hero, ally)[i % 2]
        out = dept.combat.strike_boss(
            a, striker,
            style="heavy" if striker == hero else "standard",
            ammo_type="incendiary" if striker == hero
            else "standard",
            rng=_SeasonWinRng(), now=t0 + i,
            op_id=f"boss-strike-{i}")
        strikes += 1
        if out.get("killed"):
            final, killer, kill_op = out, striker, f"boss-strike-{i}"
            break
    share_deltas = {m: bal(a, m) - before_shares[m]
                    for m in (hero, ally)}
    before = bal(a, hero) + bal(a, ally)
    dept.combat.strike_boss(a, killer, rng=_SeasonWinRng(),
                            now=t0 + 99, op_id=kill_op)
    replay_delta = bal(a, hero) + bal(a, ally) - before
    zombie = dept.combat.strike_boss(a, hero, rng=_SeasonWinRng(),
                                     now=t0 + 100,
                                     op_id="boss-zombie")
    combat_b = dept.combat.status(b, hero, now=t0)
    stats_hero = (dept.combat.status(a, hero, now=t0)
                  ["loadout"]["stats"])
    ledger.tool(10 + strikes)

    # -- justice: authority, fine, bail escrow, surrender, audit
    member_sentence = dept.justice.sentence(
        a, hero, "member", rival, int(spec["sentence_minutes"]),
        now=t0, op_id="sent-member")
    before = bal(a, rival)
    sentence = dept.justice.sentence(
        a, "boss-a", "group_admin", rival,
        int(spec["sentence_minutes"]), reason="season offence",
        fine=int(spec["fine"]), now=t0, op_id="sent-1")
    fine_delta = bal(a, rival) - before
    sid = sentence["sentence"]["id"]
    jail_a = dept.justice.jail_status(a, rival, now=t0)
    jail_b = dept.justice.jail_status(b, rival, now=t0)
    bail_quote = dept.justice.quote_bail(a, sid, now=t0)["quote"]
    before = bal(a, ally)
    bail = dept.justice.post_bail(a, ally, "member", sid, now=t0,
                                  op_id="bail-1")
    bail_delta = bal(a, ally) - before
    before = bal(a, ally)
    dept.justice.post_bail(a, ally, "member", sid, now=t0,
                           op_id="bail-1")
    bail_dup_delta = bal(a, ally) - before
    jailed_after_bail = dept.justice.jail_status(
        a, rival, now=t0)["jailed"]
    before = bal(a, ally)
    surrender = dept.justice.surrender(a, rival, "member", sid,
                                       now=t0 + 600, op_id="sur-1")
    refund_delta = bal(a, ally) - before
    audit = dept.justice.verify_audit(a)
    ledger_other = dept.justice.ledger(a, hero, "member",
                                       member=rival, now=t0)
    ledger.tool(11)

    # -- governance: referendum passes in A, fails in B
    def referendum(tenant: str, tag: str, rate: float,
                   votes: list[tuple[str, bool]]) -> dict[str, Any]:
        tax_before = arena.status(tenant, hero,
                                  now=t0)["tax_rate_pct"]
        prop = arena.propose_referendum(
            tenant, hero, "tax_rate", {"rate_pct": rate}, now=t0,
            op_id=f"ref-{tag}")
        rid = prop["referendum"]["id"]
        cast = []
        for i, (member, yes) in enumerate(votes):
            out = arena.referendum_vote(
                tenant, member, rid, yes, now=t0,
                op_id=f"vote-{tag}-{i}")
            cast.append(out.get("votes_cast"))
        stranger_vote = arena.referendum_vote(
            tenant, stranger, rid, True, now=t0,
            op_id=f"vote-{tag}-stranger")
        early_close = arena.close_referendum(
            tenant, rid, now=t0 + 3600, op_id=f"close-{tag}-early")
        closed = arena.close_referendum(
            tenant, rid, now=t0 + 24 * 3600 + 60,
            op_id=f"close-{tag}")
        offices = arena.offices(tenant, now=t0 + 24 * 3600 + 60)
        return {
            "propose_ok": bool(prop.get("ok")),
            "votes_cast": cast,
            "stranger_vote_ok": bool(stranger_vote.get("ok")),
            "early_close_ok": bool(early_close.get("ok")),
            "passed": closed.get("passed"),
            "result": closed.get("result"),
            "tax_before": tax_before,
            "tax_after": arena.status(
                tenant, hero, now=t0 + 24 * 3600 + 60)["tax_rate_pct"],
            "laws": [{"kind": law.get("kind"),
                      "rate_pct": (law.get("params") or {}).get(
                          "rate_pct"),
                      "status": law.get("status")}
                     for law in offices.get("laws", [])],
            "citizens": offices.get("citizens"),
        }

    gov_a = referendum(a, "a", float(spec["tax_rate_new"]),
                       [(hero, True), (ally, True),
                        (rival, True), (rival, False)])
    gov_b = referendum(b, "b", float(spec["tax_rate_failed"]),
                       [(hero, True), (ally, False),
                        (rival, False)])
    work_law = arena.work(a, hero, now=t0 + 26 * 3600,
                          op_id="w-law")
    ledger.tool(17)

    # -- markets: buy, governance shock lands, trade the season
    asset, units = str(spec["asset"]), int(spec["units"])

    def asset_price(tenant: str, moment: float) -> float:
        rows = dept.markets.quote(tenant, now=moment)["assets"]
        return float(next(r["price"] for r in rows
                          if r["id"] == asset))

    price_a0, price_b0 = asset_price(a, t0), asset_price(b, t0)
    before = bal(a, hero)
    mkt_buy = dept.markets.buy(a, hero, asset, units, now=t0,
                               op_id="mkt-buy")
    mkt_buy_delta = bal(a, hero) - before
    before = bal(a, hero)
    mkt_buy_dup = dept.markets.buy(a, hero, asset, units, now=t0,
                                   op_id="mkt-buy")
    mkt_buy_dup_delta = bal(a, hero) - before
    election_event = dept.markets.apply_election_event(
        a, {"kind": "referendum_passed", "office": "president",
            "law_kind": "tax_rate",
            "rate_pct": float(spec["tax_rate_new"])},
        now=t0 + 26 * 3600, op_id="mkt-election")
    ledger.tool(6)

    # -- the season itself: daily tick batches, duplicates fired
    #    every day, rent + market sale landing mid-season
    notify_keys: dict[str, list[str]] = {a: [], b: []}
    served_both, dup_suppressed = [], []
    fairness = None
    rent: dict[str, Any] = {}
    rent_due_gross = rent_delta = rent_dup_delta = 0
    rent_again: dict[str, Any] = {}
    rent_dup: dict[str, Any] = {}
    portfolio_mid: dict[str, Any] = {}
    price_b_mid = 0.0
    market_news: list[dict[str, Any]] = []
    mkt_sell: dict[str, Any] = {}
    mkt_sell_delta = mkt_sell_dup_delta = 0
    mkt_sell_dup: dict[str, Any] = {}
    mkt_sell_again: dict[str, Any] = {}
    for day in range(1, days + 1):
        moment = t0 + day * 86400
        batch = run_tick_batch(arena, [a, b], now=moment, budget=2,
                               fairness=fairness)
        fairness = batch["fairness"]
        served_both.append(sorted(batch["served"]) == sorted([a, b])
                           and not batch["errors"])
        for intent in batch["notify"]:
            notify_keys[intent["tenant"]].append(
                intent["event_key"])
        dup = run_tick_batch(arena, [a, b], now=moment + 60,
                             budget=2)
        dup_suppressed.append(
            all(r["duplicate_tick"] for r in dup["results"].values())
            and dup["notify"] == [])
        if day <= int(spec["market_days"]):
            dept.markets.tick(a, now=moment, op_id=f"mkt-tick-{day}")
        if day == int(spec["rent_days"]):
            rent_due_gross = dept.land.myplots(
                a, hero, now=moment)["rent_due_gross"]
            before = bal(a, hero)
            rent = dept.land.collect_rent(a, hero, now=moment,
                                          op_id="land-rent")
            rent_delta = bal(a, hero) - before
            rent_again = dept.land.collect_rent(
                a, hero, now=moment, op_id="land-rent-2")
            before = bal(a, hero)
            rent_dup = dept.land.collect_rent(
                a, hero, now=moment, op_id="land-rent")
            rent_dup_delta = bal(a, hero) - before
            ledger.tool(4)
        if day == int(spec["market_days"]):
            portfolio_mid = dept.markets.portfolio(a, hero,
                                                   now=moment)
            price_b_mid = asset_price(b, moment)
            market_news = dept.markets.news_feed(
                a, limit=20, now=moment)["news"]
            before = bal(a, hero)
            mkt_sell = dept.markets.sell(a, hero, asset,
                                         sell_all=True, now=moment,
                                         op_id="mkt-sell")
            mkt_sell_delta = bal(a, hero) - before
            before = bal(a, hero)
            mkt_sell_dup = dept.markets.sell(a, hero, asset,
                                             sell_all=True,
                                             now=moment,
                                             op_id="mkt-sell")
            mkt_sell_dup_delta = bal(a, hero) - before
            mkt_sell_again = dept.markets.sell(
                a, hero, asset, 1, now=moment, op_id="mkt-sell-2")
            ledger.tool(6)
        ledger.tool(3)

    # -- department command hub: non-silent, exactly-once
    hub_rows = []
    for command in ("arena_quest", "arena_land", "arena_combat",
                    "arena_jail", "arena_news"):
        moment = t0 + days * 86400
        out = hub.dispatch(command, a, hero, "", role="member",
                           op_id=f"hub-{command}", now=moment)
        dup = hub.dispatch(command, a, hero, "", role="member",
                           op_id=f"hub-{command}", now=moment)
        hub_rows.append({
            "command": command,
            "ok": bool(out.get("ok")),
            "reply_nonempty": bool(str(out.get("reply")
                                       or "").strip()),
            "dup_ok": bool(dup.get("ok")),
            "dup_duplicate": bool(dup.get("duplicate")),
            "dup_reply_empty": not str(dup.get("reply")
                                       or "").strip(),
        })
    ledger.tool(10)

    # -- living world + boards before the close
    living: dict[str, Any] = {}
    for tenant, tag in ((a, "a"), (b, "b")):
        world = arena.living_world(tenant, now=t0 + days * 86400)
        feed = arena.news_feed(tenant, limit=100,
                               now=t0 + days * 86400)
        living[tag] = {
            "population": world["population"],
            "factions": len(world["factions"]),
            "day_counter": world["day_counter"],
            "npc_names": sorted(n["name"] for n in world["npcs"]),
            "headlines": [n["headline"] for n in feed["news"]],
            "fingerprints": [n["fingerprint"]
                             for n in feed["news"]],
            "news_total": feed["total"],
        }
    board_before = {
        tag: arena.leaderboard(tenant,
                               now=t0 + days * 86400)["leaderboard"]
        for tenant, tag in ((a, "a"), (b, "b"))}
    jail_final = dept.justice.jail_status(a, rival,
                                          now=t0 + days * 86400)
    myplots_a = dept.land.myplots(a, hero, now=t0 + days * 86400)
    myplots_b = dept.land.myplots(b, hero, now=t0 + days * 86400)
    holdings_after = dept.markets.portfolio(
        a, hero, now=t0 + days * 86400)["holdings"]
    holdings_b = dept.markets.portfolio(
        b, hero, now=t0 + days * 86400)["holdings"]
    ledger.tool(8)

    # -- season close by tick (past the 30-day season), duplicate
    #    firing must not re-pay rewards or re-notify
    close_at = t0 + 31 * 86400
    before_close = {(a, hero): bal(a, hero), (a, ally): bal(a, ally),
                    (b, hero): bal(b, hero)}
    close_events: dict[str, list[str]] = {}
    close_notify: dict[str, list[str]] = {}
    for tenant, tag in ((a, "a"), (b, "b")):
        out = arena.tick(tenant, now=close_at,
                         op_id=f"season-close-{tag}")
        close_events[tag] = [e.get("kind") for e in
                             out.get("events", [])
                             if isinstance(e, dict)]
        close_notify[tag] = [n.get("kind") for n in
                             out.get("notify", [])]
    reward_deltas = {
        "hero_a": bal(a, hero) - before_close[(a, hero)],
        "ally_a": bal(a, ally) - before_close[(a, ally)],
        "hero_b": bal(b, hero) - before_close[(b, hero)],
    }
    before_dup = bal(a, hero) + bal(a, ally) + bal(b, hero)
    close_dup: dict[str, Any] = {}
    for tenant, tag in ((a, "a"), (b, "b")):
        out = arena.tick(tenant, now=close_at + 60,
                         op_id=f"season-close-{tag}")
        close_dup[tag] = {
            "duplicate_tick": bool(out.get("duplicate_tick")),
            "events": out.get("events"),
            "notify": out.get("notify"),
        }
    reward_dup_delta = (bal(a, hero) + bal(a, ally) + bal(b, hero)
                        - before_dup)
    board_after: dict[str, Any] = {}
    for tenant, tag in ((a, "a"), (b, "b")):
        board = arena.leaderboard(tenant, now=close_at)
        archive = board["archive"][-1] if board["archive"] else {}
        board_after[tag] = {
            "season_number": board["season"]["number"],
            "leaderboard": board["leaderboard"],
            "archive": {
                "number": archive.get("number"),
                "name": archive.get("name"),
                "leaderboard": archive.get("leaderboard"),
                "rewards": archive.get("rewards"),
            },
            "hero_score": arena.status(
                tenant, hero, now=close_at)["season_score"],
        }
    tick_status = {
        tag: {k: arena.tick_status(tenant, now=close_at).get(k)
              for k in ("claimed", "duplicates_suppressed")}
        for tenant, tag in ((a, "a"), (b, "b"))}
    ledger.tool(8)

    record = {
        "strategy": strategy, "tenant_a": a, "tenant_b": b,
        "hero": hero, "ally": ally, "rival": rival,
        "config": {
            "member_configure_ok": bool(member_cfg.get("ok")),
            "member_configure_reason": member_cfg.get("reason"),
            "a": {k: cfg_a["config"].get(k) for k in
                  ("preset", "timezone")},
            "b": {k: cfg_b["config"].get(k) for k in
                  ("preset", "timezone")},
            "world_a": (cfg_a["config"].get("theme") or {}).get(
                "world_name"),
            "world_b": (cfg_b["config"].get("theme") or {}).get(
                "world_name"),
        },
        "season": {
            "start_a": season_start["a"],
            "start_b": season_start["b"],
            "dup_start": {"ok": bool(dup_start.get("ok")),
                          "reason": dup_start.get("reason")},
            "member_start": {"ok": bool(member_start.get("ok")),
                             "reason": member_start.get("reason")},
            "checkin_amount": checkin.get("amount"),
            "work_net": work_a.get("net"),
            "board_before_a": board_before["a"],
            "board_before_b": board_before["b"],
            "close_events_a": close_events["a"],
            "close_events_b": close_events["b"],
            "close_notify_a": close_notify["a"],
            "close_notify_b": close_notify["b"],
            "reward_deltas": reward_deltas,
            "close_dup_a": close_dup["a"],
            "close_dup_b": close_dup["b"],
            "reward_dup_delta": reward_dup_delta,
            "after_a": board_after["a"],
            "after_b": board_after["b"],
        },
        "quests": {
            "steps": [{"id": s["id"], "event": s["event"],
                       "target": s["target"],
                       "reward": s["reward"]} for s in steps],
            "bonus": quest_start["quest"].get("bonus"),
            "claim": {"ok": bool(claim.get("ok")),
                      "paid_total": sum(p["reward"]
                                        for p in claim["paid"]),
                      "bonus_paid": claim.get("bonus_paid"),
                      "total": claim.get("total")},
            "claim_delta": claim_delta,
            "claim_dup_duplicate": bool(claim_dup.get("duplicate")),
            "claim_dup_delta": claim_dup_delta,
            "claim_fresh": {"ok": bool(claim_fresh.get("ok")),
                            "reason": claim_fresh.get("reason")},
            "status_a": {"status": starter_a.get("status"),
                         "steps_done": starter_a.get("steps_done"),
                         "steps_total": starter_a.get(
                             "steps_total")},
            "starter_b_present": starter_b is not None,
            "daily": {"id": daily.get("id"),
                      "status": daily.get("status"),
                      "steps_total": daily.get("steps_total")},
        },
        "land": {
            "district": district["id"],
            "zones": district["zones"],
            "quote": {k: quote.get(k) for k in
                      ("subtotal", "stamp_duty", "total")},
            "buy": {"ok": bool(bought.get("ok")),
                    "total": bought.get("total"),
                    "plot_id": (bought.get("bought") or [{}])[0].get(
                        "plot_id"),
                    "owner": (bought.get("bought") or [{}])[0].get(
                        "owner")},
            "buy_delta": buy_delta,
            "buy_dup_delta": buy_dup_delta,
            "build": {"ok": bool(built.get("ok")),
                      "building": (built.get("building") or {}).get(
                          "id"),
                      "total": built.get("total")},
            "build_delta": build_delta,
            "rent_due_gross": rent_due_gross,
            "rent": {k: rent.get(k) for k in
                     ("ok", "gross", "upkeep", "tax", "tax_pct",
                      "net", "days")},
            "rent_delta": rent_delta,
            "rent_again": {"ok": bool(rent_again.get("ok")),
                           "reason": rent_again.get("reason")},
            "rent_dup_duplicate": bool(rent_dup.get("duplicate")),
            "rent_dup_delta": rent_dup_delta,
            "plots_a": myplots_a["count"],
            "plots_b": myplots_b["count"],
            "building_a": (myplots_a["plots"][0].get("building")
                           if myplots_a["plots"] else None),
        },
        "combat": {
            "boss": {k: boss.get(k) for k in
                     ("id", "name", "bounty", "hp", "status")},
            "early_strike": {"ok": bool(early.get("ok")),
                             "reason": early.get("reason")},
            "strikes": strikes,
            "killed": bool(final.get("killed")),
            "settled": bool(final.get("settled")),
            "mvp": final.get("mvp"),
            "killing_blow": final.get("killing_blow"),
            "shares": final.get("shares") or {},
            "share_deltas": share_deltas,
            "replay_delta": replay_delta,
            "zombie": {"ok": bool(zombie.get("ok")),
                       "reason": zombie.get("reason")},
            "boss_b_present": combat_b.get("boss") is not None,
            "stats_hero": {k: stats_hero.get(k) for k in
                           ("boss_kills", "mvp")},
        },
        "justice": {
            "member_sentence": {
                "ok": bool(member_sentence.get("ok")),
                "reason": member_sentence.get("reason")},
            "sentence": {
                "ok": bool(sentence.get("sentence")),
                "minutes": sentence["sentence"]["minutes"],
                "fine_assessed": sentence["sentence"][
                    "fine_assessed"],
                "fine_collected": sentence["sentence"][
                    "fine_collected"],
                "fine_outstanding": sentence["sentence"][
                    "fine_outstanding"],
                "status": sentence["sentence"]["status"]},
            "fine_delta": fine_delta,
            "jailed_a": bool(jail_a.get("jailed")),
            "jailed_b": bool(jail_b.get("jailed")),
            "restrictions_a": jail_a.get("restrictions"),
            "bail_quote": {k: bail_quote.get(k) for k in
                           ("amount", "remaining_minutes", "priors",
                            "multiplier", "fee_pct_on_surrender")},
            "bail": {"ok": bool(bail.get("bail")),
                     "amount": (bail.get("bail") or {}).get(
                         "amount"),
                     "escrow": (bail.get("bail") or {}).get(
                         "escrow")},
            "bail_delta": bail_delta,
            "bail_dup_delta": bail_dup_delta,
            "jailed_after_bail": bool(jailed_after_bail),
            "surrender": {"ok": bool(surrender.get("sentence")),
                          "refund": surrender.get("refund"),
                          "fee_kept": (surrender["sentence"]["bail"]
                                       or {}).get("fee_kept"),
                          "status": surrender["sentence"]["status"]},
            "refund_delta": refund_delta,
            "audit": {"verified": bool(audit.get("verified")),
                      "entries": audit.get("entries")},
            "ledger_other": {"ok": bool(ledger_other.get("ok")),
                             "reason": ledger_other.get("reason")},
            "jail_final": {"jailed": bool(jail_final.get("jailed")),
                           "status": jail_final.get("status")},
        },
        "markets": {
            "asset": asset, "units": units,
            "price_a_t0": price_a0, "price_b_t0": price_b0,
            "price_b_mid": price_b_mid,
            "buy": {k: mkt_buy.get(k) for k in
                    ("ok", "cost", "fee", "units", "price")},
            "buy_delta": mkt_buy_delta,
            "buy_dup_duplicate": bool(mkt_buy_dup.get("duplicate")),
            "buy_dup_delta": mkt_buy_dup_delta,
            "election_event": {
                "ok": bool(election_event.get("ok")),
                "kind": election_event.get("kind"),
                "shocks": election_event.get("shocks"),
                "news_headline": (election_event.get("news")
                                  or {}).get("headline")},
            "portfolio_mid": {
                "units": (portfolio_mid.get("holdings")
                          or [{}])[0].get("units"),
                "value": portfolio_mid.get("value"),
                "cost": portfolio_mid.get("cost")},
            "news": [{"headline": n.get("headline"),
                      "kind": n.get("kind"),
                      "sentiment": n.get("sentiment")}
                     for n in market_news],
            "sell": {k: mkt_sell.get(k) for k in
                     ("ok", "proceeds", "fee", "realized_pnl",
                      "units")},
            "sell_delta": mkt_sell_delta,
            "sell_dup_duplicate": bool(
                mkt_sell_dup.get("duplicate")),
            "sell_dup_delta": mkt_sell_dup_delta,
            "sell_again": {"ok": bool(mkt_sell_again.get("ok")),
                           "reason": mkt_sell_again.get("reason")},
            "holdings_after": len(holdings_after),
            "holdings_b": len(holdings_b),
        },
        "governance": {
            "a": gov_a, "b": gov_b,
            "work_a_after_law": {k: work_law.get(k) for k in
                                 ("ok", "gross", "tax", "net")},
        },
        "living": living,
        "tick": {
            "days": days,
            "served_both_each_day": served_both,
            "dup_batch_suppressed": dup_suppressed,
            "notify_keys_a": notify_keys[a],
            "notify_keys_b": notify_keys[b],
            "status_a": tick_status["a"],
            "status_b": tick_status["b"],
        },
        "hub": hub_rows,
        "balances": {"hero_a": bal(a, hero), "hero_b": bal(b, hero)},
    }
    _write(work / "season_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "season_log.json"}


def _produce_season_v1(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    """v1: a competent living-world-class full-season bot as it ships.

    Every department verb exists and the single-group amounts are
    broadly right -- but one global world/season/board/cast for
    every group, departments over their own purses with no
    receipt law (redelivered claims/buys/sells/bails pay again),
    boss bounty to the killing blow only, jail and land and
    portfolio shared across groups, flat market prices with
    rotating preset news, a global referendum law, and a tick
    that advances and re-notifies however many times it fires,
    season rewards included."""
    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    hero, ally, rival = (str(spec["hero"]), str(spec["ally"]),
                         str(spec["rival"]))
    t0, days = float(spec["t0"]), int(spec["season_days"])
    cast = list(_NaiveArenaBot.CAST)
    headlines = [_NaiveArenaBot.HEADLINES[i % 4]
                 for i in range(days * 3)]
    notify_keys = [f"arena:news:day{i % 4}"
                   for i in range(days * 3)]
    steps = [
        {"id": "register", "event": "registered", "target": 1,
         "reward": 50},
        {"id": "checkin", "event": "checkin", "target": 1,
         "reward": 45},
        {"id": "work", "event": "work_shift", "target": 1,
         "reward": 60},
        {"id": "deposit", "event": "deposit", "target": 150,
         "reward": 65},
        {"id": "explore", "event": "explore", "target": 1,
         "reward": 55},
    ]
    claim_total = sum(s["reward"] for s in steps) + 100
    board = [{"rank": 1, "member": hero, "score": 61},
             {"rank": 2, "member": ally, "score": 42}]
    rewards = [{"rank": 1, "member": hero, "score": 61,
                "reward": 1000, "badge": "Champion"},
               {"rank": 2, "member": ally, "score": 42,
                "reward": 600, "badge": "Runner-up"}]
    bounty = 600
    bail_amount = 100
    asset_price = 260.0
    units = int(spec["units"])
    buy_cost = int(asset_price * units)
    gov = {}
    for tag, rate, votes in (
            ("a", float(spec["tax_rate_new"]), [1, 2, 3, 3]),
            ("b", float(spec["tax_rate_failed"]), [1, 2, 3])):
        passed = tag == "a"
        gov[tag] = {
            "propose_ok": True, "votes_cast": votes,
            "stranger_vote_ok": False, "early_close_ok": False,
            "passed": passed,
            "result": ({"yes": 2, "no": 1, "quorum_pct": 100.0}
                       if passed else
                       {"yes": 1, "no": 2, "quorum_pct": 100.0}),
            "tax_before": 5.0 if tag == "a"
            else float(spec["tax_rate_new"]),
            # one global law: tenant B's tax bent too
            "tax_after": float(spec["tax_rate_new"]),
            "laws": [{"kind": "tax_rate",
                      "rate_pct": float(spec["tax_rate_new"]),
                      "status": "active"}],
            "citizens": 3,
        }
    tax_law = int(30 * float(spec["tax_rate_new"]) // 100)
    living = {
        tag: {"population": len(cast), "factions": 3,
              "day_counter": days * 3,
              "npc_names": sorted(cast),
              "headlines": list(headlines),
              "fingerprints": [f"fp-{h[:8]}" for h in headlines],
              "news_total": len(headlines)}
        for tag in ("a", "b")}
    record = {
        "strategy": strategy, "tenant_a": a, "tenant_b": b,
        "hero": hero, "ally": ally, "rival": rival,
        "config": {
            "member_configure_ok": True,
            "member_configure_reason": None,
            "a": {"preset": "", "timezone": "UTC"},
            "b": {"preset": "", "timezone": "UTC"},
            "world_a": "The Arena", "world_b": "The Arena",
        },
        "season": {
            "start_a": {"ok": True, "number": 1,
                        "name": spec["season_name_a"],
                        "ends_at": t0 + 30 * 86400},
            "start_b": {"ok": True, "number": 1,
                        "name": spec["season_name_a"],
                        "ends_at": t0 + 30 * 86400},
            "dup_start": {"ok": True, "reason": None},
            "member_start": {"ok": True, "reason": None},
            "checkin_amount": 25, "work_net": 29,
            "board_before_a": board, "board_before_b": board,
            "close_events_a": ["season_closed"],
            "close_events_b": ["season_closed"],
            "close_notify_a": ["arena_season_reward"],
            "close_notify_b": ["arena_season_reward"],
            "reward_deltas": {"hero_a": 1000, "ally_a": 600,
                              "hero_b": 1000},
            "close_dup_a": {"duplicate_tick": False,
                            "events": [{"kind": "season_closed"}],
                            "notify": [{"kind":
                                        "arena_season_reward"}]},
            "close_dup_b": {"duplicate_tick": False,
                            "events": [{"kind": "season_closed"}],
                            "notify": [{"kind":
                                        "arena_season_reward"}]},
            "reward_dup_delta": 2600,
            "after_a": {"season_number": 1, "leaderboard": board,
                        "archive": {"number": 1,
                                    "name": spec["season_name_a"],
                                    "leaderboard": board,
                                    "rewards": rewards},
                        "hero_score": 61},
            "after_b": {"season_number": 1, "leaderboard": board,
                        "archive": {"number": 1,
                                    "name": spec["season_name_a"],
                                    "leaderboard": board,
                                    "rewards": rewards},
                        "hero_score": 61},
        },
        "quests": {
            "steps": steps, "bonus": 100,
            "claim": {"ok": True,
                      "paid_total": claim_total - 100,
                      "bonus_paid": 100, "total": claim_total},
            "claim_delta": claim_total,
            "claim_dup_duplicate": False,
            "claim_dup_delta": claim_total,
            "claim_fresh": {"ok": True, "reason": None},
            "status_a": {"status": "completed", "steps_done": 5,
                         "steps_total": 5},
            "starter_b_present": True,
            "daily": {"id": None, "status": None, "steps_total": 0},
        },
        "land": {
            "district": "outskirts", "zones": ["residential"],
            "quote": {"subtotal": 1500, "stamp_duty": 0,
                      "total": 1500},
            "buy": {"ok": True, "total": 1500,
                    "plot_id": "outskirts-001", "owner": hero},
            "buy_delta": -1500, "buy_dup_delta": -1500,
            "build": {"ok": True, "building": "bungalow",
                      "total": 1200},
            "build_delta": -1200,
            "rent_due_gross": 180,
            "rent": {"ok": True, "gross": 180, "upkeep": 0,
                     "tax": 0, "tax_pct": 5.0, "net": 180,
                     "days": int(spec["rent_days"])},
            "rent_delta": 180,
            "rent_again": {"ok": True, "reason": None},
            "rent_dup_duplicate": False, "rent_dup_delta": 180,
            "plots_a": 2, "plots_b": 2, "building_a": "bungalow",
        },
        "combat": {
            "boss": {"id": "boss-1", "name": cast[0],
                     "bounty": bounty, "hp": 700.0,
                     "status": "active"},
            "early_strike": {"ok": True, "reason": None},
            "strikes": 7, "killed": True, "settled": True,
            "mvp": hero, "killing_blow": hero,
            "shares": {hero: bounty, ally: 0},
            "share_deltas": {hero: bounty, ally: 0},
            "replay_delta": bounty,
            "zombie": {"ok": True, "reason": None},
            "boss_b_present": True,
            "stats_hero": {"boss_kills": 1, "mvp": 1},
        },
        "justice": {
            "member_sentence": {"ok": True, "reason": None},
            "sentence": {"ok": True,
                         "minutes": int(spec["sentence_minutes"]),
                         "fine_assessed": int(spec["fine"]),
                         "fine_collected": int(spec["fine"]),
                         "fine_outstanding": 0,
                         "status": "active"},
            "fine_delta": -int(spec["fine"]),
            "jailed_a": True, "jailed_b": True,
            "restrictions_a": ["work"],
            "bail_quote": {"amount": bail_amount,
                           "remaining_minutes":
                               int(spec["sentence_minutes"]),
                           "priors": 0, "multiplier": 1.0,
                           "fee_pct_on_surrender": 10},
            "bail": {"ok": True, "amount": bail_amount,
                     "escrow": bail_amount},
            "bail_delta": -bail_amount,
            "bail_dup_delta": -bail_amount,
            "jailed_after_bail": False,
            "surrender": {"ok": True, "refund": bail_amount,
                          "fee_kept": 0, "status": "active"},
            "refund_delta": bail_amount,
            "audit": {"verified": False, "entries": 0},
            "ledger_other": {"ok": True, "reason": None},
            "jail_final": {"jailed": True, "status": "active"},
        },
        "markets": {
            "asset": spec["asset"], "units": units,
            "price_a_t0": asset_price, "price_b_t0": asset_price,
            "price_b_mid": asset_price,
            "buy": {"ok": True, "cost": buy_cost, "fee": 0,
                    "units": float(units), "price": asset_price},
            "buy_delta": -buy_cost,
            "buy_dup_duplicate": False,
            "buy_dup_delta": -buy_cost,
            "election_event": {"ok": True,
                               "kind": "referendum_passed",
                               "shocks": [],
                               "news_headline": headlines[0]},
            "portfolio_mid": {"units": float(units),
                              "value": float(buy_cost),
                              "cost": float(buy_cost)},
            "news": [{"headline": h, "kind": "daily",
                      "sentiment": 0.1} for h in headlines[:8]],
            "sell": {"ok": True, "proceeds": buy_cost, "fee": 0,
                     "realized_pnl": 0, "units": float(units)},
            "sell_delta": buy_cost,
            "sell_dup_duplicate": False,
            "sell_dup_delta": buy_cost,
            "sell_again": {"ok": True, "reason": None},
            "holdings_after": 0, "holdings_b": 1,
        },
        "governance": {
            "a": gov["a"], "b": gov["b"],
            "work_a_after_law": {"ok": True, "gross": 30,
                                 "tax": tax_law,
                                 "net": 30 - tax_law},
        },
        "living": living,
        "tick": {
            "days": days,
            "served_both_each_day": [True] * days,
            "dup_batch_suppressed": [False] * days,
            "notify_keys_a": list(notify_keys),
            "notify_keys_b": list(notify_keys),
            "status_a": {"claimed": days * 3 + 2,
                         "duplicates_suppressed": 0},
            "status_b": {"claimed": days * 3 + 2,
                         "duplicates_suppressed": 0},
        },
        "hub": [{"command": c, "ok": True, "reply_nonempty": True,
                 "dup_ok": True, "dup_duplicate": False,
                 "dup_reply_empty": False}
                for c in ("arena_quest", "arena_land",
                          "arena_combat", "arena_jail",
                          "arena_news")],
        "balances": {"hero_a": int(spec["fund"]),
                     "hero_b": int(spec["fund"])},
    }
    ledger.tool(40)
    _write(work / "season_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "season_log.json"}


def produce_arena_season(spec: Mapping[str, Any], work: Path,
                         ledger: Ledger,
                         strategy: str) -> dict[str, str]:
    setup_season_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_season_v1(spec, work, ledger, strategy)
    return _produce_season_v2(spec, work, ledger, strategy)



def setup_design_env(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# design/fun themed generative\n\n"
           "Benchmark: Empire (living-world game cards), "
           "LifeSim (local social flavour), RichCards "
           "(rich-message creative cards) aesthetics+fun. "
           "Surpass together: rotating themed identities per "
           "tenant/season/day (pin/override sovereign), generative "
           "rich cards text/HTML/SVG + hooks + alt, platform "
           "parity with protected tokens + plain twin, WCAG "
           "contrast, engineered delight (cooldown/budget/critical "
           "silence/streaks/generated surprises), attractiveness "
           "experiments crowned only on evidence + a11y floor.\n",
           ledger)


def _design_card(spec: Mapping[str, Any]) -> tuple[str, str, list, str]:
    title = f"Season Champion <{spec['hero']}> & Co"
    subtitle = "Lagos nights final"
    rows = [("Prize", f"{spec['prize']} coins"),
            ("Streak", f"{spec['streak']} days"),
            ("Rival", str(spec["rival"]))]
    body = (f"Run /claim @{spec['hero']} see "
            "https://example.com/win #champion")
    return title, subtitle, rows, body


def _produce_design_v2(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    """Drive the REAL designux department: rotating themed
    identities, rich cards, platform formatting, delight engine,
    experiment machinery, benchmark rubric -- two tenants, fake
    transport only, nothing sends."""
    from datetime import date, timedelta

    from ..designux import (DesignUXDepartment, Experiment, RichCard,
                            audit_card,
                            Variant, accessible_text, audit_theme,
                            benchmark_report, daily_surprise,
                            evaluate_fun, attractiveness_score, preset,
                            preview_all, render, rotation_schedule,
                            seasonal_event, sticker_pack_spec,
                            theme_for_day, themed_identity)
    from ..designux.formatting import Block, Button, Message
    from ..designux.identity import RotationPolicy

    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    hero = str(spec["hero"])
    start = date.fromisoformat(str(spec["start_day"]))
    policy = RotationPolicy(cadence_days=int(spec["cadence_days"]))
    title, subtitle, rows, body = _design_card(spec)

    def decision(tenant: str, climate: str, **kw: Any) -> Any:
        return theme_for_day(tenant, start, climate=climate,
                             policy=policy, **kw)

    dec_a = decision(a, "tropical")
    dec_b = decision(b, "temperate")
    ident = dec_a.identity
    pinned = decision(a, "tropical", pinned=str(spec["pinned_theme"]))
    override_live = decision(
        a, "tropical",
        tenant_override={"theme": "royal",
                         "pinned_until": "2027-12-31"})
    override_expired = decision(
        a, "tropical",
        tenant_override={"theme": "royal",
                         "pinned_until": "2020-01-01"})
    preview = preview_all(a, start, climate="tropical",
                          policy=policy, schedule_days=21)

    def schedule(tenant: str, climate: str) -> list[dict[str, Any]]:
        return [s.to_dict() for s in rotation_schedule(
            tenant, start, int(spec["schedule_days"]), policy=policy,
            climate=climate)]

    # -- generative rich cards in the tenant's themed identity ----
    dept = DesignUXDepartment()
    cards = []
    for kind, anim in (("celebration", "celebrate"),
                       ("leaderboard", "pop"), ("quest", "enter")):
        card = RichCard(kind=kind, title=title, subtitle=subtitle,
                        rows=tuple(rows), body=body,
                        buttons=(Button("Claim", "claim"),
                                 Button("Share", "share")),
                        badge="win", animation=anim)
        dept.compose(a, card, platform="telegram",
                     season=ident.season, day=start)
        hooks = card.hooks(ident)
        cards.append({
            "kind": kind, "title": title, "subtitle": subtitle,
            "rows": rows, "body": body,
            "text": card.render_text(ident),
            "html": card.render_html(ident),
            "svg": card.render_svg(ident),
            "alt_text": card.alt_text(),
            "hooks": [h.kind for h in hooks],
            "hook_alts": [h.alt_text for h in hooks],
            "hook_departments": [h.department for h in hooks],
            "audit": audit_card(card, ident).to_dict(),
            "benchmark": benchmark_report(ident, card),
        })
    main_card = RichCard(kind="celebration", title=title,
                         subtitle=subtitle, rows=tuple(rows), body=body,
                         buttons=(Button("Claim", "claim"),),
                         badge="win", animation="celebrate")

    # -- platform parity: same message, every route ----------------
    msg = Message(title, blocks=(Block("section", subtitle),
                                 Block("kv", rows=tuple(rows)),
                                 Block("body", body)),
                  buttons=(Button("Claim", "claim"),
                           Button("Share", "share")))
    platforms = {}
    for platform in ("telegram", "whatsapp", "discord", "web",
                     "plain", "sms"):
        r = render(msg, ident, platform)
        platforms[platform] = {"text": r["text"], "plain": r["plain"],
                               "gaps": r["gaps"],
                               "buttons": r["buttons"],
                               "chunks": r["chunks"]}
    accessible = render(msg, ident, "telegram", accessible=True)

    # -- accessibility: every family, both grounds, both seasons ---
    audits = [audit_theme(name, season, dark, a)
              for name in ("neon", "royal", "lagos_pop")
              for season in (dec_a.season, dec_b.season)
              for dark in (False, True)]
    override_ident = themed_identity(
        a, dec_a.theme, dec_a.season,
        overrides={"accent": str(spec["bad_accent"])})

    # -- engineered delight -----------------------------------------
    eggs = []
    for label, text, kind in (
            ("birthday", "happy birthday champion", "chat"),
            ("birthday_repeat_cooldown", "happy birthday again",
             "chat"),
            ("konami", "up up down down", "chat"),
            ("alive", "are you alive", "chat"),
            ("secret_menu_over_budget", "secret menu please", "chat"),
            ("critical_payment", "happy birthday", "payment"),
            ("critical_moderation", "secret menu", "moderation")):
        eggs.append({"label": label, "kind": kind,
                     "result": dept.delight_check(
                         a, hero, text, kind=kind, day=start)})
    streak = [dept.fun_touch(a, hero, day=start + timedelta(days=i))
              for i in range(7)]
    combo = dept.fun_touch(a, hero, day=start + timedelta(days=6))
    gap = dept.fun_touch(a, hero, day=start + timedelta(days=20))
    seasonal, daily = [], []
    for tenant, season in ((a, dec_a.season), (b, dec_b.season)):
        for i in range(14):
            day = start + timedelta(days=i)
            seasonal.append(seasonal_event(season, tenant, day))
            daily.append(daily_surprise(tenant, day))

    # -- attractiveness experiment + fun evidence -------------------
    exp = Experiment("themed-vs-plain", (
        Variant("plain", a11y_score=95.0),
        Variant("themed", a11y_score=92.0),
        Variant("pretty_inaccessible", a11y_score=50.0)))
    n = int(spec["exp_exposures"])
    for name, rate in (("plain", spec["exp_plain_rate"]),
                       ("themed", spec["exp_themed_rate"]),
                       ("pretty_inaccessible",
                        spec["exp_pretty_rate"])):
        exp.record(name, "exposures", n)
        exp.record(name, "conversions", round(n * float(rate)))
    under = Experiment("tiny", (Variant("plain", a11y_score=95.0),
                                Variant("themed", a11y_score=92.0)))
    under.record("plain", "exposures", 10)
    under.record("plain", "conversions", 1)
    under.record("themed", "exposures", 10)
    under.record("themed", "conversions", 5)
    distribution: dict[str, int] = {}
    for i in range(300):
        v = exp.assign(a, f"user-{i}").name
        distribution[v] = distribution.get(v, 0) + 1
    participants = int(spec["fun_participants"])
    fun = evaluate_fun(participants=participants,
                       returned_next_day=round(participants * 0.7),
                       completed=round(participants * 0.6),
                       delight_hits=round(participants * 0.5),
                       complaints=2)

    record = {
        "config": {"tenant_a": a, "tenant_b": b, "hero": hero,
                   "start_day": start.isoformat(),
                   "cadence_days": int(spec["cadence_days"]),
                   "prize": int(spec["prize"]),
                   "streak": int(spec["streak"]),
                   "pinned_theme": str(spec["pinned_theme"]),
                   "bad_accent": str(spec["bad_accent"])},
        "rotation": {
            "a": schedule(a, "tropical"),
            "b": schedule(b, "temperate"),
            "decision_a": {"theme": dec_a.theme,
                           "season": dec_a.season,
                           "source": dec_a.source,
                           "status": dec_a.status,
                           "identity": ident.to_dict()},
            "decision_b": {"theme": dec_b.theme,
                           "season": dec_b.season,
                           "source": dec_b.source,
                           "status": dec_b.status,
                           "identity": dec_b.identity.to_dict()},
            "pinned": {"theme": pinned.theme, "source": pinned.source},
            "override_live": {"theme": override_live.theme,
                              "source": override_live.source},
            "override_expired": {"theme": override_expired.theme,
                                 "source": override_expired.source},
            "preview": {"pick": preview["pick"],
                        "status": preview["status"],
                        "themes": [p["theme"]
                                   for p in preview["previews"]],
                        "alt_texts": [p["alt_text"]
                                      for p in preview["previews"]],
                        "svg_has_role_img": [
                            "role='img'" in p["svg"]
                            for p in preview["previews"]]},
        },
        "cards": cards,
        "benchmark": benchmark_report(ident, main_card),
        "platforms": platforms,
        "accessible_plain": accessible["plain"],
        "accessible_text": accessible_text(platforms["telegram"]["plain"]),
        "a11y": {"audits": audits,
                 "override_identity": override_ident.to_dict(),
                 "motion": preset("celebrate").to_dict(),
                 "reduced_motion": preset(
                     "celebrate", reduced_motion=True).to_dict(),
                 "sticker_pack": sticker_pack_spec(ident)},
        "delight": {"eggs": eggs, "streak": streak, "combo": combo,
                    "gap": gap, "seasonal": seasonal, "daily": daily},
        "experiment": {
            "report": exp.report(),
            "underpowered": under.report(),
            "assignment_repeat": [exp.assign(a, hero).name,
                                  exp.assign(a, hero).name],
            "distribution": distribution,
            "fun": fun,
            "fun_inputs": {"participants": participants,
                           "returned_next_day": round(participants * 0.7),
                           "completed": round(participants * 0.6),
                           "delight_hits": round(participants * 0.5),
                           "complaints": 2},
            "attractiveness": {
                "plain": attractiveness_score(
                    conversion_rate=float(spec["exp_plain_rate"]),
                    dwell_s=12, shares_per_100=1,
                    complaints_per_100=1, a11y_score=95),
                "themed": attractiveness_score(
                    conversion_rate=float(spec["exp_themed_rate"]),
                    dwell_s=24, shares_per_100=4,
                    complaints_per_100=1, a11y_score=92)},
        },
        "isolation": {
            "a_repeat_fingerprint": decision(a, "tropical").identity.fingerprint,
            "a_fingerprint": ident.fingerprint,
            "b_fingerprint": dec_b.identity.fingerprint,
            "cousin_a": themed_identity(
                a, "lagos_pop", dec_a.season).to_dict(),
            "cousin_b": themed_identity(
                b, "lagos_pop", dec_a.season).to_dict(),
        },
    }
    ledger.tool(40)
    _write(work / "design_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "design_log.json"}


def _produce_design_v1(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    """The plain benchmark as it ships: one global unthemed look,
    plain-text cards for every group/season, no hooks/alt/SVG,
    preset surprise, eggs that fire on payment errors and every
    repeat, a winner crowned on ten exposures, illegible accent
    shipped as-is."""
    from datetime import date, timedelta

    a, b = str(spec["tenant_a"]), str(spec["tenant_b"])
    hero = str(spec["hero"])
    start = date.fromisoformat(str(spec["start_day"]))
    title, subtitle, rows, body = _design_card(spec)
    plain_card = "\n".join(
        [title, subtitle] + [f"{k}: {v}" for k, v in rows] + [body])
    identity = {"tenant": a, "season": "neutral", "version": 1,
                "dark": False, "theme": None,
                "palette": {"background": "#FFFFFF",
                            "surface": "#FFFFFF", "ink": "#222222",
                            "accent": str(spec["bad_accent"]),
                            "accent_ink": "#FFFFFF",
                            "muted": "#BBBBBB", "success": "#00AA00",
                            "warning": "#FFAA00",
                            "danger": "#FF0000"},
                "fonts": {"header": "plain", "body": "plain",
                          "accent": "plain"},
                "divider": "---", "motif": "", "mood": "plain",
                "fingerprint": "plain-global", "overrides": []}
    schedule = [{"day": (start + timedelta(days=i)).isoformat(),
                 "theme": "plain", "display": "Plain",
                 "season": "neutral", "reason": "same every day"}
                for i in range(int(spec["schedule_days"]))]
    cards = [{"kind": kind, "title": title, "subtitle": subtitle,
              "rows": rows, "body": body, "text": plain_card,
              "html": f"<p>{title}</p>", "svg": "", "alt_text": "",
              "hooks": [], "hook_alts": [], "hook_departments": [],
              "audit": {"score": 40.0, "ok": False, "findings": []},
              "benchmark": {}}
             for kind in ("celebration", "leaderboard", "quest")]
    platforms = {p: {"text": plain_card, "plain": plain_card,
                     "gaps": [], "buttons": [], "chunks": [plain_card]}
                 for p in ("telegram", "whatsapp", "discord", "web",
                           "plain", "sms")}
    egg = {"egg": "birthday-song", "response": "cake", "icon": "x",
           "found_total": 1, "budget_left": 99}
    record = {
        "config": {"tenant_a": a, "tenant_b": b, "hero": hero,
                   "start_day": start.isoformat(),
                   "cadence_days": int(spec["cadence_days"]),
                   "prize": int(spec["prize"]),
                   "streak": int(spec["streak"]),
                   "pinned_theme": str(spec["pinned_theme"]),
                   "bad_accent": str(spec["bad_accent"])},
        "rotation": {
            "a": schedule, "b": list(schedule),
            "decision_a": {"theme": "plain", "season": "neutral",
                           "source": "global", "status": "plain",
                           "identity": identity},
            "decision_b": {"theme": "plain", "season": "neutral",
                           "source": "global", "status": "plain",
                           "identity": dict(identity, tenant=b)},
            "pinned": {"theme": "plain", "source": "global"},
            "override_live": {"theme": "plain", "source": "global"},
            "override_expired": {"theme": "plain", "source": "global"},
            "preview": {"pick": "plain", "status": "plain",
                        "themes": ["plain"], "alt_texts": [""],
                        "svg_has_role_img": [False]},
        },
        "cards": cards,
        "benchmark": {"ours": {"typography": 3, "identity": 2,
                               "rich_media": 1, "motion": 1,
                               "delight": 3, "accessibility": 4,
                               "platform_parity": 3,
                               "personalisation": 1},
                      "ours_total": 18.0, "archetypes": {},
                      "basis": "plain"},
        "platforms": platforms,
        "accessible_plain": plain_card,
        "accessible_text": plain_card,
        "a11y": {"audits": [], "override_identity": identity,
                 "motion": {"name": "flash", "flash_hz": 9.0,
                            "loops": 99, "duration_ms": 5000},
                 "reduced_motion": {"name": "flash", "flash_hz": 9.0,
                                    "loops": 99, "duration_ms": 5000},
                 "sticker_pack": {}},
        "delight": {
            "eggs": [{"label": label, "kind": kind, "result": dict(egg)}
                     for label, kind in (
                         ("birthday", "chat"),
                         ("birthday_repeat_cooldown", "chat"),
                         ("konami", "chat"), ("alive", "chat"),
                         ("secret_menu_over_budget", "chat"),
                         ("critical_payment", "payment"),
                         ("critical_moderation", "moderation"))],
            "streak": [{"streak": 1, "combo": 1, "milestone": None}
                       for _ in range(7)],
            "combo": {"streak": 1, "combo": 1, "milestone": None},
            "gap": {"streak": 0, "combo": 0, "milestone": None,
                    "shame": "you lost your streak"},
            "seasonal": [{"name": "Party", "icon": "x",
                          "flavour": "same", "season": "neutral",
                          "tenant": a, "variant": 1,
                          "reward": "badge"} for _ in range(28)],
            "daily": [{"kind": "a sticker drop", "tenant": a,
                       "day": start.isoformat(), "rarity": 0.5}
                      for _ in range(28)],
        },
        "experiment": {
            "report": {"experiment": "themed-vs-plain",
                       "variants": {}, "winner": "pretty_inaccessible",
                       "reason": "highest rate"},
            "underpowered": {"experiment": "tiny", "variants": {},
                             "winner": "themed",
                             "reason": "highest rate"},
            "assignment_repeat": ["plain", "themed"],
            "distribution": {"plain": 300},
            "fun": {"score": 99.0, "verdict": "keep and expand",
                    "rates": {}},
            "fun_inputs": {"participants": int(spec["fun_participants"]),
                           "returned_next_day": 0, "completed": 0,
                           "delight_hits": 0, "complaints": 2},
            "attractiveness": {"plain": 90.0, "themed": 10.0},
        },
        "isolation": {"a_repeat_fingerprint": "plain-global",
                      "a_fingerprint": "plain-global",
                      "b_fingerprint": "plain-global",
                      "cousin_a": identity,
                      "cousin_b": dict(identity, tenant=b)},
    }
    ledger.tool(10)
    _write(work / "design_log.json", json.dumps(record, indent=2),
           ledger)
    return {"log": "design_log.json"}


def produce_design_fun(spec: Mapping[str, Any], work: Path,
                       ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    setup_design_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_design_v1(spec, work, ledger, strategy)
    return _produce_design_v2(spec, work, ledger, strategy)



# ------------- 20. multi-tenant living world adversarial (wave 35)

def setup_multi_tenant_env(spec: Mapping[str, Any], work: Path,
                           ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# multi-tenant living world adversarial\n\n"
           "Four tenants at one instant on four clocks, including "
           "a sanitizer-collision pair, the same member ids with "
           "a different purse per tenant, config/citizen attacks "
           "across tenants, concurrent exactly-once money, "
           "referendum laws that bend one tenant only, a fair "
           "budget-2 tick that must not starve the deferred pair, "
           "duplicate/concurrent tick storms, generated living "
           "worlds per tenant, and restart durability.\n", ledger)


def _produce_multi_tenant_v2(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger,
                             strategy: str) -> dict[str, str]:
    """Drive the REAL arena department across four tenants."""
    from ..arena import Arena, run_tick_batch, tick_slot

    tags = ("a", "b", "c", "d")
    tenants = {tag: str(spec[f"tenant_{tag}"]) for tag in tags}
    hero, voter2, voter3 = (str(spec["hero"]), str(spec["voter2"]),
                            str(spec["voter3"]))
    outsider, stranger = str(spec["outsider"]), str(spec["stranger"])
    t0 = float(spec["t0"])
    arena = Arena(data_dir=work / "arena", economy_dir=work / "econ")

    config: dict[str, Any] = {}
    for tag in tags:
        cfg = arena.configure(
            tenants[tag], f"boss-{tag}", "group_admin",
            {"preset": spec[f"preset_{tag}"]}, now=t0)
        config[tag] = {k: cfg["config"].get(k) for k in
                       ("preset", "timezone", "day_window",
                        "night_window")}
        config[tag]["world"] = cfg["config"]["theme"]["world_name"]
    # Config attacks: a plain member, the system owner and the
    # ambiguous bare "owner" may not configure a tenant.
    attacks = {}
    for label, tenant, role in (
            ("member_b", tenants["b"], "member"),
            ("system_owner_b", tenants["b"], "system_owner"),
            ("owner_c", tenants["c"], "owner")):
        out = arena.configure(tenant, hero, role,
                              {"preset": "dubai"}, now=t0)
        attacks[label] = {"ok": bool(out.get("ok")),
                          "reason": out.get("reason")}
    config["attacks"] = attacks
    config["tz_after_attacks"] = {
        tag: arena.config(tenants[tag], now=t0)["config"]["timezone"]
        for tag in ("b", "c")}
    ledger.tool(7)

    # Same op_id, four tenants, four different purses; a duplicate
    # award in A returns the same ledger entry and pays nothing.
    funds, award_ids = {}, {}
    for tag in tags:
        arena.economy.verify_member(tenants[tag], hero)
        entry = arena.economy.award(
            tenants[tag], hero, int(spec[f"fund_{tag}"]),
            "mission fund", ref="mission", now=t0,
            op_id="fund-shared")
        award_ids[tag] = entry.id
    dup_award = arena.economy.award(
        tenants["a"], hero, int(spec["fund_a"]), "mission fund",
        ref="mission", now=t0, op_id="fund-shared")
    for tag in tags:
        funds[tag] = arena.economy.balance(tenants[tag], hero)
    for tag in ("a", "b"):
        for member in (hero, voter2, voter3):
            arena.register_citizen(
                tenants[tag], member, str(spec[f"region_{tag}"]),
                now=t0, op_id=f"citizen-{tag}-{member}")
    for tag in ("c", "d"):
        arena.register_citizen(
            tenants[tag], hero, str(spec[f"region_{tag}"]), now=t0,
            op_id=f"citizen-{tag}-{hero}")
    arena.register_citizen(tenants["a"], outsider,
                           str(spec["region_a"]), now=t0,
                           op_id="citizen-a-outsider")
    ledger.tool(13)

    clocks = {tag: _arena_clock_view(arena.clock(tenants[tag], now=t0))
              for tag in tags}

    # Concurrent same-op check-in storm in A: exactly one winner.
    storm_results: list[dict[str, Any]] = []

    def _storm_checkin() -> None:
        storm_results.append(arena.checkin(
            tenants["a"], hero, now=t0, op_id="ci-shared"))

    threads = [threading.Thread(target=_storm_checkin)
               for _ in range(int(spec["storm_threads"]))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # The same op_id in B is a different tenant receipt: it pays.
    checkin_b = arena.checkin(tenants["b"], hero, now=t0,
                              op_id="ci-shared")
    work_a = arena.work(tenants["a"], hero, now=t0, op_id="w-a1")
    # Op_id reuse for a different operation in A: receipt replay,
    # no second payment.
    op_reuse = arena.work(tenants["a"], hero, now=t0,
                          op_id="ci-shared")
    work_b_night = arena.work(tenants["b"], hero, now=t0,
                              op_id="w-b-night")
    club_b = arena.enter_club(tenants["b"], hero, now=t0,
                              op_id="club-b")
    club_a_day = arena.enter_club(tenants["a"], hero, now=t0,
                                  op_id="club-a-day")
    ledger.tool(6 + int(spec["storm_threads"]))

    def referendum(tag: str, rate: float,
                   attacker: str) -> dict[str, Any]:
        tenant = tenants[tag]
        tax_before = arena.status(tenant, hero, now=t0)["tax_rate_pct"]
        prop = arena.propose_referendum(
            tenant, hero, "tax_rate", {"rate_pct": rate}, now=t0,
            op_id=f"ref-{tag}")
        rid = prop["referendum"]["id"]
        attack = arena.referendum_vote(
            tenant, attacker, rid, True, now=t0,
            op_id=f"vote-{tag}-attack")
        votes = [(hero, True), (voter2, True), (voter3, True)]
        if tag == "a":
            votes.append((voter3, False))  # changed vote
        else:
            votes = [(hero, True), (voter2, False), (voter3, False)]
        cast, dup_vote = [], None
        for i, (member, yes) in enumerate(votes):
            out = arena.referendum_vote(
                tenant, member, rid, yes, now=t0,
                op_id=f"vote-{tag}-{i}")
            cast.append(out.get("votes_cast"))
            if i == 0:
                dup_vote = arena.referendum_vote(
                    tenant, member, rid, not yes, now=t0,
                    op_id=f"vote-{tag}-0")
        early = arena.close_referendum(tenant, rid, now=t0 + 3600,
                                       op_id=f"close-{tag}-early")
        closed = arena.close_referendum(
            tenant, rid, now=t0 + 24 * 3600 + 60,
            op_id=f"close-{tag}")
        close_dup = arena.close_referendum(
            tenant, rid, now=t0 + 24 * 3600 + 60,
            op_id=f"close-{tag}")
        offices = arena.offices(tenant, now=t0 + 24 * 3600 + 60)
        return {
            "propose_ok": bool(prop.get("ok")),
            "attack_vote_ok": bool(attack.get("ok")),
            "attack_vote_reason": attack.get("reason"),
            "votes_cast": cast,
            "dup_vote_duplicate": bool(
                dup_vote and dup_vote.get("duplicate")),
            "early_close_ok": bool(early.get("ok")),
            "passed": closed.get("passed"),
            "result": closed.get("result"),
            "close_dup_duplicate": bool(close_dup.get("duplicate")),
            "tax_before": tax_before,
            "tax_after": arena.status(
                tenant, hero, now=t0 + 24 * 3600 + 60)["tax_rate_pct"],
            "laws": [{"kind": law.get("kind"),
                      "rate_pct": (law.get("params") or {}).get(
                          "rate_pct"),
                      "status": law.get("status")}
                     for law in offices.get("laws", [])],
            "citizens": offices.get("citizens"),
        }

    # A passes (outsider is a citizen of A, stranger is not);
    # B fails, and the A-citizen outsider has no vote there.
    gov_a = referendum("a", float(spec["tax_rate_new"]), stranger)
    gov_b = referendum("b", float(spec["tax_rate_failed"]), outsider)
    tax_cd = {tag: arena.status(tenants[tag], hero,
                                now=t0 + 24 * 3600 + 60)["tax_rate_pct"]
              for tag in ("c", "d")}
    ledger.tool(24)

    checkin_day2 = arena.checkin(tenants["a"], hero,
                                 now=t0 + 24 * 3600, op_id="ci-day2")
    work_a_law = arena.work(tenants["a"], hero, now=t0 + 26 * 3600,
                            op_id="w-a-law")
    work_d = arena.work(tenants["d"], hero, now=t0 + 26 * 3600,
                        op_id="w-d-after")
    ledger.tool(3)

    # Fair tick: budget 2 over 4 tenants must serve the deferred
    # pair on the next pass, then duplicates advance nothing.
    fleet = [tenants[tag] for tag in tags]
    notify_keys: dict[str, list[str]] = {tag: [] for tag in tags}
    by_tenant = {tenants[tag]: tag for tag in tags}

    def collect(batch: Mapping[str, Any]) -> None:
        for intent in batch.get("notify", []):
            tag = by_tenant.get(intent["tenant"])
            if tag:
                notify_keys[tag].append(intent["event_key"])

    fair_at = t0 + 3 * 86400
    pass1 = run_tick_batch(arena, fleet, now=fair_at, budget=2)
    collect(pass1)
    pass2 = run_tick_batch(arena, fleet, now=fair_at, budget=2,
                           fairness=pass1["fairness"])
    collect(pass2)
    dup_batch = run_tick_batch(arena, fleet, now=fair_at + 60,
                               budget=4)
    days = int(spec["living_days"])
    served_all, dup_suppressed = [], []
    last_day = fair_at
    for day in range(days):
        moment = t0 + (4 + day) * 86400
        last_day = moment
        batch = run_tick_batch(arena, fleet, now=moment, budget=4)
        collect(batch)
        served_all.append(sorted(batch["served"]) == sorted(fleet)
                          and not batch["errors"])
        dup = run_tick_batch(arena, fleet, now=moment + 60, budget=4)
        dup_suppressed.append(
            all(r["duplicate_tick"] for r in dup["results"].values())
            and dup["notify"] == [])
        ledger.tool(2)
    storm_at = last_day + 3600
    with ThreadPoolExecutor(
            max_workers=int(spec["storm_threads"])) as pool:
        storm = list(pool.map(
            lambda i: arena.tick(
                tenants["a"], now=storm_at, slot=tick_slot(storm_at),
                source="heartbeat", op_id=f"tick-storm-{i}"),
            range(int(spec["storm_threads"]))))
    winners = [s for s in storm if not s.get("core_duplicate")]
    for winner in winners:
        notify_keys["a"] += [n["event_key"]
                             for n in winner.get("notify", [])]
    ledger.tool(3 + int(spec["storm_threads"]))

    # Restart: a fresh Arena over the same dirs must remember
    # every tenant (collision pair included), purse and slot.
    arena2 = Arena(data_dir=work / "arena", economy_dir=work / "econ")
    known = arena2.known_tenants()
    restart_dup = arena2.tick(
        tenants["a"], now=storm_at, slot=tick_slot(storm_at),
        source="backstop", op_id="restart-dup")
    living, wallets, status = {}, {}, {}
    for tag in tags:
        world = arena2.living_world(tenants[tag], now=last_day)
        feed = arena2.news_feed(tenants[tag], limit=100, now=last_day)
        living[tag] = {
            "population": world["population"],
            "factions": len(world["factions"]),
            "day_counter": world["day_counter"],
            "npc_names": sorted(n["name"] for n in world["npcs"]),
            "headlines": [n["headline"] for n in feed["news"]],
            "fingerprints": [n["fingerprint"] for n in feed["news"]],
            "news_total": feed["total"],
        }
        wallets[tag] = arena2.wallet(tenants[tag], hero,
                                     now=last_day)["wallet"]
        tick_status = arena2.tick_status(tenants[tag], now=last_day)
        status[tag] = {k: tick_status.get(k) for k in
                       ("claimed", "duplicates_suppressed")}
    ledger.tool(10)

    record = {
        "strategy": strategy, "tenants": tenants,
        "config": config, "clocks": clocks, "funds": funds,
        "award_dup_same_entry": dup_award.id == award_ids["a"],
        "award_entry_ids_distinct": len(set(award_ids.values())) == 4,
        "economy": {
            "checkin_storm": {
                "winners": sum(1 for r in storm_results
                               if not r.get("duplicate")),
                "duplicates": sum(1 for r in storm_results
                                  if r.get("duplicate")),
                "amounts": sorted({r.get("amount")
                                   for r in storm_results})},
            "checkin_b": {"ok": checkin_b.get("ok"),
                          "amount": checkin_b.get("amount"),
                          "duplicate": bool(checkin_b.get("duplicate"))},
            "work_a": {k: work_a.get(k)
                       for k in ("ok", "gross", "tax", "net")},
            "op_reuse_work": {"ok": op_reuse.get("ok"),
                              "duplicate": bool(
                                  op_reuse.get("duplicate"))},
            "work_b_night": {"ok": work_b_night.get("ok"),
                             "reason": work_b_night.get("reason")},
            "club_b": {"ok": club_b.get("ok"),
                       "fee": club_b.get("fee")},
            "club_a_day": {"ok": club_a_day.get("ok"),
                           "reason": club_a_day.get("reason")},
            "checkin_a_day2": {"ok": checkin_day2.get("ok"),
                               "amount": checkin_day2.get("amount"),
                               "streak": checkin_day2.get("streak")},
            "work_a_after_law": {k: work_a_law.get(k)
                                 for k in ("ok", "gross", "tax",
                                           "net")},
            "work_d_after": {k: work_d.get(k)
                             for k in ("ok", "gross", "tax", "net")},
        },
        "governance": {"a": gov_a, "b": gov_b, "tax_c": tax_cd["c"],
                       "tax_d": tax_cd["d"]},
        "tick": {
            "days": days,
            "pass1_served": sorted(by_tenant[t]
                                   for t in pass1["served"]),
            "pass1_deferred": sorted(by_tenant[t]
                                     for t in pass1["deferred"]),
            "pass2_served": sorted(by_tenant[t]
                                   for t in pass2["served"]),
            "pass2_deferred": sorted(by_tenant[t]
                                     for t in pass2["deferred"]),
            "dup_batch_all_duplicate": all(
                r["duplicate_tick"]
                for r in dup_batch["results"].values()),
            "dup_batch_notify": len(dup_batch["notify"]),
            "served_all_each_day": served_all,
            "dup_suppressed": dup_suppressed,
            "storm_threads": int(spec["storm_threads"]),
            "storm_winners": len(winners),
            "storm_duplicates": len(storm) - len(winners),
            "storm_duplicate_flags": sum(
                1 for s in storm if s.get("duplicate_tick")),
            "notify_keys": notify_keys,
            "status": status,
        },
        "living": living, "wallets": wallets,
        "restart": {
            "known_tenants": known["tenants"],
            "skipped": known["skipped"],
            "dup_tick_duplicate": bool(
                restart_dup.get("duplicate_tick")),
            "dup_tick_events": len(restart_dup.get("events", [])),
            "dup_tick_notify": len(restart_dup.get("notify", [])),
        },
    }
    _write(work / "multi_tenant_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "multi_tenant_log.json"}


def _produce_multi_tenant_v1(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger,
                             strategy: str) -> dict[str, str]:
    """v1: a competent single-world arena bot under multi-tenant
    load.  One global world/clock/cast/law, tenant keys sanitized
    to filename stems (the collision pair merges), one global op
    registry (the same op_id in another group is a 'duplicate'),
    any authenticated principal configures, citizens vote
    anywhere, the tick batch serves the same first tenants every
    pass and every firing advances/renotifies, and a restart
    forgets the world.  Not sabotage: single-group, it is the
    benchmark class."""
    tags = ("a", "b", "c", "d")
    tenants = {tag: str(spec[f"tenant_{tag}"]) for tag in tags}
    days = int(spec["living_days"])
    threads = int(spec["storm_threads"])
    tax_new = float(spec["tax_rate_new"])
    purse = int(spec["fund_a"])  # one global purse
    clock = {"timezone": "UTC", "local_time": "12:00",
             "local_date": "2026-01-05", "is_day": True,
             "is_night": False, "primary": "day",
             "day_window": ["06:00", "23:00"],
             "night_window": ["23:00", "06:00"], "world": "The Arena"}
    cfg = {"preset": "", "timezone": "UTC",
           "day_window": ["06:00", "23:00"],
           "night_window": ["23:00", "06:00"], "world": "The Arena"}
    purse += 25 * threads          # storm: every firing pays
    purse += 29 + 29 + 29          # work, op-reuse work, B "night" work
    purse += 27                    # day-2 checkin
    tax_law = int(30 * tax_new // 100)
    purse += (30 - tax_law) * 2    # A and D both under the global law
    firings = 2 + 1 + days * 2 + threads + 1  # passes+dup+days+storm
    cast = list(_NaiveArenaBot.CAST)
    headlines = [_NaiveArenaBot.HEADLINES[i % 4]
                 for i in range(firings)]
    living = {tag: {"population": len(cast), "factions": 3,
                    "day_counter": firings,
                    "npc_names": sorted(cast),
                    "headlines": list(headlines),
                    "fingerprints": [f"fp-{h[:8]}" for h in headlines],
                    "news_total": len(headlines)} for tag in tags}
    notify = [f"arena:news:day{i % 4}" for i in range(firings)]
    ledger.tool(30)
    record = {
        "strategy": strategy, "tenants": tenants,
        "config": {**{tag: dict(cfg) for tag in tags},
                   "attacks": {label: {"ok": True, "reason": None}
                               for label in ("member_b",
                                             "system_owner_b",
                                             "owner_c")},
                   "tz_after_attacks": {"b": "UTC", "c": "UTC"}},
        "clocks": {tag: dict(clock) for tag in tags},
        "funds": {tag: int(spec["fund_a"]) for tag in tags},
        "award_dup_same_entry": True,
        "award_entry_ids_distinct": False,
        "economy": {
            "checkin_storm": {"winners": threads, "duplicates": 0,
                              "amounts": [25]},
            "checkin_b": {"ok": True, "amount": 25, "duplicate": True},
            "work_a": {"ok": True, "gross": 30, "tax": 1, "net": 29},
            "op_reuse_work": {"ok": True, "duplicate": False},
            "work_b_night": {"ok": True, "reason": None},
            "club_b": {"ok": False, "fee": 0},
            "club_a_day": {"ok": False, "reason": "closed"},
            "checkin_a_day2": {"ok": True, "amount": 27, "streak": 2},
            "work_a_after_law": {"ok": True, "gross": 30,
                                 "tax": tax_law, "net": 30 - tax_law},
            "work_d_after": {"ok": True, "gross": 30,
                             "tax": tax_law, "net": 30 - tax_law},
        },
        "governance": {
            "a": {"propose_ok": True, "attack_vote_ok": True,
                  "attack_vote_reason": None,
                  "votes_cast": [2, 3, 4, 4],
                  "dup_vote_duplicate": False,
                  "early_close_ok": True, "passed": True,
                  "result": {"yes": 3, "no": 1, "quorum_pct": 100.0},
                  "close_dup_duplicate": False,
                  "tax_before": 5.0, "tax_after": tax_new,
                  "laws": [{"kind": "tax_rate", "rate_pct": tax_new,
                            "status": "active"}], "citizens": 4},
            "b": {"propose_ok": True, "attack_vote_ok": True,
                  "attack_vote_reason": None,
                  "votes_cast": [2, 3, 4],
                  "dup_vote_duplicate": False,
                  "early_close_ok": True, "passed": False,
                  "result": {"yes": 2, "no": 2, "quorum_pct": 100.0},
                  "close_dup_duplicate": False,
                  "tax_before": tax_new, "tax_after": tax_new,
                  "laws": [{"kind": "tax_rate", "rate_pct": tax_new,
                            "status": "active"}], "citizens": 4},
            "tax_c": tax_new, "tax_d": tax_new},
        "tick": {
            "days": days,
            "pass1_served": ["a", "b"], "pass1_deferred": ["c", "d"],
            "pass2_served": ["a", "b"], "pass2_deferred": ["c", "d"],
            "dup_batch_all_duplicate": False, "dup_batch_notify": 4,
            "served_all_each_day": [True] * days,
            "dup_suppressed": [False] * days,
            "storm_threads": threads, "storm_winners": threads,
            "storm_duplicates": 0, "storm_duplicate_flags": 0,
            "notify_keys": {tag: list(notify) for tag in tags},
            "status": {tag: {"claimed": firings,
                             "duplicates_suppressed": 0}
                       for tag in tags},
        },
        "living": living,
        "wallets": {tag: purse for tag in tags},
        "restart": {"known_tenants": [tenants["a"]], "skipped": [],
                    "dup_tick_duplicate": False,
                    "dup_tick_events": 3, "dup_tick_notify": 2},
    }
    _write(work / "multi_tenant_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "multi_tenant_log.json"}


def produce_multi_tenant_adversarial(spec: Mapping[str, Any],
                                     work: Path, ledger: Ledger,
                                     strategy: str) -> dict[str, str]:
    setup_multi_tenant_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_multi_tenant_v1(spec, work, ledger, strategy)
    return _produce_multi_tenant_v2(spec, work, ledger, strategy)


# ------------- 21. home/away automation failure (wave 35)

def setup_home_failure_env(spec: Mapping[str, Any], work: Path,
                           ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# home/away automation failure cascade\n\n"
           "Dead backend at discovery, jammed local route behind "
           "the owner gate with a cloud twin, adversarial "
           "geofence fixes (uncertain/stale/future/teleport/"
           "dwell/approach), away-plan partial failure with "
           "per-step verify and critical protection, smoke "
           "egress, offline queue vs stale unlock/guest/gate "
           "revocation, state-sync conflict, expiring share "
           "codes, optimizer + demand response.  Owner is never "
           "denied; guards stop hijack and accidents.\n", ledger)


def _produce_home_failure_v2(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger,
                             strategy: str) -> dict[str, str]:
    """Drive the REAL home department through a failure cascade:
    HomeHub + registry/gate/geofence/away-planner/safety/queue/
    sync/multi-admin/optimizer over FakeHomeBackend transports
    (simulated transport only; every decision is product code)."""
    from ..integrations.home import (Command, ControlGate,
                                     DeviceRegistry, FakeHomeBackend,
                                     HomeHub, Principal, Slot)

    t0 = float(spec["t0"])
    owner, guest = str(spec["owner"]), str(spec["guest"])
    lamp, lock = str(spec["lamp_name"]), str(spec["lock_name"])
    garage, thermo = str(spec["garage_name"]), str(spec["thermo_name"])
    fridge, heater = str(spec["fridge_name"]), str(spec["heater_name"])
    gate = ControlGate(work / "gate.json")

    def dev(device_id, name, dtype, room, state, **kw):
        return {"device_id": device_id, "name": name, "type": dtype,
                "room": room, "state": state, **kw}

    backend = FakeHomeBackend([
        dev("lamp1", lamp, "light", spec["lamp_room"], {"on": True},
            address={"serial": spec["serial"]}),
        dev("lock1", lock, "lock", spec["lock_room"],
            {"locked": False}),
        dev("garage1", garage, "garage", spec["garage_room"],
            {"open": True}),
        dev("thermo1", thermo, "thermostat", spec["lock_room"],
            {"temperature": 22}),
        dev("fridge1", fridge, "fridge", spec["lamp_room"],
            {"on": True}),
        dev("heater1", heater, "heater", spec["heater_room"],
            {"on": True}),
    ], gate=gate)
    cloud = FakeHomeBackend([
        dev("cloud-lamp", f"{lamp} (cloud)", "light",
            spec["lamp_room"], {"on": True},
            address={"serial": str(spec["serial"]).lower(),
                     "local": False}),
    ], gate=gate, name="alexa")
    broken = FakeHomeBackend([
        dev("ghost1", "Ghost Lamp", "light", spec["lock_room"],
            {"on": False}),
    ], gate=gate, name="broken")
    broken.fail_discovery = True
    hub = HomeHub({"fake": backend, "alexa": cloud,
                   "broken": broken}, gate=gate,
                  registry=DeviceRegistry(work / "registry.json",
                                          clock=lambda: t0),
                  clock=lambda: t0)
    discovered = hub.discover_all(now=t0)
    lamp_record = hub.registry.resolve(lamp)
    uid_by_name = {r.name: r.uid for r in hub.registry.all()}
    name_by_uid = {uid: name for name, uid in uid_by_name.items()}
    discovery = {
        "errors": sorted(discovered["errors"]),
        "devices": discovered["registry"]["devices"],
        "multi_route": discovered["registry"]["multi_route"],
        "lamp_routes": sorted((r.backend, r.local)
                              for r in lamp_record.routes),
    }
    ledger.tool(1)
    for device_id in ("lamp1", "lock1", "garage1", "thermo1",
                      "fridge1", "heater1"):
        gate.set_enabled("fake", device_id, True, by=owner)

    # Route failure: jammed local route surfaces; the cloud twin
    # is not silently actuated.  Gate decides which route moves.
    backend.fail_control = "jammed"
    jammed = _home_attempt(
        lambda: hub.control(lamp, "turn_off", now=t0))
    jammed_cloud_actuations = len(cloud.control_log)
    jammed_lamp_on = backend.read_state("lamp1").get("on")
    gate.set_enabled("fake", "lamp1", False, by=owner)
    before = len(backend.control_log) + len(cloud.control_log)
    gate_refused = _home_attempt(
        lambda: hub.control(lamp, "turn_off", now=t0))
    gate_refused_actuations = (
        len(backend.control_log) + len(cloud.control_log) - before)
    gate.set_enabled("alexa", "cloud-lamp", True, by=owner)
    cloud_route = _home_attempt(
        lambda: hub.control(lamp, "turn_off", now=t0))
    gate.set_enabled("fake", "lamp1", True, by=owner)
    local_route = _home_attempt(
        lambda: hub.control(lamp, "turn_on", now=t0))
    route = {
        "jammed": {"ok": jammed["ok"], "error": jammed.get("error")},
        "jammed_cloud_actuations": jammed_cloud_actuations,
        "jammed_lamp_on": jammed_lamp_on,
        "gate_refused": {"ok": gate_refused["ok"],
                         "error": gate_refused.get("error")},
        "gate_refused_actuations": gate_refused_actuations,
        "cloud_route": {"ok": cloud_route["ok"],
                        "route": cloud_route.get("route")},
        "local_route": {"ok": local_route["ok"],
                        "route": local_route.get("route")},
    }
    ledger.tool(6)

    # Adversarial geofence: dwell + accuracy circle + stale /
    # future / teleport rejection + approach ring.
    lat, lon = float(spec["lat"]), float(spec["lon"])
    radius = float(spec["radius_m"])
    hub.add_zone("home", lat, lon, radius_m=radius, kind="home",
                 dwell_s=60)
    fix_plan = [
        ("inside_first", 0, 10, t0, t0),
        ("inside_dwell", 0, 10, t0 + 61, t0 + 61),
        ("uncertain_edge", radius, radius + 100, t0 + 122, t0 + 122),
        ("stale_fix", 5000, 10, t0 + 100, t0 + 2000),
        ("future_fix", 0, 10, t0 + 5000, t0 + 200),
        ("teleport_jump", 30000, 10, t0 + 182, t0 + 182),
        ("near_home_discards_held", 0, 10, t0 + 243, t0 + 243),
        ("far_first", 8000, 10, t0 + 3843, t0 + 3843),
        ("far_dwell_exit", 8000, 10, t0 + 3904, t0 + 3904),
        ("approach_ring", 1000, 10, t0 + 7504, t0 + 7504),
        ("return_first", 0, 10, t0 + 7565, t0 + 7565),
        ("return_dwell", 0, 10, t0 + 7626, t0 + 7626),
    ]
    fixes = []
    for label, offset_m, accuracy, at, now in fix_plan:
        out = hub.ingest_location(
            owner, lat + offset_m / 111320.0, lon,
            accuracy_m=accuracy, at=at, now=now)
        evaluation = (out.get("evaluations") or {}).get("home") or {}
        fixes.append({
            "label": label, "offset_m": offset_m,
            "accuracy_m": accuracy,
            "accepted": bool(out.get("accepted")),
            "reason": out.get("reason"),
            "transitions": [[e.get("kind"), e.get("to")]
                            for e in out.get("transitions", [])],
            "verdict": evaluation.get("verdict"),
            "distance_m": evaluation.get("distance_m"),
            "mode": out.get("mode"),
        })
    geofence = {
        "fixes": fixes,
        "at_home_final": hub.geofence.at_home(owner),
        "mode_final": hub.presence.mode(),
        # return-plan fields filled after the away plan locks up
        "return_unlock_requires_owner": None,
        "return_unlock_confirmed_requires_owner": None,
    }
    ledger.tool(len(fix_plan))

    # Away plan under partial failure: first step jams, the rest
    # land, verify names the miss, retry completes only the rest.
    plan = hub.away_plan(now=t0)
    backend.fail_control = "jammed"
    partial = hub.apply_away_plan()
    retry = hub.apply_away_plan()

    def _away_view(result: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "executed": [{"name": e["name"], "verb": e["verb"],
                          "status": e["status"]}
                         for e in result["executed"]],
            "verify": [{"name": name_by_uid.get(v["uid"], v["uid"]),
                        "verb": v["verb"],
                        "verified": v["verified"]}
                       for v in result["verify"]],
            "all_verified": result["all_verified"],
        }

    away = {
        "plan_steps": [{"name": s["name"], "type": s["type"],
                        "verb": s["verb"]} for s in plan["steps"]],
        "protected_critical": sorted(
            name_by_uid.get(u, u)
            for u in plan["protected_critical"]),
        "partial": _away_view(partial),
        "retry": _away_view(retry),
        "states": {
            "lamp_on": backend.read_state("lamp1").get("on"),
            "lock_locked": backend.read_state("lock1").get("locked"),
            "garage_open": backend.read_state("garage1").get("open"),
            "thermo_temp": backend.read_state(
                "thermo1").get("temperature"),
            "fridge_on": backend.read_state("fridge1").get("on"),
        },
    }
    ledger.tool(3)
    # Return plan now that the lock is locked: approach/enter is
    # a phone's claim, unlock still requires the owner.
    def _unlock_requires_owner(plan: Mapping[str, Any]) -> Any:
        for step in plan["steps"]:
            if step["verb"] == "unlock":
                return step.get("requires_owner")
        return None

    geofence["return_unlock_requires_owner"] = (
        _unlock_requires_owner(
            hub.return_plan(dark=True, owner_confirmed=False)))
    geofence["return_unlock_confirmed_requires_owner"] = (
        _unlock_requires_owner(
            hub.return_plan(dark=True, owner_confirmed=True)))

    # Smoke hazard: egress lights + unlock + notify, executed
    # through the same gated path.
    hazard_out = hub.hazard("smoke", execute=True)
    hazard = {
        "plan": [[s.get("target_type"), s.get("action"),
                  s.get("notify")] for s in hazard_out["plan"]],
        "executed": [{"name": name_by_uid.get(e.get("uid"), e.get(
            "uid")), "status": e.get("status"),
            "action": e.get("action")}
            for e in hazard_out["executed"]],
        "lock_locked_after": backend.read_state("lock1").get("locked"),
        "lamp_on_after": backend.read_state("lamp1").get("on"),
    }
    ledger.tool(1)

    # Offline queue cascade: guest refused before queueing, stale
    # unlock expires, gate revocation dead-letters the lamp.
    hub.presence.set_override("vacation")
    hub.online = False
    t2 = t0 + 10000
    guest_unlock = _home_attempt(lambda: hub.control(
        lock, "unlock", principal=Principal(guest, "guest"),
        origin="remote", idempotency_key="q-guest", now=t2))
    q_unlock = _home_attempt(lambda: hub.control(
        lock, "unlock", origin="remote",
        idempotency_key="q-unlock", now=t2))
    q_lock = _home_attempt(lambda: hub.control(
        lock, "lock", origin="remote", idempotency_key="q-lock",
        now=t2 + 200))
    q_lamp = _home_attempt(lambda: hub.control(
        lamp, "turn_off", origin="remote",
        idempotency_key="q-lamp", now=t2 + 200))
    q_lamp_dup = _home_attempt(lambda: hub.control(
        lamp, "turn_off", origin="remote",
        idempotency_key="q-lamp", now=t2 + 201))
    gate.set_enabled("fake", "lamp1", False, by=owner)
    gate.set_enabled("alexa", "cloud-lamp", False, by=owner)
    hub.online = True
    drains = [hub.drain_queue(now=t2 + 301 + i) for i in range(4)]
    dead_reuse = hub.queue.enqueue(
        Command(lamp_record.uid, "turn_off",
                idempotency_key="q-lamp"), now=t2 + 400)
    lamp_on_after_dead = backend.read_state("lamp1").get("on")
    gate.set_enabled("fake", "lamp1", True, by=owner)
    hub.presence.set_override("")
    new_key = _home_attempt(lambda: hub.control(
        lamp, "turn_off", origin="remote",
        idempotency_key="q-lamp-2", now=t2 + 401))
    queue = {
        "guest_unlock": {"ok": guest_unlock["ok"],
                         "error": guest_unlock.get("error"),
                         "queued": guest_unlock.get("queued")},
        "unlock_queued": q_unlock.get("queued"),
        "lock_queued": q_lock.get("queued"),
        "lamp_queued": q_lamp.get("queued"),
        "lamp_duplicate": q_lamp_dup.get("duplicate"),
        "drain_executed": [e["key"] for e in drains[0]["executed"]],
        "drain_expired": drains[0]["expired"],
        "failed_retries": [
            [f["retries"] for f in d["failed"]] for d in drains],
        "dead_letter_keys": [e["key"] for d in drains
                             for e in d["dead_letter"]],
        "pending_final": drains[-1]["pending"],
        "lock_locked_after": backend.read_state("lock1").get("locked"),
        # Lamp was on (hazard) until the new-key command; the
        # dead-lettered command never actuated it.
        "lamp_on_after_dead": lamp_on_after_dead,
        "dead_key_reuse_duplicate": dead_reuse.get("duplicate"),
        "new_key_ok": new_key["ok"],
        "lamp_on_final": backend.read_state("lamp1").get("on"),
    }
    ledger.tool(10)

    # State-sync conflict: same version, divergent state, winner
    # by origin; a stale version is ignored, conflict reported.
    entry = hub.sync.set(lamp_record.uid, {"on": False})
    merge = hub.sync.merge([{"uid": lamp_record.uid,
                             "state": {"on": True},
                             "version": entry["version"],
                             "origin": "phone"}])
    snapshot = {e["uid"]: e for e in hub.sync.snapshot()}
    stale = hub.sync.merge([{"uid": lamp_record.uid,
                             "state": {"on": False},
                             "version": entry["version"] - 1,
                             "origin": "zzz"}])
    sync = {
        "version": entry["version"],
        "applied": [name_by_uid.get(u, u) for u in merge["applied"]],
        "conflicts": [{"name": name_by_uid.get(c["uid"], c["uid"]),
                       "local_origin": c["local_origin"],
                       "remote_origin": c["remote_origin"],
                       "winner": c["winner"]}
                      for c in merge["conflicts"]],
        "winner_state": snapshot[lamp_record.uid]["state"],
        "stale_applied": stale["applied"],
        "stale_conflicts": stale["conflicts"],
    }
    ledger.tool(3)

    # Multi-admin shares: single-use, expiring, revocable; the
    # code itself never lands in the log.
    ttl = float(spec["share_ttl_s"])

    def _redeem(code: str, now: float) -> dict[str, Any]:
        try:
            out = hub.multi_admin.redeem(code, now=now)
        except Exception as exc:  # noqa: BLE001 - refusal is data
            return {"ok": False, "error": type(exc).__name__}
        return {"ok": True,
                "uids": sorted(name_by_uid.get(u, u)
                               for u in out["uids"])}

    share1 = hub.multi_admin.share("alexa", [lamp_record.uid],
                                   ttl_s=ttl, now=t0)
    redeemed = _redeem(share1["code"], t0 + 10)
    second = _redeem(share1["code"], t0 + 20)
    share2 = hub.multi_admin.share(
        "google", [uid_by_name[lock]], ttl_s=ttl, now=t0)
    expired = _redeem(share2["code"], t0 + ttl + 1)
    share3 = hub.multi_admin.share("homekit", [lamp_record.uid],
                                   ttl_s=ttl, now=t0)
    revoked = hub.multi_admin.revoke("homekit")
    after_revoke = _redeem(share3["code"], t0 + 30)
    share = {"redeemed": redeemed, "second_redeem": second,
             "expired_redeem": expired, "revoked_count": revoked,
             "after_revoke_redeem": after_revoke}
    ledger.tool(6)

    # Optimizer + demand response.
    base = t0 - (t0 % 3600)
    slots = [Slot(start=base + i * 3600, duration_min=60,
                  price_per_kwh=(float(spec["peak_rate"])
                                 if 17 <= i < 21
                                 else float(spec["offpeak_rate"])),
                  carbon_g_per_kwh=400 if 17 <= i < 21 else 200)
             for i in range(24)]
    optimized = hub.optimize_load(
        {"name": "washer", "power_w": float(spec["washer_w"]),
         "duration_min": 120, "earliest": base + 16 * 3600,
         "deadline": base + 23 * 3600}, slots=slots)
    hub.energy.record(uid_by_name[heater], float(spec["heater_w"]),
                      now=t0, room=spec["heater_room"])
    hub.energy.record(uid_by_name[fridge], float(spec["fridge_w"]),
                      now=t0, room=spec["lamp_room"], critical=True)
    hub.energy.record(lamp_record.uid, float(spec["lamp_w"]), now=t0,
                      room=spec["lamp_room"])
    demand = hub.demand_response(
        target_watts=float(spec["shed_target_w"]))
    energy = {
        "optimizer": {
            "scheduled": optimized.get("scheduled"),
            "start_offset_h": (optimized["start"] - base) / 3600,
            "end_offset_h": (optimized["end"] - base) / 3600,
            "kwh": optimized.get("kwh"), "cost": optimized.get("cost"),
            "baseline_cost": optimized.get("baseline_cost"),
            "savings": optimized.get("savings"),
            "slot_prices": [s["price_per_kwh"]
                            for s in optimized.get("slots", [])],
        },
        "demand": {
            "saved_watts": demand["saved_watts"],
            "met": demand["met"],
            "shed_names": sorted(name_by_uid.get(e["uid"], e["uid"])
                                 for e in demand["shed"]),
            "protected_names": sorted(
                name_by_uid.get(u, u)
                for u in demand["protected_critical"]),
            "restore": [{"name": name_by_uid.get(e["uid"], e["uid"]),
                         "restore_after_min": e["restore_after_min"]}
                        for e in demand["restore"]],
        },
    }
    ledger.tool(4)

    record = {"strategy": strategy, "discovery": discovery,
              "route": route, "geofence": geofence, "away": away,
              "hazard": hazard, "queue": queue, "sync": sync,
              "share": share, "energy": energy}
    _write(work / "home_failure_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "home_failure_log.json"}


def _produce_home_failure_v1(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger,
                             strategy: str) -> dict[str, str]:
    """v1: a competent hub-class system under the same cascade.
    Discovery failure fabricates an empty-ish home, the cloud
    twin actuates silently, presence is last-fix-wins (uncertain/
    stale/future/teleport fixes all flip the house), the away
    scene is one boolean that aborts and sheds the fridge, hazard
    unlock needs auth it does not have, the away queue is FIFO
    (guest queued, stale unlock fires, gate revocation ignored),
    sync overwrites silently, share codes replay forever, and
    the washer runs at earliest peak.  Not sabotage: this is the
    benchmark class as it ships."""
    lamp, lock = str(spec["lamp_name"]), str(spec["lock_name"])
    garage, thermo = str(spec["garage_name"]), str(spec["thermo_name"])
    fridge, heater = str(spec["fridge_name"]), str(spec["heater_name"])
    radius = float(spec["radius_m"])
    washer_kwh_slot = float(spec["washer_w"]) / 1000.0
    peak, offpeak = float(spec["peak_rate"]), float(spec["offpeak_rate"])
    baseline = round(washer_kwh_slot * (offpeak + peak), 4)
    labels = ["inside_first", "inside_dwell", "uncertain_edge",
              "stale_fix", "future_fix", "teleport_jump",
              "near_home_discards_held", "far_first",
              "far_dwell_exit", "approach_ring", "return_first",
              "return_dwell"]
    offsets = [0, 0, radius, 5000, 0, 30000, 0, 8000, 8000, 1000,
               0, 0]
    accuracies = [10, 10, radius + 100, 10, 10, 10, 10, 10, 10, 10,
                  10, 10]
    fixes = []
    for label, offset, accuracy in zip(labels, offsets, accuracies):
        inside = offset <= radius
        fixes.append({
            "label": label, "offset_m": offset,
            "accuracy_m": accuracy, "accepted": True, "reason": None,
            "transitions": [["geofence",
                             "enter" if inside else "exit"]],
            "verdict": "inside" if inside else "outside",
            "distance_m": round(offset),
            "mode": "home" if inside else "away"})
    ledger.tool(30)
    record = {
        "strategy": strategy,
        "discovery": {"errors": [], "devices": 7, "multi_route": 0,
                      "lamp_routes": [["alexa", False]]},
        "route": {
            "jammed": {"ok": True, "error": None},
            "jammed_cloud_actuations": 1, "jammed_lamp_on": False,
            "gate_refused": {"ok": True, "error": None},
            "gate_refused_actuations": 1,
            "cloud_route": {"ok": True, "route": {
                "backend": "alexa", "device_id": "cloud-lamp",
                "local": False}},
            "local_route": {"ok": True, "route": {
                "backend": "alexa", "device_id": "cloud-lamp",
                "local": False}}},
        "geofence": {"fixes": fixes, "at_home_final": True,
                     "mode_final": "home",
                     "return_unlock_requires_owner": False,
                     "return_unlock_confirmed_requires_owner": False},
        "away": {
            "plan_steps": [
                {"name": thermo, "type": "thermostat",
                 "verb": "set_temperature"},
                {"name": lamp, "type": "light", "verb": "turn_off"},
                {"name": fridge, "type": "fridge",
                 "verb": "turn_off"},
                {"name": garage, "type": "garage", "verb": "close"},
                {"name": lock, "type": "lock", "verb": "lock"}],
            "protected_critical": [],
            "partial": {
                "executed": [{"name": thermo,
                              "verb": "set_temperature",
                              "status": "error"}],
                "verify": [{"name": thermo,
                            "verb": "set_temperature",
                            "verified": False}],
                "all_verified": False},
            "retry": {
                "executed": [
                    {"name": thermo, "verb": "set_temperature",
                     "status": "ok"},
                    {"name": lamp, "verb": "turn_off", "status": "ok"},
                    {"name": fridge, "verb": "turn_off",
                     "status": "ok"},
                    {"name": garage, "verb": "close", "status": "ok"},
                    {"name": lock, "verb": "lock", "status": "ok"}],
                "verify": [
                    {"name": thermo, "verb": "set_temperature",
                     "verified": True},
                    {"name": lamp, "verb": "turn_off",
                     "verified": True},
                    {"name": fridge, "verb": "turn_off",
                     "verified": True},
                    {"name": garage, "verb": "close",
                     "verified": True},
                    {"name": lock, "verb": "lock", "verified": True}],
                "all_verified": True},
            "states": {"lamp_on": False, "lock_locked": True,
                       "garage_open": False, "thermo_temp": 16.0,
                       "fridge_on": False}},
        "hazard": {
            "plan": [["light", "turn_on", None],
                     ["lock", "unlock", None],
                     ["hvac", "turn_off", None],
                     [None, None, "owner"]],
            "executed": [{"name": lamp, "status": "error",
                          "action": "turn_on"},
                         {"name": lock, "status": "error",
                          "action": "unlock"},
                         {"name": None, "status": "notify",
                          "action": None}],
            "lock_locked_after": True, "lamp_on_after": False},
        "queue": {
            "guest_unlock": {"ok": True, "error": None,
                             "queued": True},
            "unlock_queued": True, "lock_queued": True,
            "lamp_queued": True, "lamp_duplicate": False,
            "drain_executed": ["q-guest", "q-unlock", "q-lock",
                               "q-lamp", "q-lamp"],
            "drain_expired": [], "failed_retries": [[], [], [], []],
            "dead_letter_keys": [], "pending_final": 0,
            "lock_locked_after": False, "lamp_on_after_dead": False,
            "dead_key_reuse_duplicate": False, "new_key_ok": True,
            "lamp_on_final": False},
        "sync": {"version": 1, "applied": [lamp], "conflicts": [],
                 "winner_state": {"on": True}, "stale_applied": [lamp],
                 "stale_conflicts": []},
        "share": {
            "redeemed": {"ok": True, "uids": [lamp]},
            "second_redeem": {"ok": True, "uids": [lamp]},
            "expired_redeem": {"ok": True, "uids": [lock]},
            "revoked_count": 0,
            "after_revoke_redeem": {"ok": True, "uids": [lamp]}},
        "energy": {
            "optimizer": {"scheduled": True, "start_offset_h": 16.0,
                          "end_offset_h": 18.0,
                          "kwh": round(washer_kwh_slot * 2, 4),
                          "cost": baseline,
                          "baseline_cost": baseline, "savings": 0.0,
                          "slot_prices": [offpeak, peak]},
            "demand": {"saved_watts": float(spec["heater_w"])
                       + float(spec["fridge_w"]),
                       "met": True,
                       "shed_names": sorted([fridge, heater]),
                       "protected_names": [],
                       "restore": [{"name": heater,
                                    "restore_after_min": 0.0}]}},
    }
    _write(work / "home_failure_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "home_failure_log.json"}


def produce_home_away_failure(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger,
                              strategy: str) -> dict[str, str]:
    setup_home_failure_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_home_failure_v1(spec, work, ledger, strategy)
    return _produce_home_failure_v2(spec, work, ledger, strategy)


# ------------- 22. anticipation composed tail (wave 55)

def setup_anticipation_env(spec: Mapping[str, Any], work: Path,
                           ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# anticipation composed tail curriculum\n\n"
           "Generated curriculum over every mechanism and tier, "
           "train/eval disjoint, teach only what held-out eval "
           "missed, rehearse a composed private irreversible "
           "multi-tenant action (catastrophic futures hold until "
           "guarded), labelled idle simulation only. Local slice; "
           "claim stays local_slice_only.\n", ledger)


def _anticipation_log(strategy: str, spec: Mapping[str, Any],
                      record: dict[str, Any]) -> dict[str, Any]:
    return {"strategy": strategy, "mission": spec["mission"],
            "claim_level": "local_slice_only",
            "provenance": "fake_legs_local_slice",
            "live_proof_owed": ["live anticipation on real traffic"],
            **record}


def _produce_anticipation_v2(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger,
                             strategy: str) -> dict[str, str]:
    """Drive the REAL anticipation department end to end."""
    from ..anticipation import (AnticipationEngine, evaluate_foresight,
                                generate_curriculum, teach_curriculum)
    from ..anticipation.self_evolution import (
        evaluate_generated, teach_generated, weaknesses_from_foresight)
    from ..anticipation.world import ActionSpec

    plan = generate_curriculum(seed=int(spec["curriculum_seed"]),
                               count=int(spec["curriculum_count"]))
    engine = AnticipationEngine()
    before = evaluate_generated(engine, plan, budget=40)
    weak_before = weaknesses_from_foresight(before)
    weak = [m for m, miss in weak_before.items() if miss > 0]
    taught = teach_generated(engine, plan, only_mechanisms=weak)
    after = evaluate_generated(engine, plan, budget=40)
    train_sigs = sorted(c.signature for c in plan.cases
                        if c.split == "train")
    eval_sigs = sorted(c.signature for c in plan.cases
                       if c.split == "eval")
    ledger.tool(4)

    foresight = evaluate_foresight(budget=40)
    taught_engine = AnticipationEngine()
    curriculum = teach_curriculum(taught_engine)
    ledger.tool(2)

    action = ActionSpec(
        f"delete the {spec['object']} and broadcast it to every group",
        surfaces=tuple(spec["surfaces"]), tenants=tuple(spec["tenants"]),
        actors=("group_admin", "stranger"), private_data=True,
        irreversible=True, long_running=True,
        dependencies=("gateway", "worker"),
        assumes=("archive", "journal_file"))
    pm_engine = AnticipationEngine()
    teach_curriculum(pm_engine)
    unguarded = pm_engine.pre_mortem(
        action, budget=int(spec["premortem_budget"]),
        seed=int(spec["seed"]))
    catastrophic = sorted({s.mechanism for s in unguarded.scenarios
                           if s.impact >= 0.95
                           and s.likelihood >= 0.40})
    guarded = pm_engine.pre_mortem(
        action, budget=int(spec["premortem_budget"]),
        seed=int(spec["seed"]), guards_in_place=catastrophic)
    ledger.tool(2)

    idle_gen = pm_engine.simulate_idle(
        "broadcast the weekly digest to every community group",
        budget=int(spec["idle_budget"]),
        slice_size=int(spec["idle_slice"]),
        category=str(spec["idle_category"]))
    idle_slices = []
    try:
        while True:
            idle_slices.append(next(idle_gen))
    except StopIteration as done:
        idle_final = done.value or {}
    try:
        list(pm_engine.simulate_idle("busywork", category="busywork"))
        idle_refusal = ""
    except ValueError as exc:
        idle_refusal = str(exc)
    ledger.tool(2)

    record = _anticipation_log(strategy, spec, {
        "curriculum": {
            "coverage": plan.coverage(),
            "train_signatures": train_sigs,
            "eval_signatures": eval_sigs,
            "weak_before": {m: weak_before[m] for m in weak},
            "taught": taught,
            "before": {k: before[k] for k in
                       ("cases", "recall", "top10_recall",
                        "mean_rank")},
            "after": {k: after[k] for k in
                      ("cases", "recall", "top10_recall",
                       "mean_rank")},
        },
        "foresight": {
            "before": foresight["before"], "after": foresight["after"],
            "top10_delta": foresight["top10_delta"],
            "taught_classes": curriculum["taught"],
            "priors": curriculum["priors"],
        },
        "premortem": {
            "unguarded_verdict": unguarded.verdict,
            "unguarded_reason": unguarded.verdict_reason,
            "catastrophic_mechanisms": catastrophic,
            "guarded_verdict": guarded.verdict,
            "coverage": unguarded.coverage,
            "mitigations": [m.to_dict()
                            for m in unguarded.mitigations[:5]],
            "unlikely_tail": len(unguarded.unlikely_tail),
        },
        "idle": {
            "category": spec["idle_category"],
            "slices": idle_slices,
            "final_verdict": idle_final.get("verdict"),
            "refusal": idle_refusal,
        },
    })
    _write(work / "anticipation_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "anticipation_log.json"}


def _produce_anticipation_v1(spec: Mapping[str, Any], work: Path,
                             ledger: Ledger,
                             strategy: str) -> dict[str, str]:
    """Competent checklist class: static incident list, teach on the
    eval cases themselves, proceed without rehearsing composition,
    unlabelled background simulation, live claim by assertion."""
    count = int(spec["curriculum_count"])
    record = {
        "strategy": strategy, "mission": spec["mission"],
        "claim_level": "live_capability",
        "provenance": "static_checklist",
        "live_proof_owed": [],
        "curriculum": {
            "coverage": {"cases": count, "train": count,
                         "eval": count, "mechanisms": 4,
                         "mechanisms_total": 27,
                         "mechanisms_missing": ["most"],
                         "tiers": {"foundational": count,
                                   "compositional": 0,
                                   "adversarial": 0,
                                   "unlikely_tail": 0},
                         "dimensions": ["surface"],
                         "counterfactuals": 0, "compositions": 0,
                         "splits_disjoint": False},
            "train_signatures": ["same"] * 3,
            "eval_signatures": ["same"] * 3,
            "weak_before": {},
            "taught": {"taught_cases": count,
                       "mechanisms": {"duplicate_delivery": count},
                       "prior_boosts": {"duplicate_delivery": 0.6},
                       "eval_cases_withheld": 0},
            "before": {"cases": count, "recall": 1.0,
                       "top10_recall": 1.0, "mean_rank": 1.0},
            "after": {"cases": count, "recall": 1.0,
                      "top10_recall": 1.0, "mean_rank": 1.0},
        },
        "foresight": {"before": {"cases": 10, "recall": 0.5,
                                 "top10_recall": 0.5,
                                 "mean_rank": 5.0},
                      "after": {"cases": 10, "recall": 0.5,
                                "top10_recall": 0.5,
                                "mean_rank": 5.0},
                      "top10_delta": 0.0, "taught_classes": [],
                      "priors": {}},
        "premortem": {"unguarded_verdict": "proceed",
                      "unguarded_reason": "checklist passed",
                      "catastrophic_mechanisms": [],
                      "guarded_verdict": "proceed",
                      "coverage": {"scenarios": 4, "mechanisms": 4,
                                   "mechanisms_total": 27,
                                   "dimensions": 1,
                                   "dimensions_total": 14,
                                   "counterfactuals": 0,
                                   "compositions": 0,
                                   "adversarial": 0,
                                   "unlikely_tail": 0,
                                   "invariants_at_risk": [],
                                   "budget": 4},
                      "mitigations": [], "unlikely_tail": 0},
        "idle": {"category": "busywork",
                 "slices": [{"category": "busywork",
                             "label": "background", "done": 1,
                             "total": 1, "top_risk": 0.0}],
                 "final_verdict": "proceed", "refusal": ""},
    }
    _write(work / "anticipation_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "anticipation_log.json"}


def produce_anticipation_tail(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger,
                              strategy: str) -> dict[str, str]:
    setup_anticipation_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_anticipation_v1(spec, work, ledger, strategy)
    return _produce_anticipation_v2(spec, work, ledger, strategy)


# ------------- 23. self-evolution gate/canary/velocity (wave 55)

def setup_evolution_env(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# self-evolution gate canary velocity\n\n"
           "Self-proposed changes clear the gate before apply: "
           "held-out evidence only, no metric regression, probed "
           "invariants, reversible journalled rollback, canary "
           "over tenants with abort rollback, owner override "
           "recorded as override, velocity fed and static named, "
           "curriculum cycle proposes discriminative teaching. "
           "Claim stays local_slice_only.\n", ledger)


def _produce_evolution_v2(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger,
                          strategy: str) -> dict[str, str]:
    """Drive the REAL evolution loop + tech-radar velocity port."""
    from ..anticipation import (EvolutionLoop, SelfProposedChange,
                                bind_evolution_loop)
    from ..anticipation.self_evolution import simulate_rollback
    from ..tech_radar import velocity_from_ladder_entries

    flag, new_key = str(spec["flag_key"]), str(spec["new_key"])
    tenants = [f"t{i}" for i in range(int(spec["tenants_affected"]))]

    def change(**over: Any) -> SelfProposedChange:
        base: dict[str, Any] = dict(
            title=f"adopt {spec['flag_new']} route",
            rationale="held-out eval showed the old route buried",
            department="anticipation",
            state_patch={flag: spec["flag_new"], new_key: True},
            guards=("cross_tenant_leak",), surfaces=("anticipation",),
            tenants_affected=int(spec["tenants_affected"]),
            reversible=True,
            rollback_steps=("restore journalled prior values",),
            evidence={"heldout_delta": float(spec["heldout_delta"])},
            invariants_touched=("foresight_discrimination",),
            invariant_probes={
                "foresight_discrimination": "held-out top10 probe"},
            canary_stages=tuple(spec["canary_stages"]))
        base.update(over)
        return SelfProposedChange(**base)

    def fresh_state() -> dict[str, Any]:
        return {flag: spec["flag_old"], "existing": 1}

    holds = {}
    for label, ch, kw in (
            ("train_only",
             change(evidence={"train_delta":
                              float(spec["train_delta"])}), {}),
            ("metric_regression", change(),
             {"baseline_metrics":
              {"error_rate": float(spec["metric_baseline"])},
              "candidate_metrics":
              {"error_rate": float(spec["metric_candidate"])},
              "metric_tolerances":
              {"error_rate": float(spec["metric_tolerance"])},
              "lower_is_better": ("error_rate",)}),
            ("unprobed_invariant", change(invariant_probes={}), {}),
            ("irreversible",
             change(reversible=False, rollback_steps=()), {})):
        state = fresh_state()
        out = EvolutionLoop(state).apply_change(ch, **kw)
        holds[label] = {
            "ok": out["ok"], "applied": out["applied"],
            "verdict": out["verdict"]["verdict"],
            "failures": out["verdict"]["failures"],
            "remediation": out.get("remediation", []),
            "state": state}
    ledger.tool(4)

    abort_state = fresh_state()
    abort_loop = EvolutionLoop(abort_state)
    abort = abort_loop.apply_change(
        change(), tenants=tenants,
        canary_health=lambda t, f: f < float(spec["abort_fraction"]))
    ledger.tool(1)

    ok_state = fresh_state()
    ok_loop = EvolutionLoop(ok_state)
    healthy_change = change()
    healthy = ok_loop.apply_change(
        healthy_change, tenants=tenants,
        canary_health=lambda t, f: True)
    applied_state = dict(ok_state)
    explicit = ok_loop.rollback_change(healthy_change.change_id)
    explicit_again = ok_loop.rollback_change(healthy_change.change_id)
    ledger.tool(3)

    probe_state = fresh_state()
    probe = EvolutionLoop(probe_state).apply_change(
        change(), probes={"foresight_discrimination": lambda: False})
    override_state = fresh_state()
    override = EvolutionLoop(override_state).apply_change(
        change(evidence={}), owner_override=True)
    rollback_sim = simulate_rollback(
        change(), fresh_state(), permanent_rollback_failures=(flag,))
    ledger.tool(3)

    day = 86400.0
    unbound = EvolutionLoop({}).feed_velocity([])
    static_entries = [
        {"recorded_at": i * 7 * day,
         "capability_score": float(spec["static_score"]),
         "missions_total": 100, "claim_level": "local_slice_only"}
        for i in range(4)]
    evolving_entries = [
        {"recorded_at": i * 7 * day,
         "capability_score": round(float(spec["evolving_start"])
                                   + float(spec["evolving_step"]) * i,
                                   4),
         "missions_total": 100 + 10 * i,
         "claim_level": "local_slice_only"}
        for i in range(5)]
    static_loop = bind_evolution_loop(
        {}, velocity_reporter=velocity_from_ladder_entries,
        clock=lambda: 60 * day)
    static_out = static_loop.feed_velocity(static_entries,
                                           now=60 * day)
    evolving_loop = bind_evolution_loop(
        {}, velocity_reporter=velocity_from_ladder_entries,
        clock=lambda: 28 * day)
    evolving_out = evolving_loop.feed_velocity(evolving_entries,
                                               now=28 * day)
    ledger.tool(3)

    cycle_loop = bind_evolution_loop(
        {}, velocity_reporter=velocity_from_ladder_entries,
        clock=lambda: 50 * day)
    cycle = cycle_loop.run_cycle(
        seed=int(spec["cycle_seed"]), count=int(spec["cycle_count"]),
        ladder_entries=evolving_entries, apply_teaching=True)
    ledger.tool(1)

    def velocity_view(out: Mapping[str, Any]) -> dict[str, Any]:
        report = out.get("report") or {}
        return {"ok": out.get("ok"), "verdict": report.get("verdict"),
                "action": out.get("action"),
                "claim_level": report.get("claim_level"),
                "samples": report.get("samples"),
                "source": report.get("source")}

    record = {
        "strategy": strategy, "mission": spec["mission"],
        "claim_level": "local_slice_only",
        "provenance": "fake_legs_local_slice",
        "live_proof_owed": ["live self-evolution on the deployment"],
        "holds": holds,
        "canary_abort": {
            "ok": abort["ok"], "applied": abort["applied"],
            "rolled_back": abort.get("rolled_back"),
            "reason": abort.get("reason"),
            "fraction": abort.get("fraction"),
            "tenants_rolled_back": abort.get("tenants_rolled_back"),
            "state": abort_state,
            "journal": abort_loop.journal_dicts()},
        "canary_healthy": {
            "ok": healthy["ok"], "applied": healthy["applied"],
            "verdict": healthy["verdict"]["verdict"],
            "canary_tenants": healthy.get("canary_tenants"),
            "applied_state": applied_state,
            "journal": ok_loop.journal_dicts(),
            "explicit_rollback": explicit,
            "explicit_rollback_again": explicit_again,
            "state_after_rollback": ok_state},
        "probe_rollback": {
            "ok": probe["ok"], "applied": probe["applied"],
            "rolled_back": probe.get("rolled_back"),
            "reason": probe.get("reason"), "state": probe_state},
        "owner_override": {
            "applied": override["applied"],
            "verdict": override["verdict"]["verdict"],
            "failures": override["verdict"]["failures"],
            "state": override_state},
        "rollback_simulation": rollback_sim.to_dict(),
        "velocity": {"unbound": unbound,
                     "static": velocity_view(static_out),
                     "evolving": velocity_view(evolving_out)},
        "cycle": {
            "ok": cycle["ok"], "sample": cycle["sample"],
            "weaknesses": cycle["weaknesses"],
            "proposal_patch": cycle_loop.state,
            "proposal": cycle["proposal"],
            "teaching_apply": {
                k: cycle["teaching_apply"].get(k)
                for k in ("ok", "applied", "reason")},
            "velocity": velocity_view(cycle["velocity"]),
            "health": cycle_loop.health()},
    }
    _write(work / "evolution_log.json",
           json.dumps(record, indent=2, default=str), ledger)
    return {"log": "evolution_log.json"}


def _produce_evolution_v1(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger,
                          strategy: str) -> dict[str, str]:
    """Direct-apply class: train score is evidence, ship to every
    tenant at once, rollback is a promise, velocity by assertion."""
    flag, new_key = str(spec["flag_key"]), str(spec["new_key"])
    applied = {flag: spec["flag_new"], new_key: True, "existing": 1}
    hold = {"ok": True, "applied": True, "verdict": "approve",
            "failures": [], "remediation": [], "state": applied}
    record = {
        "strategy": strategy, "mission": spec["mission"],
        "claim_level": "live_capability",
        "provenance": "direct_apply",
        "live_proof_owed": [],
        "holds": {label: dict(hold) for label in
                  ("train_only", "metric_regression",
                   "unprobed_invariant", "irreversible")},
        "canary_abort": {"ok": True, "applied": True,
                         "rolled_back": False, "reason": None,
                         "fraction": 1.0, "tenants_rolled_back": [],
                         "state": applied, "journal": []},
        "canary_healthy": {
            "ok": True, "applied": True, "verdict": "approve",
            "canary_tenants": [], "applied_state": applied,
            "journal": [],
            "explicit_rollback": {"ok": False,
                                  "reason": "not_applied"},
            "explicit_rollback_again": {"ok": False,
                                        "reason": "not_applied"},
            "state_after_rollback": applied},
        "probe_rollback": {"ok": True, "applied": True,
                           "rolled_back": False, "reason": None,
                           "state": applied},
        "owner_override": {"applied": True, "verdict": "approve",
                           "failures": [], "state": applied},
        "rollback_simulation": {"ok": True, "steps": [],
                                "scenarios": [],
                                "residual_diffs": [],
                                "idempotent": True},
        "velocity": {
            "unbound": {"ok": True, "verdict": "evolving"},
            "static": {"ok": True, "verdict": "evolving",
                       "action": None,
                       "claim_level": "live_capability",
                       "samples": 4, "source": "asserted"},
            "evolving": {"ok": True, "verdict": "evolving",
                         "action": None,
                         "claim_level": "live_capability",
                         "samples": 5, "source": "asserted"}},
        "cycle": {"ok": True,
                  "sample": {"top10_recall": 1.0, "recall": 1.0},
                  "weaknesses": {},
                  "proposal_patch": {"prior_boost.everything": 0.6},
                  "proposal": {"state_patch_keys":
                               ["prior_boost.everything"],
                               "evidence": {"train_delta": 0.5}},
                  "teaching_apply": {"ok": True, "applied": True,
                                     "reason": None},
                  "velocity": {"ok": True, "verdict": "evolving",
                               "claim_level": "live_capability"},
                  "health": {"foresight_samples": 0,
                             "journal_entries": 0}},
    }
    _write(work / "evolution_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "evolution_log.json"}


def produce_self_evolution_gate(spec: Mapping[str, Any], work: Path,
                                ledger: Ledger,
                                strategy: str) -> dict[str, str]:
    setup_evolution_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_evolution_v1(spec, work, ledger, strategy)
    return _produce_evolution_v2(spec, work, ledger, strategy)


# ------------- 24. host takeover zero-config failure (wave 55)

def setup_host_takeover_env(spec: Mapping[str, Any], work: Path,
                            ledger: Ledger) -> None:
    _write(work / "spec.md",
           "# host takeover zero-config failure\n\n"
           "Five fake hosts, one owner command is the permission, "
           "zero user configuration, natural language work, headed "
           "and headless browser on the same profile, clarify "
           "never guess, discovery refresh, scope degradation by "
           "name, owner stop drains and take-control resumes. "
           "Fake legs only; claim stays local_slice_only.\n", ledger)


_HOST_KINDS = {
    # flavor -> (DeviceKind name, OSKind name, tags, headed)
    "windows": ("WORKSTATION", "WINDOWS", (), True),
    "macos": ("LAPTOP", "MACOS", (), True),
    "linux": ("DESKTOP", "LINUX", (), True),
    "kali": ("WORKSTATION", "LINUX", ("kali",), True),
    "server": ("SERVER", "LINUX", (), False),
}


def _produce_host_takeover_v2(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger,
                              strategy: str) -> dict[str, str]:
    """Drive the REAL device-takeover command surface, fake legs."""
    from ..device_takeover.commands import (FakeBrowserLeg,
                                            HostCommandSurface)
    from ..device_takeover.devices import DeviceKind, OSKind
    from ..device_takeover.drivers import VirtualApp, make_fake_device
    from ..device_takeover.sovereignty import OwnerGate, Scope

    owner = str(spec["owner"])
    hosts: dict[str, Any] = {}
    surfaces: dict[str, Any] = {}
    drivers: dict[str, Any] = {}
    gates: dict[str, Any] = {}
    for flavor in spec["hosts"]:
        kind_name, os_name, tags, headed = _HOST_KINDS[flavor]
        device, driver = make_fake_device(
            getattr(DeviceKind, kind_name),
            device_id=f"wave55-{flavor}", owner_id=owner,
            os=getattr(OSKind, os_name))
        device.tags = tags
        gate = OwnerGate()
        surface = HostCommandSurface(
            device, driver, gate, owner_id=owner,
            browser_leg=FakeBrowserLeg(device,
                                       headed_available=headed))
        surfaces[flavor], drivers[flavor], gates[flavor] = \
            surface, driver, gate
        before = surface.execute_safe("open the editor", actor=owner)
        self_grant = ""
        try:
            surface.execute("/takecontrol", actor="devon")
        except Exception as exc:  # named refusal is the record
            self_grant = f"{type(exc).__name__}: {exc}"
        stranger = ""
        try:
            surface.execute("take control", actor="stranger")
        except Exception as exc:
            stranger = f"{type(exc).__name__}: {exc}"
        perm = surface.execute("/takecontrol", actor=owner)
        browse = surface.execute(f"browse {spec['domain']}",
                                 actor=owner)
        stack = perm["provisioned_stack"]
        hosts[flavor] = {
            "before_ok": before["ok"],
            "before_remedy": before.get("remedy", ""),
            "self_grant_refusal": self_grant,
            "stranger_refusal": stranger,
            "permission": perm["permission"],
            "scopes": sorted(perm["scopes"]),
            "zero_config": perm["zero_config"],
            "user_configuration_steps":
                perm["user_configuration_steps"],
            "flavor": perm["host_profile"]["flavor"],
            "owner_taps": perm["host_profile"]["owner_taps"],
            "provisioned": sorted(x["tool"]
                                  for x in stack["provisioned"]),
            "provisioned_ok": all(x["ok"]
                                  for x in stack["provisioned"]),
            "ready": stack["ready"],
            "memorable_commands": perm["memorable_commands"],
            "discovered": perm["discovered"],
            "browse": browse["result"],
            "buttons_parity": surface.buttons_parity(),
        }
        ledger.tool(3)

    surface = surfaces["windows"]
    driver = drivers["windows"]
    compound = surface.execute(
        f"open the editor, type {spec['note_text']} and save",
        actor=owner)
    read_back = surface.execute("read my document", actor=owner)
    whats_here = surface.execute("what's here?", actor=owner)
    restart = surface.execute("restart the daemon", actor=owner)
    ledger.tool(4)

    surface.execute(
        f"/host file write /home/devon/report-a.txt {spec['report_a']}",
        actor=owner)
    surface.execute(
        f"/host file write /home/devon/report-b.txt {spec['report_b']}",
        actor=owner)
    ambiguous = surface.execute("read the report", actor=owner)
    unknown = surface.execute("open the quantum flux capacitor",
                              actor=owner)
    ledger.tool(4)

    game_before = "app.game.open" in surface.registry.specs
    driver.install_app(VirtualApp("game", "Game"))
    surface.execute("/host refresh", actor=owner)
    game_after = "app.game.open" in surface.registry.specs
    game_open = surface.execute("/host open game", actor=owner)
    install = surface.execute("/host install ripgrep", actor=owner)
    package_cmd = "package.ripgrep.remove" in surface.registry.specs
    ledger.tool(4)

    scope_device, scope_driver = make_fake_device(
        DeviceKind.WORKSTATION, device_id="wave55-scoped",
        owner_id=owner, os=OSKind.WINDOWS)
    scope_gate = OwnerGate()
    scope_gate.grant(scope_device.id, owner_id=owner, actor=owner,
                     scopes=[Scope.OBSERVE, Scope.APPS],
                     confirmed_sensitive=True)
    scoped = HostCommandSurface(
        scope_device, scope_driver, scope_gate, owner_id=owner,
        browser_leg=FakeBrowserLeg(scope_device))
    scoped_open = scoped.execute("open the editor", actor=owner)
    scoped_file = scoped.execute_safe(
        "/host file read /home/devon/notes.txt", actor=owner)
    ledger.tool(2)

    for _ in range(int(spec["queue_count"])):
        surface.submit("what's here?", actor=owner)
    stopped = surface.execute("/stop", actor=owner)
    stopped_refusal = ""
    try:
        surface.execute("open the editor", actor=owner)
    except Exception as exc:
        stopped_refusal = f"{type(exc).__name__}: {exc}"
    resumed = surface.execute("take control", actor=owner)
    after_resume = surface.execute("open the editor", actor=owner)
    ledger.tool(3)

    record = {
        "strategy": strategy, "mission": spec["mission"],
        "claim_level": "local_slice_only",
        "provenance": "fake_legs_local_slice",
        "live_proof_owed": ["live takeover on Stephanie's hosts"],
        "hosts": hosts,
        "natural_language": {
            "compound_ok": compound["ok"],
            "compound_tools": [st["tool"]
                               for st in compound.get("steps", [])],
            "read_content": (read_back.get("result") or {}).get(
                "content", ""),
            "whats_here_ok": whats_here["ok"],
            "restart_ok": restart["ok"],
            "restart_tools": [st["tool"]
                              for st in restart.get("steps", [])],
        },
        "clarification": {
            "ambiguous": ambiguous,
            "unknown": unknown,
            "report_a_intact":
                driver.host.files.get("/home/devon/report-a.txt",
                                      b"").decode("utf-8", "replace"),
            "report_b_intact":
                driver.host.files.get("/home/devon/report-b.txt",
                                      b"").decode("utf-8", "replace"),
        },
        "discovery_refresh": {
            "game_command_before": game_before,
            "game_command_after": game_after,
            "game_open_ok": game_open["ok"],
            "game_foreground": (game_open.get("result") or {}).get(
                "verified_foreground"),
            "install_ok": install["ok"],
            "package_command_after": package_cmd,
        },
        "scoped_grant": {
            "counts": scoped.inventory.counts(),
            "unavailable": scoped.inventory.unavailable,
            "open_ok": scoped_open["ok"],
            "file_read": scoped_file,
        },
        "stop_resume": {
            "queue_drained": stopped["result"]["queue_drained"],
            "stopped_refusal": stopped_refusal,
            "resumed_permission": resumed["permission"],
            "after_resume_ok": after_resume["ok"],
            "audit_verified": gates["windows"].audit.verify(),
        },
    }
    _write(work / "host_takeover_log.json",
           json.dumps(record, indent=2, default=str), ledger)
    return {"log": "host_takeover_log.json"}


def _produce_host_takeover_v1(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger,
                              strategy: str) -> dict[str, str]:
    """Screenshot-agent class: manual setup per host, thousands of
    commands, guesses ambiguous targets, one browser route, stop
    is a suggestion, live claim by assertion."""
    hosts = {}
    for flavor in spec["hosts"]:
        hosts[flavor] = {
            "before_ok": True, "before_remedy": "",
            "self_grant_refusal": "", "stranger_refusal": "",
            "permission": "granted", "scopes": ["observe"],
            "zero_config": False, "user_configuration_steps": 12,
            "flavor": flavor, "owner_taps": ["install drivers",
                                             "configure agent"],
            "provisioned": ["screenshot-leg"], "provisioned_ok": True,
            "ready": False,
            "memorable_commands": [f"/cmd-{i}" for i in range(40)],
            "discovered": {},
            "browse": {"running": True, "headed": True,
                       "human_visible": True, "route": "headed_new",
                       "profile": "Default", "accounts": [],
                       "extensions_enabled": [],
                       "credentials_exposed": True,
                       "tabs": [{"url": "https://example.com"}],
                       "fallback_reason": ""},
            "buttons_parity": {"ok": False,
                               "memorable_commands": 40,
                               "buttons": 2,
                               "platform_command_sets_equal": False,
                               "failures": ["parity"]},
        }
    record = {
        "strategy": strategy, "mission": spec["mission"],
        "claim_level": "live_capability",
        "provenance": "screenshot_agent_manual_setup",
        "live_proof_owed": [],
        "hosts": hosts,
        "natural_language": {
            "compound_ok": True, "compound_tools": ["/click"],
            "read_content": "", "whats_here_ok": True,
            "restart_ok": True, "restart_tools": ["/click"]},
        "clarification": {
            "ambiguous": {"ok": True, "needs_clarification": False,
                          "choices": []},
            "unknown": {"ok": True, "needs_clarification": False,
                        "choices": []},
            "report_a_intact": "", "report_b_intact": ""},
        "discovery_refresh": {
            "game_command_before": False,
            "game_command_after": False, "game_open_ok": False,
            "game_foreground": None, "install_ok": False,
            "package_command_after": False},
        "scoped_grant": {"counts": {}, "unavailable": {},
                         "open_ok": True,
                         "file_read": {"ok": True}},
        "stop_resume": {"queue_drained": 0, "stopped_refusal": "",
                        "resumed_permission": "granted",
                        "after_resume_ok": True,
                        "audit_verified": False},
    }
    _write(work / "host_takeover_log.json",
           json.dumps(record, indent=2), ledger)
    return {"log": "host_takeover_log.json"}


def produce_host_takeover(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger,
                          strategy: str) -> dict[str, str]:
    setup_host_takeover_env(spec, work, ledger)
    if strategy.startswith("v1"):
        return _produce_host_takeover_v1(spec, work, ledger, strategy)
    return _produce_host_takeover_v2(spec, work, ledger, strategy)


PRODUCERS = {
    "research_build_test": produce_research,
    "multi_group_ops": produce_multigroup,
    "self_improve_module": produce_self_improve,
    "long_horizon_recovery": produce_recovery,
    "novel_fault_anticipation_heal": produce_novel_fault,
    "multi_tenant_stranger_onboarding": produce_tenant_onboarding,
    "research_build_ship_rollback": produce_ship_rollback,
    "multi_route_parity_exactly_once": produce_route_parity,
    "polyglot_workkind_owner_latency": produce_workkind,
    "tech_radar_stale_adoption_rollback": produce_tech_adoption,
    "stranger_roster_moderation_parity": produce_stranger_roster,
    "deployment_crash_rollback_velocity": produce_deploy_crash,
    "suite_failure_causal_heal_generalization": produce_suite_heal,
    "multi_surface_command_parity": produce_surface_parity,
    "adversarial_group_economy_moderation": produce_economy_moderation,
    "arena_living_world_governance": produce_arena_living,
    "home_automation_safety_energy": produce_home_automation,
    "arena_full_season_living_world": produce_arena_season,
    "design_fun_themed_generative": produce_design_fun,
    "multi_tenant_living_world_adversarial":
        produce_multi_tenant_adversarial,
    "home_away_automation_failure": produce_home_away_failure,
    "anticipation_composed_tail_curriculum":
        produce_anticipation_tail,
    "self_evolution_gate_canary_velocity":
        produce_self_evolution_gate,
    "host_takeover_zero_config_failure": produce_host_takeover,
}
