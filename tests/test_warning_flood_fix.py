"""Warning-flood triage (2026-12-10): startup log flood + "Devon has no brain".

Each test pins one fix from the triage of the user's 11:30-11:38 Windows
log (``scripts/run_chat_bot.py``):

1. A stored provider override (kv ``llm.provider``) replacing the mock
   with a keyless cloud provider left the router with only ocr — the
   empty-router rescue only checked ``allow_mock_fallback``, not
   ``mock_fallback_active``. Mock must register as the last resort.
2. The opportunity hunter logged one WARNING per failed query (67 per
   scan) because tools.call("web_search") ran with the deny-closed
   default grant. The inner search now carries the minimal NET_OUT
   grant, and a dead search short-circuits with ONE summary warning.
3. The registry warned once per destructive tool without lease_needs
   (~70 lines/boot). Now one summary line.
4. The no-provider mock warning printed twice per load_settings() call
   (log + stderr) and load_settings() ran twice per boot. Now once per
   process, stderr only.
5. The v11 repair warnings must not repeat on the second boot (the
   stored checksum is updated by the repair).
6. Scheduler-internal expiry ticks (``__*_tick__``) carried
   confirm=True, so every scheduled run failed under CR-11
   enforcement — a scheduled job never carries an interactive token.
7. Policy audit_mode='db' warned once per Policy instance because no
   production code ever attached a sink. build_context attaches the
   context's database.
"""

from __future__ import annotations

import io
import logging
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from nomorals.core.config import load_settings, reset_settings

_TEST_TMPDIR = os.environ.get("TMPDIR") or None


def _empty_provider_settings(tmp: str):
    return load_settings(env={}, overrides={"home": tmp}, use_env_file=False)


class MockOverrideTest(unittest.TestCase):
    """(1) Stored provider override must not leave Devon brain-less."""

    def setUp(self) -> None:
        reset_settings()
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-warnflood-")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_override_to_keyless_provider_still_boots_on_mock(self) -> None:
        from nomorals.agents.context import build_router, persist_provider_override
        from nomorals.core.events import EventBus
        from nomorals.storage.db import Database

        settings = _empty_provider_settings(self.tmp.name)
        self.assertTrue(settings.llm.mock_fallback_active)
        db = Database(Path(self.tmp.name) / "test.db")
        self.addCleanup(db.close)
        db.migrate()
        # The user had a stored /model switch to openrouter (no key):
        # build_router skips it, the chain is empty, the rescue must
        # add the mock instead of booting model-less.
        persist_provider_override(db, "openrouter", chain=["openrouter"])
        router = build_router(settings, EventBus(), db=db)
        self.assertIn("mock", router.providers())
        self.assertIn("mock", router.verify(timeout_seconds=5)["ok"])

    def test_plain_empty_provider_still_registers_mock(self) -> None:
        from nomorals.agents.context import build_router
        from nomorals.core.events import EventBus

        settings = _empty_provider_settings(self.tmp.name)
        router = build_router(settings, EventBus())
        self.assertIn("mock", router.providers())
        self.assertIn("mock", router.verify(timeout_seconds=5)["ok"])


class MockWarningOnceTest(unittest.TestCase):
    """(4) The no-provider warning is emitted once per process."""

    def test_two_loads_emit_one_warning(self) -> None:
        reset_settings()
        err = io.StringIO()
        with redirect_stderr(err):
            _empty_provider_settings(tempfile.mkdtemp(prefix="nm-warn-"))
            # Second load in the same process (get_settings() reload
            # path: learning/broker builders call it during
            # build_context after run_chat_bot loaded settings directly).
            _empty_provider_settings(tempfile.mkdtemp(prefix="nm-warn-"))
        self.assertEqual(err.getvalue().count("SCRIPTED MOCK"), 1)


class OpportunityScanTest(unittest.TestCase):
    """(2) Dead search: one summary warning, no 67-line flood."""

    def _hunter(self):
        from nomorals.agents.opportunities import OpportunityHunter

        return OpportunityHunter(settings=None)

    def test_capability_denied_search_warns_once_and_short_circuits(self) -> None:
        calls: list[str] = []

        def _denied(q: str, n: int = 6):
            calls.append(q)
            raise RuntimeError("search failed: actor 'system' lacks capability 'net.out'")

        hunter = self._hunter()
        hunter.search_fn = _denied
        with self.assertLogs("nomorals.agents.opportunities", level="WARNING") as cm:
            opps = hunter.scan(use_curated=True)
        # Search tried exactly once, then short-circuited; curated
        # results still returned; exactly one warning for the scan.
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(cm.output), 1)
        self.assertIn("web search unavailable", cm.output[0])
        self.assertIn("curated results only", cm.output[0])
        self.assertTrue(opps)

    def test_working_search_fn_is_used(self) -> None:
        def _ok(q: str, n: int = 6):
            return [{"url": "https://example.com/gig",
                     "title": "Test paid task", "snippet": "worldwide pay"}]

        hunter = self._hunter()
        hunter.search_fn = _ok
        records: list[logging.LogRecord] = []

        class _Capture(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger = logging.getLogger("nomorals.agents.opportunities")
        handler = _Capture(level=logging.WARNING)
        logger.addHandler(handler)
        try:
            opps = hunter.scan(use_curated=False)
        finally:
            logger.removeHandler(handler)
        self.assertEqual(records, [])
        self.assertTrue(opps)

    def test_money_scan_search_carries_net_out_grant(self) -> None:
        from nomorals.agents.opportunities import handle_money_command

        seen: dict[str, object] = {}

        class _Outcome:
            ok = True
            error = None

            def unwrap(self):
                return {"results": []}

        class _Tools:
            def call(self, name, **kwargs):
                seen["name"] = name
                seen["capabilities"] = kwargs.get("capabilities")
                return _Outcome()

        class _Ctx:
            tools = _Tools()
            settings = None

        # handle_money_command builds settings from the context when
        # present; give it a context carrying our stub tools.
        ctx = _Ctx()
        ctx.settings = _empty_provider_settings(
            tempfile.mkdtemp(prefix="nm-warn-"))
        handle_money_command("scan", ctx)
        self.assertEqual(seen.get("name"), "web_search")
        caps = seen.get("capabilities")
        self.assertIsNotNone(caps)
        self.assertTrue(caps.grants("net.out"))


class RegistryLeaseSummaryTest(unittest.TestCase):
    """(3) No per-tool lease_needs WARN at registration."""

    def test_destructive_tools_warn_once_as_summary(self) -> None:
        from nomorals.core.policy import Capability
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry()
        with self.assertLogs("nomorals.tools.registry", level="WARNING") as cm:
            for i in range(3):
                reg.register(
                    f"destructive_{i}",
                    lambda: "ok",
                    capability=Capability.EXEC_SHELL,
                )
            summary = reg.report_lease_needs_summary()
        self.assertEqual(len(summary), 3)
        # Exactly one warning, carrying the count — not one per tool.
        self.assertEqual(len(cm.output), 1)
        self.assertIn("3 destructive tools", cm.output[0])
        # Second report is silent.
        records: list[logging.LogRecord] = []

        class _Capture(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger = logging.getLogger("nomorals.tools.registry")
        handler = _Capture(level=logging.WARNING)
        logger.addHandler(handler)
        try:
            reg.report_lease_needs_summary()
        finally:
            logger.removeHandler(handler)
        self.assertEqual(records, [])


class TickConfirmTest(unittest.TestCase):
    """(6) Scheduler-internal expiry ticks must not require a token."""

    def test_tick_tools_have_no_confirm(self) -> None:
        from nomorals.tools.autonomy import register as register_autonomy
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry()
        register_autonomy(reg)
        for name in ("__snapshot_prune_tick__", "__burn_note_tick__",
                     "__own_domain_mail_tick__", "__share_tick__"):
            spec = reg.get(name)
            self.assertIsNotNone(spec, name)
            self.assertFalse(spec.confirm, name)

    def test_mail_tick_runs_without_confirmation(self) -> None:
        from nomorals.core.policy import Capability, CapabilitySet
        from nomorals.tools.autonomy import register as register_autonomy
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry()
        register_autonomy(reg)
        with tempfile.TemporaryDirectory(prefix="nm-tick-") as tmp:
            os.environ["NM_HOME"] = tmp
            try:
                outcome = reg.call(
                    "__own_domain_mail_tick__",
                    capabilities=CapabilitySet.of(Capability.DB_WRITE))
            finally:
                del os.environ["NM_HOME"]
        self.assertTrue(outcome.ok, getattr(outcome.error, "message", outcome))


class PolicyAuditSinkTest(unittest.TestCase):
    """(7) build_context attaches the durable audit sink."""

    def test_build_context_attaches_audit_db(self) -> None:
        from nomorals.agents.context import build_context

        with tempfile.TemporaryDirectory(prefix="nm-audit-") as tmp:
            settings = _empty_provider_settings(tmp)
            context = build_context(
                settings, with_executor=False, with_tools=False,
                with_memory=False, with_db_agent=False)
            try:
                self.assertIsNotNone(context.policy._audit_db)
                self.assertIs(context.policy._audit_db, context.db)
            finally:
                context.close()


class V11SecondBootTest(unittest.TestCase):
    """(5) The v11 repair is silent on the second boot."""

    def test_second_open_database_is_silent_on_v11(self) -> None:
        from nomorals.storage.db import open_database
        from nomorals.storage.migrations import MIGRATIONS, latest_version

        with tempfile.TemporaryDirectory(prefix="nm-v11-") as tmp:
            path = Path(tmp) / "test.db"
            # First boot on a legacy-v11 database: simulate the old
            # build's bookkeeping row, then open (repairs + migrates).
            from nomorals.storage.db import Database

            db = Database(path)
            db.migrate()
            db.execute(
                "UPDATE schema_migrations SET checksum = ?, source_checksum = ? "
                "WHERE version = 11",
                ("5e780202d4110b9e", "5e780202d4110b9e"),
            )
            db.close()
            first, _, _ = open_database(path)
            self.assertEqual(first.migrate().applied, [])
            first.close()
            # Second boot: no v11 warning at all.
            logger = logging.getLogger("nomorals.storage.schema")
            records: list[logging.LogRecord] = []

            class _Capture(logging.Handler):
                def emit(self, record):
                    records.append(record)

            handler = _Capture(level=logging.WARNING)
            logger.addHandler(handler)
            try:
                second, _, _ = open_database(path)
                second.close()
            finally:
                logger.removeHandler(handler)
            v11 = [r for r in records
                   if "0011_fix_achievements" in r.getMessage()]
            self.assertEqual(v11, [])


if __name__ == "__main__":
    unittest.main()
