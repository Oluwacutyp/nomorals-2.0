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
  Node ≥ 18), syntax-checks every Node bridge, builds BOTH Go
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
    "BridgeAssessment",
    "RebuildReport",
    "Runner",
    "assess_bridge",
    "bridge_binary_name",
    "ensure_bridge_current",
    "go_source_files",
    "node_source_files",
    "parse_version_string",
    "rebuild_bridge",
    "rollback_bridge",
    "source_hash",
    "toolchain_report",
]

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
    from the sources, a required capability is unreported, or the
    manifest's recorded sha256 does not match the file (tampered /
    half-copied).  The manifest is corroboration, never the sole
    proof — the binary's own handshake decides.
    """
    root = Path(repo) if repo is not None else repo_root_default()
    bin_dir = root / "bridge" / "bin"
    binary = bin_dir / bridge_binary_name(os_name)
    expected = source_hash(go_source_files(root))
    out = BridgeAssessment(current=False,
                           expected_source_hash=expected,
                           binary=str(binary),
                           manifest=_read_manifest(bin_dir))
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
            "all capabilities reported")
    return out


# ── toolchain ─────────────────────────────────────────────────────

def _find_go(env: Mapping[str, str]) -> str | None:
    found = shutil.which("go", path=env.get("PATH"))
    if found:
        return found
    for cand in (Path.home() / "workspace" / "tools" / "go" / "bin",
                 Path("/usr/local/go/bin"), Path("/opt/go/bin")):
        exe = cand / ("go.exe" if os.name == "nt" else "go")
        if exe.is_file():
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
    report: dict[str, Any] = {"go": go or "", "node": node or "",
                              "go_version": "", "node_version": "",
                              "node_deps": False, "problems": []}
    if go:
        code, text = runner([go, "version"], None, environ, 10.0)
        report["go_version"] = text.strip().splitlines()[0] \
            if code == 0 and text.strip() else ""
        if code != 0:
            report["problems"].append(f"go does not run: {text[:120]}")
    else:
        report["problems"].append(
            "no Go toolchain (PATH, ~/workspace/tools/go, "
            "/usr/local/go) — the Go bridge cannot be rebuilt here")
    if node:
        code, text = runner([node, "--version"], None, environ, 10.0)
        report["node_version"] = text.strip() if code == 0 else ""
        major = re.match(r"v(\d+)", report["node_version"])
        if not major or int(major.group(1)) < 18:
            report["problems"].append(
                f"node {report['node_version'] or '?'} < 18 "
                "(bridge engines floor)")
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
    action: str            # rebuilt | already-current | check | rollback | refused | failed
    detail: str = ""
    steps: list[str] = field(default_factory=list)
    assessment: BridgeAssessment | None = None
    manifest: dict[str, Any] = field(default_factory=dict)

    def render(self) -> str:
        head = f"bridge rebuild: {self.action}" + \
            (f" — {self.detail}" if self.detail else "")
        return "\n".join([head] + [f"  - {s}" for s in self.steps])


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
    if install_deps and not tools["node_deps"]:
        npm = shutil.which("npm", path=environ.get("PATH"))
        if not npm:
            return RebuildReport(False, "failed",
                                 "npm missing for --install-deps",
                                 steps, assessment)
        code, text = runner([npm, "ci", "--ignore-scripts"],
                            root / "bridge", environ, 600.0)
        if code != 0:
            return RebuildReport(False, "failed", "npm ci failed",
                                 steps + [text.strip()[-300:]],
                                 assessment)
        steps.append("npm ci: Node bridge deps installed")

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


def ensure_bridge_current(repo: Path | None = None, **kwargs: Any,
                          ) -> RebuildReport:
    """Devon's self-provisioning entry: stale → rebuild; current →
    no-op; unbuildable here → named refusal with the stale verdict
    attached (the caller surfaces it, never serves stale silently).
    """
    return rebuild_bridge(repo, **kwargs)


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
    args = parser.parse_args(argv)
    root = Path(args.repo) if args.repo else repo_root_default()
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
        print("toolchain:", json.dumps(
            toolchain_report(root), indent=2))
        return 0 if assessment.current else 1
    report = rebuild_bridge(root, force=args.force,
                            dry_run=args.dry_run,
                            install_deps=args.install_deps)
    print(report.render())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
