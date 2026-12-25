"""Bridge release artifacts — binaries out of git, provisioned by Devon.

Wave 63.  The four Go bridge binaries under ``bridge/bin/`` total
~64 MB and were committed to git; every rebuild re-committed them,
which is a major cause of the owner's RDP disk-full pull pain (a
pull replacing a running 28 MB exe, packs growing forever).  Going
forward the binaries are **not tracked** (``.gitignore`` covers
``bridge/bin/*``; history is NOT rewritten — that needs the owner's
separate approval, and old packs still carry the old blobs).

The route that replaces "committed binary" (see
``docs/BRIDGE_RELEASE_ARTIFACTS.md``):

1. **Present** — a binary already in ``bridge/bin/`` is used as-is.
   Every existing locator (pairing supervisor, computer provision,
   rebuild pipeline, doctor) keeps resolving the same path.
2. **Fetch** — a versioned GitHub Release asset, verified against
   the sha256/size pin in the tracked ``bridge/ARTIFACTS.json``
   manifest (the pin lives in git, small and reviewable; the bytes
   live in the release).  No pin, no fetch: Devon never installs an
   unverified binary.  Checksum mismatch deletes the download and
   falls through — never a half-trusted install.
3. **Build** — from the in-repo Go sources with the host toolchain
   (the wave-49 pipeline for WhatsApp, ``computer.provision`` for
   desktop).  This is also how a *stale* fetched binary gets fixed.
4. **Setup card** — a labelled, honest fallback naming exactly
   what is missing and the one command / publish step that fixes
   it.  Never a silent stub, never "re-pull the repo" (the
   binaries are no longer in the repo to pull).

Owner controls (env, read fresh on every call):

* ``NM_BRIDGE_PROVISION_STOP=1`` — owner stop: no fetch, no build;
  a present binary still serves.  Labelled in every report.
* ``NM_BRIDGE_FETCH=off`` — fetch leg only disabled (build remains).
* ``NM_BRIDGE_ARTIFACT_REPO`` / ``NM_BRIDGE_ARTIFACT_TAG`` /
  ``NM_BRIDGE_ARTIFACT_BASE_URL`` — release coordinates override
  (mirror / fork / pinned older release).
* ``NM_BRIDGE_ARTIFACT_TOKEN`` — bearer token for a private repo's
  release download.  Sent only to github.com, never logged.

Profile-aware sizing (capability identical on every profile, only
chunk/timeout/parallelism adapt): termux fetches serially with a
small chunk, workstation fetches all four in parallel.

One command on the owner host::

    bridge/fetch.sh          # or bridge\\fetch.bat on Windows
    python -m nomorals.bridge_artifacts --ensure --all

Producer side (whoever cuts a release)::

    bridge/rebuild.sh --force                 # fresh binaries
    python -m nomorals.bridge_artifacts --repin --tag bridge-YYYY.MM.DD.N
    python -m nomorals.bridge_artifacts --publish-plan
    # then the printed `gh release create …` (owner credentials)

Tests drive fetch/verify/fallback with fake legs — no network, no
credentials (``tests/test_wave63_bridge_artifacts.py``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlparse

# Farm pool (core is L1; this module is pinned L4 in
# tests/test_layering.py for its L4 build legs): ensure_all's
# parallel legs wait on network fetch / subprocess build, so
# the pool declares io.
from .core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "ARTIFACTS",
    "MANIFEST_REL",
    "ArtifactReport",
    "Fetcher",
    "artifact_filename",
    "artifact_url",
    "ensure_all",
    "ensure_artifact",
    "fetch_artifact",
    "load_manifest",
    "main",
    "owner_stopped",
    "parse_desktop_version_string",
    "profile_sizing",
    "publish_plan",
    "repin",
    "setup_card",
]

MANIFEST_REL = Path("bridge") / "ARTIFACTS.json"

#: bridge name → platform filename + Go source dir (repo-relative).
ARTIFACTS: dict[str, dict[str, str]] = {
    "whatsapp": {
        "linux": "whatsapp-bridge-linux",
        "windows": "whatsapp-bridge.exe",
        "source_dir": "bridge/gobridge",
    },
    "desktop": {
        "linux": "desktop-bridge-linux",
        "windows": "desktop-bridge.exe",
        "source_dir": "bridge/desktopbridge",
    },
}

# Fetcher(url, dest, timeout, max_bytes, chunk, token) -> None.
# Injectable so tests run the whole ladder with fake legs.
Fetcher = Callable[[str, Path, float, int, int, str], None]
# Builder(bridge, repo_root, dest) -> (ok, detail)
Builder = Callable[[str, Path, Path], tuple[bool, str]]

_ALLOWED_HOSTS = ("github.com", "objects.githubusercontent.com",
                  "release-assets.githubusercontent.com")
_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MAX_ARTIFACT_BYTES = 256 * 1024 * 1024


def repo_root_default() -> Path:
    return Path(__file__).resolve().parents[1]


def artifact_filename(bridge: str, platform: str | None = None) -> str:
    plat = platform or ("windows" if os.name == "nt" else "linux")
    if plat in ("win32", "nt", "win"):
        plat = "windows"
    return ARTIFACTS[bridge][plat]


def load_manifest(repo: Path | None = None) -> dict[str, Any]:
    root = Path(repo) if repo is not None else repo_root_default()
    try:
        data = json.loads((root / MANIFEST_REL).read_text())
    except Exception:  # noqa: BLE001 - absent/corrupt reads as {}
        return {}
    return data if isinstance(data, dict) else {}


def owner_stopped(env: Mapping[str, str] | None = None) -> bool:
    environ = env if env is not None else os.environ
    return str(environ.get("NM_BRIDGE_PROVISION_STOP", "")
               ).strip().lower() in ("1", "true", "yes", "on")


def _fetch_disabled(env: Mapping[str, str]) -> bool:
    return str(env.get("NM_BRIDGE_FETCH", "")
               ).strip().lower() in ("off", "no", "0", "false")


def profile_sizing(profile: str | None = None) -> dict[str, Any]:
    """Fetch sizing per runtime profile.  Same capability ladder on
    every profile — only chunk size, timeout and parallelism move."""
    kind = (profile or "").strip().lower()
    if kind not in ("termux", "laptop", "workstation"):
        try:
            from .core.profiles import get_profile_kind
            kind = get_profile_kind()
        except Exception:  # noqa: BLE001 - sizing must never block
            kind = "laptop"
    table = {
        "termux": {"chunk": 64 * 1024, "timeout": 120.0, "parallel": 1},
        "laptop": {"chunk": 256 * 1024, "timeout": 120.0, "parallel": 2},
        "workstation": {"chunk": 1024 * 1024, "timeout": 180.0,
                        "parallel": 4},
    }
    return {"profile": kind, **table[kind]}


def artifact_url(manifest: Mapping[str, Any], filename: str,
                 env: Mapping[str, str] | None = None) -> str:
    """The release-asset URL for ``filename``; ``""`` when the
    coordinates are missing or fail validation (never guess)."""
    environ = env if env is not None else os.environ
    if not _TAG_RE.match(filename) and filename not in (
            spec[p] for spec in ARTIFACTS.values()
            for p in ("linux", "windows")):
        return ""
    base = str(environ.get("NM_BRIDGE_ARTIFACT_BASE_URL", "")
               ).strip().rstrip("/")
    if base:
        parsed = urlparse(base)
        if parsed.scheme != "https" or not _host_allowed(
                parsed.hostname or ""):
            return ""
        return f"{base}/{filename}"
    repo = str(environ.get("NM_BRIDGE_ARTIFACT_REPO", "")
               or manifest.get("repo", "")).strip()
    tag = str(environ.get("NM_BRIDGE_ARTIFACT_TAG", "")
              or manifest.get("tag", "")).strip()
    if not _SLUG_RE.match(repo) or not _TAG_RE.match(tag):
        return ""
    return (f"https://github.com/{repo}/releases/download/"
            f"{tag}/{filename}")


def _host_allowed(host: str) -> bool:
    host = host.lower()
    return host in _ALLOWED_HOSTS or host.endswith(
        ".githubusercontent.com")


def _default_fetcher(url: str, dest: Path, timeout: float,
                     max_bytes: int, chunk: int, token: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not _host_allowed(
            parsed.hostname or ""):
        raise ValueError(f"refusing non-GitHub artifact URL: {url}")
    headers = {"User-Agent": "devon-bridge-artifacts/1",
               "Accept": "application/octet-stream"}
    if token and parsed.hostname == "github.com":
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    written = 0
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        final = urlparse(resp.geturl())
        if final.scheme != "https" or not _host_allowed(
                final.hostname or ""):
            raise ValueError(
                f"artifact redirect left GitHub: {resp.geturl()}")
        with dest.open("wb") as fh:
            while True:
                block = resp.read(chunk)
                if not block:
                    break
                written += len(block)
                if written > max_bytes:
                    raise ValueError(
                        f"artifact exceeds {max_bytes} bytes — "
                        "aborting download")
                fh.write(block)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class ArtifactReport:
    bridge: str
    filename: str
    path: str
    ok: bool
    # found | fetched | built | setup-card | owner-stop
    action: str
    detail: str = ""
    steps: list[str] = field(default_factory=list)
    card: dict[str, Any] = field(default_factory=dict)

    def render(self) -> str:
        head = (f"bridge artifact {self.bridge}: {self.action}"
                + (f" — {self.detail}" if self.detail else ""))
        lines = [head] + [f"  - {s}" for s in self.steps]
        if self.card:
            lines.append("  setup card:")
            lines += [f"    {k}: {v}" for k, v in self.card.items()]
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {"bridge": self.bridge, "filename": self.filename,
                "path": self.path, "ok": self.ok,
                "action": self.action, "detail": self.detail,
                "steps": list(self.steps), "card": dict(self.card)}


def _bridge_pins_dict(root: Path) -> dict[str, Any]:
    """Wave 76: the single-source pins registry, for repin/check.
    Lazy import (the rebuild module imports this one lazily too);
    an unreadable registry reads as {} and is named by callers,
    never invented."""
    try:
        from .social.chat.whatsapp_bridge_rebuild import bridge_pins
        return bridge_pins(root).to_dict()
    except Exception:  # noqa: BLE001
        return {}


def setup_card(bridge: str, repo: Path, manifest: Mapping[str, Any],
               reason: str) -> dict[str, Any]:
    """The labelled fallback when no artifact and no build landed.
    One plain word for the owner; the publish step named for
    whoever cuts releases.  Honest about the stale-pin case."""
    card = {
        "bridge": bridge,
        "state": "FALLBACK — no verified binary provisioned",
        "reason": reason,
        # Wave 64: one plain word, Devon provisions herself —
        # no host commands for the owner to paste.
        "one_word": "say 'update' and Devon re-provisions the "
                    "bridge herself",
        "build_from_source": (
            "Devon rebuilds from "
            f"{ARTIFACTS[bridge]['source_dir']}/ herself when a "
            "Go toolchain is present"),
        "release": (
            f"tag {manifest.get('tag') or '(unset)'} on "
            f"{manifest.get('repo') or '(unset)'} — status "
            f"{manifest.get('status') or 'unknown'}; producer: "
            "rebuild, --repin, --publish-plan, gh release create "
            "(docs/BRIDGE_RELEASE_ARTIFACTS.md)"),
        "note": ("bridge binaries are no longer committed to git; "
                 "re-pulling the repo will not restore them"),
        # Wave 76: currency is part of provisioning — the same
        # plain word checks pins vs installed/running/latest,
        # moves pins, rebuilds and npm-ci's, then gives a restart
        # verdict.  No commands for the owner to paste.
        "currency": ("say 'update' and Devon also checks bridge "
                     "currency (Baileys/whatsmeow/sqlite pins vs "
                     "installed, running and latest), updates the "
                     "pins herself with rollback, rebuilds, and "
                     "reports the restart verdict in plain words"),
    }
    if manifest.get("stale_pin"):
        card["stale_pin"] = (
            "the pinned WhatsApp binaries predate the wave-49 "
            "source stamp — publish only as labelled continuity, "
            "prefer rebuild + repin first")
    return card


def fetch_artifact(bridge: str, repo: Path, dest: Path,
                   manifest: Mapping[str, Any], *,
                   fetcher: Fetcher = _default_fetcher,
                   env: Mapping[str, str] | None = None,
                   profile: str | None = None,
                   ) -> tuple[bool, str]:
    """Fetch + verify + atomically install one artifact.
    Returns (ok, detail); on any failure nothing is installed."""
    environ = dict(env if env is not None else os.environ)
    pin = (manifest.get("artifacts") or {}).get(dest.name)
    if not isinstance(pin, dict) or not pin.get("sha256"):
        return False, (f"no sha256 pin for {dest.name} in "
                       f"{MANIFEST_REL} — refusing an unverified "
                       "download")
    # Wave 81: an unpublished pin has no release to fetch — skip
    # the guaranteed-404 round-trip and go straight to build.
    # An explicit owner coordinate override (mirror/fork/other
    # tag) is the owner pointing at a real release: fetch then.
    status = str(manifest.get("status") or "unknown")
    overridden = any(str(environ.get(k, "")).strip() for k in (
        "NM_BRIDGE_ARTIFACT_BASE_URL", "NM_BRIDGE_ARTIFACT_TAG",
        "NM_BRIDGE_ARTIFACT_REPO"))
    if status != "published" and not overridden:
        return False, (
            f"release {manifest.get('tag') or '(untagged)'} is "
            f"{status} — fetch skipped (nothing published to "
            "download yet); build-from-source leg follows. "
            "Producer: rebuild, --repin, --publish-plan, gh "
            "release create, flip status to published "
            "(docs/BRIDGE_RELEASE_ARTIFACTS.md)")
    url = artifact_url(manifest, dest.name, environ)
    if not url:
        return False, ("no valid release coordinates (repo/tag/"
                       "base-url) — nothing to fetch from")
    sizing = profile_sizing(profile)
    expected_size = int(pin.get("size") or 0)
    max_bytes = min(_MAX_ARTIFACT_BYTES,
                    expected_size + (1 << 20) if expected_size
                    else _MAX_ARTIFACT_BYTES)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + f".part-{os.getpid()}")
    try:
        fetcher(url, part, sizing["timeout"], max_bytes,
                sizing["chunk"],
                str(environ.get("NM_BRIDGE_ARTIFACT_TOKEN", "")))
        if not part.is_file() or part.stat().st_size == 0:
            return False, f"download produced no file ({url})"
        if expected_size and part.stat().st_size != expected_size:
            return False, (f"size mismatch for {dest.name}: got "
                           f"{part.stat().st_size}, pin says "
                           f"{expected_size} — download discarded")
        digest = _sha256(part)
        if digest != str(pin["sha256"]).lower():
            return False, (f"sha256 mismatch for {dest.name}: got "
                           f"{digest[:12]}…, pin says "
                           f"{str(pin['sha256'])[:12]}… — download "
                           "discarded, nothing installed")
        os.replace(part, dest)
        if os.name != "nt":
            os.chmod(dest, 0o755)
        return True, (f"fetched {dest.name} from {url} "
                      f"(sha256 verified, profile "
                      f"{sizing['profile']})")
    except Exception as exc:  # noqa: BLE001 - failure is the answer
        return False, (f"fetch failed ({type(exc).__name__}: "
                       f"{exc}) — no release artifact installed")
    finally:
        part.unlink(missing_ok=True)


def _default_builder(bridge: str, repo: Path,
                     dest: Path) -> tuple[bool, str]:
    if bridge == "whatsapp":
        from .social.chat.whatsapp_bridge_rebuild import rebuild_bridge
        report = rebuild_bridge(repo, fetch_fallback=False)
        return (bool(report.ok and dest.is_file()),
                f"wave-49 rebuild: {report.action} — {report.detail}")
    from .computer.provision import ProvisionError, build_bridge
    try:
        built = build_bridge(into=dest)
    except ProvisionError as exc:
        return False, str(exc)
    return built.is_file(), "built from bridge/desktopbridge"


def ensure_artifact(bridge: str, repo: Path | None = None, *,
                    dest: Path | None = None,
                    platform: str | None = None,
                    fetcher: Fetcher = _default_fetcher,
                    builder: Builder | None = None,
                    env: Mapping[str, str] | None = None,
                    profile: str | None = None,
                    allow_build: bool = True,
                    ) -> ArtifactReport:
    """The provisioning ladder for one bridge binary:
    present → fetch+verify → build → setup card.  Owner stop
    halts fetch/build (a present binary still serves)."""
    root = Path(repo) if repo is not None else repo_root_default()
    environ = dict(env if env is not None else os.environ)
    filename = artifact_filename(bridge, platform)
    target = Path(dest) if dest is not None else \
        root / "bridge" / "bin" / filename
    manifest = load_manifest(root)
    steps: list[str] = []

    if target.is_file() and target.stat().st_size > 0:
        pin = (manifest.get("artifacts") or {}).get(filename) or {}
        if pin.get("sha256") and _sha256(target) != \
                str(pin["sha256"]).lower():
            steps.append(
                "present binary does not match the release pin "
                "(locally rebuilt or older) — kept as-is; the "
                "rebuild pipeline owns staleness verdicts")
        # Wave 76: a release pinned against an older whatsmeow
        # than go.mod now pins is a stale artifact even when its
        # sha256 matches — name it here; 'update' rebuilds.
        if bridge == "whatsapp":
            recorded = (manifest.get("bridge_pins") or {}).get(
                "whatsmeow")
            current_pin = _bridge_pins_dict(root).get("whatsmeow")
            if recorded and current_pin and recorded != current_pin:
                steps.append(
                    f"release pinned against whatsmeow {recorded}, "
                    f"bridge/gobridge/go.mod now pins "
                    f"{current_pin} — stale artifact; say 'update' "
                    "and Devon rebuilds against the current pin")
        return ArtifactReport(bridge, filename, str(target), True,
                              "found", "already in bridge/bin/",
                              steps)

    if owner_stopped(environ):
        card = setup_card(bridge, root, manifest,
                          "owner stop (NM_BRIDGE_PROVISION_STOP) "
                          "is on — fetch and build are halted")
        return ArtifactReport(bridge, filename, str(target), False,
                              "owner-stop",
                              "provisioning halted by owner stop",
                              steps, card)

    if _fetch_disabled(environ):
        steps.append("fetch leg disabled by owner "
                     "(NM_BRIDGE_FETCH=off)")
    else:
        ok, detail = fetch_artifact(
            bridge, root, target, manifest, fetcher=fetcher,
            env=environ, profile=profile)
        steps.append(detail)
        if ok:
            return ArtifactReport(bridge, filename, str(target),
                                  True, "fetched", detail, steps)

    if allow_build:
        build = builder or _default_builder
        try:
            ok, detail = build(bridge, root, target)
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        steps.append(f"build-from-source: {detail}")
        if ok and target.is_file():
            return ArtifactReport(bridge, filename, str(target),
                                  True, "built", detail, steps)

    reason = steps[-1] if steps else "no route attempted"
    card = setup_card(bridge, root, manifest, reason)
    return ArtifactReport(bridge, filename, str(target), False,
                          "setup-card",
                          "no artifact fetched and no build landed",
                          steps, card)


def ensure_all(repo: Path | None = None, *,
               bridges: Sequence[str] = ("whatsapp", "desktop"),
               platforms: Sequence[str] | None = None,
               profile: str | None = None,
               **kwargs: Any) -> list[ArtifactReport]:
    """Ensure every bridge (this platform by default; both
    platforms with ``platforms=("linux", "windows")`` — the
    release-staging shape).  Parallelism is profile-sized."""
    root = Path(repo) if repo is not None else repo_root_default()
    plats = list(platforms) if platforms else [None]  # type: ignore[list-item]
    jobs = [(b, p) for b in bridges for p in plats]
    sizing = profile_sizing(profile)
    workers = max(1, min(sizing["parallel"], len(jobs)))

    def run(job: tuple[str, str | None]) -> ArtifactReport:
        bridge, plat = job
        return ensure_artifact(bridge, root, platform=plat,
                               profile=profile, **kwargs)

    if workers == 1:
        return [run(job) for job in jobs]
    with ThreadPoolExecutor(max_workers=workers,
                            thread_name_prefix="bridge-artifacts",
                            work_kind="io") as pool:
        # fetch/build legs wait on network/subprocess (io physics)
        return list(pool.map(run, jobs))


# ── producer side: repin + publish plan ───────────────────────────

def _source_hash(root: Path, bridge: str) -> str:
    src = root / ARTIFACTS[bridge]["source_dir"]
    files = [p for p in sorted(src.glob("*.go"))
             if not p.name.endswith("_test.go")]
    for name in ("go.mod", "go.sum"):
        if (src / name).is_file():
            files.append(src / name)
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.name):
        digest.update(path.name.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def repin(repo: Path | None = None, *, tag: str,
          status: str = "unpublished") -> dict[str, Any]:
    """Regenerate ``bridge/ARTIFACTS.json`` pins from the binaries
    currently in ``bridge/bin/``.  Raises ValueError when any of
    the four is missing — a partial pin set never ships."""
    root = Path(repo) if repo is not None else repo_root_default()
    if not _TAG_RE.match(tag):
        raise ValueError(f"invalid release tag: {tag!r}")
    previous = load_manifest(root)
    artifacts: dict[str, Any] = {}
    for bridge, spec in ARTIFACTS.items():
        for plat in ("linux", "windows"):
            name = spec[plat]
            path = root / "bridge" / "bin" / name
            if not path.is_file():
                raise ValueError(
                    f"cannot repin: {name} missing from bridge/bin/ "
                    "(rebuild first)")
            artifacts[name] = {
                "bridge": bridge, "platform": plat, "arch": "amd64",
                "sha256": _sha256(path),
                "size": path.stat().st_size,
            }
    manifest = {
        "schema": 1,
        "repo": previous.get("repo") or "Oluwacutyp/nomorals-2.0",
        "tag": tag,
        "status": status,
        "stale_pin": False,
        "sources_hash_at_pin": {
            b: _source_hash(root, b) for b in ARTIFACTS},
        # Wave 76: which dependency pins these binaries were built
        # against (single-source registry), so a later pin move
        # makes the artifact detectably stale instead of silently
        # old.
        "bridge_pins": _bridge_pins_dict(root),
        "artifacts": artifacts,
    }
    target = root / MANIFEST_REL
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True)
                   + "\n")
    os.replace(tmp, target)
    return manifest


#: Desktop bridge wire protocol the --version handshake must name
#: (nomorals/computer/protocol.py PROTOCOL_VERSION).
DESKTOP_PROTOCOL = 1

_DESKTOP_VERSION_RE = re.compile(
    r"devon-desktop-bridge\s+(?P<program>\S+)\s*"
    r"\(commit\s+(?P<commit>[^,]+),\s*built\s+(?P<built>[^,]+),"
    r"\s*source\s+(?P<source>[0-9a-fA-F]+|unknown),"
    r"\s*protocol\s+(?P<protocol>\d+),"
    r"\s*platform\s+(?P<platform>[^)]+)\)")


def parse_desktop_version_string(text: str) -> dict[str, Any]:
    """Parse a desktop-bridge ``--version`` line (wave 81).
    ``{}`` when the line is not that handshake — a pre-wave-81
    binary prints nothing, which is exactly the stale signal."""
    match = _DESKTOP_VERSION_RE.search(text or "")
    if not match:
        return {}
    return {
        "program": match.group("program"),
        "commit": match.group("commit").strip(),
        "built": match.group("built").strip(),
        "source_hash": match.group("source").strip().lower(),
        "protocol": int(match.group("protocol")),
        "platform": match.group("platform").strip(),
    }


# HandshakeRunner(argv) -> (returncode, combined_output).
HandshakeRunner = Callable[[Sequence[str]], tuple[int, str]]


def _default_handshake_runner(argv: Sequence[str],
                              ) -> tuple[int, str]:
    try:
        # stdin DEVNULL: a pre-wave-81 desktop binary treats
        # --version as protocol input and would wait on stdin.
        done = subprocess.run(list(argv), capture_output=True,
                              stdin=subprocess.DEVNULL,
                              text=True, timeout=10)
    except Exception as exc:  # noqa: BLE001 - failure is the answer
        return 1, f"{type(exc).__name__}: {exc}"
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _git_target(root: Path) -> tuple[str, list[str]]:
    """(HEAD sha, problems) for ``gh release create --target``.

    The tag must point at the commit whose tree carries the
    manifest + sources the assets were pinned from, so a dirty
    bridge tree (uncommitted repin/source/pin edits) refuses:
    commit first, then publish — never a tag describing bytes
    its tree does not contain."""
    def git(*args: str) -> tuple[int, str]:
        try:
            done = subprocess.run(
                ["git", *args], cwd=str(root), capture_output=True,
                text=True, timeout=30)
        except Exception as exc:  # noqa: BLE001
            return 1, f"{type(exc).__name__}: {exc}"
        return done.returncode, (done.stdout or "") + \
            (done.stderr or "")

    code, out = git("rev-parse", "HEAD")
    sha = out.strip().splitlines()[0].strip() if out.strip() else ""
    if code != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha):
        return "", [f"cannot resolve HEAD for --target "
                    f"({out.strip()[:160] or 'no git checkout'}) — "
                    "publish from the committed tree"]
    code, out = git(
        "status", "--porcelain", "--", str(MANIFEST_REL),
        "bridge/gobridge", "bridge/desktopbridge",
        "bridge/package.json")
    dirty = [line for line in out.splitlines() if line.strip()]
    if code != 0:
        return sha, [f"cannot check bridge tree cleanliness: "
                     f"{out.strip()[:160]}"]
    if dirty:
        return sha, ["bridge sources/manifest dirty vs HEAD "
                     f"({'; '.join(dirty[:6])}) — commit the "
                     "repin/sources first so --target HEAD "
                     "describes the pinned bytes"]
    return sha, []


def _native_handshakes(root: Path, current_sources: dict[str, str],
                       current_pins: Mapping[str, Any],
                       runner: HandshakeRunner,
                       ) -> tuple[dict[str, Any], list[str]]:
    """Run each native-platform binary's ``--version`` and check
    it against current sources/pins.  Cross-platform assets
    cannot execute here; their sha256 pin + completeness gate
    is their proof, named as such in the plan.  Returns
    (handshake-by-bridge, stale-class problems)."""
    problems: list[str] = []
    shakes: dict[str, Any] = {}
    for bridge in ARTIFACTS:
        name = artifact_filename(bridge)
        path = root / "bridge" / "bin" / name
        if not path.is_file():
            shakes[bridge] = {"binary": name, "checked": False,
                              "reason": "missing (completeness "
                                        "gate names it)"}
            continue
        code, text = runner([str(path), "--version"])
        if bridge == "whatsapp":
            try:
                from .social.chat.whatsapp_bridge_rebuild import (
                    CAPABILITIES, parse_version_string)
                shake = parse_version_string(text) \
                    if code == 0 else {}
                caps = list(CAPABILITIES)
            except Exception:  # noqa: BLE001
                shake, caps = {}, []
            shakes[bridge] = {"binary": name, "checked": True,
                              **shake}
            if not shake:
                problems.append(
                    f"{name} --version handshake failed (exit "
                    f"{code}): {text.strip()[:160] or 'no output'}")
                continue
            if shake.get("source_hash") != current_sources[bridge]:
                problems.append(
                    f"{name} handshake source "
                    f"{str(shake.get('source_hash'))[:12]}… != "
                    f"current gobridge sources "
                    f"{current_sources[bridge][:12]}… — rebuild "
                    "+ repin before publishing")
            missing = [c for c in caps
                       if c not in shake.get("capabilities", [])]
            if missing:
                problems.append(
                    f"{name} handshake missing capabilities: "
                    + ", ".join(missing))
            pin = str(current_pins.get("whatsmeow") or "")
            if pin and shake.get("whatsmeow") != pin:
                problems.append(
                    f"{name} handshake whatsmeow "
                    f"{shake.get('whatsmeow')} != go.mod pin {pin}")
        else:
            shake = parse_desktop_version_string(text) \
                if code == 0 else {}
            shakes[bridge] = {"binary": name, "checked": True,
                              **shake}
            if not shake:
                problems.append(
                    f"{name} --version handshake failed (exit "
                    f"{code}): {text.strip()[:160] or 'no output'} "
                    "— pre-wave-81 binary or not a desktop "
                    "bridge; rebuild + repin before publishing")
                continue
            if shake.get("source_hash") != current_sources[bridge]:
                problems.append(
                    f"{name} handshake source "
                    f"{str(shake.get('source_hash'))[:12]}… != "
                    f"current desktopbridge sources "
                    f"{current_sources[bridge][:12]}… — rebuild "
                    "+ repin before publishing")
            if shake.get("protocol") != DESKTOP_PROTOCOL:
                problems.append(
                    f"{name} handshake protocol "
                    f"{shake.get('protocol')} != expected "
                    f"{DESKTOP_PROTOCOL}")
    return shakes, problems



def publish_plan(repo: Path | None = None, *,
                 allow_stale: bool = False,
                 stage: bool = True,
                 runner: HandshakeRunner | None = None,
                 head_sha: str | None = None) -> dict[str, Any]:
    """Stage the four pinned binaries + SHA256SUMS for a GitHub
    Release and return the exact publish command.  Upload itself
    needs owner credentials and is never done here.

    Wave-81 gates, all named in ``problems`` (stale-class gates
    downgrade to ``warnings`` under ``allow_stale`` — a labelled
    continuity release; completeness/pin-byte/target gates never
    downgrade):

    * completeness — exactly the four expected assets pinned
      (whatsapp+desktop × linux+windows), each pin's
      bridge/platform/arch/sha256/size well-formed, tag/repo
      valid, present bytes matching their pin;
    * source-hash — ``sources_hash_at_pin`` equals the current
      gobridge/desktopbridge source hash for both bridges;
    * pins — recorded ``bridge_pins`` equals the current
      single-source registry (baileys/whatsmeow/sqlite/go/node);
    * native handshake — each native-platform binary's
      ``--version`` proves current source (+ caps/whatsmeow for
      WhatsApp, protocol for desktop); cross-platform assets
      ride their sha256 pin, named in the plan;
    * target — ``gh release create --target <HEAD sha>`` with a
      clean bridge tree, so the tag describes the pinned bytes.

    ``runner``/``head_sha`` are test seams (fake handshake legs,
    no git checkout needed); production resolves both for real.
    Release notes carry every asset sha256 + source hashes +
    pins, so the release page itself is auditable."""
    root = Path(repo) if repo is not None else repo_root_default()
    manifest = load_manifest(root)
    problems: list[str] = []
    warnings: list[str] = []

    def stale_gate(msg: str) -> None:
        (warnings if allow_stale else problems).append(msg)

    if not manifest:
        problems.append(f"no {MANIFEST_REL} manifest")
    if manifest.get("stale_pin"):
        stale_gate(
            "pinned WhatsApp binaries are stale (pre-wave-49, no "
            "source stamp) — rebuild + repin first, or pass "
            "--allow-stale for a labelled continuity release")
    tag = str(manifest.get("tag") or "")
    repo_slug = str(manifest.get("repo") or "")
    if not _TAG_RE.match(tag):
        problems.append(f"manifest tag {tag!r} is not a valid "
                        "release tag — repin with --tag")
    if not _SLUG_RE.match(repo_slug):
        problems.append(f"manifest repo {repo_slug!r} is not an "
                        "owner/name slug")

    # Completeness: exactly the expected four, well-formed pins,
    # present bytes matching.
    expected: dict[str, tuple[str, str]] = {
        spec[plat]: (bridge, plat)
        for bridge, spec in ARTIFACTS.items()
        for plat in ("linux", "windows")}
    pinned = manifest.get("artifacts") or {}
    if not isinstance(pinned, dict):
        problems.append("manifest artifacts is not a mapping")
        pinned = {}
    for name in sorted(set(pinned) - set(expected)):
        problems.append(f"manifest pins unknown artifact {name} "
                        "— completeness is exactly the four "
                        "bridge binaries")
    assets: list[Path] = []
    for name, (bridge, plat) in sorted(expected.items()):
        pin = pinned.get(name)
        if not isinstance(pin, dict):
            problems.append(f"{name} not pinned in {MANIFEST_REL} "
                            "— repin after a full rebuild")
            continue
        if pin.get("bridge") != bridge or \
                pin.get("platform") != plat or \
                pin.get("arch") != "amd64":
            problems.append(
                f"{name} pin identity {pin.get('bridge')}/"
                f"{pin.get('platform')}/{pin.get('arch')} != "
                f"{bridge}/{plat}/amd64")
        if not re.fullmatch(r"[0-9a-f]{64}",
                            str(pin.get("sha256") or "")):
            problems.append(f"{name} pin sha256 malformed")
        if not isinstance(pin.get("size"), int) or \
                int(pin.get("size") or 0) <= 0:
            problems.append(f"{name} pin size missing/invalid")
        path = root / "bridge" / "bin" / name
        if not path.is_file():
            problems.append(f"{name} missing from bridge/bin/")
        elif _sha256(path) != str(pin.get("sha256", "")).lower():
            problems.append(
                f"{name} does not match its pin — repin after a "
                "rebuild, never publish unpinned bytes")
        elif isinstance(pin.get("size"), int) and \
                path.stat().st_size != pin["size"]:
            problems.append(f"{name} size {path.stat().st_size} "
                            f"!= pin size {pin['size']}")
        else:
            assets.append(path)

    # Source-hash + pins gates vs the tree as it stands now.
    current_sources = {b: _source_hash(root, b) for b in ARTIFACTS}
    recorded_sources = manifest.get("sources_hash_at_pin") or {}
    for bridge in ARTIFACTS:
        recorded = str(recorded_sources.get(bridge) or "")
        if not recorded:
            stale_gate(f"manifest records no {bridge} source "
                       "hash at pin — repin so the release "
                       "proves which sources it carries")
        elif recorded != current_sources[bridge]:
            stale_gate(
                f"{bridge} sources moved since pin: recorded "
                f"{recorded[:12]}… != current "
                f"{current_sources[bridge][:12]}… — rebuild + "
                "repin, or --allow-stale continuity")
    current_pins = _bridge_pins_dict(root)
    recorded_pins = manifest.get("bridge_pins") or {}
    if not recorded_pins:
        stale_gate("manifest records no bridge_pins — repin so "
                   "the release proves its dependency pins")
    else:
        for key in ("baileys", "whatsmeow", "sqlite",
                    "go_version", "node_floor"):
            if recorded_pins.get(key) != current_pins.get(key):
                stale_gate(
                    f"bridge pin {key} moved since pin: "
                    f"recorded {recorded_pins.get(key)!r} != "
                    f"current {current_pins.get(key)!r} — "
                    "rebuild + repin, or --allow-stale "
                    "continuity")

    # Native handshake gate.
    shakes, shake_problems = _native_handshakes(
        root, current_sources, current_pins,
        runner or _default_handshake_runner)
    for msg in shake_problems:
        stale_gate(msg)

    # Target gate.
    if head_sha is not None:
        target = head_sha.strip()
        if not re.fullmatch(r"[0-9a-f]{40}", target):
            problems.append(f"head_sha {head_sha!r} is not a "
                            "full commit sha for --target")
    else:
        target, target_problems = _git_target(root)
        problems.extend(target_problems)

    notes_lines = [
        "WhatsApp + desktop Go bridge binaries; sha256 pins in "
        "bridge/ARTIFACTS.json.",
        f"target commit: {target or '(unresolved)'}",
        "assets (sha256):",
    ]
    for path in assets:
        notes_lines.append(f"  {_sha256(path)}  {path.name}")
    notes_lines.append("source hashes at pin:")
    for bridge in sorted(ARTIFACTS):
        notes_lines.append(
            f"  {bridge}: "
            f"{recorded_sources.get(bridge) or '(unrecorded)'}")
    notes_lines.append(
        "bridge pins: " + ", ".join(
            f"{k}={recorded_pins.get(k) or '(unrecorded)'}"
            for k in ("baileys", "whatsmeow", "sqlite",
                      "go_version", "node_floor")))
    if warnings:
        notes_lines.append("LABELLED CONTINUITY RELEASE "
                           "(--allow-stale):")
        notes_lines += [f"  ! {w}" for w in warnings]
    notes = "\n".join(notes_lines)

    plan: dict[str, Any] = {
        "ok": not problems, "problems": problems,
        "warnings": warnings,
        "tag": tag, "repo": repo_slug,
        "status": manifest.get("status", "unknown"),
        "target": target, "head_sha": target,
        "assets": [str(p) for p in assets], "command": "",
        "staged_to": "", "notes": notes,
        "source_hashes": {"recorded": dict(recorded_sources),
                          "current": current_sources},
        "bridge_pins": {"recorded": dict(recorded_pins),
                        "current": current_pins},
        "handshake": shakes,
        "handshake_scope": (
            "native-platform binaries executed (--version); "
            "cross-platform assets proven by sha256 pin + "
            "completeness only"),
    }
    if problems:
        return plan
    stage_dir = root / "bridge" / "bin" / "release-assets"
    if stage:
        stage_dir.mkdir(parents=True, exist_ok=True)
        sums = []
        for path in assets:
            shutil.copy2(path, stage_dir / path.name)
            sums.append(f"{_sha256(path)}  {path.name}")
        (stage_dir / "SHA256SUMS").write_text("\n".join(sums) + "\n")
        shutil.copy2(root / MANIFEST_REL,
                     stage_dir / "ARTIFACTS.json")
        plan["staged_to"] = str(stage_dir)
    names = " ".join(f"bridge/bin/release-assets/{p.name}"
                     for p in assets)
    plan["command"] = (
        f"gh release create {shlex.quote(tag)} {names} "
        "bridge/bin/release-assets/SHA256SUMS "
        "bridge/bin/release-assets/ARTIFACTS.json "
        f"--repo {shlex.quote(repo_slug)} "
        f"--target {target} "
        f"--title {shlex.quote(f'Devon bridge binaries {tag}')} "
        f"--notes {shlex.quote(notes)}")
    plan["after_publish"] = (
        "flip bridge/ARTIFACTS.json status to \"published\" and "
        "commit; owner hosts then self-provision via "
        "bridge/fetch.sh|fetch.bat or automatically at launch "
        "(fetch skips unpublished pins, wave 81)")
    return plan

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bridge release artifacts: fetch / ensure / "
                    "repin / publish-plan (binaries live in GitHub "
                    "Releases, pins in bridge/ARTIFACTS.json)")
    parser.add_argument("--repo", default=None)
    parser.add_argument("--bridge", default="all",
                        choices=["all", *ARTIFACTS])
    parser.add_argument("--check", action="store_true",
                        help="report presence + pins; touch nothing")
    parser.add_argument("--ensure", action="store_true",
                        help="present -> fetch+verify -> build -> "
                             "setup card (default action)")
    parser.add_argument("--fetch-only", action="store_true",
                        help="fetch leg only, no build fallback")
    parser.add_argument("--all-platforms", action="store_true",
                        help="both linux+windows binaries")
    parser.add_argument("--repin", action="store_true")
    parser.add_argument("--tag", default="")
    parser.add_argument("--publish-plan", action="store_true")
    parser.add_argument("--allow-stale", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.repo) if args.repo else repo_root_default()
    bridges = list(ARTIFACTS) if args.bridge == "all" \
        else [args.bridge]

    if args.repin:
        if not args.tag:
            print("--repin needs --tag bridge-YYYY.MM.DD.N")
            return 2
        try:
            manifest = repin(root, tag=args.tag)
        except ValueError as exc:
            print(f"repin refused: {exc}")
            return 2
        print(json.dumps(manifest, indent=2, sort_keys=True))
        return 0
    if args.publish_plan:
        plan = publish_plan(root, allow_stale=args.allow_stale)
        if args.json:
            print(json.dumps(plan, indent=2, sort_keys=True))
        else:
            for problem in plan["problems"]:
                print(f"  ! {problem}")
            for warning in plan.get("warnings") or []:
                print(f"  ~ continuity (--allow-stale): {warning}")
            if plan["ok"]:
                print(f"staged: {plan['staged_to']}")
                print(f"publish (owner credentials):\n"
                      f"  {plan['command']}")
                print(f"after: {plan['after_publish']}")
        return 0 if plan["ok"] else 2
    if args.check:
        manifest = load_manifest(root)
        rows = []
        for bridge in bridges:
            name = artifact_filename(bridge)
            path = root / "bridge" / "bin" / name
            pin = (manifest.get("artifacts") or {}).get(name) or {}
            rows.append({
                "bridge": bridge, "filename": name,
                "present": path.is_file(),
                "pin_sha256": pin.get("sha256", ""),
                "matches_pin": bool(
                    path.is_file() and pin.get("sha256")
                    and _sha256(path) == pin["sha256"]),
                "url": artifact_url(manifest, name),
                "release_status": manifest.get("status", "unknown"),
                "owner_stop": owner_stopped(),
                "bridge_pins_at_release":
                    manifest.get("bridge_pins") or {},
                "bridge_pins_current": _bridge_pins_dict(root),
            })
        print(json.dumps(rows, indent=2, sort_keys=True)
              if args.json else "\n".join(
                  f"{r['bridge']}: {r['filename']} "
                  f"present={r['present']} "
                  f"matches_pin={r['matches_pin']} "
                  f"release={r['release_status']}" for r in rows))
        return 0 if all(r["present"] for r in rows) else 1

    reports = ensure_all(
        root, bridges=bridges,
        platforms=("linux", "windows") if args.all_platforms
        else None,
        allow_build=not args.fetch_only)
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2,
                         sort_keys=True))
    else:
        for report in reports:
            print(report.render())
    return 0 if all(r.ok for r in reports) else 2


if __name__ == "__main__":
    sys.exit(main())
