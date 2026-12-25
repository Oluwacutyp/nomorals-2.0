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

Persisted grants/denies written before the migration still carry
the legacy alias strings. Reads canonicalize them (a stored
``network`` grant grants ``net.out``; a stored ``network`` deny
denies it) and writes store only canonical names, so standing
authority survives the rename in both directions.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from nomorals.community.policy import COMMUNITY_CAPABILITIES
from nomorals.core.grant_registry import GrantRegistry
from nomorals.core.policy import (
    LEGACY_CAPABILITY_ALIASES,
    ROLE_PRESETS,
    Capability,
    CapabilitySet,
    Policy,
    TimedGrant,
    canonical_capability,
)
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


EXPECTED_ALIASES = {
    "network": "net.out",
    "shell": "exec.shell",
    "code.bisect": "exec.shell",
    "media": "media.gen",
    "memory": "mem.write",
    "memory.write": "mem.write",
    "memory.read": "mem.read",
}


class _Db:
    """The execute/query DB seam Policy.save_rules/load_rules use,
    backed by real sqlite so the persisted rows are the proof."""

    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:")
        self._conn.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        self._conn.execute(sql, params)
        self._conn.commit()

    def query(self, sql, params=()):
        return [dict(r) for r in self._conn.execute(sql, params)]


class LegacyAliasPersistenceTests(unittest.TestCase):
    def test_alias_map_is_exactly_the_adjudicated_seven(self) -> None:
        self.assertEqual(LEGACY_CAPABILITY_ALIASES, EXPECTED_ALIASES)
        for legacy, canonical in EXPECTED_ALIASES.items():
            self.assertEqual(canonical_capability(legacy), canonical)
            self.assertIn(canonical, Capability.ALL)
        # Canonical names, patterns and extensions pass through.
        for name in ("net.out", "fs.*", "*", "adopted.cap"):
            self.assertEqual(canonical_capability(name), name)

    def test_legacy_persisted_grant_bites_on_canonical(self) -> None:
        db = _Db()
        Policy(audit_mode="memory").save_rules(db)  # create schema
        for legacy in ("network", "memory.write", "code.bisect"):
            db.execute(
                "INSERT INTO policy_grants (capability) VALUES (?)",
                (legacy,))
        policy = Policy(audit_mode="memory")
        policy.load_rules(db)
        self.assertEqual(
            policy.list_grants(), ["exec.shell", "mem.write", "net.out"])
        for canonical in ("net.out", "mem.write", "exec.shell"):
            decision = policy.check(canonical, actor="owner")
            self.assertTrue(decision.allowed, (canonical, decision.reason))
        # The legacy spelling itself resolves to the same capability.
        decision = policy.check("network", actor="owner")
        self.assertTrue(decision.allowed, decision.reason)
        self.assertEqual(decision.capability, "net.out")

    def test_legacy_persisted_deny_bites_on_canonical(self) -> None:
        db = _Db()
        Policy(audit_mode="memory").save_rules(db)  # create schema
        db.execute(
            "INSERT INTO policy_grants (capability) VALUES ('net.out')")
        db.execute(
            "INSERT INTO policy_rules"
            " (capability, effect, note, priority, conditional)"
            " VALUES ('network', 'deny', 'no network', 100, 0)")
        policy = Policy(audit_mode="memory")
        policy.load_rules(db)
        self.assertEqual(
            [r["capability"] for r in policy.list_rules()], ["net.out"])
        for spelling in ("net.out", "network"):
            decision = policy.check(spelling, actor="owner")
            self.assertFalse(decision.allowed, spelling)
            self.assertEqual(decision.reason, "no network")

    def test_writes_store_only_canonical_names(self) -> None:
        db = _Db()
        policy = Policy(audit_mode="memory")
        policy.grant("network", "memory", "media")
        policy.deny("shell", note="no shell")
        policy.allow("memory.read")
        policy.save_rules(db)
        grants = {r["capability"]
                  for r in db.query("SELECT capability FROM policy_grants")}
        rules = {r["capability"]
                 for r in db.query("SELECT capability FROM policy_rules")}
        self.assertEqual(grants, {"net.out", "mem.write", "media.gen"})
        self.assertEqual(rules, {"exec.shell", "mem.read"})
        self.assertTrue((grants | rules).isdisjoint(EXPECTED_ALIASES))
        # In-memory grant objects are canonical by construction too.
        self.assertEqual(
            CapabilitySet.of("network").patterns, frozenset({"net.out"}))
        self.assertEqual(
            TimedGrant("memory.write", ttl_s=60).patterns,
            frozenset({"mem.write"}))

    def test_legacy_grant_registry_row_reads_canonical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grant-registry.json"
            path.write_text(json.dumps({
                "format": "core.grant_registry.v1",
                "grants": {"grt_legacy": {
                    "grant_id": "grt_legacy",
                    "patterns": ["network", "memory.read"],
                    "actor": "owner", "subject": "", "note": "",
                    "source": "test", "issued_at": time.time(),
                    "expires_at": time.time() + 3600, "ttl_s": 3600,
                    "state": "active", "revoked_at": None,
                    "revoked_by": "", "revoke_note": "",
                }},
                "events": [],
            }))
            registry = GrantRegistry(path)
            self.assertTrue(registry.grants("grt_legacy", "net.out"))
            self.assertTrue(registry.grants("grt_legacy", "mem.read"))
            self.assertEqual(
                registry.get("grt_legacy")["patterns"],
                ["mem.read", "net.out"])
            registry.save()
            stored = path.read_text()
            self.assertNotIn('"network"', stored)
            self.assertNotIn('"memory.read"', stored)



class LegacyWildcardPatternTests(unittest.TestCase):
    """Legacy wildcard patterns expand to canonical capabilities:
    a stored ``memory.*`` deny must still deny mem.read/mem.write
    (the exact-alias migration alone left it matching nothing),
    and legacy wildcard grants must still grant."""

    def test_pattern_expansion_table(self) -> None:
        from nomorals.core.policy import canonical_capability_patterns

        cases = {
            "memory.*": ("mem.read", "mem.write"),
            "memory*": ("mem.read", "mem.write"),
            "memory.read*": ("mem.read",),
            "memory.write*": ("mem.write",),
            "network.*": ("net.out",),
            "network*": ("net.out",),
            "shell*": ("exec.shell",),
            "shell.*": ("exec.shell",),
            "code.bisect*": ("exec.shell",),
            "code.bisect.*": ("exec.shell",),
            "media*": ("media.gen",),
            "media.*": ("media.gen",),
            "memory.read.*": ("mem.read",),
            "memory.write.*": ("mem.write",),
            # Only exactly <alias>.* gets the dotted-family
            # fallback; other dotted suffixes pass through.
            "network.foo*": ("network.foo*",),
            "shell.foo*": ("shell.foo*",),
            "media.foo*": ("media.foo*",),
            "code.bisect.foo*": ("code.bisect.foo*",),
            "memory.foo*": ("memory.foo*",),
            "memory.?": ("memory.?",),
            "network.?": ("network.?",),
            "shell.?": ("shell.?",),
            # Exact aliases keep their one canonical name.
            "memory": ("mem.write",),
            "network": ("net.out",),
            # Canonical / extension patterns pass through un-narrowed.
            "fs.*": ("fs.*",),
            "net*": ("net*",),
            "mem*": ("mem*",),
            "mem.*": ("mem.*",),
            "media.g*": ("media.g*",),
            "*": ("*",),
            "adopted.cap": ("adopted.cap",),
        }
        for pattern, expected in cases.items():
            self.assertEqual(
                canonical_capability_patterns(pattern), expected, pattern)

    def test_legacy_wildcard_grants_bite(self) -> None:
        grants = {
            "memory.*": ("mem.read", "mem.write"),
            "memory*": ("mem.read", "mem.write"),
            "network*": ("net.out",),
            "network.*": ("net.out",),
            "shell*": ("exec.shell",),
            "code.bisect*": ("exec.shell",),
            "media*": ("media.gen",),
            "memory.read*": ("mem.read",),
        }
        for pattern, caps in grants.items():
            grant = CapabilitySet.of(pattern)
            for cap in caps:
                self.assertTrue(grant.grants(cap), (pattern, cap))
            # Expansion is exact: no canonical sibling leaks in.
            self.assertEqual(set(grant.patterns), set(caps), pattern)
        self.assertFalse(CapabilitySet.of("memory.read*").grants("mem.write"))
        self.assertFalse(CapabilitySet.of("network*").grants("net.browser"))
        # Non-<alias>.* dotted patterns are not widened to the
        # alias's canonical capability.
        self.assertFalse(
            CapabilitySet.of("network.foo*").grants("net.out"))
        self.assertFalse(CapabilitySet.of("shell.foo*").grants("exec.shell"))
        self.assertFalse(CapabilitySet.of("memory.?").grants("mem.write"))
        self.assertFalse(CapabilitySet.of("memory.?").grants("mem.read"))
        # Canonical patterns are not narrowed by the legacy table.
        self.assertTrue(CapabilitySet.of("net*").grants("net.browser"))
        self.assertEqual(
            TimedGrant("memory.*", ttl_s=60).patterns,
            frozenset({"mem.read", "mem.write"}))

    def test_legacy_wildcard_deny_bites(self) -> None:
        policy = Policy(audit_mode="memory")
        policy.grant("mem.read", "mem.write", "net.out", "exec.shell")
        policy.deny("memory.*", note="no memory")
        policy.deny("network*", note="no network")
        policy.deny("shell*", note="no shell")
        for cap, note in (("mem.read", "no memory"),
                          ("mem.write", "no memory"),
                          ("net.out", "no network"),
                          ("exec.shell", "no shell")):
            decision = policy.check(cap, actor="owner")
            self.assertFalse(decision.allowed, cap)
            self.assertEqual(decision.reason, note, cap)
        # Persisted form is canonical rows, one per capability.
        self.assertEqual(
            sorted(r["capability"] for r in policy.list_rules()),
            ["exec.shell", "mem.read", "mem.write", "net.out"])

    def test_persisted_legacy_wildcard_deny_and_grant_bite(self) -> None:
        db = _Db()
        Policy(audit_mode="memory").save_rules(db)  # create schema
        db.execute(
            "INSERT INTO policy_grants (capability) VALUES ('memory.*')")
        db.execute(
            "INSERT INTO policy_grants (capability) VALUES ('network*')")
        db.execute(
            "INSERT INTO policy_rules"
            " (capability, effect, note, priority, conditional)"
            " VALUES ('memory.*', 'deny', 'no memory', 100, 0)")
        policy = Policy(audit_mode="memory")
        policy.load_rules(db)
        self.assertEqual(policy.list_grants(),
                         ["mem.read", "mem.write", "net.out"])
        for cap in ("mem.read", "mem.write"):
            decision = policy.check(cap, actor="owner")
            self.assertFalse(decision.allowed, cap)
            self.assertEqual(decision.reason, "no memory", cap)
        self.assertTrue(
            policy.check("net.out", actor="owner").allowed)
        # Re-saving stores only canonical names.
        policy.save_rules(db)
        stored = {r["capability"] for r in db.query(
            "SELECT capability FROM policy_grants")}
        stored |= {r["capability"] for r in db.query(
            "SELECT capability FROM policy_rules")}
        self.assertEqual(stored, {"mem.read", "mem.write", "net.out"})

    def test_expand_and_minus_keep_legacy_semantics(self) -> None:
        grant = CapabilitySet.of("memory.*", "net.out")
        self.assertEqual(grant.as_list(),
                         ["mem.read", "mem.write", "net.out"])
        self.assertEqual(
            grant.minus("memory.*").as_list(), ["net.out"])
        self.assertEqual(
            CapabilitySet.all().minus("memory.*").grants("mem.read"),
            False)
        self.assertTrue(
            CapabilitySet.all().minus("memory.*").grants("fs.read"))
        both = CapabilitySet.of("memory*").intersect(
            CapabilitySet.of("mem.read", "fs.read"))
        self.assertEqual(both.as_list(), ["mem.read"])

    def test_legacy_wildcard_grant_registry_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grant-registry.json"
            path.write_text(json.dumps({
                "format": "core.grant_registry.v1",
                "grants": {"grt_legacy_wild": {
                    "grant_id": "grt_legacy_wild",
                    "patterns": ["memory.*", "shell*"],
                    "actor": "owner", "subject": "", "note": "",
                    "source": "test", "issued_at": time.time(),
                    "expires_at": time.time() + 3600, "ttl_s": 3600,
                    "state": "active", "revoked_at": None,
                    "revoked_by": "", "revoke_note": "",
                }},
                "events": [],
            }))
            registry = GrantRegistry(path)
            self.assertTrue(registry.grants("grt_legacy_wild", "mem.read"))
            self.assertTrue(registry.grants("grt_legacy_wild", "mem.write"))
            self.assertTrue(registry.grants("grt_legacy_wild", "exec.shell"))
            self.assertEqual(
                registry.get("grt_legacy_wild")["patterns"],
                ["exec.shell", "mem.read", "mem.write"])
            registry.save()
            stored = path.read_text()
            self.assertNotIn('"memory.*"', stored)
            self.assertNotIn('"shell*"', stored)


if __name__ == "__main__":
    unittest.main()
