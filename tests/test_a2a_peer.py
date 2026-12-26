"""Tests for nomorals.agents.a2a_peer (Workshop 4, slice 1)."""

import unittest

from nomorals.agents.a2a_peer import (
    Grant,
    PeerError,
    attenuate,
    build_self_card,
    inbound_task_gate,
    parse_peer_card,
    verify_chain,
)
from nomorals.agents.agent_directory import AgentDescriptor

NOW = 10_000.0


def devon(**kwargs):
    kwargs.setdefault("kind", "internal")
    kwargs.setdefault("capabilities", {"review_code", "write_code"})
    kwargs.setdefault("requires", {"gpu"})
    kwargs.setdefault("authority", "owner")
    kwargs.setdefault("presence", "ready")
    kwargs.setdefault("last_seen_s", NOW)
    kwargs.setdefault("source", "self")
    return AgentDescriptor(agent_id="devon", **kwargs)


def root(**kwargs):
    kwargs.setdefault("grant_id", "g0")
    kwargs.setdefault("issuer", "operator")
    kwargs.setdefault("holder", "peer_a")
    kwargs.setdefault("authority", "operate")
    kwargs.setdefault("capabilities", {"review_code", "write_code"})
    kwargs.setdefault("scope", {"repo:nomorals", "topic:ci"})
    kwargs.setdefault("budget", 100.0)
    kwargs.setdefault("expires_s", NOW + 3600)
    return Grant(**kwargs)


class AttenuationTests(unittest.TestCase):
    def test_narrower_hop_mints_and_chain_verifies(self):
        child = attenuate(
            root(), grant_id="g1", holder="devon", now_s=NOW,
            authority="workspace_write", capabilities={"review_code"},
            scope={"repo:nomorals"}, budget=25.0, expires_s=NOW + 600)
        self.assertEqual(child.issuer, "peer_a")
        self.assertEqual(child.depth, 1)
        verdict = verify_chain([root(), child], now_s=NOW)
        self.assertTrue(verdict.ok, verdict.reasons)
        self.assertEqual(verdict.effective.grant_id, "g1")

    def test_omitted_dimensions_inherit_equal(self):
        child = attenuate(root(), grant_id="g1", holder="devon", now_s=NOW)
        self.assertEqual(child.authority.value, "operate")
        self.assertEqual(child.budget, 100.0)
        self.assertTrue(verify_chain([root(), child], now_s=NOW).ok)

    def test_each_widening_dimension_refused_by_name(self):
        cases = [
            ({"authority": "owner"}, "authority_widened"),
            ({"capabilities": {"review_code", "spend"}}, "capabilities_widened:spend"),
            ({"scope": {"repo:nomorals", "repo:other"}}, "scope_widened:repo:other"),
            ({"budget": 101.0}, "budget_widened"),
            ({"expires_s": NOW + 7200}, "expiry_widened"),
        ]
        for kwargs, needle in cases:
            with self.assertRaises(PeerError) as caught:
                attenuate(root(), grant_id="g1", holder="devon",
                          now_s=NOW, **kwargs)
            self.assertEqual(caught.exception.code, "authority_widening")
            self.assertIn(needle, str(caught.exception))

    def test_all_widenings_named_together_not_first_only(self):
        with self.assertRaises(PeerError) as caught:
            attenuate(root(), grant_id="g1", holder="devon", now_s=NOW,
                      authority="owner", budget=999.0)
        self.assertIn("authority_widened", str(caught.exception))
        self.assertIn("budget_widened", str(caught.exception))

    def test_expired_parent_mints_nothing(self):
        with self.assertRaises(PeerError) as caught:
            attenuate(root(), grant_id="g1", holder="devon",
                      now_s=NOW + 3600)
        self.assertEqual(caught.exception.code, "grant_expired")

    def test_hand_assembled_widening_chain_fails_verification(self):
        forged = Grant(
            grant_id="g1", issuer="peer_a", holder="devon",
            authority="owner", capabilities={"review_code"},
            scope={"repo:nomorals"}, budget=10.0,
            expires_s=NOW + 60, parent_id="g0", depth=1)
        verdict = verify_chain([root(), forged], now_s=NOW)
        self.assertFalse(verdict.ok)
        self.assertTrue(any("authority_widened" in r for r in verdict.reasons))
        self.assertIsNone(verdict.effective)

    def test_broken_linkage_issuer_cycle_and_empty_named(self):
        self.assertEqual(verify_chain([], now_s=NOW).reasons, ("empty_chain",))
        wrong_parent = Grant(
            grant_id="g1", issuer="peer_a", holder="devon",
            authority="read_only", expires_s=NOW + 60,
            parent_id="nope", depth=1)
        verdict = verify_chain([root(), wrong_parent], now_s=NOW)
        self.assertTrue(any(r.startswith("broken_linkage") for r in verdict.reasons))
        cycle = attenuate(root(), grant_id="g1", holder="operator", now_s=NOW)
        verdict = verify_chain([root(), cycle], now_s=NOW)
        self.assertTrue(any(r.startswith("holder_cycle") for r in verdict.reasons))

    def test_garbage_refused_typed(self):
        for make in (
            lambda: root(budget=True),
            lambda: root(budget=float("nan")),
            lambda: root(capabilities="review_code"),
            lambda: root(issuer="peer_a"),  # self-grant
            lambda: root(depth=1),  # root shape mismatch
            lambda: attenuate("nope", grant_id="g1", holder="x", now_s=NOW),
            lambda: verify_chain("g0", now_s=NOW),
        ):
            with self.assertRaises(PeerError) as caught:
                make()
            self.assertEqual(caught.exception.code, "bad_input")


class SelfCardTests(unittest.TestCase):
    def card(self, **kwargs):
        kwargs.setdefault("name", "Devon")
        kwargs.setdefault("description", "Peer agent")
        kwargs.setdefault("version", "1.0.0")
        kwargs.setdefault("endpoint_url", "https://devon.example/a2a")
        return build_self_card(devon(), **kwargs)

    def test_card_shape_skills_are_capabilities_not_requires(self):
        card = self.card()
        self.assertEqual(
            card["supportedInterfaces"][0]["protocolBinding"], "JSONRPC")
        self.assertEqual(
            [s["id"] for s in card["skills"]], ["review_code", "write_code"])
        self.assertEqual(card["x-nomorals"]["requires"], ["gpu"])
        self.assertFalse(card["x-nomorals"]["identity_block_present"])

    def test_owner_authority_clamped_never_offered_to_peer(self):
        card = self.card()
        self.assertEqual(card["x-nomorals"]["authority_ceiling"], "operate")
        self.assertEqual(card["x-nomorals"]["authority_clamped_from"], "owner")

    def test_explicit_ceiling_rules(self):
        card = self.card(peer_authority_ceiling="read_only")
        self.assertEqual(card["x-nomorals"]["authority_ceiling"], "read_only")
        self.assertIsNone(card["x-nomorals"]["authority_clamped_from"])
        with self.assertRaises(PeerError):
            self.card(peer_authority_ceiling="owner")
        weak = devon(authority="read_only")
        with self.assertRaises(PeerError) as caught:
            build_self_card(
                weak, name="Devon", description="d", version="1",
                endpoint_url="https://devon.example/a2a",
                peer_authority_ceiling="operate")
        self.assertEqual(caught.exception.code, "authority_widening")

    def test_endpoint_and_identity_garbage_refused(self):
        for url in ("ftp://x.example", "https://user:pw@x.example",
                    "https://x.example/a2a#frag", "not a url"):
            with self.assertRaises(PeerError):
                self.card(endpoint_url=url)
        with self.assertRaises(PeerError):
            self.card(identity="signed-trust-me")
        card = self.card(identity={"algorithm": "ed25519"})
        self.assertEqual(card["identity"], {"algorithm": "ed25519"})
        self.assertTrue(card["x-nomorals"]["identity_block_present"])


class PeerCardTests(unittest.TestCase):
    def foreign(self, **overrides):
        card = {
            "name": "Peer A",
            "supportedInterfaces": [{
                "url": "https://peer.example/a2a",
                "protocolBinding": "JSONRPC",
                "protocolVersion": "1.0",
            }],
            "capabilities": {"streaming": True},
            "skills": [{"id": "review_code"}, {"id": "translate"}],
            "x-nomorals": {"authority_ceiling": "operate"},
        }
        card.update(overrides)
        return card

    def test_peer_card_becomes_directory_descriptor_read_only(self):
        result = parse_peer_card(
            self.foreign(), agent_id="peer_a", source="a2a_card",
            last_seen_s=NOW)
        self.assertEqual(result.descriptor.kind.value, "a2a_peer")
        self.assertEqual(
            result.descriptor.capabilities, {"review_code", "translate"})
        # Advertised authority is a claim, not a grant.
        self.assertEqual(result.descriptor.authority.value, "read_only")
        self.assertIn("advertised_authority_ignored:operate", result.notes)
        self.assertTrue(result.streaming)
        self.assertEqual(result.endpoint_url, "https://peer.example/a2a")

    def test_dropped_and_duplicate_skills_named(self):
        result = parse_peer_card(
            self.foreign(skills=[
                {"id": "review_code"}, {"id": "review_code"},
                {"name": "no id"}, "junk", {"id": "has space"}]),
            agent_id="peer_a", source="a2a_card")
        self.assertEqual(result.descriptor.capabilities, {"review_code"})
        self.assertIn("skills_dropped_no_id:3", result.notes)
        self.assertIn("skills_deduped:review_code", result.notes)

    def test_no_jsonrpc_interface_refused_naming_bindings(self):
        card = self.foreign(supportedInterfaces=[{
            "url": "https://peer.example/grpc",
            "protocolBinding": "GRPC", "protocolVersion": "1.0"}])
        with self.assertRaises(PeerError) as caught:
            parse_peer_card(card, agent_id="peer_a", source="a2a_card")
        self.assertEqual(caught.exception.code, "no_jsonrpc_interface")
        self.assertIn("GRPC", str(caught.exception))

    def test_legacy_card_parses_with_note(self):
        result = parse_peer_card(
            {"name": "Old", "url": "https://old.example/a2a",
             "protocolVersion": "0.3", "skills": []},
            agent_id="old", source="a2a_card")
        self.assertEqual(result.protocol_version, "0.3")
        self.assertIn("legacy_card_shape:top_level_url", result.notes)
        self.assertIn("no_skills_declared", result.notes)

    def test_self_card_round_trips_through_peer_parser(self):
        card = build_self_card(
            devon(), name="Devon", description="d", version="1",
            endpoint_url="https://devon.example/a2a")
        result = parse_peer_card(card, agent_id="devon_peer", source="card")
        self.assertEqual(
            result.descriptor.capabilities, {"review_code", "write_code"})


class InboundGateTests(unittest.TestCase):
    def chain_to_devon(self):
        return [root(), attenuate(
            root(), grant_id="g1", holder="devon", now_s=NOW,
            authority="workspace_write", capabilities={"review_code"},
            scope={"repo:nomorals"}, budget=25.0, expires_s=NOW + 600)]

    def test_task_inside_grant_accepted(self):
        verdict = inbound_task_gate(
            devon(), self.chain_to_devon(), capability="review_code",
            authority="read_only", scope={"repo:nomorals"}, cost=10.0,
            now_s=NOW)
        self.assertTrue(verdict.accepted, verdict.reasons)
        self.assertEqual(verdict.reasons, ())

    def test_every_excess_named(self):
        verdict = inbound_task_gate(
            devon(), self.chain_to_devon(), capability="write_code",
            authority="owner", scope={"repo:other"}, cost=999.0, now_s=NOW)
        self.assertFalse(verdict.accepted)
        joined = " ".join(verdict.reasons)
        for needle in ("capability_not_granted:write_code",
                       "authority_exceeds_grant",
                       "scope_exceeds_grant:repo:other",
                       "cost_exceeds_budget"):
            self.assertIn(needle, joined)

    def test_undeclared_capability_and_holder_mismatch_named(self):
        verdict = inbound_task_gate(
            devon(), self.chain_to_devon(), capability="spend",
            authority="read_only", now_s=NOW)
        self.assertIn("capability_not_declared:spend", verdict.reasons)
        other = [root()]  # holder peer_a, not devon
        verdict = inbound_task_gate(
            devon(), other, capability="review_code",
            authority="read_only", now_s=NOW)
        self.assertTrue(any(
            r.startswith("grant_holder_mismatch") for r in verdict.reasons))

    def test_invalid_chain_refused_before_task_checks(self):
        verdict = inbound_task_gate(
            devon(), [], capability="review_code",
            authority="read_only", now_s=NOW)
        self.assertEqual(verdict.reasons, ("chain_invalid:empty_chain",))


if __name__ == "__main__":
    unittest.main()
