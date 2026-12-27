"""Wave 49 — WA bridge rebuild pipeline + button emission shapes.

Live context: Devon WA self-chat /help plain list, no buttons,
``wa_page`` token leak.  Wave 48 fixed the Python ladder and both
bridges' ``buttonLines`` filter in SOURCE — but the committed Go
binary was built 2026-11-23 (commit 99fb54ce), a month behind its
sources, and nothing could tell: ``--version`` only proved it ran.
The Node bridge additionally relayed interactive/list protobufs
without the <biz> binary node receivers require to render buttons.

Pins (fake legs only — no real WA traffic, no creds, no network):
* version handshake parsing, old lines read stale;
* stale assessment (no stamp / hash mismatch / missing caps /
  manifest tamper) and current assessment;
* rebuild pipeline with a fake toolchain: staged build, handshake
  verification, atomic swap, manifest, rollback, swap-failure
  rollback, no-Go refusal, dry-run touches nothing;
* Node/Go source shapes: biz nodes, nav-token filter, tap routing
  with exactly one slash, status build block;
* adapter stale verdict from a status build block;
* Node/Python source-hash parity (when node is present).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from nomorals.social.chat.whatsapp_bridge_rebuild import (
    CAPABILITIES,
    assess_bridge,
    go_source_files,
    node_source_files,
    parse_version_string,
    rebuild_bridge,
    rollback_bridge,
    source_hash,
    toolchain_report,
)

REPO = Path(__file__).resolve().parents[1]
OLD_VERSION = ("devon-whatsapp-bridge gobridge/1.0.0 "
               "(commit 99fb54ce, built 2026-11-23T22:37:31Z, "
               "whatsmeow v0.0.0-20261102152715-54038813c47f)")


def _version_line(source: str, caps=CAPABILITIES) -> str:
    return ("devon-whatsapp-bridge gobridge/1.0.0 "
            f"(commit abc1234, built 2026-12-24T00:00:00Z, "
            f"source {source}, caps {'+'.join(caps)}, "
            "whatsmeow v0.0.0-test)")


def _fake_repo(tmp: str) -> Path:
    root = Path(tmp)
    (root / "bridge" / "gobridge").mkdir(parents=True)
    (root / "bridge" / "bin").mkdir(parents=True)
    (root / "bridge" / "gobridge" / "main.go").write_text(
        "package main\n")
    (root / "bridge" / "gobridge" / "main_test.go").write_text(
        "package main\n")
    (root / "bridge" / "gobridge" / "go.mod").write_text(
        "module x\n")
    (root / "bridge" / "whatsapp-bridge.mjs").write_text("// node\n")
    (root / "bridge" / "package.json").write_text("{}\n")
    (root / "bridge" / "bin" / "whatsapp-bridge-linux").write_text(
        "OLD-LINUX")
    (root / "bridge" / "bin" / "whatsapp-bridge.exe").write_text(
        "OLD-EXE")
    return root


class FakeRunner:
    """Fake toolchain: go build writes the ldflags into the staged
    file; --version reads them back as a handshake.  ``fail_build``
    / ``bad_handshake`` arm the failure legs."""

    def __init__(self, *, fail_build=False, bad_handshake=False,
                 version_override=None):
        self.calls: list[list[str]] = []
        self.fail_build = fail_build
        self.bad_handshake = bad_handshake
        self.version_override = version_override

    def __call__(self, argv, cwd, env, timeout):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[-1] == "--version" and "whatsapp-bridge" in argv[0]:
            if self.version_override is not None:
                return 0, self.version_override
            try:
                body = Path(argv[0]).read_text()
            except OSError:
                return 1, "missing"
            match = re.search(r"bridgeSourceHash=([0-9a-f]+)", body)
            if not match:
                return 0, OLD_VERSION
            source = "0" * 64 if self.bad_handshake \
                else match.group(1)
            return 0, _version_line(source)
        if argv[1:2] == ["version"]:  # go version
            return 0, "go version go1.27.3 linux/amd64"
        if argv[-1] == "--version":  # node --version
            return 0, "v24.0.0"
        if "--check" in argv:
            return 0, ""
        if argv[1:3] == ["rev-parse", "--short"]:
            return 0, "abc1234\n"
        if "build" in argv:
            if self.fail_build:
                return 1, "compile error: boom"
            out = Path(argv[argv.index("-o") + 1])
            ldflags = argv[argv.index("-ldflags") + 1]
            out.write_text(f"FAKE-BINARY {ldflags}")
            return 0, ""
        return 1, f"unexpected argv {argv}"


def _env_with_fake_tools(tmp: str) -> dict:
    """PATH with fake go/node executables so toolchain discovery
    succeeds without a real toolchain."""
    bindir = Path(tmp) / "fakebin"
    bindir.mkdir(exist_ok=True)
    for name in ("go", "node"):
        exe = bindir / name
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)
    return {"PATH": str(bindir)}


class HandshakeTests(unittest.TestCase):
    def test_old_version_line_parses_without_stamp(self):
        shake = parse_version_string(OLD_VERSION)
        self.assertEqual(shake["commit"], "99fb54ce")
        self.assertEqual(shake["source_hash"], "")
        self.assertEqual(shake["capabilities"], [])

    def test_new_version_line_round_trips(self):
        shake = parse_version_string(_version_line("ab" * 32))
        self.assertEqual(shake["source_hash"], "ab" * 32)
        self.assertEqual(shake["capabilities"], list(CAPABILITIES))

    def test_garbage_is_not_a_handshake(self):
        self.assertEqual(parse_version_string("hello"), {})


class AssessTests(unittest.TestCase):
    def test_committed_shape_old_binary_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            verdict = assess_bridge(root, runner=FakeRunner())
            self.assertFalse(verdict.current)
            self.assertTrue(any("no source stamp" in r
                                for r in verdict.reasons))

    def test_hash_mismatch_and_missing_caps_are_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            runner = FakeRunner(version_override=_version_line(
                "f" * 64, caps=("unwrap_inbound",)))
            verdict = assess_bridge(root, runner=runner)
            self.assertFalse(verdict.current)
            joined = " ".join(verdict.reasons)
            self.assertIn("source hash mismatch", joined)
            self.assertIn("nav_token_filter", joined)

    def test_manifest_tamper_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            expected = source_hash(go_source_files(root))
            (root / "bridge" / "bin" / "bridge-manifest.json"
             ).write_text(json.dumps({"binaries": {
                 "whatsapp-bridge-linux": {"sha256": "0" * 64}}}))
            runner = FakeRunner(
                version_override=_version_line(expected))
            verdict = assess_bridge(root, runner=runner)
            self.assertFalse(verdict.current)
            self.assertTrue(any("manifest sha256" in r
                                for r in verdict.reasons))


class RebuildTests(unittest.TestCase):
    def test_rebuild_swaps_atomically_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            runner = FakeRunner()
            report = rebuild_bridge(root, runner=runner,
                                    env=_env_with_fake_tools(tmp))
            self.assertTrue(report.ok, report.render())
            self.assertEqual(report.action, "rebuilt")
            linux = (root / "bridge" / "bin"
                     / "whatsapp-bridge-linux").read_text()
            self.assertIn("FAKE-BINARY", linux)
            self.assertIn("bridgeSourceHash="
                          + source_hash(go_source_files(root)), linux)
            manifest = json.loads(
                (root / "bridge" / "bin" / "bridge-manifest.json"
                 ).read_text())
            self.assertEqual(manifest["source_hash"],
                             source_hash(go_source_files(root)))
            self.assertEqual(manifest["capabilities"],
                             list(CAPABILITIES))
            # Now current: a second run is a no-op.
            again = rebuild_bridge(root, runner=runner,
                                   env=_env_with_fake_tools(tmp))
            self.assertEqual(again.action, "already-current")
            # Rollback restores the old pair.
            back = rollback_bridge(root)
            self.assertTrue(back.ok)
            self.assertEqual(
                (root / "bridge" / "bin"
                 / "whatsapp-bridge-linux").read_text(), "OLD-LINUX")

    def test_build_failure_leaves_binaries_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            report = rebuild_bridge(
                root, runner=FakeRunner(fail_build=True),
                env=_env_with_fake_tools(tmp))
            self.assertFalse(report.ok)
            self.assertEqual(
                (root / "bridge" / "bin"
                 / "whatsapp-bridge-linux").read_text(), "OLD-LINUX")
            self.assertFalse(
                (root / "bridge" / "bin"
                 / "bridge-manifest.json").exists())

    def test_bad_staged_handshake_never_swaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            report = rebuild_bridge(
                root, runner=FakeRunner(bad_handshake=True),
                env=_env_with_fake_tools(tmp))
            self.assertFalse(report.ok)
            self.assertIn("handshake", report.detail)
            self.assertEqual(
                (root / "bridge" / "bin"
                 / "whatsapp-bridge-linux").read_text(), "OLD-LINUX")

    def test_no_go_toolchain_is_named_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            report = rebuild_bridge(root, runner=FakeRunner(),
                                    env={"PATH": "/nonexistent"})
            # A real go under ~/workspace/tools would satisfy the
            # search; only assert refusal when truly absent.
            if not toolchain_report(
                    root, runner=FakeRunner(),
                    env={"PATH": "/nonexistent"})["go"]:
                self.assertFalse(report.ok)
                self.assertEqual(report.action, "refused")
                self.assertIn("no Go toolchain", report.detail)

    def test_dry_run_touches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp)
            report = rebuild_bridge(root, runner=FakeRunner(),
                                    env=_env_with_fake_tools(tmp),
                                    dry_run=True)
            self.assertTrue(report.ok)
            self.assertEqual(
                (root / "bridge" / "bin"
                 / "whatsapp-bridge-linux").read_text(), "OLD-LINUX")
            self.assertFalse(any("build" in c and "-o" in c
                                 for c in FakeRunner().calls))


class SourceShapeTests(unittest.TestCase):
    """The bridges' own shapes — what actually goes on the wire."""

    @classmethod
    def setUpClass(cls):
        cls.node = (REPO / "bridge" / "whatsapp-bridge.mjs"
                    ).read_text()
        cls.go_main = (REPO / "bridge" / "gobridge" / "main.go"
                       ).read_text()
        cls.go_msg = (REPO / "bridge" / "gobridge" / "messages.go"
                      ).read_text()

    def test_node_emits_biz_nodes_for_buttons_and_lists(self):
        for needle in ("bizNodesFor", "additionalNodes",
                       "type: 'native_flow', v: '1'",
                       "attrs: { v: '9', name: 'mixed' }",
                       # wave 76 / Baileys 7.3.0: single_select
                       # lists are not delivered (can 405)
                       "type: 'product_list', v: '2'",
                       "biz_bot: '1'"):
            self.assertIn(needle, self.node)

    def test_node_nav_filter_and_tap_routing(self):
        self.assertIn("isNavData", self.node)
        self.assertIn(".filter(([, id]) => !isNavData(id))",
                      self.node)
        # taps normalise to exactly one slash
        self.assertIn("replace(/^\\//, '')", self.node)
        # native/list payload shapes
        self.assertIn("name: 'quick_reply'", self.node)
        self.assertIn("buttonParamsJson: JSON.stringify({", self.node)
        self.assertIn("rowId: id", self.node)
        self.assertIn("listType: LM.ListType.SINGLE_SELECT",
                      self.node)

    def test_go_payload_and_tap_shapes(self):
        self.assertIn('"quick_reply"', self.go_msg)
        self.assertIn("MessageVersion: proto.Int32(3)", self.go_msg)
        self.assertIn("ListMessage_SINGLE_SELECT", self.go_msg)
        self.assertIn("func isNavData", self.go_msg)
        self.assertIn("strings.TrimPrefix(btnID", self.go_msg)
        self.assertIn("strings.TrimPrefix(fid", self.go_msg)
        # status verb carries the build block (was program-only)
        self.assertIn('"build": bridgeBuildInfo()', self.go_msg)

    def test_handshake_fields_on_both_bridges(self):
        for cap in CAPABILITIES:
            self.assertIn(cap, self.go_main)
            self.assertIn(cap, self.node)
        self.assertIn("bridgeSourceHash", self.go_main)
        self.assertIn("source_hash", self.node)
        self.assertIn("build: bridgeBuildBlock()", self.node)

    def test_source_hash_excludes_go_tests(self):
        names = [p.name for p in go_source_files(REPO)]
        self.assertNotIn("messages_test.go", names)
        self.assertIn("messages.go", names)
        self.assertIn("go.mod", names)
        node_names = [p.name for p in node_source_files(REPO)]
        self.assertIn("whatsapp-bridge.mjs", node_names)

    @unittest.skipUnless(shutil.which("node"), "node absent")
    def test_node_python_source_hash_parity(self):
        script = (
            "const fs=require('fs'),path=require('path'),"
            "{createHash}=require('crypto');"
            f"const here={json.dumps(str(REPO / 'bridge'))};"
            "const names=fs.readdirSync(here)"
            ".filter(n=>n.endsWith('.mjs')||n==='package.json')"
            ".sort();const d=createHash('sha256');"
            "for(const name of names){d.update(name);d.update('\\0');"
            "d.update(fs.readFileSync(path.join(here,name)));"
            "d.update('\\0');}console.log(d.digest('hex'));")
        out = subprocess.run(["node", "-e", script],
                             capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(
            out.stdout.strip(),
            source_hash(node_source_files(REPO)))


class AdapterStaleTests(unittest.TestCase):
    def test_status_build_block_names_stale_bridge(self):
        from nomorals.social.chat.whatsapp import WhatsAppAdapter
        adapter = object.__new__(WhatsAppAdapter)
        adapter.bridge_program = "gobridge/1.0.0"
        adapter.bridge_build = {"program": "gobridge/1.0.0",
                                "commit": "99fb54ce"}
        adapter.bridge_stale = []
        adapter._bridge_stale_key = ("", "")
        adapter._note_bridge_staleness()
        joined = " ".join(adapter.bridge_stale)
        self.assertIn("no source stamp", joined)
        self.assertIn("nav_token_filter", joined)

    def test_current_build_block_is_not_stale(self):
        from nomorals.social.chat.whatsapp import WhatsAppAdapter
        adapter = object.__new__(WhatsAppAdapter)
        adapter.bridge_program = "gobridge/1.0.0"
        adapter.bridge_build = {
            "source_hash": source_hash(go_source_files(REPO)),
            **{cap: True for cap in CAPABILITIES}}
        adapter.bridge_stale = ["x"]
        adapter._bridge_stale_key = ("", "")
        adapter._note_bridge_staleness()
        self.assertEqual(adapter.bridge_stale, [])


if __name__ == "__main__":
    unittest.main()
