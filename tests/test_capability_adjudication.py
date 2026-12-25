"""Capability adjudication pins (2026-12-25).

The registry census measured 25 unregistered capability extensions.
Each was adjudicated against its call sites:

* legitimate domain capabilities register in Capability.ALL, so the
  owner/orchestrator enumerated grant (M-9) actually covers the
  tools Devon already runs — before this, e.g. service_call's
  finance check denied the owner preset while a wildcard allowed it;
* alias/wrong strings (network, shell, media, memory, memory.read,
  memory.write, code.bisect) migrate to core names at their call
  sites and must never re-enter the vocabulary;
* community.fun, hidden from the census because community specs are
  adopted wholesale, registers with its sibling community.miniapp,
  and validate_capabilities() derives unregistered extensions from
  the specs so adoption can never hide one again.

No non-owner role preset is widened by the registration: a domain
capability reaches a role only when that preset is re-audited.
"""

from __future__ import annotations

import unittest

from nomorals.community.policy import COMMUNITY_CAPABILITIES
from nomorals.core.policy import ROLE_PRESETS, Capability, CapabilitySet
from nomorals.tools.registry import ToolRegistry, ToolSpec

LEGITIMATE = {
    "agent.plan", "agent.subagents", "anime.lookup", "builders.proxy",
    "characters.manage", "community.miniapp", "community.fun",
    "finance", "location.manage", "publicface.manage",
    "pulses.manage", "shopping.deals", "shows.manage", "social.play",
    "stream.read", "training.export", "travel.manage",
    "travel.whitelabel", "verify.run",
}

ALIASES = {
    "code.bisect", "media", "memory", "memory.read", "memory.write",
    "network", "shell",
}


class CapabilityAdjudicationTests(unittest.TestCase):
    def test_legitimate_extensions_are_registered(self) -> None:
        self.assertLessEqual(LEGITIMATE, set(Capability.ALL))
        # No duplicate entries crept into the enumerated grant.
        self.assertEqual(len(Capability.ALL), len(set(Capability.ALL)))

    def test_aliases_are_not_vocabulary(self) -> None:
        self.assertTrue(ALIASES.isdisjoint(Capability.ALL))

    def test_owner_and_orchestrator_cover_domain_capabilities(self) -> None:
        for role in ("owner", "orchestrator"):
            grant = CapabilitySet.role(role)
            for cap in LEGITIMATE:
                self.assertTrue(grant.grants(cap), f"{role} lost {cap!r}")

    def test_no_non_owner_preset_widened(self) -> None:
        for role, preset in ROLE_PRESETS.items():
            if role in ("owner", "orchestrator"):
                continue
            self.assertTrue(
                LEGITIMATE.isdisjoint(preset),
                f"preset {role!r} silently gained a domain capability",
            )

    def test_community_allowlist_matches_registered_names(self) -> None:
        self.assertEqual(
            COMMUNITY_CAPABILITIES,
            frozenset({Capability.COMMUNITY_MINIAPP,
                       Capability.COMMUNITY_FUN}),
        )
        self.assertLessEqual(COMMUNITY_CAPABILITIES, set(Capability.ALL))

    def test_validate_derives_from_adopted_specs(self) -> None:
        reg = ToolRegistry(needs_brain_cache=False)
        # Adopted wholesale, exactly like the community registry:
        # register() never sees this spec, so discovery alone would
        # miss its capability.
        reg._tools["adopted"] = ToolSpec(
            name="adopted", fn=lambda: {}, capability="adopted.cap")
        reg._tools["narrowed"] = ToolSpec(
            name="narrowed", fn=lambda: {}, capability=Capability.FS_READ,
            action_capabilities={"write": "adopted.write"})
        report = reg.validate_capabilities()
        self.assertEqual(
            report["unregistered_extensions"],
            ["adopted.cap", "adopted.write"],
        )
        reg.register_capability_extension("adopted.cap")
        reg.register_capability_extension("adopted.write")
        self.assertEqual(
            reg.validate_capabilities()["unregistered_extensions"], [])


if __name__ == "__main__":
    unittest.main()
