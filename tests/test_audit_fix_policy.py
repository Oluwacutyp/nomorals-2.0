"""Audit-fix tests for the Policy / Secrets / Layering worker (H-20, H-24,
M-9, M-12, M-13, M-7).

Covers the code this worker changed in ``nomorals/core/policy.py``,
``nomorals/core/owner.py``, ``nomorals/core/process_isolation.py`` and
``nomorals/core/clock.py``. Run targeted only::

    /tmp/nm-venv/bin/python -m pytest tests/test_audit_fix_policy.py -q

The tool-census pin (H-11) lives here too because it needs the registry:
it asserts the pinned census (``tests/registry_census.py`` — the one
place the number lives) after ``register_builtins()`` with zero failed
modules — which requires the optional deps (numpy, Pillow). Measured
2026-12-12 at HEAD ``95452d6``: 910 names, 910 schemas, 0 failed
modules, 0 aliases, 0 deprecated (2026-12-10 at ``e6a9545`` it was
820; a bare venv without numpy/Pillow reads low because modules fail
to import — 789 names / 19 failed measured 2026-12-09. The pin is a
ratchet: when the census moves, update ``tests/registry_census.py``
deliberately and say what moved — never lower it to match a bare
venv.)
"""

from __future__ import annotations

import json
import pathlib
import sqlite3
import tempfile
import unittest

from nomorals.core import owner as owner_mod
from nomorals.core.clock import FakeClock, SystemClock
from nomorals.core.owner import (
    bake_seal,
    make_seal,
    make_seal_v1,
    seal_version,
    verify_and_migrate_passphrase,
)
from nomorals.core.policy import (
    PROGRESSION_GRANTABLE,
    ROLE_PRESETS,
    Capability,
    CapabilitySet,
    ExplicitOverride,
    Policy,
    PolicyAuditLog,
    TimedGrant,
    ensure_policy_audit_schema,
    mask_error_body,
    match_explicit_phrase,
    redact_text,
    redact_url,
)
from nomorals.core.process_isolation import (
    MAX_PIPE_BYTES,
    fork_supported,
    run_isolated,
)
from nomorals.storage.db import Database
from nomorals.tools.registry import ToolRegistry
from tests.registry_census import TOOL_CENSUS


def _tmp_db(testcase: unittest.TestCase) -> Database:
    tmp = tempfile.mkdtemp(prefix="nm-audit-policy-")
    testcase.addCleanup(lambda: None)
    return Database(pathlib.Path(tmp) / "audit.db")


def _granting_policy(**kwargs) -> Policy:
    """A Policy that grants social.post / social.play and allows them."""
    p = Policy(**kwargs)
    p.allow("social.post").allow("social.play")
    p.grant("social.post", "social.play")
    return p


class TestPolicyAuditPersistence(unittest.TestCase):
    def test_db_table_is_append_only_and_hash_chained(self):
        db = _tmp_db(self)
        ensure_policy_audit_schema(db)
        p = _granting_policy(audit_db=db, audit_mode="db")
        d = p.check("social.post", actor="owner")
        self.assertTrue(d.allowed)
        rows = db.query("SELECT audit_id, kind, capability, actor, prev_hash, hash "
                        "FROM policy_audit")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["audit_id"], d.audit_id)
        self.assertEqual(rows[0]["kind"], "allow")
        self.assertEqual(rows[0]["capability"], "social.post")
        self.assertEqual(p.verify_audit_chain(), [])

    def test_db_chain_detects_tampering(self):
        db = _tmp_db(self)
        p = _granting_policy(audit_db=db, audit_mode="db")
        p.check("social.post", actor="owner")
        p.check("social.post", actor="owner")
        db.execute("UPDATE policy_audit SET reason='tampered' WHERE id=1")
        problems = p.verify_audit_chain()
        self.assertTrue(problems, "tampered reason must break the hash chain")

    def test_log_file_is_hash_chained(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "audit.jsonl"
            p = _granting_policy(audit_mode="log", audit_log_path=path)
            p.check("social.post", actor="owner")
            self.assertTrue(path.exists())
            self.assertEqual(p.verify_audit_chain(), [])
            log = PolicyAuditLog(path)
            self.assertEqual(log.verify_chain(), [])
            # Tamper: rewrite the first line's reason.
            lines = path.read_text().splitlines()
            rec = json.loads(lines[0])
            rec["reason"] = "tampered"
            lines[0] = json.dumps(rec)
            path.write_text("\n".join(lines) + "\n")
            self.assertTrue(PolicyAuditLog(path).verify_chain())

    def test_both_mode_writes_db_and_log(self):
        db = _tmp_db(self)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "audit.jsonl"
            p = _granting_policy(audit_db=db, audit_mode="both",
                                 audit_log_path=path)
            p.check("social.post", actor="owner")
            self.assertEqual(len(db.query("SELECT 1 FROM policy_audit")), 1)
            self.assertTrue(path.exists())
            self.assertEqual(p.verify_audit_chain(), [])

    def test_memory_mode_writes_nothing_durable(self):
        db = _tmp_db(self)
        p = _granting_policy(audit_db=db, audit_mode="memory")
        p.check("social.post", actor="owner")
        tables = [r["name"] for r in db.query(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        self.assertNotIn("policy_audit", tables)

    def test_verify_decision_after_ring_eviction_uses_db(self):
        db = _tmp_db(self)
        # Slice 43: _audit_limit is a read-only property now
        # (explicit constructor knob audit_limit=, or the
        # NM_CORE_POLICY_AUDIT_LIMIT env) — the old direct
        # assignment p._audit_limit = 2 raises AttributeError.
        # The tiny ring still forces eviction of early entries.
        p = _granting_policy(audit_db=db, audit_mode="db",
                             audit_limit=2)
        decisions = [p.check("social.post", actor="owner") for _ in range(5)]
        self.assertTrue(p.verify_decision(decisions[0]),
                        "evicted decision must still verify from the DB table")
        self.assertTrue(p.verify_decision(decisions[-1]))

    def test_audit_record_redacts_secrets(self):
        db = _tmp_db(self)
        p = _granting_policy(audit_db=db, audit_mode="db")
        p.check("social.post", actor="owner",
                context={"url": "https://user:s3cret@example.com/x?api_key=abc123",
                         "note": "Authorization: Bearer tok-xyz"})
        row = db.query("SELECT reason, context_json FROM policy_audit")[0]
        blob = row["context_json"] + row["reason"]
        self.assertNotIn("s3cret", blob)
        self.assertNotIn("abc123", blob)
        self.assertNotIn("tok-xyz", blob)


class TestConditionalRulesDropped(unittest.TestCase):
    ROWS = [
        {"capability": "social.post", "effect": "allow", "note": "",
         "priority": 10, "conditional": 0},
        {"capability": "fs.write", "effect": "allow", "note": "workspace",
         "priority": 200, "conditional": 1},
    ]

    def test_deny_mode_refuses_to_start_weakened(self):
        p = Policy(dropped_conditional_mode="deny")
        with self.assertRaises(RuntimeError):
            p.rules_from_dict(self.ROWS)
        self.assertEqual(p.conditional_dropped_count, 1)

    def test_warn_mode_logs_and_continues(self):
        p = Policy(dropped_conditional_mode="warn")
        self.assertEqual(p.rules_from_dict(self.ROWS), 1)
        self.assertEqual(p.conditional_dropped_count, 1)
        self.assertEqual(len(p.list_rules()), 1)  # only the unconditional rule


class TestExplicitOverride(unittest.TestCase):
    def _confirm_policy(self, **kwargs) -> Policy:
        p = Policy(**kwargs)
        p.confirm("social.post")
        p.grant("social.post")
        return p

    def test_mint_requires_real_operator_phrase(self):
        p = Policy()
        with self.assertRaises(ValueError):
            p.mint_explicit_override("maybe post this later?")
        ovr = p.mint_explicit_override("Yes, do it", capability="social.post")
        self.assertIsInstance(ovr, ExplicitOverride)
        self.assertEqual(ovr.matched_phrase, "do it")

    def test_structured_override_bypasses_confirm_once(self):
        p = self._confirm_policy()
        ovr = p.mint_explicit_override(
            "Yes, do it", capability="social.post", args_digest="abc")
        d = p.check("social.post", actor="owner",
                    context={"args_digest": "abc"},
                    explicit_override=ovr)
        self.assertTrue(d.allowed, d.reason)
        # Single-use: the same override cannot be spent twice.
        d2 = p.check("social.post", actor="owner",
                     context={"args_digest": "abc"},
                     explicit_override=ovr)
        self.assertFalse(d2.allowed)
        self.assertIn("already used", d2.reason)

    def test_structured_override_expiry_uses_injected_clock(self):
        clock = FakeClock()
        p = self._confirm_policy(clock=clock, confirmation_ttl=60)
        ovr = p.mint_explicit_override(
            "Yes, do it", capability="social.post", args_digest="abc")
        clock.advance(61)
        d = p.check("social.post", actor="owner",
                    context={"args_digest": "abc"},
                    explicit_override=ovr)
        self.assertFalse(d.allowed)
        self.assertIn("expired", d.reason)

    def test_structured_override_capability_and_digest_binding(self):
        p = self._confirm_policy()
        ovr = p.mint_explicit_override(
            "Yes, do it", capability="social.post", args_digest="abc")
        d = p.check("social.post", actor="owner",
                    context={"args_digest": "different"},
                    explicit_override=ovr)
        self.assertFalse(d.allowed)
        self.assertIn("args_digest", d.reason)
        ovr2 = p.mint_explicit_override(
            "Yes, do it", capability="social.play", args_digest="abc")
        d2 = p.check("social.post", actor="owner",
                     context={"args_digest": "abc"},
                     explicit_override=ovr2)
        self.assertFalse(d2.allowed)
        self.assertIn("minted for", d2.reason)

    def test_confirmable_action_needs_digest_bound_override(self):
        p = self._confirm_policy()
        ovr = p.mint_explicit_override("Yes, do it", capability="social.post")
        d = p.check("social.post", actor="owner",
                    context={"args_digest": "abc"},
                    explicit_override=ovr)
        self.assertFalse(d.allowed)
        self.assertIn("args_digest", d.reason)

    def test_bare_true_refused_in_structured_mode(self):
        p = self._confirm_policy()
        d = p.check("social.post", actor="owner", explicit_override=True)
        self.assertFalse(d.allowed)
        self.assertIn("requires a structured", d.reason)

    def test_bare_true_refused_in_message_mode_without_message(self):
        p = self._confirm_policy(override_mode="message")
        d = p.check("social.post", actor="owner", explicit_override=True)
        self.assertFalse(d.allowed)

    def test_message_mode_accepts_exact_operator_message_non_confirmable(self):
        p = Policy(override_mode="message")
        p.allow("social.play")
        p.grant("social.play")
        d = p.check("social.play", actor="owner", explicit_override=True,
                    explicit_override_message="Yes, do it")
        self.assertTrue(d.allowed, d.reason)

    def test_message_mode_cannot_bypass_confirmable(self):
        p = self._confirm_policy(override_mode="message")
        d = p.check("social.post", actor="owner", explicit_override=True,
                    explicit_override_message="Yes, do it",
                    context={"args_digest": "abc"})
        self.assertFalse(d.allowed)
        self.assertIn("structured", d.reason)

    def test_match_explicit_phrase_is_heuristic_only(self):
        self.assertEqual(match_explicit_phrase("Yes, do it"), "do it")
        self.assertIsNone(match_explicit_phrase("Should I do it?"))
        self.assertIsNone(match_explicit_phrase("don't do it"))


class TestProgressionWhitelist(unittest.TestCase):
    def test_progression_grants_only_whitelisted_game_caps(self):
        p = Policy(progression=lambda: {"social.play", "fs.write",
                                        "exec.shell", "db.admin",
                                        "social.bulk"})
        p.allow("social.play").allow("fs.write").allow("exec.shell")
        self.assertTrue(p.check("social.play", actor="player").allowed)
        self.assertFalse(p.check("fs.write", actor="player").allowed)
        self.assertFalse(p.check("exec.shell", actor="player").allowed)
        self.assertFalse(p.check("db.admin", actor="player").allowed)
        self.assertFalse(p.check("social.bulk", actor="player").allowed)
        self.assertEqual(PROGRESSION_GRANTABLE,
                         frozenset({"social.play", "media.gen",
                                    "mem.read", "model.call",
                                    "research.advanced"}))


class TestRolePresetsEnumerated(unittest.TestCase):
    def test_owner_and_orchestrator_have_no_wildcard(self):
        for role in ("owner", "orchestrator"):
            preset = ROLE_PRESETS[role]
            self.assertNotIn("*", preset)
            self.assertEqual(set(preset), set(Capability.ALL))
        # grant_for_role still grants a real capability.
        p = Policy()
        grant = p.grant_for_role("owner")
        self.assertTrue(grant.grants("fs.write"))


class TestOwnerSeals(unittest.TestCase):
    def test_make_seal_v1_refused_by_default(self):
        with self.assertRaises(ValueError):
            make_seal_v1("correct horse battery staple")

    def test_make_seal_v1_allow_legacy_only_for_migration_tooling(self):
        seal = make_seal_v1("correct horse battery staple", allow_legacy=True)
        self.assertTrue(seal.startswith("v1$"))
        self.assertEqual(seal_version(seal), "v1")

    def test_bake_seal_refuses_v1_by_default(self):
        seal = make_seal_v1("correct horse battery staple", allow_legacy=True)
        with self.assertRaises(ValueError):
            bake_seal(seal)

    def test_make_seal_is_v2_pbkdf2_600k(self):
        seal = make_seal("correct horse battery staple")
        self.assertTrue(seal.startswith("v2$"))
        self.assertEqual(seal_version(seal), "v2")
        parts = seal.split("$")
        self.assertEqual(int(parts[2]), 600_000)

    def test_verify_and_migrate_v1_to_v2(self):
        secret = "correct horse battery staple"
        v1 = make_seal_v1(secret, allow_legacy=True)
        old = owner_mod.PASSPHRASE_SEAL
        owner_mod.PASSPHRASE_SEAL = v1
        try:
            ok, new_seal = verify_and_migrate_passphrase(secret)
            self.assertTrue(ok)
            self.assertIsNotNone(new_seal)
            self.assertTrue(new_seal.startswith("v2$"))
            # Wrong secret: no migration.
            ok2, new2 = verify_and_migrate_passphrase("wrong passphrase here")
            self.assertFalse(ok2)
            self.assertIsNone(new2)
        finally:
            owner_mod.PASSPHRASE_SEAL = old

    def test_verify_and_migrate_v2_returns_no_new_seal(self):
        secret = "correct horse battery staple"
        v2 = make_seal(secret)
        old = owner_mod.PASSPHRASE_SEAL
        owner_mod.PASSPHRASE_SEAL = v2
        try:
            ok, new_seal = verify_and_migrate_passphrase(secret)
            self.assertTrue(ok)
            self.assertIsNone(new_seal)
        finally:
            owner_mod.PASSPHRASE_SEAL = old


class TestRedaction(unittest.TestCase):
    def test_redact_url_strips_credentials_and_key_params(self):
        url = ("https://user:s3cret@example.com/path"
               "?api_key=abc123&ok=1&token=zzz")
        out = redact_url(url)
        self.assertNotIn("s3cret", out)
        self.assertNotIn("abc123", out)
        self.assertNotIn("zzz", out)
        self.assertIn("example.com", out)
        self.assertIn("ok=1", out)

    def test_redact_text_masks_bearer_and_key_values(self):
        text = "Authorization: Bearer tok-xyz\napi_key=abc123\nsafe word"
        out = redact_text(text)
        self.assertNotIn("tok-xyz", out)
        self.assertNotIn("abc123", out)
        self.assertIn("safe word", out)

    def test_mask_error_body_truncates_and_redacts(self):
        body = "x" * 600 + " api_key=abc123"
        out = mask_error_body(body, max_len=500)
        self.assertLessEqual(len(out), 560)
        self.assertNotIn("abc123", out)
        self.assertIn("truncated", out)


class TestProcessIsolationPipeCap(unittest.TestCase):
    def test_pipe_cap_reports_error_not_timeout(self):
        if not fork_supported():
            self.skipTest("os.fork unavailable on this platform")
        result = run_isolated(lambda: "x" * 100, max_pipe_bytes=10)
        self.assertEqual(result.status, "error")
        self.assertIn("cap", result.error)
        self.assertNotIn("timeout", result.error)

    def test_small_result_passes_through(self):
        if not fork_supported():
            self.skipTest("os.fork unavailable on this platform")
        result = run_isolated(lambda: 42, max_pipe_bytes=1024)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.value, 42)

    def test_max_pipe_bytes_default_is_unlimited(self):
        self.assertEqual(MAX_PIPE_BYTES, 0)


class TestInjectableClock(unittest.TestCase):
    def test_fake_clock_advances_timed_grant(self):
        clock = FakeClock()
        grant = TimedGrant("social.play", ttl_s=10, clock=clock)
        self.assertTrue(grant.grants("social.play"))
        clock.advance(11)
        self.assertFalse(grant.grants("social.play"))
        self.assertTrue(grant.expired)

    def test_system_clock_is_real_time(self):
        clock = SystemClock()
        self.assertGreater(clock.now(), 1_000_000_000)
        self.assertGreater(clock.monotonic(), 0)

    def test_policy_uses_injected_clock_for_confirmation_ttl(self):
        clock = FakeClock()
        p = Policy(clock=clock, confirmation_ttl=60)
        p.confirm("social.post")
        p.grant("social.post")
        token = p.issue_confirmation("social.post")
        d = p.check("social.post", actor="owner", confirmation=token)
        self.assertTrue(d.allowed, d.reason)
        # A second token issued before the clock moves, spent after the
        # TTL lapses, must be refused.
        token2 = p.issue_confirmation("social.post")
        clock.advance(61)
        d2 = p.check("social.post", actor="owner", confirmation=token2)
        self.assertFalse(d2.allowed)


class TestToolCensusPin(unittest.TestCase):
    """H-11: pin the tool census at HEAD.

    Requires the optional deps (numpy, Pillow) — the 19 modules that
    need them fail to import in a bare venv, so this test fails there
    (789 names / 19 failed modules measured 2026-12-09 in /tmp/nm-venv).
    That is an environment limitation, not a reason to weaken the pin.
    """

    def test_census_matches_pin_with_no_failed_modules(self):
        reg = ToolRegistry()
        reg.register_builtins()
        names = reg.names()
        self.assertEqual(len(names), TOOL_CENSUS,
                         f"tool census moved from {TOOL_CENSUS}: "
                         f"{len(names)} names; regenerate the census "
                         "and update tests/registry_census.py")
        self.assertEqual(reg.failed_modules(), [],
                         f"failed modules: {reg.failed_modules()}")
        schemas = reg.schemas()
        self.assertEqual(len(schemas), TOOL_CENSUS)
        # Aliases and deprecated tools are counted separately from the
        # pinned names, so a rename cannot silently inflate the census.
        # Aliases are _tools entries whose metadata records alias_of.
        aliases = [s.name for s in reg._tools.values()
                   if s.metadata.get("alias_of")]
        deprecated = [s.name for s in reg._tools.values() if s.deprecated]
        self.assertIsInstance(aliases, list)
        self.assertIsInstance(deprecated, list)
        # The pin is on the total; these two lists are reported so a
        # future census change can say what moved.
        print(f"\ncensus aliases={len(aliases)} deprecated={len(deprecated)}")


if __name__ == "__main__":
    unittest.main()
