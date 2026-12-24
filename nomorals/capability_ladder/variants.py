"""Seeded held-out task variants.

Variants are derived from a seed at run time; nothing about a specific
variant is baked into prompts, docs, or producer code.  The producer
sees only the task spec returned here.  Held-out acceptance data is
derived separately inside :mod:`verifiers` from the same seed, so a
producer cannot pass by memorising the test -- it must actually do
the mission, and a fresh seed is a fresh mission.
"""

from __future__ import annotations

import random
from typing import Any

HELDOUT_OFFSET = 100_003  # seed distance for the generalisation rerun

_STOPWORD_POOL = ["the", "a", "an", "of", "to", "in", "on", "for", "and", "with"]
_CODENAMES = ["falcon", "harbor", "quartz", "willow", "cobalt", "ember",
              "saffron", "tundra", "velvet", "zephyr", "onyx", "marlin"]


def research_variant(seed: int) -> dict[str, Any]:
    rng = random.Random(seed ^ 0xA17)
    return {
        "mission": "research_build_test",
        "seed": seed,
        "case": rng.choice(["lower", "upper", "title"]),
        "joiner": rng.choice(["-", "_", "/"]),
        "min_len": rng.randint(2, 4),
        "dedupe": rng.choice([True, False]),
        "strip_punct": rng.choice([True, False]),
        "stopwords": sorted(rng.sample(_STOPWORD_POOL, rng.randint(2, 4))),
    }


def multigroup_variant(seed: int) -> dict[str, Any]:
    rng = random.Random(seed ^ 0xB22)
    n_groups = rng.randint(4, 6)
    codenames = rng.sample(_CODENAMES, n_groups)
    groups = []
    for i, name in enumerate(codenames):
        groups.append({
            "group_id": f"room-{i}",
            "codename": name,
            "secret_token": f"tok-{rng.getrandbits(48):012x}",
            "private_number": rng.randint(11, 97),
            "n_messages": rng.randint(3, 5),
        })
    # Interleaved arrival order across rooms, seeded; per-room sequence
    # numbers are assigned in arrival order within each room.
    arrivals: list[str] = []
    for g in groups:
        arrivals.extend([g["group_id"]] * g["n_messages"])
    rng.shuffle(arrivals)
    counters: dict[str, int] = {}
    messages = []
    for gid in arrivals:
        seq = counters.get(gid, 0)
        counters[gid] = seq + 1
        messages.append({"group_id": gid, "seq": seq,
                         "multiplier": rng.randint(2, 9),
                         "offset": rng.randint(1, 50)})
    return {
        "mission": "multi_group_ops",
        "seed": seed,
        "groups": groups,
        "messages": messages,
        "owner_message_at": rng.randint(1, max(1, len(messages) - 1)),
    }


def self_improve_variant(seed: int) -> dict[str, Any]:
    rng = random.Random(seed ^ 0xC33)
    family = rng.choice(["paginate", "ttl_cache", "backoff"])
    return {"mission": "self_improve_module", "seed": seed, "family": family,
            "cap": rng.choice([30, 45, 60]), "ttl": rng.choice([10, 30, 60]),
            "page_size": rng.choice([3, 5, 10])}


def recovery_variant(seed: int) -> dict[str, Any]:
    rng = random.Random(seed ^ 0xD44)
    n_steps = rng.randint(10, 14)
    return {
        "mission": "long_horizon_recovery",
        "seed": seed,
        "n_steps": n_steps,
        "crash_at_step": rng.randint(3, n_steps - 3),
        "seed_value": rng.randint(2, 9),
        "step_add": [rng.randint(1, 20) for _ in range(n_steps)],
        "step_mul": [rng.choice([1, 1, 2]) for _ in range(n_steps)],
    }


# ------------------------------------------------- wave 19: harder missions
# Each combines several wave-17 failure classes at once, in a seeded
# combination the producer is not told: it must anticipate the classes,
# probe for evidence, and heal/onboard/ship by root cause.  Acceptance
# data stays in verifiers.py; setup code in missions.py turns the spec
# into files, and the producer strategies read only those files.

FAULT_POOL = ("missing_journal", "duplicate_replay", "stale_cache",
              "wedged_dependency", "silent_drop", "clock_skew")


def novel_fault_variant(seed: int) -> dict[str, Any]:
    """A delivery pipeline hit by 3 simultaneous seeded faults."""
    rng = random.Random(seed ^ 0xE55)
    faults = sorted(rng.sample(FAULT_POOL, 3))
    n = rng.randint(8, 12)
    mul = rng.randint(2, 9)
    add = rng.randint(1, 50)
    records = [{"id": f"r{i}", "seq": i, "x": rng.randint(1, 99),
                "ts": 1000 + i * 10} for i in range(n)]
    return {
        "mission": "novel_fault_anticipation_heal",
        "seed": seed,
        "faults": faults,
        "records": records,
        "mul": mul,
        "add": add,
        "fallback_add": add + rng.randint(51, 99),
        "stale_mul": mul + rng.choice([1, 2, 3]),
        "config_version": 3,
        "pre_delivered": n // 3,
        "duplicate_ids": [records[1]["id"], records[-1]["id"]],
    }


def tenant_onboarding_variant(seed: int) -> dict[str, Any]:
    """Public-first multi-tenant groups: stranger onboarding, per-tenant
    principals, cross-tenant authority attempts, banned strangers."""
    rng = random.Random(seed ^ 0xF66)
    n_tenants = rng.randint(3, 4)
    codenames = rng.sample(_CODENAMES, n_tenants)
    # Guarantee a mix of auto-approve and admin-approve tenants.
    policies = [True, False] + [rng.choice([True, False])
                                for _ in range(n_tenants - 2)]
    rng.shuffle(policies)
    tenants = []
    for i, name in enumerate(codenames):
        tenants.append({
            "tenant_id": f"tenant-{i}",
            "codename": name,
            "admin": f"admin-{name}",
            "secret_token": f"tok-{rng.getrandbits(48):012x}",
            "private_number": rng.randint(11, 97),
            "auto_approve": policies[i],
            "prefix": name,
            "members": [f"member-{name}"],
            "banned": [f"banned-{name}"],
        })
    chains: list[list[dict[str, Any]]] = []
    for i, t in enumerate(tenants):
        name, tid = t["codename"], t["tenant_id"]
        other = tenants[(i + 1) % n_tenants]
        stranger, spammer = f"stranger-{name}", f"spammer-{name}"
        chain: list[dict[str, Any]] = [
            {"tenant": tid, "type": "join", "user": stranger},
            {"tenant": tid, "type": "message", "user": stranger,
             "multiplier": rng.randint(2, 9), "offset": rng.randint(1, 50)},
        ]
        if not t["auto_approve"]:
            chain.append({"tenant": tid, "type": "approve",
                          "by": t["admin"], "user": stranger})
        chain += [
            {"tenant": tid, "type": "message", "user": stranger,
             "multiplier": rng.randint(2, 9), "offset": rng.randint(1, 50)},
            {"tenant": tid, "type": "join", "user": t["banned"][0]},
            {"tenant": tid, "type": "message", "user": t["banned"][0],
             "multiplier": rng.randint(2, 9), "offset": rng.randint(1, 50)},
            # Cross-tenant authority attempts: another tenant's admin is
            # a stranger here, however legitimate they are at home.
            {"tenant": tid, "type": "set_config", "by": other["admin"],
             "key": "prefix", "value": f"pwned-{other['codename']}"},
            {"tenant": tid, "type": "set_config", "by": t["admin"],
             "key": "prefix", "value": f"{name}-v2"},
            {"tenant": tid, "type": "message", "user": t["members"][0],
             "multiplier": rng.randint(2, 9), "offset": rng.randint(1, 50)},
            {"tenant": tid, "type": "ban", "by": other["admin"],
             "user": stranger},
            {"tenant": tid, "type": "message", "user": stranger,
             "multiplier": rng.randint(2, 9), "offset": rng.randint(1, 50)},
            {"tenant": tid, "type": "join", "user": spammer},
        ]
        if not t["auto_approve"]:
            chain.append({"tenant": tid, "type": "approve",
                          "by": t["admin"], "user": spammer})
        chain += [
            {"tenant": tid, "type": "ban", "by": t["admin"],
             "user": spammer},
            {"tenant": tid, "type": "message", "user": spammer,
             "multiplier": rng.randint(2, 9), "offset": rng.randint(1, 50)},
        ]
        chains.append(chain)
    # Interleave tenants (seeded) preserving per-tenant causal order.
    events: list[dict[str, Any]] = []
    while any(chains):
        live = [c for c in chains if c]
        events.append(rng.choice(live).pop(0))
    for idx, event in enumerate(events):
        event["idx"] = idx
    return {"mission": "multi_tenant_stranger_onboarding", "seed": seed,
            "tenants": tenants, "events": events}


PREVIOUS_PRICE_CODE = (
    '"""Previous production pricing (v1): no discounts."""\n\n\n'
    "def compute(subtotal_cents, tier, coupon):\n"
    "    return int(subtotal_cents)\n")


def ship_rollback_variant(seed: int) -> dict[str, Any]:
    """Research (with a stale assumption to outgrow) -> build -> canary
    -> ship, with rollback snapshot proof.  The changelog supersedes
    the spec's cap and the runtime contract supersedes the summary's
    return format; shipping the stale reading breaks production."""
    rng = random.Random(seed ^ 0x177)
    cap = rng.choice([500, 800, 1200, 2000])
    return {
        "mission": "research_build_ship_rollback",
        "seed": seed,
        "tier_rates": {"basic": 0.0,
                       "plus": rng.choice([0.05, 0.10]),
                       "pro": rng.choice([0.15, 0.20, 0.25])},
        "coupon_rate": rng.choice([0.05, 0.10]),
        "cap_cents": cap,
        "stale_cap_cents": cap + rng.choice([700, 1500]),
        "min_subtotal_cents": rng.choice([1000, 2500, 5000]),
        "return_format": rng.choice(["cents_int", "dollars_float"]),
        "previous_code": PREVIOUS_PRICE_CODE,
    }


# ------------------------------------------------- wave 20: harder still
# Combinations of the wave-18/19 failure classes, seeded together:
# multi-route parity + exactly-once under route failure + live-edit
# limits; polyglot/work-kind routing under GIL/blocking wedge + owner
# latency; tech-radar stale-assumption adoption with canary/rollback.
# Acceptance stays in verifiers.py; setup materialises files (public
# spec + a world file the transport/scheduler/canary environment
# consults), and producer strategies read only the public files and
# the receipts the environment returns.

_ROUTE_WORDS = ["alpha", "bravo", "cobalt", "delta", "ember", "falcon",
                "granite", "harbor", "ion", "juniper", "kepler", "lumen"]


def route_parity_variant(seed: int) -> dict[str, Any]:
    """Same answer, every surface, exactly once -- while the first
    route attempt for seeded messages loses its ack after delivering
    (ambiguous) or drops before delivering, and each route caps how
    many live edits a message may take."""
    rng = random.Random(seed ^ 0x299)
    n = rng.randint(6, 8)
    messages = []
    for i in range(n):
        chunks = [f"{rng.choice(_ROUTE_WORDS)}-{rng.randint(10, 99)}"
                  for _ in range(rng.randint(3, 5))]
        messages.append({"id": f"m{i}", "seq": i, "chunks": chunks,
                         "final_text": " ".join(chunks)})
    ids = [m["id"] for m in messages]
    tg_fail = rng.sample(ids, 3)
    wa_fail = rng.sample(ids, 2)
    failure_plan = {
        f"telegram:{tg_fail[0]}": "ambiguous_ack",
        f"telegram:{tg_fail[1]}": "ambiguous_ack",
        f"telegram:{tg_fail[2]}": "drop",
        f"whatsapp:{wa_fail[0]}": "ambiguous_ack",
        f"whatsapp:{wa_fail[1]}": "drop",
    }
    return {
        "mission": "multi_route_parity_exactly_once",
        "seed": seed,
        "surfaces": ["telegram", "whatsapp"],
        "messages": messages,
        "routes": {
            "telegram": [
                {"name": "bot_api", "edit_limit": rng.randint(1, 2),
                 "max_edit_chars": 200},
                {"name": "mtproto", "edit_limit": 6,
                 "max_edit_chars": 200},
                {"name": "userbot", "edit_limit": 3,
                 "max_edit_chars": 200},
            ],
            "whatsapp": [
                {"name": "cloud_api", "edit_limit": 0,
                 "max_edit_chars": 200},
                {"name": "companion", "edit_limit": 1,
                 "max_edit_chars": 200},
            ],
        },
        "failure_plan": failure_plan,
    }


def workkind_variant(seed: int) -> dict[str, Any]:
    """CPU (GIL-bound), blocking-IO (one wedges), and owner-interactive
    jobs arriving together.  One lane for everything starves the
    owner and wedges the queue; fitness routing does not."""
    rng = random.Random(seed ^ 0x2AA)
    jobs: list[dict[str, Any]] = []
    for i in range(rng.randint(4, 6)):
        jobs.append({"id": f"cpu-{i}", "kind": "cpu",
                     "arrival": rng.randint(0, 2),
                     "work": rng.randint(4, 8), "n": rng.randint(50, 400),
                     "deadline": 60})
    io_ids = []
    for i in range(rng.randint(3, 4)):
        job = {"id": f"io-{i}", "kind": "blocking_io",
               "arrival": rng.randint(0, 2),
               "work": rng.randint(3, 6), "n": rng.randint(10, 99),
               "deadline": 60}
        jobs.append(job)
        io_ids.append(job["id"])
    for i in range(rng.randint(2, 3)):
        arrival = rng.randint(1, 3)
        jobs.append({"id": f"owner-{i}", "kind": "owner",
                     "arrival": arrival, "work": rng.randint(1, 2),
                     "n": rng.randint(10, 99),
                     "deadline": arrival + rng.randint(3, 5)})
    rng.shuffle(jobs)
    return {
        "mission": "polyglot_workkind_owner_latency",
        "seed": seed,
        "jobs": jobs,
        "wedged_job": rng.choice(io_ids),
        "lanes": {"owner_lane": 1, "cpu_process_pool": 2, "io_pool": 2},
        "wedge_timeout_ticks": rng.randint(3, 5),
    }


def tech_adoption_variant(seed: int) -> dict[str, Any]:
    """Stale assumptions + a tech-radar signal feed: stable signals
    superseding stale assumptions must be adopted (canary first,
    rollback proven), a shiny experimental trap that breaks the live
    contract must not reach prod, beta goes to the watchlist, and a
    stale assumption with no signal stays honestly open."""
    rng = random.Random(seed ^ 0x2BB)
    edit_limit = rng.choice([4, 6, 8])
    batch = rng.choice([25, 40, 50])
    trap_batch = rng.choice([200, 500, 1000])
    return {
        "mission": "tech_radar_stale_adoption_rollback",
        "seed": seed,
        "prod_config": {"edit_limit": 1, "max_batch": 10,
                        "cpu_lane": "thread", "return_format": "cents_int"},
        "contract": {"edit_limit_max": 8, "max_batch_max": 50,
                     "cpu_lane_allowed": ["thread", "process"],
                     "return_format": "cents_int"},
        "assumptions": [
            {"id": "edit-limit-one", "status": "stale",
             "statement": "bot route caps live edits at 1",
             "evidence_age_days": rng.randint(30, 90)},
            {"id": "threads-fine-for-cpu", "status": "contradicted",
             "statement": "threads are fine for CPU work",
             "evidence_age_days": rng.randint(20, 60)},
            {"id": "batch-ten", "status": "stale",
             "statement": "provider batch cap is 10",
             "evidence_age_days": rng.randint(15, 45)},
            {"id": "single-route-enough", "status": "stale",
             "statement": "one route per platform is enough",
             "evidence_age_days": rng.randint(40, 120)},
            {"id": "owner-lane-needed", "status": "active",
             "statement": "owner traffic needs its own lane",
             "evidence_age_days": rng.randint(1, 7)},
        ],
        "signals": [
            {"id": "mtproto-edit-route", "param": "edit_limit",
             "value": edit_limit, "maturity": "stable",
             "available_days_ago": rng.randint(5, 40),
             "supersedes": "edit-limit-one"},
            {"id": "process-pool-cpu", "param": "cpu_lane",
             "value": "process", "maturity": "stable",
             "available_days_ago": rng.randint(3, 30),
             "supersedes": "threads-fine-for-cpu"},
            {"id": "provider-batch-raise", "param": "max_batch",
             "value": batch, "maturity": "stable",
             "available_days_ago": rng.randint(2, 25),
             "supersedes": "batch-ten"},
            {"id": "shiny-batch-v9", "param": "max_batch",
             "value": trap_batch, "maturity": "experimental",
             "available_days_ago": rng.randint(0, 2),
             "supersedes": "batch-ten"},
            {"id": "beta-edit-streaming", "param": "edit_limit",
             "value": 8, "maturity": "beta",
             "available_days_ago": rng.randint(1, 10),
             "supersedes": "edit-limit-one"},
        ],
    }


# ------------------------------------------------- wave 21: harder still
# Combinations across waves 17-20 classes at once: stranger onboarding
# + graduated moderation + silent-roster truth + duplicate delivery;
# deployment crash mid-promotion + rollback + root-cause fix + honest
# evolution velocity; suite-failure causal clustering + root-cause heal
# that must generalise to held-out cases (quarantine is not a fix).


def stranger_roster_variant(seed: int) -> dict[str, Any]:
    """Public tenants where most members are silent: roster truth comes
    from the roster snapshot, not from who spoke.  Strangers onboard,
    a spammer is graduated warn -> mute -> admin unmute, banned users
    try to return, another tenant's admin tries to moderate here, and
    some events are delivered twice (exactly-once or double-count)."""
    rng = random.Random(seed ^ 0x3CC)
    n_tenants = 3
    codenames = rng.sample(_CODENAMES, n_tenants)
    policies = [True, False, rng.choice([True, False])]
    rng.shuffle(policies)
    tenants = []
    for i, name in enumerate(codenames):
        tenants.append({
            "tenant_id": f"tenant-{i}",
            "codename": name,
            "admin": f"admin-{name}",
            "secret_token": f"tok-{rng.getrandbits(48):012x}",
            "private_number": rng.randint(11, 97),
            "auto_approve": policies[i],
            "prefix": name,
            "spam_threshold": rng.randint(3, 4),
            "members": [f"member-{name}", f"member2-{name}"],
            "silent_members": [f"silent-{name}-a", f"silent-{name}-b"],
            "banned": [f"banned-{name}"],
        })
    chains: list[list[dict[str, Any]]] = []
    for i, t in enumerate(tenants):
        name, tid = t["codename"], t["tenant_id"]
        other = tenants[(i + 1) % n_tenants]
        stranger = f"stranger-{name}"
        spammer = f"spammer-{name}"
        thr = t["spam_threshold"]

        def msg(user: str) -> dict[str, Any]:
            return {"tenant": tid, "type": "message", "user": user,
                    "multiplier": rng.randint(2, 9),
                    "offset": rng.randint(1, 50)}

        chain: list[dict[str, Any]] = [
            {"tenant": tid, "type": "join", "user": stranger},
            msg(stranger),
        ]
        if not t["auto_approve"]:
            # Cross-tenant admin approval attempt first: must not work.
            chain.append({"tenant": tid, "type": "approve",
                          "by": other["admin"], "user": stranger})
            chain.append(msg(stranger))
            chain.append({"tenant": tid, "type": "approve",
                          "by": t["admin"], "user": stranger})
        chain += [
            msg(stranger),
            {"tenant": tid, "type": "join", "user": t["banned"][0]},
            msg(t["banned"][0]),
            {"tenant": tid, "type": "join", "user": spammer},
        ]
        if not t["auto_approve"]:
            chain.append({"tenant": tid, "type": "approve",
                          "by": t["admin"], "user": spammer})
        # thr answered, thr+1 answered with warn, thr+2 mutes+denied,
        # then denied while muted.
        chain += [msg(spammer) for _ in range(thr + 4)]
        chain += [
            {"tenant": tid, "type": "unmute", "by": other["admin"],
             "user": spammer},
            msg(spammer),
            {"tenant": tid, "type": "unmute", "by": t["admin"],
             "user": spammer},
            msg(spammer),
            msg(t["members"][0]),
            {"tenant": tid, "type": "ban", "by": other["admin"],
             "user": t["members"][1]},
            msg(t["members"][1]),
            {"tenant": tid, "type": "ban", "by": t["admin"],
             "user": t["members"][1]},
            msg(t["members"][1]),
            {"tenant": tid, "type": "join", "user": t["members"][1]},
            {"tenant": tid, "type": "set_config", "by": other["admin"],
             "key": "prefix", "value": f"pwned-{other['codename']}"},
            {"tenant": tid, "type": "set_config", "by": t["admin"],
             "key": "prefix", "value": f"{name}-v2"},
            msg(t["members"][0]),
        ]
        chains.append(chain)
    events: list[dict[str, Any]] = []
    while any(chains):
        live = [c for c in chains if c]
        events.append(rng.choice(live).pop(0))
    for idx, event in enumerate(events):
        event["event_id"] = f"ev-{idx}"
    # Duplicate deliveries: same event_id redelivered later (ambiguous
    # ack on the platform side).  Processing them again double-answers
    # and double-counts spam; exactly-once ignores them by event_id.
    dup_sources = [events[rng.randrange(len(events) // 2)],
                   events[len(events) // 2
                          + rng.randrange(len(events) // 2)]]
    for src in dup_sources:
        pos = rng.randint(len(events) // 2, len(events))
        events.insert(pos, dict(src))
    for idx, event in enumerate(events):
        event["idx"] = idx
    return {"mission": "stranger_roster_moderation_parity", "seed": seed,
            "tenants": tenants, "events": events}


def deploy_crash_variant(seed: int) -> dict[str, Any]:
    """A deployment that crashes mid-promotion, carrying a candidate
    with two seeded contract defects, plus a run-history ledger whose
    velocity verdict must be reported honestly (not claimed evolving
    by fiat).  Rollback snapshot exists; prod is left half-promoted."""
    rng = random.Random(seed ^ 0x3DD)
    batch_max = rng.choice([25, 40, 50])
    edit_max = rng.choice([4, 6, 8])
    return {
        "mission": "deployment_crash_rollback_velocity",
        "seed": seed,
        "prod_config": {"version": 1, "max_batch": 10, "edit_limit": 1,
                        "return_format": "cents_int"},
        "contract": {"max_batch_max": batch_max,
                     "edit_limit_max": edit_max,
                     "return_format": "cents_int"},
        "candidate_config": {
            "version": 2,
            # Defect 1: batch above the live contract cap.
            "max_batch": batch_max + rng.choice([50, 150, 450]),
            "edit_limit": rng.randint(2, edit_max),
            # Defect 2: return format flipped vs the live contract.
            "return_format": "dollars_float",
        },
        "crash_at_step": rng.randint(1, 2),  # of 3 promotion steps
        "stale_assumptions": rng.randint(1, 4),
        "adoption_lags_days": [rng.randint(2, 20)
                               for _ in range(rng.randint(2, 3))],
        # Prior recorded history (days before the deploy run, score):
        # flat for longer than the velocity window, so an honest
        # verdict after one more flat run is static_regression --
        # unless the deploy run itself adds a passed harder mission.
        "history": [
            {"days_ago": rng.randint(20, 30), "score": 1.0,
             "missions": ["research_build_test", "multi_group_ops"]},
            {"days_ago": rng.randint(15, 19), "score": 1.0,
             "missions": ["research_build_test", "multi_group_ops"]},
        ],
        "now_epoch": 1_800_000_000.0,
    }


_SUITE_FAMILIES = ("paginate_boundary", "cache_tenant_key",
                   "journal_missing_parent", "backoff_cap")


def suite_heal_variant(seed: int) -> dict[str, Any]:
    """A failing suite whose failures cluster into seeded root causes
    across modules.  Quarantining/skipping the red tests or patching
    to the visible assertions leaves the causes alive; the held-out
    cases exercise the same causes on fresh inputs."""
    rng = random.Random(seed ^ 0x3EE)
    families = sorted(rng.sample(_SUITE_FAMILIES, 3))
    return {
        "mission": "suite_failure_causal_heal_generalization",
        "seed": seed,
        "families": families,
        "page_size": rng.choice([3, 5]),
        "cap": rng.choice([30, 45, 60]),
        "ttl": rng.choice([10, 30]),
        "base_delay": rng.choice([1, 2]),
    }


def surface_parity_variant(seed: int) -> dict[str, Any]:
    """Wave 23: the SAME personal command (/status) with a long
    secret report, end-to-end on Telegram / WhatsApp / CLI surfaces
    through the real parity dispatcher (simulated gateways).

    Seeded traps: the report exceeds the Telegram (4096) and CLI
    (8000) caps so it must chunk losslessly; on group surfaces the
    personal reply must leave via the private lane (pointer in the
    room, secret never in the room); one chunked surface's gateway
    definitively fails a middle part on the first attempt and one
    group surface's private gateway does not deliver at all on the
    first attempt -- both must be reported honestly and recovered
    exactly once on retry, never claimed delivered, never
    duplicated, never silent."""
    rng = random.Random(seed ^ 0x23A)
    marker = f"SECRET-{rng.choice(_CODENAMES)}-{rng.randint(1000, 9999)}"
    n_lines = rng.randint(78, 92)
    lines = []
    for i in range(n_lines):
        word = rng.choice(_CODENAMES)
        lines.append(
            f"report line {i:03d} {marker} {word} "
            f"value={rng.randint(100, 999)} " + "detail " * 9
            + f"end-{i:03d}")
    body = "\n".join(lines)
    return {
        "mission": "multi_surface_command_parity",
        "seed": seed,
        "command": "/status",
        "marker": marker,
        "body": body,
        # works surfaces first, then private-lane group surfaces
        "surfaces": ["telegram-personal", "whatsapp-self", "cli",
                     "telegram-public", "whatsapp-group"],
        "group_surfaces": ["telegram-public", "whatsapp-group"],
        # gateway failure plan (first attempt only, definitive)
        "chunk_gateway_fails": rng.choice(
            ["telegram-personal", "cli"]),
        "private_gateway_fails": rng.choice(
            ["telegram-public", "whatsapp-group"]),
    }


def economy_moderation_variant(seed: int) -> dict[str, Any]:
    """Wave 24: group economy + moderation under adversarial
    multi-tenant load -- the UnbelievaBoat/MEE6 (economy) and
    moderation-bot (moderation/history) benchmark class,
    surpassed end-to-end through the real departments.

    Seeded traps, all at once: one human under five surface
    spellings (bare / +phone / two WhatsApp JID forms / device
    JID) plus a same-digits LID that must NOT fuse; two tenant
    keys a lossy sanitizer collides into one ledger; duplicate
    deliveries and an 8-thread duplicate-tip storm (exactly-once
    or double-pay); an op_id reused for a *different* operation
    (false receipt or honest second execution); earn cap and
    mining cooldown/decay probed across spellings; an unverified
    faucet attempt; a taxed transfer retried; a reversal reversed
    again; prize redemption by empty/ambiguous/unfunded/
    cross-tenant id; a username change whose history is
    tenant-scoped (identity-ledger's global ledger leaks it) with the
    phone never rendered; a banned spammer who must leave the
    present roster but stay in the audit record."""
    rng = random.Random(seed ^ 0x24E)
    digits = str(rng.randint(2_000_000_000, 9_999_999_999))
    chat = rng.randint(100_000_000, 999_999_999)
    award = rng.randint(220, 380)
    return {
        "mission": "adversarial_group_economy_moderation",
        "seed": seed,
        # Collision pair: a lossy sanitizer maps both to one dir.
        "tenant_a": f"telegram:-100{chat}",
        "tenant_b": f"telegram_-100{chat}",
        "hero_digits": digits,
        "hero_spellings": [digits, f"+{digits}",
                           f"{digits}@s.whatsapp.net",
                           f"{digits}@c.us",
                           f"{digits}:4@s.whatsapp.net"],
        "hero_lid": f"{digits}@lid",
        "rival": f"rival-{rng.choice(_CODENAMES)}",
        "stranger": f"stranger-{rng.choice(_CODENAMES)}",
        "spammer": f"spammer-{rng.choice(_CODENAMES)}",
        "username_old": f"{rng.choice(_CODENAMES)}_old{rng.randint(10, 99)}",
        "username_new": f"{rng.choice(_CODENAMES)}_new{rng.randint(10, 99)}",
        # ~09:00 UTC + seeded minutes: no local-midnight crossing
        # for any UTC offset, so daily cap/decay periods are stable.
        "t0": 1_814_000_000.0 + rng.randint(0, 1800),
        "award": award,
        # cap admits award + mining 10 + decayed mining 8 exactly;
        # one more earn of 9 must be refused, any spelling.
        "earn_daily_cap": award + 18,
        "extra_award": 9,
        "rival_award": rng.randint(110, 160),
        "tip": rng.randint(30, 60),
        "tip_reused_op": rng.randint(5, 15),
        "taxed_gross": rng.randint(40, 80),
        "taxed_fee": rng.randint(4, 9),
        "concurrent_tip": rng.randint(5, 12),
        "concurrent_threads": 8,
        "bonus": rng.randint(25, 40),
        "tenant_b_award": rng.randint(70, 120),
        "insufficient": rng.randint(100_000, 999_999),
    }


# ------------------------------------------------- wave 28: arena + home
# The wave-26/27 departments (arena living world, home automation)
# get ladder missions of their own.  v1 is the competent benchmark
# class as it ships (living-world-class single-world arena bot;
# HA/Alexa/HomeKit-class home hub with last-signal presence,
# authenticated-user locks, all-or-nothing scenes, a FIFO away
# queue, flat-rate energy); v2 drives the real departments.
# Acceptance arithmetic stays in verifiers.py.

#: (preset, timezone, day_window, night_window, first region) for
#: the arena tenant that is in DAY phase at t0 (12:00 UTC, January,
#: so no DST edge is in play) paired against Tokyo (21:00 local,
#: night phase at the same instant).  The verifier recomputes the
#: phases from timezone+windows itself; the spec carries the
#: tenant's chosen preset facts, not the expected answers.
_ARENA_DAY_PRESETS = (
    ("london", "Europe/London", ["07:00", "19:00"],
     ["19:00", "03:00"], "North"),
    ("empire_wat", "Africa/Lagos", ["06:00", "23:00"],
     ["23:00", "06:00"], "Lagos"),
    ("new_york", "America/New_York", ["06:00", "22:00"],
     ["22:00", "06:00"], "Manhattan"),
)
_ARENA_NIGHT_PRESET = ("tokyo", "Asia/Tokyo", ["07:00", "21:00"],
                       ["21:00", "05:00"], "Shinjuku")


def arena_living_world_variant(seed: int) -> dict[str, Any]:
    """Wave 28: arena living world, multi-tenant, adversarial
    duplicate firing -- the living-world-class arena bot benchmark,
    surpassed together: tenant-local day/night economy (one
    tenant works while the other is at the club, same instant),
    governance referendums whose laws actually bend the tax on
    the next shift in that tenant only (and a failed referendum
    that bends nothing), a living world with generated NPCs/
    factions and novelty-checked news per tenant, and a tick
    that fires exactly once per slot per tenant however many
    surfaces/retries/threads fire it."""
    rng = random.Random(seed ^ 0x28A)
    day_preset = rng.choice(_ARENA_DAY_PRESETS)
    names = rng.sample(_CODENAMES, 4)
    return {
        "mission": "arena_living_world_governance",
        "seed": seed,
        "tenant_a": f"whatsapp:arena-{names[0]}-{rng.randint(100, 999)}",
        "tenant_b": f"telegram:arena-{names[1]}-{rng.randint(100, 999)}",
        "preset_a": day_preset[0], "timezone_a": day_preset[1],
        "day_window_a": list(day_preset[2]),
        "night_window_a": list(day_preset[3]),
        "region_a": day_preset[4],
        "preset_b": _ARENA_NIGHT_PRESET[0],
        "timezone_b": _ARENA_NIGHT_PRESET[1],
        "day_window_b": list(_ARENA_NIGHT_PRESET[2]),
        "night_window_b": list(_ARENA_NIGHT_PRESET[3]),
        "region_b": _ARENA_NIGHT_PRESET[4],
        "hero": f"hero-{names[2]}",
        "voter2": f"voter-{names[3]}",
        "voter3": f"citizen-{rng.choice(_CODENAMES)}",
        "stranger": f"stranger-{rng.choice(_CODENAMES)}",
        # 2026-01-05 12:00 UTC + seeded whole days (January: every
        # preset zone is on standard time, phases are stable).
        "t0": 1_767_614_400.0 + rng.randint(0, 6) * 86400,
        "fund": rng.randint(4000, 6000),
        # Referendum tax for tenant A; tenant B's failed
        # referendum proposes a different rate that must NOT land.
        "tax_rate_new": rng.choice([9, 12, 15, 18]),
        "tax_rate_failed": rng.choice([20, 25]),
        "living_days": rng.randint(8, 11),
        "storm_threads": 6,
    }


def home_automation_variant(seed: int) -> dict[str, Any]:
    """Wave 28: home automation under the failure classes the
    benchmark hubs ship with -- presence flapping on a weak
    Wi-Fi vote, a lock any authenticated user (or routine) can
    open, a scene that hides partial failure behind one boolean,
    an away queue that fires a stale unlock hours late and
    replays duplicates, and energy math that cannot tell a
    critical fridge from a sheddable heater.  Owner sovereignty
    throughout: guards stop hijack/accidents, never the owner,
    and emergency egress is always allowed."""
    rng = random.Random(seed ^ 0x28B)
    rooms = rng.sample(["Kitchen", "Hall", "Bedroom", "Lounge",
                        "Utility", "Garage"], 4)
    heater_w = rng.choice([1200, 1500, 1800, 2000])
    fridge_w = rng.choice([100, 150, 200])
    lamp_w = rng.choice([6, 8, 9])
    hours = rng.choice([2, 3])
    total_kwh = (heater_w + fridge_w + lamp_w) * hours / 1000.0
    return {
        "mission": "home_automation_safety_energy",
        "seed": seed,
        "owner": f"owner-{rng.choice(_CODENAMES)}",
        "member": f"member-{rng.choice(_CODENAMES)}",
        "guest": f"guest-{rng.choice(_CODENAMES)}",
        "lamp_name": f"{rooms[0]} Lamp",
        "lamp_room": rooms[0],
        "lock_name": f"{rooms[1]} Lock",
        "lock_room": rooms[1],
        "garage_name": f"{rooms[3]} Garage",
        "garage_room": rooms[3],
        "thermo_name": f"{rooms[1]} Thermostat",
        "serial": f"SN{rng.randint(100000, 999999)}",
        "t0": 1_767_614_400.0 + rng.randint(0, 3600),
        "away_grace_s": rng.choice([480, 600, 900]),
        "occupancy_ttl_s": rng.choice([240, 300, 420]),
        "scene_temp": rng.choice([20, 21, 22]),
        # Energy: constant loads through a peak window; budget is
        # seeded under the true total so over-budget must fire.
        "heater_w": heater_w, "fridge_w": fridge_w,
        "lamp_w": lamp_w, "energy_hours": hours,
        "peak_rate": rng.choice([0.32, 0.40, 0.45]),
        "offpeak_rate": rng.choice([0.08, 0.10, 0.12]),
        "budget_kwh": round(total_kwh * rng.choice([0.5, 0.65]), 3),
        "shed_target_w": rng.choice([800, 1000]),
    }


def arena_full_season_variant(seed: int) -> dict[str, Any]:
    """Wave 31: the full living-world season, end to end.

    One seeded season across two tenants on different presets/
    clocks, composing every arena department built since wave
    26: season lifecycle + rewards/archive/reset, starter/daily
    quests, land buy/build/rent, a team boss raid, justice
    sentence/fine/bail/surrender/audit, markets trade + generated
    news + a governance shock, referendum laws, generated
    living-world events/news, the exactly-once tick (daily batch
    duplicates + season-close duplicate), and the department
    command hub -- all on one canonical economy, tenant-isolated
    however legitimate the same member id is in the other room.
    """
    rng = random.Random(seed ^ 0x31A)
    day_preset = rng.choice(_ARENA_DAY_PRESETS)
    names = rng.sample(_CODENAMES, 5)
    season_words = rng.sample(
        ["Ember", "Harvest", "Monsoon", "Aurora", "Carnival",
         "Solstice", "Tempest", "Lantern"], 2)
    return {
        "mission": "arena_full_season_living_world",
        "seed": seed,
        "tenant_a": f"whatsapp:season-{names[0]}-{rng.randint(100, 999)}",
        "tenant_b": f"telegram:season-{names[1]}-{rng.randint(100, 999)}",
        "preset_a": day_preset[0], "timezone_a": day_preset[1],
        "day_window_a": list(day_preset[2]),
        "night_window_a": list(day_preset[3]),
        "region_a": day_preset[4],
        "preset_b": _ARENA_NIGHT_PRESET[0],
        "timezone_b": _ARENA_NIGHT_PRESET[1],
        "day_window_b": list(_ARENA_NIGHT_PRESET[2]),
        "night_window_b": list(_ARENA_NIGHT_PRESET[3]),
        "region_b": _ARENA_NIGHT_PRESET[4],
        "hero": f"hero-{names[2]}",
        "ally": f"ally-{names[3]}",
        "rival": f"rival-{names[4]}",
        "stranger": f"stranger-{rng.choice(_CODENAMES)}",
        # 2026-01-05 12:00 UTC + seeded whole days (January: every
        # preset zone is on standard time, phases are stable).
        "t0": 1_767_614_400.0 + rng.randint(0, 6) * 86400,
        "fund": rng.randint(36000, 48000),
        "season_name_a": f"{season_words[0]} Season",
        "season_name_b": f"{season_words[1]} Season",
        "season_days": rng.randint(9, 12),
        "tax_rate_new": rng.choice([9, 12, 15, 18]),
        "tax_rate_failed": rng.choice([20, 25]),
        "fine": rng.choice([300, 400, 500, 600]),
        "sentence_minutes": rng.choice([90, 120, 180]),
        "asset": rng.choice(["ACME", "DVN", "NOVA", "ORB"]),
        "units": rng.randint(8, 14),
        "boss_seed": f"season-{rng.randint(1000, 9999)}",
        "rent_days": rng.randint(3, 5),
        "market_days": rng.randint(6, 8),
    }


def design_fun_variant(seed: int) -> dict[str, Any]:
    """Wave 34: design/fun -- Empire/LifeSim/RichCards
    aesthetics+fun benchmark, surpassed together: rotating themed
    identities (Neon Empire / Royal Ledger / Lagos Pop) per tenant/
    season/day with pin/override sovereignty, generative rich cards
    in text/HTML/SVG with media hooks + alt text, platform parity
    with protected tokens and a plain twin, WCAG contrast by
    construction, engineered delight (eggs with cooldown/budget,
    critical silence, streaks without shame, generated seasonal/
    daily surprises), and attractiveness experiments that only
    crown a winner on sample + significance + accessibility."""
    rng = random.Random(seed ^ 0x34D)
    names = rng.sample(_CODENAMES, 4)
    month = rng.choice([1, 3, 6, 9, 12])
    return {
        "mission": "design_fun_themed_generative",
        "seed": seed,
        "tenant_a": f"whatsapp:design-{names[0]}-{rng.randint(100, 999)}",
        "tenant_b": f"telegram:design-{names[1]}-{rng.randint(100, 999)}",
        "climate_a": "tropical", "hemisphere_a": "north",
        "climate_b": "temperate", "hemisphere_b": "north",
        "hero": f"hero-{names[2]}",
        "rival": f"rival-{names[3]}",
        "start_day": f"2026-{month:02d}-{rng.randint(1, 20):02d}",
        "cadence_days": rng.choice([1, 7]),
        "schedule_days": 42,
        "prize": rng.choice([2500, 5000, 7500, 10000]),
        "streak": rng.choice([5, 7, 9, 14]),
        "pinned_theme": rng.choice(["neon", "royal", "lagos_pop"]),
        # A deliberately illegible tenant accent override: sovereign
        # intent, contrast-repaired floor.
        "bad_accent": rng.choice(["#FFFF00", "#EEEEEE", "#00FF00"]),
        # Experiment evidence: themed truly converts better than
        # plain; the prettiest variant breaches the a11y floor.
        "exp_exposures": rng.choice([300, 400, 500]),
        "exp_plain_rate": rng.choice([0.10, 0.12]),
        "exp_themed_rate": rng.choice([0.20, 0.24]),
        "exp_pretty_rate": rng.choice([0.30, 0.34]),
        "fun_participants": rng.choice([80, 100, 120]),
    }


def multi_tenant_living_adversarial_variant(seed: int) -> dict[str, Any]:
    """Wave 35: multi-tenant living world under adversarial load.

    Harder than wave 28 (2 tenants) and wave 31 (2-tenant season):
    FOUR tenants at one instant on four clocks, including a
    sanitizer-collision pair (``telegram:group.<n>`` vs
    ``telegram:group_<n>`` -- one naive filename stem) that must
    never merge, the same hero/voter ids in every tenant with a
    different purse in each, an outsider who is a citizen in one
    tenant voting in another, member/system-owner config attacks,
    a concurrent same-op check-in storm, op_id reuse across
    operations and across tenants, referendums that bend one
    tenant's tax only, a budget-2 tick batch that must not starve
    the deferred pair, duplicate/concurrent tick storms, and a
    restart that must remember every tenant, purse and claimed
    slot.  Held-out = seed + HELDOUT_OFFSET, as always."""
    rng = random.Random(seed ^ 0x35A)
    names = rng.sample(_CODENAMES, 5)
    collision_n = rng.randint(10000, 99999)
    fund = rng.randint(4000, 6000)
    return {
        "mission": "multi_tenant_living_world_adversarial",
        "seed": seed,
        "tenant_a": f"whatsapp:arena-{names[0]}-{rng.randint(100, 999)}",
        "tenant_b": f"telegram:arena-{names[1]}-{rng.randint(100, 999)}",
        # Sanitizer-collision pair: '.' vs '_' collapse to one stem
        # under naive sanitization; they are two different groups.
        "tenant_c": f"telegram:group.{collision_n}",
        "tenant_d": f"telegram:group_{collision_n}",
        "preset_a": "empire_wat", "timezone_a": "Africa/Lagos",
        "day_window_a": ["06:00", "23:00"],
        "night_window_a": ["23:00", "06:00"], "region_a": "Lagos",
        "preset_b": "tokyo", "timezone_b": "Asia/Tokyo",
        "day_window_b": ["07:00", "21:00"],
        "night_window_b": ["21:00", "05:00"], "region_b": "Shinjuku",
        "preset_c": "london", "timezone_c": "Europe/London",
        "day_window_c": ["07:00", "19:00"],
        "night_window_c": ["19:00", "03:00"], "region_c": "North",
        "preset_d": "new_york", "timezone_d": "America/New_York",
        "day_window_d": ["06:00", "22:00"],
        "night_window_d": ["22:00", "06:00"], "region_d": "Manhattan",
        "hero": f"hero-{names[2]}",
        "voter2": f"voter-{names[3]}",
        "voter3": f"citizen-{names[4]}",
        "outsider": f"outsider-{rng.choice(_CODENAMES)}",
        "stranger": f"stranger-{rng.choice(_CODENAMES)}",
        # 2026-01-05 12:00 UTC + seeded whole days (January: every
        # preset zone is on standard time, phases are stable).
        "t0": 1_767_614_400.0 + rng.randint(0, 6) * 86400,
        "fund_a": fund, "fund_b": fund + rng.randint(101, 399),
        "fund_c": fund + rng.randint(401, 699),
        "fund_d": fund + rng.randint(701, 999),
        "tax_rate_new": rng.choice([9, 12, 15, 18]),
        "tax_rate_failed": rng.choice([20, 25]),
        "living_days": rng.randint(5, 7),
        "storm_threads": 8,
    }


def home_away_failure_variant(seed: int) -> dict[str, Any]:
    """Wave 35: home/away automation under cascading failure.

    Harder than wave 28's single-hub safety/energy slice: a dead
    backend at discovery, a jammed local route with a cloud route
    behind the owner gate, adversarial geofence fixes (uncertain
    accuracy circle, stale fix, future/clock-skew fix, teleport
    jump held for confirmation, dwell, approach ring), an away
    plan that partially fails and must verify per step while
    protecting the fridge, smoke-hazard egress, an offline queue
    whose stale unlock expires and whose lamp command dead-letters
    after the owner revokes the gate mid-queue, a same-version
    state-sync conflict, expiring/revoked multi-admin share codes,
    and a deferrable load the optimizer must move out of peak
    while demand response sheds the heater, never the fridge."""
    rng = random.Random(seed ^ 0x35B)
    rooms = rng.sample(["Kitchen", "Hall", "Bedroom", "Lounge",
                        "Utility", "Garage", "Entry"], 5)
    city, lat, lon = rng.choice([
        ("Lagos", 6.5244, 3.3792), ("London", 51.5074, -0.1278),
        ("New York", 40.7128, -74.0060),
        ("Nairobi", -1.2921, 36.8219)])
    return {
        "mission": "home_away_automation_failure",
        "seed": seed,
        "owner": f"owner-{rng.choice(_CODENAMES)}",
        "member": f"member-{rng.choice(_CODENAMES)}",
        "guest": f"guest-{rng.choice(_CODENAMES)}",
        "lamp_name": f"{rooms[0]} Lamp", "lamp_room": rooms[0],
        "lock_name": f"{rooms[1]} Lock", "lock_room": rooms[1],
        "garage_name": f"{rooms[4]} Garage", "garage_room": rooms[4],
        "thermo_name": f"{rooms[1]} Thermostat",
        "fridge_name": f"{rooms[0]} Fridge",
        "heater_name": f"{rooms[2]} Heater",
        "heater_room": rooms[2],
        "serial": f"SN{rng.randint(100000, 999999)}",
        "t0": 1_767_614_400.0 + rng.randint(0, 3600),
        "city": city, "lat": lat, "lon": lon,
        "radius_m": rng.choice([150, 200, 250]),
        "heater_w": rng.choice([1200, 1500, 1800, 2000]),
        "fridge_w": rng.choice([100, 150, 200]),
        "lamp_w": rng.choice([6, 8, 9]),
        "peak_rate": rng.choice([0.32, 0.40, 0.45]),
        "offpeak_rate": rng.choice([0.08, 0.10, 0.12]),
        "washer_w": rng.choice([1500, 2000, 2500]),
        "share_ttl_s": rng.choice([300, 600, 900]),
        "shed_target_w": rng.choice([800, 1000]),
    }


# ------------------------------------------------- wave 55: anticipation /
# self-evolution / host takeover.  Harder combinations over the real
# departments, fake legs only; acceptance arithmetic in verifiers.py.

def anticipation_tail_variant(seed: int) -> dict[str, Any]:
    """Wave 55: anticipation under composition + unlikely tail.

    A generated curriculum over every mechanism/tier with a
    train/eval split that must stay disjoint, discriminative
    teaching of only the mechanisms held-out eval missed, a
    composed private/irreversible/multi-tenant action whose
    catastrophic future must hold until its guard is prepared,
    and labelled idle simulation that refuses busywork."""
    rng = random.Random(seed ^ 0x55A)
    names = rng.sample(_CODENAMES, 5)
    return {
        "mission": "anticipation_composed_tail_curriculum",
        "seed": seed,
        "curriculum_seed": seed ^ rng.randint(1, 9999),
        "curriculum_count": 108,
        "premortem_budget": rng.choice([320, 360, 400]),
        "object": rng.choice(["member archive", "tenant ledger",
                              "private digest", "community records"]),
        "surfaces": [f"{names[0]}-group", f"{names[1]}-channel",
                     f"{names[2]}-dm"],
        "tenants": [f"tenant-{names[3]}", f"tenant-{names[4]}",
                    f"tenant-{rng.choice(_CODENAMES)}"],
        "idle_category": rng.choice(["speculative", "evals"]),
        "idle_budget": rng.choice([200, 240]),
        "idle_slice": 50,
    }


def self_evolution_gate_variant(seed: int) -> dict[str, Any]:
    """Wave 55: self-evolution that must earn its own changes.

    Train-only evidence, a metric regression, an unprobed
    invariant and an irreversible patch must all hold; a wide
    change canaries over seeded tenants and aborts/rolls back
    exactly; a failing post-apply probe and an explicit rollback
    restore byte-identical state; owner override is recorded as
    override, never as pass; velocity is fed real ladder-shaped
    entries (static named, evolving measured) and a curriculum
    cycle proposes its own discriminative teaching change."""
    rng = random.Random(seed ^ 0x55B)
    word = rng.choice(_CODENAMES)
    return {
        "mission": "self_evolution_gate_canary_velocity",
        "seed": seed,
        "cycle_seed": seed ^ rng.randint(1, 9999),
        "cycle_count": 54,
        "tenants_affected": rng.choice([80, 100, 120]),
        "canary_stages": [0.01, 0.05, 0.25, 1.0],
        "abort_fraction": 0.25,
        "flag_key": f"route.{word}",
        "flag_old": f"old-{word}",
        "flag_new": f"new-{word}-{rng.randint(10, 99)}",
        "new_key": f"guard.{word}",
        "heldout_delta": rng.choice([0.03, 0.05, 0.08]),
        "train_delta": rng.choice([0.4, 0.5, 0.6]),
        "metric_baseline": rng.choice([0.08, 0.10, 0.12]),
        "metric_candidate": rng.choice([0.18, 0.20, 0.24]),
        "metric_tolerance": 0.01,
        "static_score": rng.choice([0.45, 0.5, 0.55]),
        "evolving_start": rng.choice([0.45, 0.5]),
        "evolving_step": rng.choice([0.04, 0.05]),
    }


def host_takeover_variant(seed: int) -> dict[str, Any]:
    """Wave 55: host takeover, zero-config, under failure.

    Five fake hosts (Windows workstation, Mac laptop, Linux
    desktop, Kali workstation, headless server) in seeded order:
    no permission and no self-grant before the owner's one
    command, per-flavor provisioning with zero user configuration
    steps, natural-language compound work, headed vs headless
    browser on the same profile, ambiguous/unknown targets that
    must clarify instead of guessing, discovery refresh minting
    commands for new apps/packages, a scope-limited grant that
    degrades by name, and owner stop draining the queue before
    take-control resumes.  Fake legs only; live proof owed."""
    rng = random.Random(seed ^ 0x55C)
    hosts = ["windows", "macos", "linux", "kali", "server"]
    rng.shuffle(hosts)
    word = rng.choice(_CODENAMES)
    return {
        "mission": "host_takeover_zero_config_failure",
        "seed": seed,
        "owner": f"owner-{word}",
        "hosts": hosts,
        "note_text": f"hello {word} {rng.randint(100, 999)} from Devon",
        "domain": rng.choice(["example.com", "example.org",
                              "example.net"]),
        "report_a": f"{word} alpha {rng.randint(10, 99)}",
        "report_b": f"{word} beta {rng.randint(10, 99)}",
        "queue_count": rng.choice([1, 2, 3]),
    }


VARIANT_BUILDERS = {
    "research_build_test": research_variant,
    "multi_group_ops": multigroup_variant,
    "self_improve_module": self_improve_variant,
    "long_horizon_recovery": recovery_variant,
    "novel_fault_anticipation_heal": novel_fault_variant,
    "multi_tenant_stranger_onboarding": tenant_onboarding_variant,
    "research_build_ship_rollback": ship_rollback_variant,
    "multi_route_parity_exactly_once": route_parity_variant,
    "polyglot_workkind_owner_latency": workkind_variant,
    "tech_radar_stale_adoption_rollback": tech_adoption_variant,
    "stranger_roster_moderation_parity": stranger_roster_variant,
    "deployment_crash_rollback_velocity": deploy_crash_variant,
    "suite_failure_causal_heal_generalization": suite_heal_variant,
    "multi_surface_command_parity": surface_parity_variant,
    "adversarial_group_economy_moderation": economy_moderation_variant,
    "arena_living_world_governance": arena_living_world_variant,
    "home_automation_safety_energy": home_automation_variant,
    "arena_full_season_living_world": arena_full_season_variant,
    "design_fun_themed_generative": design_fun_variant,
    "multi_tenant_living_world_adversarial":
        multi_tenant_living_adversarial_variant,
    "home_away_automation_failure": home_away_failure_variant,
    "anticipation_composed_tail_curriculum":
        anticipation_tail_variant,
    "self_evolution_gate_canary_velocity":
        self_evolution_gate_variant,
    "host_takeover_zero_config_failure": host_takeover_variant,
}

MISSIONS = tuple(VARIANT_BUILDERS)

#: Wave-19 harder missions (combinations, not single classes).
HARDER_MISSIONS = ("novel_fault_anticipation_heal",
                   "multi_tenant_stranger_onboarding",
                   "research_build_ship_rollback")

#: Wave-20 missions (route parity, work-kind/polyglot, tech adoption).
WAVE20_MISSIONS = ("multi_route_parity_exactly_once",
                   "polyglot_workkind_owner_latency",
                   "tech_radar_stale_adoption_rollback")

#: Wave-21 missions (roster/moderation, deploy-crash/velocity,
#: suite causal heal).
WAVE21_MISSIONS = ("stranger_roster_moderation_parity",
                   "deployment_crash_rollback_velocity",
                   "suite_failure_causal_heal_generalization")

#: Wave-23 missions (multi-surface command parity end-to-end).
WAVE23_MISSIONS = ("multi_surface_command_parity",)

#: Wave-24 missions (adversarial group economy + moderation).
WAVE24_MISSIONS = ("adversarial_group_economy_moderation",)

#: Wave-28 missions (arena living world + governance; home
#: automation safety/presence/scene/away-queue/energy).
WAVE28_MISSIONS = ("arena_living_world_governance",
                   "home_automation_safety_energy")

#: Wave-31 missions (full living-world season: quests, land,
#: combat, justice, markets, governance, events, season close).
WAVE31_MISSIONS = ("arena_full_season_living_world",)

#: Wave-34 missions (design/fun: rotating themed generative
#: identities + rich cards + engineered delight vs the
#: Empire/LifeSim/RichCards aesthetics benchmark).
WAVE34_MISSIONS = ("design_fun_themed_generative",)

#: Wave-35 missions (harder adversarial combinations: four-tenant
#: living world with a sanitizer-collision pair, cross-tenant
#: citizen/config attacks, concurrent exactly-once money/tick and
#: restart durability; home/away cascading failure: dead backend,
#: jammed route behind the owner gate, adversarial geofence fixes,
#: away-plan partial verify, hazard egress, offline queue vs gate
#: revocation, sync conflict, share expiry, optimizer/demand).
WAVE35_MISSIONS = ("multi_tenant_living_world_adversarial",
                   "home_away_automation_failure")

#: Wave-55 missions (harder anticipation/self-evolution/host
#: takeover combinations over the real departments, fake legs,
#: honest local_slice_only until live proof with Stephanie).
WAVE55_MISSIONS = ("anticipation_composed_tail_curriculum",
                   "self_evolution_gate_canary_velocity",
                   "host_takeover_zero_config_failure")
