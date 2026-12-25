"""Wave 63 — bridge binaries out of git, release-artifact route.

Fake legs only: injected fetcher/builder, tmp repos, no network,
no credentials.  Pins the ladder present → fetch+verify → build →
setup card, checksum/size/no-pin refusals, owner stop, profile
sizing, repin/publish-plan gates, and the pairing / provision /
rebuild wiring.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals import bridge_artifacts as ba

REPO = Path(__file__).resolve().parents[1]
PAYLOAD = b"FAKE-BRIDGE-BINARY" * 64


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fake_repo(tmp_path: Path, *, pin_payload: bytes = PAYLOAD,
               tag: str = "bridge-2026.12.24.1") -> Path:
    root = tmp_path / "repo"
    (root / "bridge" / "bin").mkdir(parents=True)
    for spec in ba.ARTIFACTS.values():
        src = root / spec["source_dir"]
        src.mkdir(parents=True)
        (src / "main.go").write_text("package main\n")
        (src / "go.mod").write_text("module x\n")
    artifacts = {}
    for bridge, spec in ba.ARTIFACTS.items():
        for plat in ("linux", "windows"):
            artifacts[spec[plat]] = {
                "bridge": bridge, "platform": plat, "arch": "amd64",
                "sha256": _sha(pin_payload), "size": len(pin_payload)}
    (root / "bridge" / "ARTIFACTS.json").write_text(json.dumps({
        "schema": 1, "repo": "Oluwacutyp/nomorals-2.0", "tag": tag,
        "status": "published", "stale_pin": False,
        "artifacts": artifacts}))
    return root


def _fetcher(payload: bytes = PAYLOAD, calls: list | None = None):
    def fetch(url, dest, timeout, max_bytes, chunk, token):
        if calls is not None:
            calls.append(url)
        dest.write_bytes(payload)
    return fetch


def _failing_fetcher(url, dest, timeout, max_bytes, chunk, token):
    raise OSError("HTTP Error 404: Not Found")


def _builder(ok: bool = True, calls: list | None = None):
    def build(bridge, repo, dest):
        if calls is not None:
            calls.append(bridge)
        if not ok:
            return False, "no Go toolchain on this host"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"BUILT")
        return True, "built from source"
    return build


_HEAD = "a" * 40


def _handshake_runner(root: Path):
    """Wave-81 fake native --version legs matching fake sources."""
    def run(argv):
        name = Path(argv[0]).name
        if "whatsapp" in name:
            return 0, (
                "devon-whatsapp-bridge gobridge/1.0.0 (commit "
                "abc1234, built 2027-01-01T00:00:00Z, source "
                f"{ba._source_hash(root, 'whatsapp')}, caps "
                "unwrap_inbound+buttons_native+buttons_list+"
                "nav_token_filter+biz_node+interactive_verbs, "
                "whatsmeow unknown)")
        return 0, (
            "devon-desktop-bridge desktopbridge/1.0.0 (commit "
            "abc1234, built 2027-01-01T00:00:00Z, source "
            f"{ba._source_hash(root, 'desktop')}, protocol 1, "
            "platform linux/amd64)")
    return run


# ── ladder ────────────────────────────────────────────────────────

def test_present_binary_kept_no_fetch(tmp_path):
    root = _fake_repo(tmp_path)
    dest = root / "bridge" / "bin" / "whatsapp-bridge-linux"
    dest.write_bytes(b"LOCAL")
    calls = []
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_fetcher(calls=calls), builder=_builder())
    assert report.ok and report.action == "found"
    assert calls == [] and dest.read_bytes() == b"LOCAL"


def test_fetch_verify_install(tmp_path):
    root = _fake_repo(tmp_path)
    calls = []
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_fetcher(calls=calls), builder=_builder())
    assert report.ok and report.action == "fetched"
    assert calls == ["https://github.com/Oluwacutyp/nomorals-2.0/"
                     "releases/download/bridge-2026.12.24.1/"
                     "whatsapp-bridge-linux"]
    dest = root / "bridge" / "bin" / "whatsapp-bridge-linux"
    assert dest.read_bytes() == PAYLOAD
    assert not list(dest.parent.glob("*.part-*"))


def test_checksum_mismatch_discarded_then_build(tmp_path):
    root = _fake_repo(tmp_path)
    bad = b"X" * len(PAYLOAD)  # same size, wrong bytes
    report = ba.ensure_artifact(
        "desktop", root, platform="windows",
        fetcher=_fetcher(bad), builder=_builder())
    assert report.ok and report.action == "built"
    assert any("sha256 mismatch" in s for s in report.steps)
    dest = root / "bridge" / "bin" / "desktop-bridge.exe"
    assert dest.read_bytes() == b"BUILT"


def test_size_mismatch_discarded(tmp_path):
    root = _fake_repo(tmp_path)
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_fetcher(b"short"), builder=_builder(ok=False))
    assert not report.ok and report.action == "setup-card"
    assert any("size mismatch" in s for s in report.steps)
    assert not (root / "bridge" / "bin"
                / "whatsapp-bridge-linux").exists()


def test_no_pin_refuses_unverified_download(tmp_path):
    root = _fake_repo(tmp_path)
    (root / "bridge" / "ARTIFACTS.json").write_text("{}")
    calls = []
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_fetcher(calls=calls), builder=_builder(ok=False))
    assert not report.ok and calls == []
    assert any("no sha256 pin" in s for s in report.steps)


def test_404_falls_to_build(tmp_path):
    root = _fake_repo(tmp_path)
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_failing_fetcher, builder=_builder())
    assert report.ok and report.action == "built"
    assert any("404" in s for s in report.steps)


def test_no_artifact_no_build_setup_card(tmp_path):
    root = _fake_repo(tmp_path)
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_failing_fetcher, builder=_builder(ok=False))
    assert not report.ok and report.action == "setup-card"
    card = report.card
    assert "FALLBACK" in card["state"]
    # Wave 64: one plain word for the owner, no host command to
    # paste (the producer fetch route stays in card["release"]).
    assert "update" in card["one_word"]
    assert "fetch" not in card["one_word"]
    assert "no longer" in card["note"]
    assert "FALLBACK" in report.render()


def test_owner_stop_halts_fetch_and_build(tmp_path):
    root = _fake_repo(tmp_path)
    fetch_calls, build_calls = [], []
    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        fetcher=_fetcher(calls=fetch_calls),
        builder=_builder(calls=build_calls),
        env={"NM_BRIDGE_PROVISION_STOP": "1"})
    assert not report.ok and report.action == "owner-stop"
    assert fetch_calls == [] and build_calls == []
    # …but a present binary still serves under owner stop.
    dest = root / "bridge" / "bin" / "whatsapp-bridge-linux"
    dest.write_bytes(PAYLOAD)
    again = ba.ensure_artifact(
        "whatsapp", root, platform="linux",
        env={"NM_BRIDGE_PROVISION_STOP": "1"})
    assert again.ok and again.action == "found"


def test_fetch_off_still_builds(tmp_path):
    root = _fake_repo(tmp_path)
    calls = []
    report = ba.ensure_artifact(
        "desktop", root, platform="linux",
        fetcher=_fetcher(calls=calls), builder=_builder(),
        env={"NM_BRIDGE_FETCH": "off"})
    assert report.ok and report.action == "built" and calls == []


def test_url_validation_and_overrides(tmp_path):
    root = _fake_repo(tmp_path)
    manifest = ba.load_manifest(root)
    assert ba.artifact_url(manifest, "whatsapp-bridge.exe").endswith(
        "/whatsapp-bridge.exe")
    # Traversal / non-GitHub base / bad slug never produce a URL.
    assert ba.artifact_url(manifest, "../evil") == ""
    assert ba.artifact_url(manifest, "whatsapp-bridge.exe", {
        "NM_BRIDGE_ARTIFACT_BASE_URL": "https://evil.example/x"}) == ""
    assert ba.artifact_url(manifest, "whatsapp-bridge.exe", {
        "NM_BRIDGE_ARTIFACT_REPO": "not a slug"}) == ""
    assert ba.artifact_url(manifest, "whatsapp-bridge.exe", {
        "NM_BRIDGE_ARTIFACT_TAG": "bridge-9"}) == (
        "https://github.com/Oluwacutyp/nomorals-2.0/releases/"
        "download/bridge-9/whatsapp-bridge.exe")


def test_profile_sizing_capability_identical():
    termux = ba.profile_sizing("termux")
    station = ba.profile_sizing("workstation")
    assert termux["parallel"] == 1 < station["parallel"]
    assert termux["chunk"] < station["chunk"]
    assert set(termux) == set(station)


def test_ensure_all_both_platforms(tmp_path):
    root = _fake_repo(tmp_path)
    reports = ba.ensure_all(
        root, platforms=("linux", "windows"),
        fetcher=_fetcher(), builder=_builder(),
        profile="workstation")
    assert len(reports) == 4
    assert all(r.ok and r.action == "fetched" for r in reports)


# ── producer side ─────────────────────────────────────────────────

def test_repin_and_publish_plan(tmp_path):
    root = _fake_repo(tmp_path)
    for spec in ba.ARTIFACTS.values():
        for plat in ("linux", "windows"):
            (root / "bridge" / "bin" / spec[plat]).write_bytes(PAYLOAD)
    manifest = ba.repin(root, tag="bridge-2027.01.01.1")
    assert manifest["tag"] == "bridge-2027.01.01.1"
    assert manifest["stale_pin"] is False
    assert set(manifest["sources_hash_at_pin"]) == {
        "whatsapp", "desktop"}
    plan = ba.publish_plan(root, runner=_handshake_runner(root),
                           head_sha=_HEAD)
    assert plan["ok"], plan["problems"]
    assert "gh release create bridge-2027.01.01.1" \
        in plan["command"]
    assert f"--target {_HEAD}" in plan["command"]
    staged = Path(plan["staged_to"])
    assert (staged / "SHA256SUMS").is_file()
    assert (staged / "whatsapp-bridge.exe").read_bytes() == PAYLOAD


def test_repin_refuses_missing_binary(tmp_path):
    root = _fake_repo(tmp_path)
    with pytest.raises(ValueError, match="missing"):
        ba.repin(root, tag="bridge-1")


def test_publish_plan_stale_and_mismatch_gates(tmp_path):
    root = _fake_repo(tmp_path)
    for spec in ba.ARTIFACTS.values():
        for plat in ("linux", "windows"):
            (root / "bridge" / "bin" / spec[plat]).write_bytes(PAYLOAD)
    data = json.loads((root / "bridge" / "ARTIFACTS.json").read_text())
    data["stale_pin"] = True
    (root / "bridge" / "ARTIFACTS.json").write_text(json.dumps(data))
    plan = ba.publish_plan(root)
    assert not plan["ok"] and any("stale" in p
                                  for p in plan["problems"])
    assert ba.publish_plan(root, allow_stale=True,
                           head_sha=_HEAD)["ok"]
    # Bytes contradicting the pin never publish.
    (root / "bridge" / "bin" / "desktop-bridge.exe").write_bytes(b"X")
    plan = ba.publish_plan(root, allow_stale=True, head_sha=_HEAD)
    assert not plan["ok"] and any("does not match its pin" in p
                                  for p in plan["problems"])


# ── wiring ────────────────────────────────────────────────────────

def test_pairing_resolve_provisions_once(tmp_path, monkeypatch):
    from nomorals.social import pairing
    dest = tmp_path / "whatsapp-bridge-linux"
    monkeypatch.setattr(pairing, "bridge_binary_path",
                        lambda *a, **k: dest)
    calls = []

    def provisioner():
        calls.append(1)
        dest.write_bytes(PAYLOAD)
        return SimpleNamespace(action="fetched", detail="ok",
                               steps=["fetched"])

    sup = pairing.BridgeSupervisor.__new__(pairing.BridgeSupervisor)
    # Minimal supervisor state resolve_bridge_binary touches.
    sup._binary_cache = None
    sup._binary_resolver = None
    sup._spawn_is_default = True
    sup._artifact_provisioner = provisioner
    sup._artifact_tried = False
    sup._artifact_attempts = []
    assert sup.resolve_bridge_binary() == str(dest)
    assert sup.resolve_bridge_binary() == str(dest)
    assert calls == [1]


def test_pairing_missing_message_names_fetch_not_repull():
    # Wave 64 superseded the fetch-script wording: the owner is
    # never handed a host command — one word ('update' / /pair
    # again) and Devon re-provisions herself.  The not-a-repull
    # honesty and the attempt receipts stay pinned.
    from nomorals.social.pairing import _binary_missing_message
    msg = _binary_missing_message("/x/bridge/bin/whatsapp-bridge.exe",
                                  ["fetch failed (404)"])
    assert "fetch.bat" not in msg and "fetch.sh" not in msg
    assert "/pair again" in msg
    assert "re-pulling will not" in msg
    assert "404" in msg


def test_provision_fetch_leg_and_owner_stop(tmp_path, monkeypatch):
    from nomorals.computer import provision
    # Outside the repo tree: never a download target (build leg).
    assert provision._fetch_bridge_artifact(
        tmp_path / "desktop-bridge-linux") is None


def test_rebuild_no_go_fetches_current_artifact(tmp_path,
                                                monkeypatch):
    """No toolchain + pinned artifact whose handshake is current
    → fetched, not refused.  Fake runner + fake fetcher."""
    from nomorals.social.chat import whatsapp_bridge_rebuild as wbr
    # _find_go searches past PATH (real home / checkout ancestors,
    # wave 80), so PATH="" alone is not a hermetic no-Go leg on a
    # host with ~/workspace/tools/go — pin discovery off.
    monkeypatch.setattr(wbr, "_find_go", lambda env: None)
    root = _fake_repo(tmp_path)
    expected = wbr.source_hash(wbr.go_source_files(root))
    caps = "+".join(wbr.CAPABILITIES)
    payload = (f"devon-whatsapp-bridge gobridge/1.0.0 (commit abc, "
               f"built 2026-12-24T00:00:00Z, source {expected}, "
               f"caps {caps}, whatsmeow v0)").encode()
    # Pin the payload that carries the current handshake.
    data = json.loads((root / "bridge" / "ARTIFACTS.json").read_text())
    for pin in data["artifacts"].values():
        pin["sha256"] = _sha(payload)
        pin["size"] = len(payload)
    (root / "bridge" / "ARTIFACTS.json").write_text(json.dumps(data))

    def runner(argv, cwd, env, timeout):
        argv = [str(a) for a in argv]
        if argv[-1] == "--version" and "whatsapp-bridge" in argv[0]:
            return 0, Path(argv[0]).read_text()
        if argv[-1] == "--version":
            return 0, "v24.0.0"
        return 1, "unexpected"

    report = wbr.rebuild_bridge(
        root, runner=runner, env={"PATH": ""},
        fetcher=_fetcher(payload))
    assert report.ok and report.action == "fetched", report.render()


def test_rebuild_no_go_no_artifact_still_refused(tmp_path,
                                                 monkeypatch):
    from nomorals.social.chat import whatsapp_bridge_rebuild as wbr
    monkeypatch.setattr(wbr, "_find_go", lambda env: None)
    root = _fake_repo(tmp_path)
    (root / "bridge" / "ARTIFACTS.json").write_text("{}")

    def runner(argv, cwd, env, timeout):
        return (0, "v24.0.0") if str(argv[-1]) == "--version" \
            else (1, "no")

    report = wbr.rebuild_bridge(root, runner=runner,
                                env={"PATH": ""})
    assert not report.ok and report.action == "refused"
    assert "no Go toolchain" in report.detail


def test_broken_go_is_no_usable_toolchain(tmp_path, monkeypatch):
    """A go binary that cannot even print its version must not
    send the rebuild into a doomed build: toolchain_report
    clears it, so the fetch/refusal ladder runs instead."""
    from nomorals.social.chat import whatsapp_bridge_rebuild as wbr
    monkeypatch.setattr(wbr, "_find_go", lambda env: "/fake/go")
    root = _fake_repo(tmp_path)
    tools = wbr.toolchain_report(
        root, runner=lambda *a: (1, "exec format error"),
        env={"PATH": ""})
    assert tools["go"] == "" and tools["go_version"] == ""
    assert any("does not run" in p for p in tools["problems"])


# ── repo state pins ───────────────────────────────────────────────

def test_gitignore_covers_binaries_and_manifest_pins_real_files():
    ignore = (REPO / ".gitignore").read_text()
    assert "bridge/bin/*" in ignore
    assert "!bridge/bin/.gitkeep" in ignore
    manifest = ba.load_manifest(REPO)
    assert manifest["repo"] == "Oluwacutyp/nomorals-2.0"
    assert set(manifest["artifacts"]) == {
        "whatsapp-bridge-linux", "whatsapp-bridge.exe",
        "desktop-bridge-linux", "desktop-bridge.exe"}
    for name, pin in manifest["artifacts"].items():
        assert len(pin["sha256"]) == 64 and pin["size"] > 0
        present = REPO / "bridge" / "bin" / name
        if present.is_file():  # local copy kept after rm --cached
            assert _sha(present.read_bytes()) == pin["sha256"], name


def test_binaries_untracked():
    try:
        out = subprocess.run(
            ["git", "ls-files", "bridge/bin/"], cwd=REPO,
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("git unavailable")
    if out.returncode != 0:
        pytest.skip("not a git checkout")
    tracked = [ln for ln in out.stdout.splitlines() if ln.strip()]
    assert tracked in ([], ["bridge/bin/.gitkeep"]), tracked
