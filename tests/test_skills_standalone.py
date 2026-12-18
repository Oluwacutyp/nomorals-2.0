"""Standalone skills surface: SkillService facade + CLI verbs +
distillation wiring + filebook bundles + env-configurable caps.

Covers the census gaps: no authoring/validate surface, dead
pin/diff/verify/import/uninstall/search/recommend, write-only repair
tickets, unexposed dry_run, un-runnable $env wiring, CLI run with no
capability grant, broken distillation wiring, compiled skills that
load forever, and bundle dirs without SKILL.md being unreachable.
"""

from __future__ import annotations

import argparse
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.result import Ok
from nomorals.skills.filebook import FileSkillLibrary, SkillDoc
from nomorals.skills.manifest import SkillManifest
from nomorals.skills.service import SkillService, allow_env_for
from nomorals.storage.db import Database


class FakeTools:
    """Minimal ToolRegistry-shaped fake recording capability grants."""

    def __init__(self):
        self._fns = {
            "shout": lambda text="", **kw: {"shouted": str(text).upper()},
            "wrap": lambda input=None, shouted="", **kw: {
                "wrapped": "<%s>" % (shouted or
                                     (input or {}).get("shouted", ""))},
            "boom": self._boom,
        }
        self.calls = []
        self.grants = []

    @staticmethod
    def _boom(**kw):
        raise RuntimeError("simulated explosion")

    def names(self):
        return sorted(self._fns)

    def register(self, name, fn, description="", capability="", **kw):
        self._fns[name] = fn
        return name

    def unregister(self, name):
        return self._fns.pop(name, None) is not None

    def call(self, tool, actor="", capabilities=None, **kwargs):
        self.calls.append((tool, kwargs))
        self.grants.append(capabilities)
        if tool not in self._fns:
            from nomorals.core.result import Err
            return Err(f"unknown tool {tool!r}")
        try:
            return Ok(self._fns[tool](**kwargs))
        except Exception as exc:  # noqa: BLE001
            from nomorals.core.result import Err
            return Err(str(exc))


def _manifest(name="chain", version="1.0.0", **over):
    data = {
        "name": name, "version": version,
        "tools": ["shout", "wrap"],
        "input_schema": {"text": "str"},
        "output_schema": {"wrapped": "str"},
        "wiring": [{"text": "$input.text"},
                   {"shouted": "$0.shouted"}],
        "description": "shout then wrap text",
        "tags": ["text"],
    }
    data.update(over)
    return data


class ServiceHarness(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Database(":memory:")
        self.tools = FakeTools()
        self.svc = SkillService(self.db, tools=self.tools,
                                home=Path(self._tmp.name))
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in list(os.environ):
            if key.startswith("NM_SKILL_") or key == "NM_DISTILL_PROVE":
                del os.environ[key]


class ScaffoldValidateRunTests(ServiceHarness):
    def test_scaffold_validate_install_dry_run_run(self):
        manifest = self.svc.scaffold("greet", "shout a greeting",
                                     tools=["shout", "wrap"],
                                     tags=["text"])
        self.assertEqual(manifest["tools"], ["shout", "wrap"])
        check = self.svc.validate(manifest)
        self.assertTrue(check["ok"], check)
        installed = self.svc.install(manifest)
        self.assertTrue(installed["ok"], installed)
        self.assertTrue(installed["skill"]["active"])

        dry = self.svc.dry_run("greet", {"text": "hi"})
        self.assertTrue(dry["ok"], dry)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(self.tools.calls, [])  # nothing invoked

        result = self.svc.run("greet", {"text": "hi"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outputs"]["1"], {"wrapped": "<HI>"})

    def test_validate_preflight_unknown_tool_and_warnings(self):
        bad = self.svc.validate(_manifest(tools=["shout", "nope_tool"],
                                          wiring=[{}, {}],
                                          description="", tags=[]))
        self.assertFalse(bad["ok"])
        self.assertTrue(any("nope_tool" in e for e in bad["errors"]))
        self.assertTrue(any("description" in w for w in bad["warnings"]))
        broken = self.svc.validate({"name": "x"})
        self.assertFalse(broken["ok"])
        self.assertTrue(broken["errors"])

    def test_install_from_path_and_package(self):
        path = Path(self._tmp.name) / "m.json"
        import json
        path.write_text(json.dumps(_manifest()), encoding="utf-8")
        self.assertTrue(self.svc.install(str(path))["ok"])
        exported = self.svc.export("chain")
        self.assertTrue(exported["ok"])
        other = SkillService(Database(":memory:"), tools=self.tools,
                             home=Path(self._tmp.name))
        imported = other.import_package(exported["package"])
        self.assertTrue(imported["ok"], imported)
        self.assertEqual(other.get("chain")["skill"]["version"], "1.0.0")


class VersioningTests(ServiceHarness):
    def test_pin_rollback_diff_versions_search_recommend(self):
        self.svc.install(_manifest())
        self.svc.install(_manifest(version="2.0.0",
                                   description="shout then wrap v2"))
        versions = self.svc.versions("chain")
        self.assertEqual(versions["versions"], ["1.0.0", "2.0.0"])
        self.assertEqual(versions["active_version"], "1.0.0")
        self.assertTrue(self.svc.pin("chain", "2.0.0")["ok"])
        self.assertEqual(self.svc.get("chain")["skill"]["version"],
                         "2.0.0")
        diff = self.svc.diff("chain", "1.0.0", "2.0.0")
        self.assertTrue(diff["ok"])
        self.assertTrue(any("description" in c for c in diff["changes"]))
        # rollback is just pinning back
        self.assertTrue(self.svc.pin("chain", "1.0.0")["ok"])
        self.assertEqual(self.svc.get("chain")["skill"]["version"],
                         "1.0.0")
        self.assertTrue(self.svc.search("shout wrap")["results"])
        self.assertTrue(self.svc.recommend("wrap some text")["results"])
        self.assertTrue(self.svc.verify("chain")["ok"])
        self.assertFalse(self.svc.pin("chain", "9.9.9")["ok"])

    def test_enable_disable_uninstall_and_bench_pollution(self):
        self.svc.install(_manifest())
        self.assertTrue(self.svc.run("chain", {"text": "a"})["ok"])
        self.assertEqual(self.svc.bench("chain")["runs"], 1)
        # input-validation failure: ticket, but no bench run recorded
        bad = self.svc.run("chain", {})
        self.assertFalse(bad["ok"])
        self.assertEqual(self.svc.bench("chain")["runs"], 1)
        # disabled: same — must not tank the success rate
        self.assertTrue(self.svc.disable("chain")["ok"])
        self.assertFalse(self.svc.run("chain", {"text": "a"})["ok"])
        self.assertEqual(self.svc.bench("chain")["runs"], 1)
        self.assertTrue(self.svc.enable("chain")["ok"])
        removed = self.svc.uninstall("chain")
        self.assertEqual(removed["removed"], 1)
        self.assertFalse(self.svc.get("chain")["ok"])
        self.assertFalse(self.svc.uninstall("chain")["ok"])

    def test_regression_defaults_to_active_vs_previous(self):
        self.svc.install(_manifest())
        self.svc.install(_manifest(version="2.0.0"))
        self.svc.pin("chain", "2.0.0")
        for _ in range(3):
            self.svc.bench_store.record("chain", "1.0.0", success=True,
                                        latency_ms=10)
            self.svc.bench_store.record("chain", "2.0.0", success=False,
                                        latency_ms=10)
        verdict = self.svc.regression("chain")
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["candidate"], "2.0.0")
        self.assertEqual(verdict["baseline"], "1.0.0")
        self.assertTrue(verdict["regressed"])


class TicketTests(ServiceHarness):
    def test_tickets_readable_resolvable_patterns(self):
        self.svc.install(_manifest(name="fragile", tools=["boom"],
                                   wiring=[{}], output_schema={}))
        result = self.svc.run("fragile", {"text": "x"})
        self.assertFalse(result["ok"])
        self.assertIsNotNone(result["ticket"])
        listed = self.svc.tickets("fragile")
        self.assertEqual(listed["open"], 1)
        self.assertEqual(listed["tickets"][0]["id"],
                         result["ticket"]["id"])
        patterns = self.svc.ticket_patterns("fragile")
        self.assertTrue(patterns["patterns"])
        resolved = self.svc.resolve_ticket(result["ticket"]["id"],
                                           "fixed upstream")
        self.assertTrue(resolved["ok"])
        self.assertEqual(self.svc.tickets("fragile")["open"], 0)
        self.assertFalse(self.svc.resolve_ticket("nope")["ok"])


class CompileRetireTests(ServiceHarness):
    def test_compile_gate_seed_then_retire_compiled(self):
        self.svc.install(_manifest())
        held = self.svc.compile("chain", min_runs=3,
                                min_success_rate=0.5)
        self.assertFalse(held["ok"])  # bench gate holds unproven skills
        self.assertEqual(held["status"], "insufficient")
        for _ in range(3):
            self.svc.bench_store.record("chain", "1.0.0", success=True,
                                        latency_ms=5)
        done = self.svc.compile("chain", min_runs=3,
                                min_success_rate=0.5)
        self.assertTrue(done["ok"], done)
        self.assertEqual(self.svc.compiled_status()["count"], 1)
        from nomorals.skills.compiler import register_compiled
        tool_name = register_compiled(self.tools,
                                      self.svc.compiled_store, "chain")
        self.assertIn(tool_name, self.tools.names())
        retired = self.svc.retire_compiled("chain")
        self.assertTrue(retired["ok"], retired)
        self.assertTrue(retired["unregistered"])
        self.assertNotIn(tool_name, self.tools.names())
        self.assertEqual(self.svc.compiled_status()["count"], 0)
        # interpreted package untouched
        self.assertTrue(self.svc.get("chain")["ok"])
        self.assertFalse(self.svc.retire_compiled("chain")["ok"])


class EnvWiringTests(ServiceHarness):
    def test_allow_env_default_on_for_owner_off_for_others(self):
        self.assertTrue(allow_env_for("owner"))
        self.assertTrue(allow_env_for("cli"))
        self.assertFalse(allow_env_for("guest"))
        os.environ["NM_SKILL_ALLOW_ENV"] = "off"
        self.assertFalse(allow_env_for("owner"))
        os.environ["NM_SKILL_ALLOW_ENV"] = "on"
        self.assertTrue(allow_env_for("guest"))

    def test_env_wiring_runs_for_owner(self):
        os.environ["NM_SKILL_TEST_WORD"] = "from-env"
        self.svc.install(_manifest(
            name="envy", tools=["shout"], output_schema={},
            input_schema={},
            wiring=[{"text": "$env.NM_SKILL_TEST_WORD"}]))
        result = self.svc.run("envy", {})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outputs"]["0"],
                         {"shouted": "FROM-ENV"})
        os.environ["NM_SKILL_ALLOW_ENV"] = "off"
        self.assertFalse(self.svc.run("envy", {})["ok"])


class CapsEnvTests(ServiceHarness):
    def test_retries_and_description_caps_configurable(self):
        os.environ["NM_SKILL_MAX_RETRIES"] = "0"  # unlimited
        manifest = SkillManifest.from_dict(_manifest(
            retries={"max_attempts": 50}))
        self.assertEqual(manifest.retry_policy()["max_attempts"], 50)
        os.environ["NM_SKILL_MAX_RETRIES"] = "2"
        with self.assertRaises(Exception):
            SkillManifest.from_dict(_manifest(
                retries={"max_attempts": 3}))
        os.environ["NM_SKILL_MAX_DESCRIPTION"] = "0"
        long_desc = "word " * 200
        manifest = SkillManifest.from_dict(
            _manifest(description=long_desc.strip()))
        self.assertGreater(len(manifest.description), 200)

    def test_bench_window_env(self):
        for _ in range(5):
            self.svc.bench_store.record("s", "1.0.0", success=True,
                                        latency_ms=1)
        os.environ["NM_SKILL_BENCH_WINDOW"] = "2"
        self.assertEqual(self.svc.bench_store.score("s")["runs"], 2)
        os.environ["NM_SKILL_BENCH_WINDOW"] = "0"
        self.assertEqual(self.svc.bench_store.score("s")["runs"], 5)


class FilebookTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.seed = root / "seed"
        self.user = root / "user"
        self.seed.mkdir()
        self.user.mkdir()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in list(os.environ):
            if key.startswith("NM_SKILL_"):
                del os.environ[key]

    def _flat(self, root, skill_id, title="T", summary="s"):
        (root / f"{skill_id}.md").write_text(
            f"---\nid: {skill_id}\ntitle: {title}\nsummary: {summary}\n"
            f"topics: {skill_id}\ntriggers: {skill_id}\n---\nbody\n",
            encoding="utf-8")

    def test_bundle_without_skill_md_attaches_to_flat_twin(self):
        self._flat(self.seed, "anatomy", summary="isometric figures")
        bundle = self.seed / "anatomy"
        (bundle / "scripts").mkdir(parents=True)
        (bundle / "scripts" / "kit.py").write_text("x=1")
        (bundle / "ref.md").write_text("ref")
        lib = FileSkillLibrary(seed_dir=self.seed, user_dir=self.user)
        doc = lib.get("anatomy")
        self.assertEqual(doc.bundle_dir, str(bundle))
        self.assertEqual(set(doc.bundle_files()),
                         {"scripts/kit.py", "ref.md"})

    def test_bundle_without_twin_synthesized_and_routable(self):
        bundle = self.seed / "bughunter"
        (bundle / "commands").mkdir(parents=True)
        (bundle / "commands" / "hunt.md").write_text("# hunt")
        (bundle / "commands" / "chain.md").write_text("# chain")
        (bundle / "LICENSE").write_text("MIT")
        lib = FileSkillLibrary(seed_dir=self.seed, user_dir=self.user)
        doc = lib.get("bughunter")
        self.assertIsNotNone(doc)
        self.assertEqual(doc.bundle_dir, str(bundle))
        routed = lib.route("bughunter commands", limit=3)
        self.assertEqual(routed[0][0].id, "bughunter")

    def test_real_seed_bundles_reachable(self):
        lib = FileSkillLibrary(user_dir=self.user)
        for skill_id in ("anatomy", "anatomy-reveal", "blender-skills",
                         "modern-web-guidance", "bughunter"):
            doc = lib.get(skill_id)
            self.assertIsNotNone(doc, skill_id)
            self.assertTrue(doc.bundle_dir, skill_id)
            self.assertTrue(doc.bundle_files(limit=0), skill_id)

    def test_delete_disable_enable_user_doc_seed_readonly(self):
        self._flat(self.seed, "seeded")
        lib = FileSkillLibrary(seed_dir=self.seed, user_dir=self.user)
        refused = lib.delete_doc("seeded")
        self.assertFalse(refused["ok"])
        self.assertIn("read-only", refused["reason"])
        self._flat(self.user, "mine", summary="my skill")
        self.assertIsNotNone(lib.get("mine"))  # mtime cache sees it
        disabled = lib.disable_doc("mine")
        self.assertTrue(disabled["ok"], disabled)
        self.assertIsNone(lib.get("mine"))
        self.assertEqual(lib.disabled_docs(), ["mine"])
        self.assertTrue(lib.enable_doc("mine")["ok"])
        self.assertIsNotNone(lib.get("mine"))
        deleted = lib.delete_doc("mine")
        self.assertTrue(deleted["ok"], deleted)
        self.assertIsNone(lib.get("mine"))

    def test_mtime_cache_picks_up_edits(self):
        self._flat(self.user, "alpha", summary="first version")
        lib = FileSkillLibrary(seed_dir=self.seed, user_dir=self.user)
        self.assertEqual(lib.get("alpha").summary, "first version")
        self._flat(self.user, "alpha",
                   summary="second version, longer summary text")
        self.assertIn("second", lib.get("alpha").summary)

    def test_route_and_promote_caps_env(self):
        for i in range(4):
            self._flat(self.user, f"skill{i}", summary="common topic")
        lib = FileSkillLibrary(seed_dir=self.seed, user_dir=self.user)
        # default: documented route_limit 5 (slice 44 aligned the
        # enforcement default with SkillsSettings/docs; was 3).
        self.assertEqual(len(lib.route("common topic")), 4)
        os.environ["NM_SKILL_ROUTE_LIMIT"] = "0"
        self.assertEqual(len(lib.route("common topic")), 4)
        os.environ["NM_SKILL_PROMOTE_AFTER"] = "5"
        self.assertEqual(lib.draft_progress("x")["needed"], 5)


class DistillationTests(ServiceHarness):
    def test_wiring_derived_from_trace_args(self):
        from nomorals.agents import skill_distillation as D
        steps = [
            SimpleNamespace(tool_name="shout", thought="s",
                            tool_args={"text": "hello"}),
            SimpleNamespace(tool_name="wrap", thought="w",
                            tool_args={"shouted": "HELLO"}),
        ]
        llm = lambda prompt: (  # noqa: E731
            "NAME: greet\nDESCRIPTION: greet loudly\n"
            "TOOLS: shout, wrap\nWORKFLOW:\n1. shout\n2. wrap\n")
        draft = D.distill("greet", steps, ["shout", "wrap"], llm_fn=llm)
        self.assertIsNotNone(draft)
        manifest = draft.to_manifest()
        self.assertEqual(manifest["wiring"][0], {"text": "$input.text"})
        self.assertEqual(manifest["wiring"][1], {"shouted": "$last"})
        self.assertIn("text", manifest["input_schema"])
        SkillManifest.from_dict(manifest)  # validates as a real manifest
        # draft installs unpinned and is pin-able via the service
        self.assertTrue(self.svc.install(manifest)["ok"])
        self.svc.registry.deactivate(draft.name)
        self.assertFalse(self.svc.get(draft.name)["ok"])
        version = self.svc.versions(draft.name)["versions"][0]
        self.assertTrue(self.svc.pin(draft.name, version)["ok"])
        result = self.svc.run(draft.name, {"text": "hey"})
        self.assertTrue(result["ok"], result)


class StatusAndCliTests(ServiceHarness):
    def test_status_summarises_all_three_systems(self):
        self.svc.install(_manifest())
        self.db.execute(
            "CREATE TABLE skills (id TEXT, name TEXT)")
        self.db.execute("INSERT INTO skills VALUES ('1', 'texty')")
        status = self.svc.status()
        self.assertTrue(status["ok"])
        self.assertEqual(status["packages"]["skills"], 1)
        self.assertEqual(status["text_library"]["total"], 1)
        self.assertGreater(status["filebook"]["total"], 10)
        self.assertGreaterEqual(status["filebook"]["bundles"], 5)
        self.assertGreater(status["filebook"]["bundle_files"], 100)
        self.assertIn("compiled", status)
        self.assertIn("tickets", status)

    def test_dispatch_routes_new_verbs_to_package_handler(self):
        from nomorals.cmdline import dispatch
        seen = []
        with mock.patch.object(
                dispatch, "_cmd_skill_pkg",
                lambda args, ctx: seen.append(args.action) or 0), \
                mock.patch.object(dispatch, "_cmd_skill",
                                  lambda args, ctx: 99):
            for verb in ("compile", "compiled", "pin", "diff", "verify",
                         "export", "import", "uninstall", "search",
                         "dry-run", "tickets", "scaffold", "validate",
                         "status", "retire-compiled"):
                args = argparse.Namespace(action=verb)
                self.assertEqual(dispatch._dispatch_skill(args, None), 0,
                                 verb)
            # legacy library verbs still go to the games handler
            args = argparse.Namespace(action="create")
            self.assertEqual(dispatch._dispatch_skill(args, None), 99)
        self.assertEqual(len(seen), 15)

    def test_cli_run_passes_explicit_owner_grant(self):
        from nomorals.cmdline.commands.skills import _cmd_skill_pkg
        tools = self.tools
        context = SimpleNamespace(
            db=self.db,
            tools=SimpleNamespace(register_builtins=lambda: tools))
        self.svc.install(_manifest())
        args = argparse.Namespace(
            action="run", name="chain", version="",
            input='{"text": "hi"}', manifest="", description="",
            tags="", json=True, min_runs=20, min_success_rate=0.95)
        self.assertEqual(_cmd_skill_pkg(args, context), 0)
        self.assertTrue(self.tools.grants)
        grant = self.tools.grants[-1]
        self.assertIsNotNone(grant)  # explicit grant, not deny-closed
        self.assertGreater(len(grant.as_list()), 5)
        # status verb renders through the service too
        args.action = "status"
        args.name = ""
        self.assertEqual(_cmd_skill_pkg(args, context), 0)


if __name__ == "__main__":
    unittest.main()
