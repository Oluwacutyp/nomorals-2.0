"""WhatsApp bridge rebuild pipeline — Devon self-provisions her bridge.

Wave 49.  The live bug behind this module: the committed Go bridge
binary in ``bridge/bin/`` was built 2026-11-23 (commit ``99fb54ce``)
while the bridge *sources* kept moving (button pagination, the
wave-48 ``wa_page`` nav-token filter, …).  Nothing detected the
drift: the supervisor's ``--version`` probe only proved the binary
*ran*, and the program marker (``gobridge/1.0.0``) is identical in
every build, so a stale binary verified exactly like a current one
and served plain-text degradations the sources no longer produce.

The contract this module owns:

* **Source hash** — a deterministic sha256 over the exact inputs of
  each bridge (Go: ``bridge/gobridge/*.go`` non-test + ``go.mod`` /
  ``go.sum``; Node: ``bridge/*.mjs`` + ``package.json``), computed
  as ``name \\0 bytes \\0`` per file in sorted order.  The Go build
  stamps it via ``-ldflags -X main.bridgeSourceHash=…``; the Node
  bridge computes the same hash over its own files at startup.
  Both report it in the status build block and (Go) ``--version``,
  alongside capability flags (``buttons_native``, ``buttons_list``,
  ``nav_token_filter``, ``biz_node``).
* **Stale detection** — :func:`assess_bridge` compares the running /
  on-disk binary's reported source hash + capabilities against the
  sources on disk.  A binary with no source stamp (every pre-wave-49
  build) is stale by definition: it cannot prove it carries the
  current sources.
* **Rebuild** — :func:`rebuild_bridge` checks the toolchain (Go,
  Node ≥ 20), syntax-checks every Node bridge, builds BOTH Go
  binaries (linux + windows) into a staging dir with commit / built
  / source-hash stamps, verifies the staged native binary's
  ``--version`` handshake (source hash matches, capabilities
  present), then atomically swaps the pair into ``bridge/bin/``
  (``os.replace``), keeping the previous pair as a rollback backup
  and writing ``bridge/bin/bridge-manifest.json`` (source hash,
  commit, per-binary sha256) atomically.  Any failure before or
  during the swap rolls back to the previous pair — a half-swapped
  bridge is never left behind.  No network: ``GOPROXY=off`` (module
  cache only); ``npm ci`` runs only when explicitly requested.
* **Rollback** — :func:`rollback_bridge` restores the backed-up pair
  and manifest.

Wave 76 (bridge currency): the pins had drifted a full major
behind upstream (Baileys 6.7.24 while 7.3.0 was latest, whatsmeow
pinned 2026-11-02) and nothing anywhere compared pin, installed,
running, and latest.  Now: :func:`bridge_pins` is the single-source
registry (parsed from ``bridge/package.json`` +
``bridge/gobridge/go.mod`` — never a hardcoded duplicate) exposed
to the radar (``wa_lifecycle.poll_bridge_currency``) and the
handshake; :func:`assess_bridge` is also stale when the binary's
handshake whatsmeow differs from the ``go.mod`` pin;
:func:`assess_node_bridge` covers the Node rung (installed Baileys
vs pin, lockfile vs pin, Node ≥ 20 floor); the dependency-update
leg (:func:`update_bridge_dependencies`) is the one explicit
network step — ``go get …@latest`` / ``npm install --save-exact``
with the old pins backed up and restored byte-for-byte on any
failure, because the rebuild itself stays ``GOPROXY=off``; and
:func:`plain_word_bridge_update` is what the owner's plain word
"update" runs for the bridge: currency check → pin update when
the radar shows newer → rebuild + ``npm ci`` → a restart verdict
in plain words, no decorative commands.

Devon calls :func:`ensure_bridge_current` (self-provisioning: stale
→ rebuild; toolchain missing → wave-63 release-artifact fetch
(``nomorals.bridge_artifacts``, sha256-pinned in
``bridge/ARTIFACTS.json`` — the binaries are no longer committed
to git), then a named, honest refusal, never a silent stale
serve).  Humans / scripts use the CLI::

    python -m nomorals.social.chat.whatsapp_bridge_rebuild [--check]
        [--dry-run] [--rollback] [--install-deps] [--repo PATH]

or ``bridge/rebuild.sh`` / ``bridge/rebuild.bat``.  Restarting a
running bridge onto the new binary stays the supervisor's job —
this module swaps files, it never kills a live session holder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

__all__ = [
    "CAPABILITIES",
    "MANIFEST_NAME",
    "NODE_FLOOR",
    "BridgeAssessment",
    "BridgePins",
    "NodeBridgeAssessment",
    "RebuildReport",
    "Runner",
    "assess_bridge",
    "assess_node_bridge",
    "bridge_binary_name",
    "bridge_pins",
    "ensure_bridge_current",
    "go_source_files",
    "node_source_files",
    "parse_version_string",
    "plain_word_bridge_update",
    "rebuild_bridge",
    "rollback_bridge",
    "source_hash",
    "toolchain_report",
    "update_bridge_dependencies",
]

#: Baileys 7's floor (and ``bridge/package.json`` engines): a Node
#: older than this cannot run the current Node bridge, whatever an
#: older engines line in a stale checkout claims.
NODE_FLOOR = 20

#: Capability flags every current bridge must report in its build
#: block / --version handshake.  A bridge missing any of them
#: predates the fix it names and is stale.
CAPABILITIES = (
    "unwrap_inbound",
    "buttons_native",
    "buttons_list",
    "nav_token_filter",
    "biz_node",
    "interactive_verbs",
)

MANIFEST_NAME = "bridge-manifest.json"
_BACKUP_DIR = ".backup"
_STAGING_PREFIX = ".staging-"

# Runner(argv, cwd, env, timeout) -> (returncode, combined_output).
# Injectable so tests drive the whole pipeline with fake legs —
# no real Go/Node builds, no network, no WhatsApp traffic.
Runner = Callable[[Sequence[str], Path | None, Mapping[str, str], float],
                  tuple[int, str]]


def _default_runner(argv: Sequence[str], cwd: Path | None,
                    env: Mapping[str, str], timeout: float,
                    ) -> tuple[int, str]:
    try:
        done = subprocess.run(
            list(argv), cwd=str(cwd) if cwd else None,
            env=dict(env), capture_output=True, text=True,
            timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - the failure is the answer
        return 1, f"{type(exc).__name__}: {exc}"
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def repo_root_default() -> Path:
    return Path(__file__).resolve().parents[3]


def bridge_binary_name(os_name: str | None = None) -> str:
    return "whatsapp-bridge.exe" if (os_name or os.name) == "nt" \
        else "whatsapp-bridge-linux"


# ── source hashing ────────────────────────────────────────────────

def go_source_files(repo: Path) -> list[Path]:
    """The exact inputs of the Go binary (tests excluded — they do
    not change the binary)."""
    gobridge = repo / "bridge" / "gobridge"
    files = [p for p in sorted(gobridge.glob("*.go"))
             if not p.name.endswith("_test.go")]
    for name in ("go.mod", "go.sum"):
        if (gobridge / name).is_file():
            files.append(gobridge / name)
    return files


def node_source_files(repo: Path) -> list[Path]:
    bridge = repo / "bridge"
    files = sorted(bridge.glob("*.mjs"))
    if (bridge / "package.json").is_file():
        files.append(bridge / "package.json")
    return files


def source_hash(files: Sequence[Path]) -> str:
    """Deterministic hash: ``name \\0 bytes \\0`` per file, sorted
    by name.  The Node bridge computes the identical digest over
    its own file set at startup (whatsapp-bridge.mjs
    ``bridgeSourceHash``) — keep the two in lockstep."""
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.name):
        digest.update(path.name.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ── pins registry (wave 76, single source) ────────────────────────
#
# The dependency pins live in exactly two files — bridge/package.json
# (Baileys + Node engines) and bridge/gobridge/go.mod (whatsmeow,
# sqlite, Go directive).  Everything that needs a pin (radar current
# side, handshake comparison, manifest, setup card) parses them
# here; a hardcoded copy anywhere else is how 6.7.24 stayed "current"
# while upstream shipped 7.3.0.

@dataclass
class BridgePins:
    """The pinned bridge dependencies, parsed — never duplicated."""

    baileys: str = ""          # exact version, range stripped
    baileys_spec: str = ""     # raw package.json spec, as written
    baileys_exact: bool = False
    node_floor: int = NODE_FLOOR
    whatsmeow: str = ""
    sqlite: str = ""
    go_version: str = ""       # go.mod `go` directive
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"baileys": self.baileys,
                "baileys_spec": self.baileys_spec,
                "baileys_exact": self.baileys_exact,
                "node_floor": self.node_floor,
                "whatsmeow": self.whatsmeow,
                "sqlite": self.sqlite,
                "go_version": self.go_version,
                "problems": list(self.problems)}


_EXACT_SPEC_RE = re.compile(r"^v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?$")
_GO_REQUIRE_RE = re.compile(
    r"^\s*(?P<module>[\w./~\-]+)\s+(?P<version>v\S+)", re.M)


def _parse_go_mod(text: str) -> tuple[str, dict[str, str]]:
    """(go directive, {module: version}) from go.mod text — both
    the ``require ( … )`` block and single-line ``require`` forms."""
    go_version = ""
    modules: dict[str, str] = {}
    in_block = False
    for line in text.splitlines():
        stripped = line.split("//", 1)[0].strip()
        if not stripped:
            continue
        if stripped.startswith("go ") and not in_block:
            go_version = stripped[3:].strip()
        elif stripped == "require (":
            in_block = True
        elif stripped == ")" and in_block:
            in_block = False
        elif stripped.startswith("require "):
            match = _GO_REQUIRE_RE.match(stripped[len("require "):])
            if match:
                modules[match.group("module")] = match.group("version")
        elif in_block:
            match = _GO_REQUIRE_RE.match(stripped)
            if match:
                modules[match.group("module")] = match.group("version")
    return go_version, modules


def bridge_pins(repo: Path | None = None) -> BridgePins:
    """Parse the pins registry from the two files that own it.

    Absent/unparseable files land in ``problems`` with the pin left
    empty — a missing pin is named, never invented, and consumers
    treat empty as "cannot compare" rather than "matches"."""
    root = Path(repo) if repo is not None else repo_root_default()
    pins = BridgePins()
    package_json = root / "bridge" / "package.json"
    package: Any = None
    try:
        package = json.loads(package_json.read_text())
    except Exception as exc:  # noqa: BLE001
        pins.problems.append(
            f"bridge/package.json unreadable ({type(exc).__name__})"
            " — Baileys pin unknown")
    if isinstance(package, dict):
        spec = str((package.get("dependencies") or {}).get(
            "@whiskeysockets/baileys") or "")
        pins.baileys_spec = spec
        pins.baileys_exact = bool(_EXACT_SPEC_RE.match(spec))
        pins.baileys = spec.lstrip("v^~>=< ").split(" ")[0] \
            if spec else ""
        if not spec:
            pins.problems.append(
                "no @whiskeysockets/baileys dependency in "
                "bridge/package.json")
        elif not pins.baileys_exact:
            pins.problems.append(
                f"Baileys spec {spec!r} is a range, not an exact "
                "pin — installed-vs-pin cannot be exact; the "
                "update leg re-pins with --save-exact")
        engines = str((package.get("engines") or {}).get("node")
                      or "")
        floor = re.search(r">=\s*(\d+)", engines)
        if floor:
            pins.node_floor = max(NODE_FLOOR, int(floor.group(1)))
    go_mod = root / "bridge" / "gobridge" / "go.mod"
    try:
        go_version, modules = _parse_go_mod(go_mod.read_text())
    except Exception as exc:  # noqa: BLE001
        pins.problems.append(
            f"bridge/gobridge/go.mod unreadable "
            f"({type(exc).__name__}) — whatsmeow/sqlite pins unknown")
        go_version, modules = "", {}
    pins.go_version = go_version
    pins.whatsmeow = modules.get("go.mau.fi/whatsmeow", "")
    pins.sqlite = modules.get("modernc.org/sqlite", "")
    if go_mod.is_file() and not pins.whatsmeow:
        pins.problems.append(
            "go.mau.fi/whatsmeow not required in "
            "bridge/gobridge/go.mod — handshake cannot be compared")
    if go_mod.is_file() and not pins.sqlite:
        pins.problems.append(
            "modernc.org/sqlite not required in "
            "bridge/gobridge/go.mod")
    return pins


def _installed_baileys(root: Path) -> str:
    try:
        data = json.loads(
            (root / "bridge" / "node_modules" / "@whiskeysockets"
             / "baileys" / "package.json").read_text())
    except Exception:  # noqa: BLE001 - absent reads as ""
        return ""
    return str(data.get("version") or "") if isinstance(data, dict) \
        else ""


def _locked_baileys(root: Path) -> str:
    try:
        data = json.loads(
            (root / "bridge" / "package-lock.json").read_text())
        entry = (data.get("packages") or {}).get(
            "node_modules/@whiskeysockets/baileys") or {}
    except Exception:  # noqa: BLE001
        return ""
    return str(entry.get("version") or "") \
        if isinstance(entry, dict) else ""


# ── version handshake ─────────────────────────────────────────────

_VERSION_RE = re.compile(
    r"devon-whatsapp-bridge\s+(?P<program>\S+)\s*"
    r"\(commit\s+(?P<commit>[^,]+),\s*built\s+(?P<built>[^,]+),"
    r"(?:\s*source\s+(?P<source>[0-9a-fA-F]+|unknown),)?"
    r"(?:\s*caps\s+(?P<caps>[^,)]+),)?"
    r"\s*whatsmeow\s+(?P<whatsmeow>[^)]+)\)")


def parse_version_string(text: str) -> dict[str, Any]:
    """Parse a bridge ``--version`` line into its handshake fields.
    ``{}`` when the line is not a bridge version string at all.
    Pre-wave-49 lines parse with ``source``/``caps`` empty — which
    is precisely how stale detection recognises them."""
    match = _VERSION_RE.search(text or "")
    if not match:
        return {}
    caps = [c.strip() for c in (match.group("caps") or "").split("+")
            if c.strip()]
    return {
        "program": match.group("program"),
        "commit": match.group("commit").strip(),
        "built": match.group("built").strip(),
        "source_hash": (match.group("source") or "").strip().lower(),
        "capabilities": caps,
        "whatsmeow": match.group("whatsmeow").strip(),
    }


@dataclass
class BridgeAssessment:
    """Is the on-disk Go bridge current with its sources?"""

    current: bool
    reasons: list[str] = field(default_factory=list)
    expected_source_hash: str = ""
    binary: str = ""
    handshake: dict[str, Any] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)
    pins: dict[str, Any] = field(default_factory=dict)

    def render(self) -> str:
        verdict = "current" if self.current else "STALE"
        lines = [f"bridge {verdict}: {self.binary}"]
        lines += [f"  - {r}" for r in self.reasons]
        return "\n".join(lines)


def _read_manifest(bin_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((bin_dir / MANIFEST_NAME).read_text())
    except Exception:  # noqa: BLE001 - absent/corrupt reads as {}
        return {}
    return data if isinstance(data, dict) else {}


def assess_bridge(repo: Path | None = None, *,
                  runner: Runner = _default_runner,
                  env: Mapping[str, str] | None = None,
                  os_name: str | None = None) -> BridgeAssessment:
    """Compare the committed Go binary against the sources on disk.

    Stale when: the binary is missing, does not run ``--version``,
    carries no source stamp (pre-wave-49), its source hash differs
    from the sources, a required capability is unreported, the
    manifest's recorded sha256 does not match the file (tampered /
    half-copied), or (wave 76) the handshake's whatsmeow differs
    from the ``go.mod`` pin — a binary built against another
    whatsmeow than the sources pin is stale even when its source
    hash was stamped by a tree whose go.mod has since moved.  The
    manifest is corroboration, never the sole proof — the binary's
    own handshake decides.
    """
    root = Path(repo) if repo is not None else repo_root_default()
    bin_dir = root / "bridge" / "bin"
    binary = bin_dir / bridge_binary_name(os_name)
    expected = source_hash(go_source_files(root))
    pins = bridge_pins(root)
    out = BridgeAssessment(current=False,
                           expected_source_hash=expected,
                           binary=str(binary),
                           manifest=_read_manifest(bin_dir),
                           pins=pins.to_dict())
    if not binary.is_file():
        out.reasons.append(
            "binary missing — Devon fetches the pinned release "
            "artifact or rebuilds from source on update")
        return out
    code, text = runner([str(binary), "--version"], None,
                        env or os.environ, 10.0)
    handshake = parse_version_string(text) if code == 0 else {}
    out.handshake = handshake
    if not handshake:
        out.reasons.append(
            f"--version handshake failed (exit {code}): "
            f"{text.strip()[:160] or 'no output'}")
        return out
    if not handshake["source_hash"]:
        out.reasons.append(
            "binary carries no source stamp (pre-wave-49 build, "
            f"commit {handshake['commit']}, built "
            f"{handshake['built']}) — cannot prove it matches "
            "the bridge sources")
    elif handshake["source_hash"] != expected:
        out.reasons.append(
            "source hash mismatch: binary "
            f"{handshake['source_hash'][:12]}… != sources "
            f"{expected[:12]}… (commit {handshake['commit']}, "
            f"built {handshake['built']})")
    missing = [c for c in CAPABILITIES
               if c not in handshake["capabilities"]]
    if missing:
        out.reasons.append(
            "capabilities unreported: " + ", ".join(missing))
    # Wave 76: handshake whatsmeow vs the go.mod pin.  Compared
    # only when both sides exist — an absent pin is a pins-registry
    # problem (named there), not proof of a match or a mismatch.
    running_whatsmeow = str(handshake.get("whatsmeow") or "").strip()
    if pins.whatsmeow and running_whatsmeow and \
            running_whatsmeow != pins.whatsmeow:
        out.reasons.append(
            f"whatsmeow mismatch: binary built against "
            f"{running_whatsmeow}, bridge/gobridge/go.mod pins "
            f"{pins.whatsmeow} — rebuild on update")
    recorded_pins = out.manifest.get("pins") or {}
    if isinstance(recorded_pins, dict) and pins.whatsmeow and \
            recorded_pins.get("whatsmeow") and \
            recorded_pins["whatsmeow"] != pins.whatsmeow:
        out.reasons.append(
            "manifest pins whatsmeow "
            f"{recorded_pins['whatsmeow']} != go.mod pin "
            f"{pins.whatsmeow} (binary predates the pin move)")
    recorded = (out.manifest.get("binaries") or {}).get(binary.name)
    if isinstance(recorded, dict) and recorded.get("sha256"):
        if recorded["sha256"] != _file_sha256(binary):
            out.reasons.append(
                "manifest sha256 does not match the binary file "
                "(damaged or half-copied)")
    out.current = not out.reasons
    if out.current:
        out.reasons.append(
            f"source {expected[:12]}…, commit "
            f"{handshake['commit']}, built {handshake['built']}, "
            "all capabilities reported"
            + (f", whatsmeow {running_whatsmeow} matches the "
               "go.mod pin" if pins.whatsmeow else ""))
    return out


@dataclass
class NodeBridgeAssessment:
    """Is the Node bridge rung current: installed Baileys, lockfile
    and Node itself against the pins registry?"""

    current: bool
    reasons: list[str] = field(default_factory=list)
    pin: str = ""
    installed: str = ""
    locked: str = ""
    node_version: str = ""
    node_floor: int = NODE_FLOOR

    def render(self) -> str:
        verdict = "current" if self.current else "STALE"
        lines = [f"node bridge {verdict}: baileys pin "
                 f"{self.pin or '?'} installed "
                 f"{self.installed or 'none'} node "
                 f"{self.node_version or '?'} "
                 f"(floor >={self.node_floor})"]
        lines += [f"  - {r}" for r in self.reasons]
        return "\n".join(lines)


def assess_node_bridge(repo: Path | None = None, *,
                       runner: Runner = _default_runner,
                       env: Mapping[str, str] | None = None,
                       ) -> NodeBridgeAssessment:
    """Wave 76 Node-rung assessment.  Stale when Baileys is not
    installed, the installed version differs from the
    ``package.json`` pin, the lockfile resolves a different
    Baileys than the pin (``npm ci`` would install the wrong one),
    Node is missing, or Node is below the floor (≥20 for Baileys
    7, or the engines floor when higher)."""
    root = Path(repo) if repo is not None else repo_root_default()
    environ = dict(env or os.environ)
    pins = bridge_pins(root)
    out = NodeBridgeAssessment(
        current=False, pin=pins.baileys,
        installed=_installed_baileys(root),
        locked=_locked_baileys(root), node_floor=pins.node_floor)
    if not pins.baileys:
        out.reasons.append(
            "no Baileys pin readable from bridge/package.json — "
            "currency cannot be proven")
    elif not out.installed:
        out.reasons.append(
            f"Baileys {pins.baileys} pinned but not installed "
            "(bridge/node_modules absent) — npm ci on update")
    elif out.installed != pins.baileys:
        out.reasons.append(
            f"installed Baileys {out.installed} != package.json "
            f"pin {pins.baileys} — npm ci on update")
    if pins.baileys and out.locked and out.locked != pins.baileys:
        out.reasons.append(
            f"package-lock resolves Baileys {out.locked} != pin "
            f"{pins.baileys} — lockfile out of sync, npm ci would "
            "install the wrong version")
    node = shutil.which("node", path=environ.get("PATH"))
    if not node:
        out.reasons.append(
            "no Node.js on PATH — the Node bridge cannot run here")
    else:
        code, text = runner([node, "--version"], None, environ, 10.0)
        out.node_version = text.strip() if code == 0 else ""
        major = re.match(r"v(\d+)", out.node_version)
        if not major:
            out.reasons.append(
                f"node --version unreadable: {text.strip()[:80]!r}")
        elif int(major.group(1)) < pins.node_floor:
            out.reasons.append(
                f"node {out.node_version} < {pins.node_floor} "
                "(Baileys 7 / bridge engines floor) — the Node "
                "bridge needs a newer Node")
    out.current = not out.reasons
    if out.current:
        out.reasons.append(
            f"Baileys {out.installed} installed and locked, node "
            f"{out.node_version} >= {pins.node_floor}")
    return out


# ── toolchain ─────────────────────────────────────────────────────

def _find_go(env: Mapping[str, str]) -> str | None:
    found = shutil.which("go", path=env.get("PATH"))
    if found:
        return found
    # Same search as computer.provision.find_go: a redirected
    # $HOME (sandbox/service env) must not hide the toolchain in
    # the account's real home or beside the checkout's ancestors.
    homes = [Path(env["HOME"]).expanduser()] if env.get("HOME") \
        else [Path.home()]
    try:
        import pwd

        homes.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except Exception:  # noqa: BLE001 — no passwd entry (Windows)
        pass
    roots = [home / "workspace" / "tools" / "go" for home in homes]
    roots.extend(ancestor / "tools" / "go"
                 for ancestor in repo_root_default().parents)
    roots.extend([Path("/usr/local/go"), Path("/opt/go")])
    if env.get("GOROOT"):
        roots.insert(0, Path(env["GOROOT"]).expanduser())
    for root in roots:
        exe = root / "bin" / ("go.exe" if os.name == "nt" else "go")
        if exe.is_file() and os.access(exe, os.X_OK):
            return str(exe)
    return None


def toolchain_report(repo: Path | None = None, *,
                     runner: Runner = _default_runner,
                     env: Mapping[str, str] | None = None,
                     ) -> dict[str, Any]:
    """What Devon can build with on this machine — named honestly,
    never assumed.  Node deps presence is reported, not fetched."""
    root = Path(repo) if repo is not None else repo_root_default()
    environ = dict(env or os.environ)
    go = _find_go(environ)
    node = shutil.which("node", path=environ.get("PATH"))
    pins = bridge_pins(root)
    report: dict[str, Any] = {"go": go or "", "node": node or "",
                              "go_version": "", "node_version": "",
                              "node_deps": False, "problems": [],
                              "pins": pins.to_dict(),
                              "baileys_installed":
                                  _installed_baileys(root)}
    if go:
        code, text = runner([go, "version"], None, environ, 10.0)
        report["go_version"] = text.strip().splitlines()[0] \
            if code == 0 and text.strip() else ""
        if code != 0 or not report["go_version"]:
            # Found but unusable (broken/wrong-arch binary, dead
            # shim): not a toolchain.  Clearing ``go`` routes the
            # rebuild to the fetch/refusal ladder instead of a
            # doomed ``go build`` reporting plain "failed".
            report["problems"].append(
                f"go at {go} does not run: {text[:120]} — "
                "treated as no usable Go toolchain")
            report["go"] = ""
    else:
        report["problems"].append(
            "no Go toolchain (PATH, ~/workspace/tools/go, "
            "/usr/local/go) — the Go bridge cannot be rebuilt here")
    if node:
        code, text = runner([node, "--version"], None, environ, 10.0)
        report["node_version"] = text.strip() if code == 0 else ""
        major = re.match(r"v(\d+)", report["node_version"])
        if not major or int(major.group(1)) < pins.node_floor:
            report["problems"].append(
                f"node {report['node_version'] or '?'} < "
                f"{pins.node_floor} (Baileys 7 / bridge engines "
                "floor)")
    else:
        report["problems"].append(
            "no Node.js — the Node bridge cannot be syntax-checked")
    report["node_deps"] = (
        root / "bridge" / "node_modules" / "@whiskeysockets"
        / "baileys").is_dir()
    return report


# ── rebuild / rollback ────────────────────────────────────────────

@dataclass
class RebuildReport:
    ok: bool
    action: str            # rebuilt | already-current | check | rollback | refused | failed | fetched | updated | currency
    detail: str = ""
    steps: list[str] = field(default_factory=list)
    assessment: BridgeAssessment | None = None
    manifest: dict[str, Any] = field(default_factory=dict)
    # Wave 76 currency layer (all optional, appended for compat):
    pins_before: dict[str, Any] = field(default_factory=dict)
    pins_after: dict[str, Any] = field(default_factory=dict)
    radar: list[dict[str, Any]] = field(default_factory=list)
    node_assessment: NodeBridgeAssessment | None = None
    restart_needed: bool = False
    plain_verdict: str = ""

    def render(self) -> str:
        head = f"bridge rebuild: {self.action}" + \
            (f" — {self.detail}" if self.detail else "")
        lines = [head] + [f"  - {s}" for s in self.steps]
        if self.plain_verdict:
            lines.append(self.plain_verdict)
        return "\n".join(lines)


def _atomic_write_json(path: Path, data: Mapping[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + f".tmp-{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def _git_commit(root: Path, runner: Runner,
                env: Mapping[str, str]) -> str:
    code, text = runner(["git", "rev-parse", "--short", "HEAD"],
                        root, env, 10.0)
    commit = text.strip().splitlines()[0].strip() \
        if code == 0 and text.strip() else ""
    return commit or "dev"


def _fetch_release_artifact(root: Path, *, fetcher: Any = None,
                            ) -> tuple[bool, str] | None:
    """Wave-63 fetch leg for the no-toolchain path.  ``None`` when
    the present binary already matches the pin (fetching the same
    bytes cannot fix staleness) or provisioning is owner-stopped."""
    try:
        from ...bridge_artifacts import (fetch_artifact,
                                         load_manifest,
                                         owner_stopped)
        if owner_stopped():
            return False, ("owner stop (NM_BRIDGE_PROVISION_STOP) "
                           "— fetch halted")
        manifest = load_manifest(root)
        dest = root / "bridge" / "bin" / bridge_binary_name()
        pin = (manifest.get("artifacts") or {}).get(dest.name) or {}
        if dest.is_file() and pin.get("sha256") and \
                _file_sha256(dest) == str(pin["sha256"]).lower():
            return None
        kwargs: dict[str, Any] = {}
        if fetcher is not None:
            kwargs["fetcher"] = fetcher
        return fetch_artifact("whatsapp", root, dest, manifest,
                              **kwargs)
    except Exception as exc:  # noqa: BLE001 - named, never raised
        return False, f"{type(exc).__name__}: {exc}"


def _npm_ci(root: Path, *, runner: Runner,
            env: Mapping[str, str]) -> tuple[bool, str]:
    """Install the Node bridge deps exactly as locked.  The one
    Node network leg; callers gate it (plain-word update /
    explicit install_deps), it never runs on a bare check."""
    npm = shutil.which("npm", path=env.get("PATH"))
    if not npm:
        return False, "npm missing — Node bridge deps not installed"
    code, text = runner([npm, "ci", "--ignore-scripts"],
                        root / "bridge", env, 600.0)
    if code != 0:
        return False, f"npm ci failed: {text.strip()[-300:]}"
    installed = _installed_baileys(root)
    return True, ("npm ci: Node bridge deps installed"
                  + (f" (Baileys {installed})" if installed else ""))


def rebuild_bridge(repo: Path | None = None, *,
                   runner: Runner = _default_runner,
                   env: Mapping[str, str] | None = None,
                   force: bool = False,
                   dry_run: bool = False,
                   install_deps: bool = False,
                   targets: Sequence[tuple[str, str, str]] | None = None,
                   fetch_fallback: bool = True,
                   fetcher: Any = None,
                   ) -> RebuildReport:
    """Rebuild both Go binaries and atomically swap them in.

    ``targets`` is ``(GOOS, GOARCH, filename)`` rows; default linux
    + windows amd64 (the committed pair).  A no-op (already
    current) unless ``force``.  ``dry_run`` reports the plan and
    touches nothing.
    """
    root = Path(repo) if repo is not None else repo_root_default()
    environ = dict(env or os.environ)
    bin_dir = root / "bridge" / "bin"
    steps: list[str] = []
    assessment = assess_bridge(root, runner=runner, env=environ)
    if assessment.current and not force:
        return RebuildReport(
            True, "already-current",
            "binary matches sources; nothing to rebuild",
            assessment.reasons, assessment)
    tools = toolchain_report(root, runner=runner, env=environ)
    steps.append(f"toolchain: go={tools['go_version'] or 'MISSING'} "
                 f"node={tools['node_version'] or 'MISSING'} "
                 f"node_deps={'yes' if tools['node_deps'] else 'no'}")
    if not tools["go"]:
        # Wave 63: no toolchain is no longer a dead end — fetch the
        # sha256-pinned release artifact (binaries left git) when
        # the on-disk binary is missing or differs from the pin,
        # then re-assess: fetched-but-still-stale stays refused.
        if fetch_fallback and not dry_run:
            fetched = _fetch_release_artifact(root, fetcher=fetcher)
            if fetched is not None:
                ok, detail = fetched
                steps.append(f"release artifact: {detail}")
                if ok:
                    again = assess_bridge(root, runner=runner,
                                          env=environ)
                    if again.current:
                        return RebuildReport(
                            True, "fetched",
                            "no Go toolchain here; pinned release "
                            "artifact fetched, verified and current",
                            steps + again.reasons, again)
                    steps += again.reasons
        return RebuildReport(
            False, "refused",
            "no Go toolchain on this machine — Devon cannot "
            "rebuild the Go bridge here and no current pinned "
            "release artifact landed; the stale/missing binary "
            "stays named, never silently served as current — "
            "say 'update' and Devon retries provisioning "
            "herself (docs/BRIDGE_RELEASE_ARTIFACTS.md)",
            steps + tools["problems"], assessment)
    expected = assessment.expected_source_hash
    commit = _git_commit(root, runner, environ)
    built = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rows = list(targets or (("linux", "amd64", "whatsapp-bridge-linux"),
                            ("windows", "amd64", "whatsapp-bridge.exe")))
    plan = [f"build {name} ({goos}/{goarch}) commit={commit} "
            f"source={expected[:12]}…"
            for goos, goarch, name in rows]
    if dry_run:
        return RebuildReport(True, "check",
                             "dry run — plan only, nothing touched",
                             steps + plan, assessment)

    # Node side: syntax-check every bridge script (the Node bridge
    # has no build step; a syntax error there is a broken rung).
    if tools["node"]:
        for script in sorted((root / "bridge").glob("*.mjs")):
            code, text = runner([tools["node"], "--check",
                                 str(script)], None, environ, 30.0)
            if code != 0:
                return RebuildReport(
                    False, "failed",
                    f"node --check failed for {script.name}",
                    steps + [text.strip()[:300]], assessment)
        steps.append("node --check: all bridge/*.mjs clean")
    if install_deps:
        # Wave 76: npm ci not only when deps are absent — also when
        # the installed Baileys is not the pinned one (a pin move
        # without an install is the silent-stale shape).
        node_state = assess_node_bridge(root, runner=runner,
                                        env=environ)
        if not tools["node_deps"] or (
                node_state.pin
                and node_state.installed != node_state.pin):
            ok, detail = _npm_ci(root, runner=runner, env=environ)
            if not ok:
                return RebuildReport(False, "failed", detail,
                                     steps, assessment)
            steps.append(detail)

    staging = bin_dir / f"{_STAGING_PREFIX}{os.getpid()}"
    backup = bin_dir / _BACKUP_DIR
    ldflags = (f"-X main.bridgeCommit={commit} "
               f"-X main.bridgeBuilt={built} "
               f"-X main.bridgeSourceHash={expected}")
    try:
        staging.mkdir(parents=True, exist_ok=True)
        for goos, goarch, name in rows:
            build_env = {**environ, "CGO_ENABLED": "0",
                         "GOPROXY": "off", "GOOS": goos,
                         "GOARCH": goarch}
            code, text = runner(
                [tools["go"], "build", "-trimpath",
                 "-ldflags", ldflags, "-o", str(staging / name), "."],
                root / "bridge" / "gobridge", build_env, 900.0)
            if code != 0 or not (staging / name).is_file():
                return RebuildReport(
                    False, "failed", f"go build {name} failed",
                    steps + [text.strip()[-300:]], assessment)
            steps.append(f"built {name} "
                         f"({(staging / name).stat().st_size} bytes)")

        # Verify the staged native binary's handshake BEFORE swap.
        native = staging / bridge_binary_name()
        if native.is_file():
            code, text = runner([str(native), "--version"], None,
                                environ, 10.0)
            shake = parse_version_string(text) if code == 0 else {}
            if shake.get("source_hash") != expected:
                return RebuildReport(
                    False, "failed",
                    "staged binary handshake does not carry the "
                    "expected source hash — not swapping",
                    steps + [text.strip()[:200]], assessment)
            missing = [c for c in CAPABILITIES
                       if c not in shake.get("capabilities", [])]
            if missing:
                return RebuildReport(
                    False, "failed",
                    "staged binary missing capabilities: "
                    + ", ".join(missing), steps, assessment)
            pins_now = bridge_pins(root)
            if pins_now.whatsmeow and shake.get("whatsmeow") and \
                    shake["whatsmeow"] != pins_now.whatsmeow:
                return RebuildReport(
                    False, "failed",
                    "staged binary whatsmeow "
                    f"{shake['whatsmeow']} != go.mod pin "
                    f"{pins_now.whatsmeow} — not swapping",
                    steps, assessment)
            steps.append("staged handshake verified: source "
                         f"{expected[:12]}…, caps "
                         + "+".join(shake["capabilities"]))

        manifest = {
            "program": "gobridge/1.0.0",
            "commit": commit,
            "built": built,
            "source_hash": expected,
            "node_source_hash": source_hash(node_source_files(root)),
            "capabilities": list(CAPABILITIES),
            # Wave 76: the pins this pair was built against, from
            # the single-source registry — assess_bridge compares
            # them against the live go.mod on every check.
            "pins": bridge_pins(root).to_dict(),
            "binaries": {
                name: {"sha256": _file_sha256(staging / name),
                       "size": (staging / name).stat().st_size}
                for _goos, _arch, name in rows},
        }

        # Atomic swap with rollback backup of the previous pair.
        backup.mkdir(parents=True, exist_ok=True)
        swapped: list[str] = []
        try:
            for _goos, _arch, name in rows:
                current = bin_dir / name
                if current.is_file():
                    shutil.copy2(current, backup / name)
                os.replace(staging / name, current)
                swapped.append(name)
            old_manifest = bin_dir / MANIFEST_NAME
            if old_manifest.is_file():
                shutil.copy2(old_manifest, backup / MANIFEST_NAME)
            _atomic_write_json(old_manifest, manifest)
        except Exception as exc:  # noqa: BLE001 - roll back, then report
            for name in swapped:
                saved = backup / name
                if saved.is_file():
                    os.replace(saved, bin_dir / name)
            return RebuildReport(
                False, "failed",
                f"swap failed ({type(exc).__name__}: {exc}) — "
                "previous binaries restored", steps, assessment)
        steps.append("atomic swap complete; previous pair kept in "
                     f"bridge/bin/{_BACKUP_DIR}/ for rollback")
        steps.append("restart the running bridge to serve the new "
                     "binary (supervisor's job — live sessions "
                     "are never killed by a rebuild)")
        return RebuildReport(True, "rebuilt",
                             f"commit {commit}, source "
                             f"{expected[:12]}…",
                             steps, assessment, manifest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def rollback_bridge(repo: Path | None = None) -> RebuildReport:
    """Restore the pre-rebuild pair + manifest from the backup."""
    root = Path(repo) if repo is not None else repo_root_default()
    bin_dir = root / "bridge" / "bin"
    backup = bin_dir / _BACKUP_DIR
    names = [n for n in ("whatsapp-bridge-linux",
                         "whatsapp-bridge.exe")
             if (backup / n).is_file()]
    if not names:
        return RebuildReport(False, "rollback",
                             "no backup pair to roll back to")
    for name in names:
        os.replace(backup / name, bin_dir / name)
    saved_manifest = backup / MANIFEST_NAME
    if saved_manifest.is_file():
        os.replace(saved_manifest, bin_dir / MANIFEST_NAME)
    elif (bin_dir / MANIFEST_NAME).is_file():
        (bin_dir / MANIFEST_NAME).unlink()
    return RebuildReport(True, "rollback",
                         "restored " + ", ".join(names))


# ── wave 76: dependency update leg + plain-word update ────────────
#
# The rebuild is deliberately offline (GOPROXY=off, module cache
# only), which also means it can never move a pin: go.mod/package.json
# only change when a human edits them, and nobody did for a major
# version.  This leg is the explicit, gated exception — it runs
# only from the owner's plain word "update" (or the CLI flag a
# script passes on purpose), backs the four pin files up first,
# moves the pins with the real package managers, and restores the
# backup byte-for-byte if any step fails.  The rebuild that follows
# is still GOPROXY=off against the now-current module cache.

_PIN_FILES = (Path("bridge/package.json"),
              Path("bridge/package-lock.json"),
              Path("bridge/gobridge/go.mod"),
              Path("bridge/gobridge/go.sum"))
_PINS_BACKUP_DIR = ".pins-backup"


def _backup_pins(root: Path) -> Path:
    backup = root / "bridge" / "bin" / _PINS_BACKUP_DIR
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir(parents=True, exist_ok=True)
    for rel in _PIN_FILES:
        src = root / rel
        if src.is_file():
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
    return backup


def _restore_pins(root: Path, backup: Path) -> list[str]:
    restored = []
    for rel in _PIN_FILES:
        saved = backup / rel
        if saved.is_file():
            shutil.copy2(saved, root / rel)
            restored.append(str(rel))
        elif (root / rel).is_file():
            # Did not exist before the update leg; remove what the
            # leg created so the tree is byte-identical to before.
            (root / rel).unlink()
            restored.append(str(rel) + " (removed)")
    return restored


def update_bridge_dependencies(
        repo: Path | None = None, *,
        runner: Runner = _default_runner,
        env: Mapping[str, str] | None = None,
        targets: Mapping[str, str] | None = None,
        dry_run: bool = False) -> RebuildReport:
    """Move the bridge pins to latest (or to ``targets``).

    ``targets`` maps ``baileys`` / ``whatsmeow`` / ``sqlite`` to an
    exact version (from the radar); a component absent from
    ``targets`` is left pinned as-is, and with no ``targets`` at
    all every component goes to ``@latest``.  Go side:
    ``go get go.mau.fi/whatsmeow@<v> modernc.org/sqlite@<v>`` then
    ``go mod tidy``, with the proxy explicitly re-enabled for this
    leg only.  Node side: ``npm install --save-exact
    @whiskeysockets/baileys@<v>`` so the pin stays exact.  Any
    failure restores the backed-up pin files and reports the
    rollback — a half-moved pin set never survives."""
    root = Path(repo) if repo is not None else repo_root_default()
    environ = dict(env or os.environ)
    before = bridge_pins(root)
    wanted = dict(targets) if targets is not None else {
        "baileys": "latest", "whatsmeow": "latest",
        "sqlite": "latest"}
    steps = [f"pins before: baileys {before.baileys or '?'} "
             f"whatsmeow {before.whatsmeow or '?'} "
             f"sqlite {before.sqlite or '?'}"]
    go_targets = [(module, wanted[key]) for key, module in
                  (("whatsmeow", "go.mau.fi/whatsmeow"),
                   ("sqlite", "modernc.org/sqlite"))
                  if wanted.get(key)]
    plan = []
    if go_targets:
        plan.append("go get " + " ".join(
            f"{m}@{v}" for m, v in go_targets) + " && go mod tidy")
    if wanted.get("baileys"):
        plan.append("npm install --save-exact "
                    f"@whiskeysockets/baileys@{wanted['baileys']}")
    if not plan:
        return RebuildReport(True, "already-current",
                             "no dependency targets to move",
                             steps, pins_before=before.to_dict(),
                             pins_after=before.to_dict())
    if dry_run:
        return RebuildReport(True, "check",
                             "dry run — pin-update plan only",
                             steps + plan,
                             pins_before=before.to_dict(),
                             pins_after=before.to_dict())
    backup = _backup_pins(root)
    steps.append(f"pin files backed up to bridge/bin/"
                 f"{_PINS_BACKUP_DIR}/ for rollback")

    def fail(detail: str, tail: str = "") -> RebuildReport:
        restored = _restore_pins(root, backup)
        return RebuildReport(
            False, "failed",
            detail + " — pins rolled back to the backup",
            steps + ([tail] if tail else [])
            + ["restored: " + ", ".join(restored)],
            pins_before=before.to_dict(),
            pins_after=bridge_pins(root).to_dict())

    if go_targets:
        go = _find_go(environ)
        if not go:
            return fail("no Go toolchain — whatsmeow/sqlite pins "
                        "cannot move here")
        # The one leg where the proxy is on: GOPROXY=off is the
        # rebuild's law, and exactly what blocked dep updates.
        get_env = {**environ,
                   "GOPROXY": environ.get("GOPROXY")
                   if environ.get("GOPROXY") not in (None, "off")
                   else "https://proxy.golang.org,direct",
                   "GOFLAGS": "-mod=mod"}
        code, text = runner(
            [go, "get"] + [f"{m}@{v}" for m, v in go_targets],
            root / "bridge" / "gobridge", get_env, 900.0)
        if code != 0:
            return fail("go get failed", text.strip()[-300:])
        steps.append("go get: " + ", ".join(
            f"{m}@{v}" for m, v in go_targets))
        code, text = runner([go, "mod", "tidy"],
                            root / "bridge" / "gobridge",
                            get_env, 900.0)
        if code != 0:
            return fail("go mod tidy failed", text.strip()[-300:])
        steps.append("go mod tidy: go.mod/go.sum settled")
    if wanted.get("baileys"):
        npm = shutil.which("npm", path=environ.get("PATH"))
        if not npm:
            return fail("npm missing — Baileys pin cannot move here")
        code, text = runner(
            [npm, "install", "--save-exact", "--ignore-scripts",
             f"@whiskeysockets/baileys@{wanted['baileys']}"],
            root / "bridge", environ, 900.0)
        if code != 0:
            return fail("npm install failed", text.strip()[-300:])
        steps.append("npm install --save-exact "
                     f"@whiskeysockets/baileys@{wanted['baileys']}")
    after = bridge_pins(root)
    steps.append(f"pins after: baileys {after.baileys or '?'} "
                 f"whatsmeow {after.whatsmeow or '?'} "
                 f"sqlite {after.sqlite or '?'}")
    moved = (after.baileys, after.whatsmeow, after.sqlite) != \
        (before.baileys, before.whatsmeow, before.sqlite)
    return RebuildReport(
        True, "updated" if moved else "already-current",
        "bridge pins moved; rebuild + restart serve them"
        if moved else "pins already at the requested versions",
        steps, pins_before=before.to_dict(),
        pins_after=after.to_dict(), restart_needed=moved)


def _radar_rows(readings: Sequence[Any]) -> list[dict[str, Any]]:
    return [{"component": r.component.value, "current": r.current,
             "latest": r.latest,
             "update_available": r.update_available,
             "breaking": r.breaking, "error": r.error}
            for r in readings]


def plain_word_bridge_update(
        repo: Path | None = None, *,
        runner: Runner = _default_runner,
        env: Mapping[str, str] | None = None,
        transport: Any = None,
        radar_timeout: float = 10.0,
        move_pins: bool = True,
        restart: Callable[[], Any] | None = None,
        fetcher: Any = None) -> RebuildReport:
    """What the owner's plain word "update" runs for the bridge.

    Audit (wave 76): the chat update path (runtime → UpdateManager)
    pulled the repo, backed up/restored bridge binaries and ran
    import/layering/db health — it never checked bridge currency,
    never rebuilt a stale bridge, never ran ``npm ci``, and
    :func:`ensure_bridge_current` had no caller at all.  This is
    the missing leg, in one call the update path can make:

    1. currency check — pins registry vs running handshake
       (:func:`assess_bridge`), installed/locked Baileys + Node
       floor (:func:`assess_node_bridge`), and the real radar
       (npm + Go proxy; offline is a named verdict, not a block);
    2. pin move — radar-newer components go through
       :func:`update_bridge_dependencies` (backup + rollback);
    3. rebuild + ``npm ci`` — forced when pins moved or either
       rung is stale, ``GOPROXY=off`` as always;
    4. restart verdict in plain words — ``restart`` is the
       supervisor's callable when wired; without it the verdict
       says plainly that a restart is still needed and the running
       bridge keeps serving the old binary until then.  No
       decorative commands for the owner to paste, ever."""
    root = Path(repo) if repo is not None else repo_root_default()
    environ = dict(env or os.environ)
    steps: list[str] = []
    before = bridge_pins(root)
    go_state = assess_bridge(root, runner=runner, env=environ)
    node_state = assess_node_bridge(root, runner=runner, env=environ)
    steps.append("currency: " + go_state.render().replace("\n", "; "))
    steps.append("currency: "
                 + node_state.render().replace("\n", "; "))
    for problem in before.problems:
        steps.append(f"pins: {problem}")

    readings: list[Any] = []
    try:
        from .wa_lifecycle import poll_bridge_currency
        readings = poll_bridge_currency(
            root, transport=transport, timeout=radar_timeout)
    except Exception as exc:  # noqa: BLE001 - radar never blocks
        steps.append(f"radar unavailable ({type(exc).__name__}: "
                     f"{exc}) — rebuilding on current pins")
    radar = _radar_rows(readings)
    targets: dict[str, str] = {}
    for row in radar:
        if row["error"]:
            steps.append(f"radar {row['component']}: {row['error']}")
        elif row["update_available"]:
            steps.append(
                f"radar {row['component']}: {row['current']} -> "
                f"{row['latest']} available"
                + (" (major)" if row["breaking"] else ""))
            targets[row["component"]] = row["latest"]
        else:
            steps.append(f"radar {row['component']}: "
                         f"{row['current']} is latest")

    pins_moved = False
    if targets and move_pins:
        moved = update_bridge_dependencies(
            root, runner=runner, env=environ, targets=targets)
        steps += moved.steps
        if not moved.ok:
            verdict = ("I checked for bridge updates and found "
                       "newer versions, but moving to them failed "
                       f"({moved.detail}). Your bridge is unchanged "
                       "and still serving — nothing for you to do; "
                       "say 'update' again and I'll retry.")
            return RebuildReport(
                False, "failed", moved.detail, steps, go_state,
                pins_before=before.to_dict(),
                pins_after=bridge_pins(root).to_dict(), radar=radar,
                node_assessment=node_state, plain_verdict=verdict)
        pins_moved = moved.action == "updated"
    elif targets:
        steps.append("pin move held by caller — rebuilding on "
                     "current pins")

    rebuild = rebuild_bridge(
        root, runner=runner, env=environ,
        force=pins_moved or not node_state.current,
        install_deps=True, fetcher=fetcher)
    steps += rebuild.steps
    node_after = assess_node_bridge(root, runner=runner, env=environ)
    if rebuild.ok and not node_after.current:
        # Go rung rebuilt but the Node rung is still stale (e.g.
        # npm ci landed a lockfile the pin disagrees with): say so
        # as a failure, never as current.
        steps.append("node bridge still stale after update: "
                     + "; ".join(node_after.reasons))
    ok = bool(rebuild.ok and node_after.current)
    restart_needed = bool(pins_moved or rebuild.action in
                          ("rebuilt", "fetched"))
    restarted = False
    if ok and restart_needed and restart is not None:
        try:
            restart()
            restarted = True
            steps.append("bridge restarted onto the new build")
        except Exception as exc:  # noqa: BLE001
            steps.append(f"bridge restart failed "
                         f"({type(exc).__name__}: {exc})")
    after = bridge_pins(root)
    if not ok:
        verdict = ("I checked the WhatsApp bridge and it is not "
                   "fully current yet: "
                   + (rebuild.detail if not rebuild.ok
                      else "; ".join(node_after.reasons))
                   + ". The bridge you have keeps serving; say "
                     "'update' and I'll retry — no commands for "
                     "you to run.")
    elif restarted:
        verdict = ("Bridge updated and restarted: Baileys "
                   f"{after.baileys}, whatsmeow {after.whatsmeow}. "
                   "Nothing for you to do.")
    elif restart_needed:
        verdict = ("Bridge updated: Baileys "
                   f"{after.baileys}, whatsmeow {after.whatsmeow}. "
                   "One restart is still needed before the running "
                   "bridge serves the new build — Devon restarts "
                   "it herself as part of update; until then the "
                   "old bridge keeps serving.")
    else:
        verdict = ("Bridge already current: Baileys "
                   f"{after.baileys}, whatsmeow {after.whatsmeow}, "
                   "installed and running versions match the pins. "
                   "No restart needed.")
    return RebuildReport(
        ok, "updated" if restart_needed else rebuild.action,
        rebuild.detail, steps, rebuild.assessment or go_state,
        rebuild.manifest, pins_before=before.to_dict(),
        pins_after=after.to_dict(), radar=radar,
        node_assessment=node_after,
        restart_needed=restart_needed and not restarted,
        plain_verdict=verdict)


def ensure_bridge_current(repo: Path | None = None, **kwargs: Any,
                          ) -> RebuildReport:
    """Devon's self-provisioning entry: stale → rebuild; current →
    no-op; unbuildable here → named refusal with the stale verdict
    attached (the caller surfaces it, never serves stale silently).

    Wave 76: the Node rung is part of "current" — a current Go
    binary beside a stale/missing Baileys install is not current.
    With ``install_deps`` the Node rung is repaired by ``npm ci``;
    without it the staleness is named in the steps, not hidden
    behind the Go verdict."""
    root = Path(repo) if repo is not None else repo_root_default()
    runner = kwargs.get("runner", _default_runner)
    environ = dict(kwargs.get("env") or os.environ)
    report = rebuild_bridge(root, **kwargs)
    node_state = assess_node_bridge(root, runner=runner, env=environ)
    report.node_assessment = node_state
    if node_state.current:
        return report
    if kwargs.get("install_deps") and report.ok:
        ok, detail = _npm_ci(root, runner=runner, env=environ)
        report.steps.append(detail)
        report.node_assessment = assess_node_bridge(
            root, runner=runner, env=environ)
        if not ok or not report.node_assessment.current:
            report.ok = False
            report.action = "failed"
            report.detail = ("Go bridge current but Node bridge "
                             "stale: " + "; ".join(
                                 report.node_assessment.reasons))
        return report
    report.steps.append(
        "node bridge stale (not repaired without install_deps): "
        + "; ".join(node_state.reasons))
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="WhatsApp bridge stale-check / rebuild / rollback")
    parser.add_argument("--repo", default=None)
    parser.add_argument("--check", action="store_true",
                        help="assess only; exit 1 when stale")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--install-deps", action="store_true",
                        help="npm ci when Node deps are absent")
    parser.add_argument("--fetch", action="store_true",
                        help="wave 63: fetch the sha256-pinned "
                             "release artifact instead of building")
    parser.add_argument("--currency", action="store_true",
                        help="wave 76: pins + Go/Node assessment + "
                             "real radar (npm/Go proxy); exit 1 "
                             "when either rung is stale or a newer "
                             "pin exists")
    parser.add_argument("--update-deps", action="store_true",
                        help="wave 76: move pins to latest "
                             "(go get / npm install --save-exact, "
                             "backup + rollback), then rebuild")
    parser.add_argument("--plain-update", action="store_true",
                        help="wave 76: the owner's plain word "
                             "'update' for the bridge — currency, "
                             "pin move, rebuild + npm ci, restart "
                             "verdict in plain words")
    args = parser.parse_args(argv)
    root = Path(args.repo) if args.repo else repo_root_default()
    if args.plain_update:
        report = plain_word_bridge_update(root)
        print(report.render())
        return 0 if report.ok else 1
    if args.currency:
        from .wa_lifecycle import poll_bridge_currency
        pins = bridge_pins(root)
        print("pins:", json.dumps(pins.to_dict(), indent=2))
        go_state = assess_bridge(root)
        node_state = assess_node_bridge(root)
        print(go_state.render())
        print(node_state.render())
        newer = False
        for row in _radar_rows(poll_bridge_currency(root)):
            print(f"radar {row['component']}: pin "
                  f"{row['current'] or '?'} latest "
                  f"{row['latest'] or '?'}"
                  + (f" ERROR {row['error']}" if row["error"] else "")
                  + (" UPDATE AVAILABLE" if row["update_available"]
                     else ""))
            newer = newer or row["update_available"]
        return 0 if (go_state.current and node_state.current
                     and not newer) else 1
    if args.update_deps:
        moved = update_bridge_dependencies(root)
        print(moved.render())
        if not moved.ok:
            return 1
        report = rebuild_bridge(root, force=True, install_deps=True)
        print(report.render())
        return 0 if report.ok else 1
    if args.fetch:
        from ...bridge_artifacts import ensure_artifact
        artifact = ensure_artifact("whatsapp", root,
                                   allow_build=False)
        print(artifact.render())
        if artifact.ok:
            print(assess_bridge(root).render())
        return 0 if artifact.ok else 2
    if args.rollback:
        report = rollback_bridge(root)
        print(report.render())
        return 0 if report.ok else 1
    if args.check:
        assessment = assess_bridge(root)
        print(assessment.render())
        node_state = assess_node_bridge(root)
        print(node_state.render())
        print("toolchain:", json.dumps(
            toolchain_report(root), indent=2))
        return 0 if (assessment.current
                     and node_state.current) else 1
    report = rebuild_bridge(root, force=args.force,
                            dry_run=args.dry_run,
                            install_deps=args.install_deps)
    print(report.render())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
