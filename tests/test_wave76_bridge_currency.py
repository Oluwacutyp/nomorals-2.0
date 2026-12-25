"""Wave 76 — WA bridge currency, Python layer (fixer C).

Live context: Baileys pin sat at 6.7.24 while 7.3.0 was latest,
whatsmeow pinned 2026-11-02, and nothing compared pin / installed /
running / latest; the rebuild's GOPROXY=off also meant pins could
never move; plain-word "update" never checked the bridge at all.

Pins (fake legs only — injected runner/transport, no network, no
real Go/Node builds, no WA traffic):
* single-source pins registry parsed from package.json + go.mod;
* assess_bridge stale on handshake whatsmeow != go.mod pin;
* Node assessment: installed/locked Baileys vs pin, Node >= 20;
* real radar fetchers (npm + Go proxy) over fake transport,
  offline-safe named errors, wired into wa_lifecycle;
* dependency-update leg: go get / npm install --save-exact with
  proxy re-enabled for that leg only, pins backup + byte rollback;
* plain-word update: currency -> pin move -> rebuild + npm ci ->
  restart verdict in plain words; offline radar still rebuilds.
"""

from __future__ import annotations

import json
import re
import urllib.error
from pathlib import Path

import pytest

from nomorals import bridge_artifacts as ba
from nomorals.social.chat import whatsapp_bridge_rebuild as wbr
from nomorals.social.chat.wa_lifecycle import (
    Component, RadarFetchError, WALifecycle, bridge_radar_fetcher,
    go_proxy_latest_fetcher, npm_latest_fetcher, poll_bridge_currency)
from nomorals.social.chat.whatsapp_bridge_rebuild import (
    CAPABILITIES, assess_bridge, assess_node_bridge, bridge_pins,
    go_source_files, plain_word_bridge_update, source_hash,
    update_bridge_dependencies)

REPO = Path(__file__).resolve().parents[1]
OLD_WHATSMEOW = "v0.0.0-20261102152715-54038813c47f"
NEW_WHATSMEOW = "v0.0.0-20261222190848-64f7de68a738"


def _fake_repo(tmp_path: Path, *, baileys="6.7.24",
               installed="6.7.24", locked=None,
               whatsmeow=OLD_WHATSMEOW, sqlite="v1.61.1") -> Path:
    root = tmp_path / "repo"
    (root / "bridge" / "gobridge").mkdir(parents=True)
    (root / "bridge" / "bin").mkdir(parents=True)
    (root / "bridge" / "gobridge" / "main.go").write_text(
        "package main\n")
    (root / "bridge" / "gobridge" / "go.mod").write_text(
        "module devon/whatsapp-gobridge\n\ngo 1.27.3\n\nrequire (\n"
        f"\tgo.mau.fi/whatsmeow {whatsmeow}\n"
        "\tgoogle.golang.org/protobuf v1.36.12\n"
        f"\tmodernc.org/sqlite {sqlite}\n)\n\nrequire (\n"
        "\tgo.mau.fi/util v0.11.0 // indirect\n)\n")
    (root / "bridge" / "gobridge" / "go.sum").write_text("sums\n")
    (root / "bridge" / "whatsapp-bridge.mjs").write_text("// node\n")
    (root / "bridge" / "package.json").write_text(json.dumps({
        "name": "devon-whatsapp-bridge", "private": True,
        "type": "module", "engines": {"node": ">=20"},
        "dependencies": {"@whiskeysockets/baileys": baileys,
                         "qrcode-terminal": "^0.12.0"}}))
    (root / "bridge" / "package-lock.json").write_text(json.dumps({
        "lockfileVersion": 3,
        "packages": {"node_modules/@whiskeysockets/baileys":
                     {"version": locked or baileys}}}))
    if installed:
        pkg = (root / "bridge" / "node_modules"
               / "@whiskeysockets" / "baileys")
        pkg.mkdir(parents=True)
        (pkg / "package.json").write_text(
            json.dumps({"name": "@whiskeysockets/baileys",
                        "version": installed}))
    (root / "bridge" / "bin" / "whatsapp-bridge-linux").write_text(
        "OLD-LINUX")
    (root / "bridge" / "bin" / "whatsapp-bridge.exe").write_text(
        "OLD-EXE")
    return root


def _env(tmp_path: Path) -> dict:
    bindir = tmp_path / "fakebin"
    bindir.mkdir(exist_ok=True)
    for name in ("go", "node", "npm"):
        exe = bindir / name
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)
    return {"PATH": str(bindir)}


class FakeRunner:
    """Fake toolchain + package managers.  ``go get`` / ``npm
    install`` rewrite the pin files the way the real tools would;
    ``npm ci`` installs the locked version."""

    def __init__(self, root: Path, *, whatsmeow=OLD_WHATSMEOW,
                 node_version="v24.0.0", fail=()):
        self.root = root
        self.whatsmeow = whatsmeow
        self.node_version = node_version
        self.fail = set(fail)
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, cwd, env, timeout):
        argv = [str(a) for a in argv]
        self.calls.append((argv, dict(env)))
        joined = " ".join(argv)
        for needle in self.fail:
            if needle in joined:
                return 1, f"boom: {needle}"
        if argv[-1] == "--version" and "whatsapp-bridge" in argv[0]:
            try:
                body = Path(argv[0]).read_text()
            except OSError:
                return 1, "missing"
            match = re.search(r"bridgeSourceHash=([0-9a-f]+)", body)
            if not match:
                return 0, ("devon-whatsapp-bridge gobridge/1.0.0 "
                           "(commit old, built 2026-11-23T00:00:00Z, "
                           f"whatsmeow {self.whatsmeow})")
            return 0, ("devon-whatsapp-bridge gobridge/1.0.0 "
                       "(commit abc1234, built 2026-12-25T00:00:00Z, "
                       f"source {match.group(1)}, "
                       f"caps {'+'.join(CAPABILITIES)}, "
                       f"whatsmeow {self.whatsmeow})")
        if argv[1:2] == ["version"]:
            return 0, "go version go1.27.3 linux/amd64"
        if argv[-1] == "--version":
            return 0, self.node_version
        if "--check" in argv:
            return 0, ""
        if argv[1:3] == ["rev-parse", "--short"]:
            return 0, "abc1234\n"
        if "build" in argv and "-o" in argv:
            out = Path(argv[argv.index("-o") + 1])
            out.write_text("FAKE-BINARY "
                           + argv[argv.index("-ldflags") + 1])
            return 0, ""
        if argv[1:2] == ["get"]:
            go_mod = self.root / "bridge" / "gobridge" / "go.mod"
            text = go_mod.read_text()
            for spec in argv[2:]:
                module, _, version = spec.rpartition("@")
                if version == "latest":
                    version = NEW_WHATSMEOW \
                        if "whatsmeow" in module else "v1.64.0"
                text = re.sub(rf"({re.escape(module)}\s+)v\S+",
                              rf"\g<1>{version}", text)
                if "whatsmeow" in module:
                    self.whatsmeow = version
            go_mod.write_text(text)
            return 0, ""
        if argv[1:3] == ["mod", "tidy"]:
            return 0, ""
        if argv[1:2] == ["install"]:
            spec = argv[-1]
            version = spec.rpartition("@")[2]
            if version == "latest":
                version = "7.3.0"
            pkg_path = self.root / "bridge" / "package.json"
            pkg = json.loads(pkg_path.read_text())
            pkg["dependencies"]["@whiskeysockets/baileys"] = version
            pkg_path.write_text(json.dumps(pkg))
            self._set_locked_and_installed(version)
            return 0, ""
        if argv[1:2] == ["ci"]:
            locked = json.loads(
                (self.root / "bridge" / "package-lock.json")
                .read_text())["packages"][
                    "node_modules/@whiskeysockets/baileys"]["version"]
            self._set_locked_and_installed(locked)
            return 0, ""
        return 1, f"unexpected argv {argv}"

    def _set_locked_and_installed(self, version: str) -> None:
        lock = self.root / "bridge" / "package-lock.json"
        lock.write_text(json.dumps({
            "lockfileVersion": 3,
            "packages": {"node_modules/@whiskeysockets/baileys":
                         {"version": version}}}))
        pkg = (self.root / "bridge" / "node_modules"
               / "@whiskeysockets" / "baileys")
        pkg.mkdir(parents=True, exist_ok=True)
        (pkg / "package.json").write_text(json.dumps(
            {"name": "@whiskeysockets/baileys", "version": version}))


# ── pins registry ─────────────────────────────────────────────────

def test_pins_parsed_from_the_two_owning_files(tmp_path):
    root = _fake_repo(tmp_path)
    pins = bridge_pins(root)
    assert pins.baileys == "6.7.24" and pins.baileys_exact
    assert pins.whatsmeow == OLD_WHATSMEOW
    assert pins.sqlite == "v1.61.1"
    assert pins.go_version == "1.27.3"
    assert pins.node_floor == 20
    assert pins.problems == []


def test_pins_range_spec_and_missing_files_are_named(tmp_path):
    root = _fake_repo(tmp_path, baileys="^6.7.24")
    pins = bridge_pins(root)
    assert pins.baileys == "6.7.24" and not pins.baileys_exact
    assert any("range" in p for p in pins.problems)
    bare = bridge_pins(tmp_path / "nowhere")
    assert bare.baileys == "" and bare.whatsmeow == ""
    assert len(bare.problems) == 2


def test_real_repo_pins_parse():
    pins = bridge_pins(REPO)
    assert pins.baileys and pins.whatsmeow and pins.sqlite
    assert pins.node_floor >= 20


# ── assessments ───────────────────────────────────────────────────

def test_assess_bridge_stale_on_whatsmeow_mismatch(tmp_path):
    root = _fake_repo(tmp_path)
    runner = FakeRunner(root)
    report = wbr.rebuild_bridge(root, runner=runner,
                                env=_env(tmp_path))
    assert report.ok, report.render()
    assert assess_bridge(root, runner=runner).current
    # Pin moves (another fixer / go get) without a rebuild: the
    # running binary's handshake now disagrees with go.mod.
    go_mod = root / "bridge" / "gobridge" / "go.mod"
    go_mod.write_text(go_mod.read_text().replace(
        OLD_WHATSMEOW, NEW_WHATSMEOW))
    verdict = assess_bridge(root, runner=runner)
    assert not verdict.current
    assert any("whatsmeow mismatch" in r for r in verdict.reasons)
    assert verdict.pins["whatsmeow"] == NEW_WHATSMEOW


def test_node_assessment_installed_locked_and_floor(tmp_path):
    root = _fake_repo(tmp_path, installed="6.7.18")
    verdict = assess_node_bridge(root, runner=FakeRunner(root),
                                 env=_env(tmp_path))
    assert not verdict.current
    assert any("installed Baileys 6.7.18" in r
               for r in verdict.reasons)

    root2 = _fake_repo(tmp_path / "b", locked="7.3.0")
    verdict = assess_node_bridge(root2, runner=FakeRunner(root2),
                                 env=_env(tmp_path))
    assert not verdict.current
    assert any("package-lock resolves" in r for r in verdict.reasons)

    root3 = _fake_repo(tmp_path / "c", installed=None)
    verdict = assess_node_bridge(
        root3, runner=FakeRunner(root3, node_version="v18.19.0"),
        env=_env(tmp_path))
    assert not verdict.current
    joined = " ".join(verdict.reasons)
    assert "not installed" in joined
    assert "node v18.19.0 < 20" in joined

    root4 = _fake_repo(tmp_path / "d")
    assert assess_node_bridge(root4, runner=FakeRunner(root4),
                              env=_env(tmp_path)).current


# ── radar fetchers ────────────────────────────────────────────────

def _transport(routes: dict):
    def send(url, timeout):
        for needle, payload in routes.items():
            if needle in url:
                if isinstance(payload, Exception):
                    raise payload
                return payload
        raise AssertionError(f"unexpected radar URL {url}")
    return send


def test_radar_fetchers_real_shapes():
    send = _transport({
        "registry.npmjs.org": json.dumps({"version": "7.3.0"}),
        "proxy.golang.org/go.mau.fi/whatsmeow": json.dumps(
            {"Version": NEW_WHATSMEOW, "Time": "2026-12-22T19:08:48Z"}),
        "proxy.golang.org/modernc.org/sqlite": json.dumps(
            {"Version": "v1.64.0"}),
    })
    fetch = bridge_radar_fetcher(send)
    from nomorals.social.chat.wa_lifecycle import (
        BRIDGE_CURRENCY_SOURCES)
    docs = {s.component: fetch(s) for s in BRIDGE_CURRENCY_SOURCES}
    assert docs[Component.BAILEYS]["version"] == "7.3.0"
    assert docs[Component.WHATSMEOW]["Version"] == NEW_WHATSMEOW
    assert docs[Component.SQLITE]["Version"] == "v1.64.0"


def test_radar_offline_and_bad_payload_are_named():
    from nomorals.social.chat.wa_lifecycle import RadarSource
    npm_src = RadarSource(Component.BAILEYS,
                          "npm:@whiskeysockets/baileys", "npm")
    with pytest.raises(RadarFetchError) as err:
        npm_latest_fetcher(_transport(
            {"registry": OSError("no route to host")}))(
                npm_src)
    assert err.value.name == "radar_offline:npm"

    with pytest.raises(RadarFetchError) as err:
        npm_latest_fetcher(_transport({"registry": "not json"}))(
            npm_src)
    assert err.value.name == "radar_bad_payload:npm"

    http = urllib.error.HTTPError("u", 503, "down", None, None)
    go_src = RadarSource(Component.WHATSMEOW,
                         "go:go.mau.fi/whatsmeow", "go_proxy")
    with pytest.raises(RadarFetchError) as err:
        go_proxy_latest_fetcher(_transport({"proxy": http}))(go_src)
    assert err.value.name == "radar_http_503:go_proxy"

    proto_src = RadarSource(Component.WA_PROTO, "proto:x", "proto")
    with pytest.raises(RadarFetchError) as err:
        bridge_radar_fetcher(_transport({}))(proto_src)
    assert err.value.name == "radar_no_source:proto"


def test_poll_bridge_currency_wired_into_lifecycle(tmp_path):
    root = _fake_repo(tmp_path)
    send = _transport({
        "registry.npmjs.org": {"version": "7.3.0"},
        "whatsmeow": {"Version": NEW_WHATSMEOW},
        "sqlite": {"Version": "v1.64.0"},
    })
    readings = WALifecycle().poll_bridge_currency(
        root, transport=send)
    by = {r.component: r for r in readings}
    assert by[Component.BAILEYS].update_available
    assert by[Component.BAILEYS].breaking  # 6 -> 7
    assert by[Component.BAILEYS].current == "6.7.24"  # from pins
    assert by[Component.WHATSMEOW].update_available
    assert by[Component.SQLITE].latest == "v1.64.0"

    offline = poll_bridge_currency(
        root, transport=_transport(
            {"registry": OSError("offline"),
             "proxy": OSError("offline")}))
    assert all(r.error.startswith("radar_offline:")
               for r in offline)
    assert not any(r.update_available for r in offline)


# ── dependency update leg ─────────────────────────────────────────

def test_update_leg_moves_pins_with_proxy_on(tmp_path):
    root = _fake_repo(tmp_path)
    runner = FakeRunner(root)
    report = update_bridge_dependencies(
        root, runner=runner, env=_env(tmp_path),
        targets={"baileys": "7.3.0", "whatsmeow": NEW_WHATSMEOW,
                 "sqlite": "v1.64.0"})
    assert report.ok and report.action == "updated", report.render()
    pins = bridge_pins(root)
    assert (pins.baileys, pins.whatsmeow, pins.sqlite) == \
        ("7.3.0", NEW_WHATSMEOW, "v1.64.0")
    go_get = [c for c in runner.calls if c[0][1:2] == ["get"]]
    assert go_get and go_get[0][1]["GOPROXY"] != "off"
    assert f"go.mau.fi/whatsmeow@{NEW_WHATSMEOW}" in go_get[0][0]
    npm = [c for c in runner.calls if c[0][1:2] == ["install"]]
    assert "--save-exact" in npm[0][0]
    assert "@whiskeysockets/baileys@7.3.0" in npm[0][0]
    # Rollback backup of the old pins is kept.
    backup = (root / "bridge" / "bin" / ".pins-backup"
              / "bridge" / "gobridge" / "go.mod")
    assert OLD_WHATSMEOW in backup.read_text()


def test_update_leg_failure_rolls_pins_back_byte_for_byte(tmp_path):
    root = _fake_repo(tmp_path)
    before = {rel: (root / rel).read_bytes()
              for rel in ("bridge/package.json",
                          "bridge/package-lock.json",
                          "bridge/gobridge/go.mod",
                          "bridge/gobridge/go.sum")}
    runner = FakeRunner(root, fail=("install",))
    report = update_bridge_dependencies(
        root, runner=runner, env=_env(tmp_path),
        targets={"baileys": "7.3.0", "whatsmeow": NEW_WHATSMEOW})
    assert not report.ok
    assert "rolled back" in report.detail
    for rel, blob in before.items():
        assert (root / rel).read_bytes() == blob, rel


def test_update_leg_dry_run_touches_nothing(tmp_path):
    root = _fake_repo(tmp_path)
    runner = FakeRunner(root)
    report = update_bridge_dependencies(
        root, runner=runner, env=_env(tmp_path), dry_run=True)
    assert report.ok and report.action == "check"
    assert runner.calls == []
    assert bridge_pins(root).baileys == "6.7.24"


# ── plain-word update ─────────────────────────────────────────────

def test_plain_word_update_end_to_end(tmp_path):
    root = _fake_repo(tmp_path)
    runner = FakeRunner(root)
    send = _transport({
        "registry.npmjs.org": {"version": "7.3.0"},
        "whatsmeow": {"Version": NEW_WHATSMEOW},
        "sqlite": {"Version": "v1.64.0"},
    })
    restarts = []
    report = plain_word_bridge_update(
        root, runner=runner, env=_env(tmp_path), transport=send,
        restart=lambda: restarts.append(True))
    assert report.ok, report.render()
    assert report.action == "updated"
    assert restarts == [True]
    assert not report.restart_needed
    assert "updated and restarted" in report.plain_verdict
    assert "7.3.0" in report.plain_verdict
    # Pins moved, binary rebuilt against them, Node rung current.
    assert bridge_pins(root).baileys == "7.3.0"
    assert assess_bridge(root, runner=runner).current
    assert report.node_assessment.current
    # The rebuild itself stayed offline.
    builds = [c for c in runner.calls
              if "build" in c[0] and "-o" in c[0]]
    assert builds and all(c[1]["GOPROXY"] == "off" for c in builds)


def test_plain_word_update_offline_radar_still_rebuilds(tmp_path):
    root = _fake_repo(tmp_path, installed="6.7.18")
    runner = FakeRunner(root)
    send = _transport({"registry": OSError("offline"),
                       "proxy": OSError("offline")})
    report = plain_word_bridge_update(
        root, runner=runner, env=_env(tmp_path), transport=send)
    assert report.ok, report.render()
    assert any("radar_offline" in s for s in report.steps)
    # npm ci repaired the stale install; restart verdict is plain.
    assert report.node_assessment.current
    assert report.restart_needed
    assert "restart" in report.plain_verdict
    assert "say 'update'" not in report.plain_verdict


def test_plain_word_update_already_current(tmp_path):
    root = _fake_repo(tmp_path, baileys="7.3.0", installed="7.3.0",
                      whatsmeow=NEW_WHATSMEOW, sqlite="v1.64.0")
    runner = FakeRunner(root, whatsmeow=NEW_WHATSMEOW)
    assert wbr.rebuild_bridge(root, runner=runner,
                              env=_env(tmp_path)).ok
    send = _transport({
        "registry.npmjs.org": {"version": "7.3.0"},
        "whatsmeow": {"Version": NEW_WHATSMEOW},
        "sqlite": {"Version": "v1.64.0"},
    })
    report = plain_word_bridge_update(
        root, runner=runner, env=_env(tmp_path), transport=send)
    assert report.ok, report.render()
    assert not report.restart_needed
    assert "already current" in report.plain_verdict


# ── bridge_artifacts currency surface ─────────────────────────────

def test_repin_records_bridge_pins_and_card_names_currency(tmp_path):
    root = _fake_repo(tmp_path)
    for name in ("whatsapp-bridge-linux", "whatsapp-bridge.exe",
                 "desktop-bridge-linux", "desktop-bridge.exe"):
        (root / "bridge" / "bin" / name).write_bytes(b"BIN" * 32)
    (root / "bridge" / "desktopbridge").mkdir(exist_ok=True)
    (root / "bridge" / "desktopbridge" / "main.go").write_text(
        "package main\n")
    manifest = ba.repin(root, tag="bridge-2026.12.25.1")
    assert manifest["bridge_pins"]["baileys"] == "6.7.24"
    assert manifest["bridge_pins"]["whatsmeow"] == OLD_WHATSMEOW
    card = ba.setup_card("whatsapp", root, manifest, "test")
    assert "currency" in card and "update" in card["currency"]


def test_present_binary_names_stale_release_pin(tmp_path):
    root = _fake_repo(tmp_path)
    (root / "bridge" / "ARTIFACTS.json").write_text(json.dumps({
        "schema": 1, "repo": "Oluwacutyp/nomorals-2.0",
        "tag": "bridge-x", "status": "published",
        "bridge_pins": {"whatsmeow": "v0.0.0-20250101000000-old"},
        "artifacts": {}}))
    report = ba.ensure_artifact("whatsapp", root)
    assert report.ok and report.action == "found"
    assert any("stale artifact" in s for s in report.steps)
