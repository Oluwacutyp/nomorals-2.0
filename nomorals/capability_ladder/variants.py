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


VARIANT_BUILDERS = {
    "research_build_test": research_variant,
    "multi_group_ops": multigroup_variant,
    "self_improve_module": self_improve_variant,
    "long_horizon_recovery": recovery_variant,
}

MISSIONS = tuple(VARIANT_BUILDERS)
