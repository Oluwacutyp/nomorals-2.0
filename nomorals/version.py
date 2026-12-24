"""Version metadata — the smallest entry corporation.

Stdlib-only, no I/O, importable in microseconds from any layer
(it sits below L1).  ``parse_version`` is the one parser every
surface shares, so ``0.1.0``, ``1.2``, ``2.0.0-rc.3`` and
``3.1.4+build.9`` all mean the same thing everywhere; malformed
input raises ``ValueError`` naming the bad component instead of
crashing package import with a bare ``int()`` traceback.

Wave 14 completes the corporation: correct prerelease ordering
(``dev < alpha < beta < candidate < final`` via
:meth:`VersionInfo.sort_key` — raw tuple comparison orders the
level strings alphabetically and is kept only for
``sys.version_info`` shape compatibility), ``compare_versions``
and ``satisfies`` for upgrade gates, and metrics/health/QA with
a standalone entry (``python -m nomorals.version``).

Wave 15 completes it honestly: ``__version__`` here is the single
source every surface reads (package, CLI parser, API, hub,
``python -m nomorals --version`` fast path via
:func:`format_version`; ``pyproject.toml`` packaging metadata is
pinned to it by ``tests/test_wave15_entry_version.py`` so the one
unavoidable copy cannot drift silently).  The standalone CLI
rejects unknown arguments with exit 2 instead of printing the
version and exiting 0, ``--help`` prints usage, ``--json``
answers machine-readably, an empty ``satisfies`` spec raises
instead of silently passing an upgrade gate, and
:class:`VersionInfo` validates its components.  QA records
its true verdict into department learning under ``version``
(lazily, fail-open; ``NM_VERSION_LEARNING=0`` disables) — parsing
itself never records, never imports, never does I/O.
Docs: ``docs/ROOT_ENTRY.md``.
"""

from __future__ import annotations

import os
import re
import sys
import threading
import time
from collections import namedtuple
from typing import Any, Sequence

__version__ = "0.1.0"

DEPARTMENT = "version"
SCHEMA = "nomorals.version/v2"

_LOCK = threading.Lock()
_METRICS: dict[str, Any] = {
    "parses": 0, "parse_failures": 0, "comparisons": 0,
    "qa_runs": 0, "qa_failures": 0, "last_qa_ok": None,
}

__all__ = ["__version__", "version_info", "version_tuple",
           "parse_version", "VersionInfo", "DEPARTMENT", "SCHEMA",
           "compare_versions", "satisfies", "format_version",
           "ComponentStamp", "HandshakeResult", "component_stamps",
           "register_component", "verify_handshake",
           "component_census", "component_digest",
           "register_all_components", "build_deploy_manifest",
           "verify_deploy_manifest",
           "metrics", "health", "qa_self_check", "main"]


def format_version() -> str:
    """The one spelled form: ``nomorals <__version__>``.

    Every ``--version`` surface prints this (or the bare
    ``__version__``); no surface spells its own copy.
    """
    return f"nomorals {__version__}"


class VersionInfo(namedtuple(
        "VersionInfo",
        ["major", "minor", "patch", "releaselevel", "serial"],
        defaults=["final", 0])):
    """sys.version_info-shaped tuple: comparable, sliceable.

    Components are validated at construction: a negative or
    boolean component, or an unknown release level, raises
    ``ValueError`` naming it — an invalid version must never
    sort as if it were final.  (``typing.NamedTuple`` forbids
    overriding ``__new__``, hence the ``namedtuple`` base; the
    tuple/``_replace``/``_asdict`` surface is identical.)
    """

    __slots__ = ()

    major: int
    minor: int
    patch: int
    releaselevel: str
    serial: int

    def __new__(cls, major: int, minor: int, patch: int,
                releaselevel: str = "final",
                serial: int = 0) -> "VersionInfo":
        for name, value in (("major", major), ("minor", minor),
                            ("patch", patch), ("serial", serial)):
            if isinstance(value, bool) or not isinstance(value, int) \
                    or value < 0:
                raise ValueError(
                    f"invalid version {name}: {value!r}")
        if releaselevel not in _LEVEL_ORDER:
            raise ValueError(
                f"invalid version releaselevel: {releaselevel!r}")
        return super().__new__(cls, major, minor, patch,
                               releaselevel, serial)

    def __str__(self) -> str:
        """Canonical string; bare pre-1.0 alpha stays unspelled."""
        base = f"{self.major}.{self.minor}.{self.patch}"
        # Bare alpha on a 0.x line (the pre-1.0 label) is not
        # spelled, so str(version_info) == __version__.  An alpha
        # on a release line is real information and is spelled.
        bare_alpha = self.releaselevel == "alpha" \
            and self.major == 0 and not self.serial
        if self.releaselevel != "final" and not bare_alpha:
            base += f"-{self.releaselevel}"
            if self.serial:
                base += f".{self.serial}"
        elif self.serial:
            base += f"-{self.releaselevel}.{self.serial}"
        return base

    @property
    def is_prerelease(self) -> bool:
        """True for dev/alpha/beta/candidate builds."""
        return self.releaselevel != "final"

    @property
    def sort_key(self) -> tuple[int, int, int, int, int]:
        """Correct ordering key: dev<alpha<beta<candidate<final."""
        return (self.major, self.minor, self.patch,
                _LEVEL_ORDER.get(self.releaselevel, 4), self.serial)


# Back-compat private alias (older imports).
_VersionInfo = VersionInfo

_LEVELS = {
    "a": "alpha", "alpha": "alpha",
    "b": "beta", "beta": "beta",
    "rc": "candidate", "candidate": "candidate",
    "dev": "dev", "final": "final", "": "final",
}
_LEVEL_ORDER = {"dev": 0, "alpha": 1, "beta": 2, "candidate": 3,
                "final": 4}
_RE = re.compile(
    r"^\s*v?(?P<major>\d+)(?:\.(?P<minor>\d+))?"
    r"(?:\.(?P<patch>\d+))?"
    r"(?:[-.]?(?P<level>alpha|beta|candidate|rc|dev|a|b)"
    r"\.?(?P<serial>\d+)?)?"
    r"(?:\+[0-9A-Za-z.-]+)?\s*$")


def parse_version(text: str) -> VersionInfo:
    """Parse a version string; ``ValueError`` on malformed input."""
    match = _RE.match(str(text or ""))
    with _LOCK:
        _METRICS["parses"] += 1
        if match is None:
            _METRICS["parse_failures"] += 1
    if match is None:
        raise ValueError(f"unparseable version: {text!r}")
    parts = match.groupdict()
    for name in ("major", "minor", "patch", "serial"):
        digits = parts[name] or ""
        if len(digits) > 18:
            with _LOCK:
                _METRICS["parse_failures"] += 1
            raise ValueError(
                f"unparseable version: {text!r} "
                f"({name} component too large)")
    return VersionInfo(
        major=int(parts["major"]),
        minor=int(parts["minor"] or 0),
        patch=int(parts["patch"] or 0),
        releaselevel=_LEVELS[(parts["level"] or "").lower()],
        serial=int(parts["serial"] or 0),
    )


version_info = parse_version(__version__)
# Pre-1.0 substrate: honest alpha label, as before wave 13.
if version_info.major == 0 and version_info.releaselevel == "final":
    version_info = version_info._replace(releaselevel="alpha")

#: Plain comparable tuple for ``version_tuple >= (0, 1, 0)`` checks.
version_tuple: tuple[int, int, int] = (
    version_info.major, version_info.minor, version_info.patch)

def compare_versions(left: str | VersionInfo,
                     right: str | VersionInfo) -> int:
    """-1/0/1 by correct prerelease ordering (upgrade gates)."""
    a = left if isinstance(left, VersionInfo) \
        else parse_version(str(left))
    b = right if isinstance(right, VersionInfo) \
        else parse_version(str(right))
    with _LOCK:
        _METRICS["comparisons"] += 1
    return (a.sort_key > b.sort_key) - (a.sort_key < b.sort_key)


def satisfies(version: str | VersionInfo, spec: str) -> bool:
    """True if ``version`` meets a comma spec (``>=1.2,<2``).

    Operators: ``>= <= > < == !=`` (bare version means ``==``).
    A malformed clause raises ``ValueError`` naming it — an
    upgrade gate must never silently pass on a typo.
    """
    info = version if isinstance(version, VersionInfo) \
        else parse_version(str(version))
    if not str(spec or "").strip(" ,"):
        raise ValueError("empty version spec: a gate with no "
                         "clauses must not silently pass")
    for clause in str(spec or "").split(","):
        clause = clause.strip()
        if not clause:
            continue
        match = re.match(r"^(>=|<=|==|!=|>|<)?\s*(.+)$", clause)
        if match is None:  # pragma: no cover - regex is total
            raise ValueError(f"unparseable spec clause: {clause!r}")
        op = match.group(1) or "=="
        try:
            bound = parse_version(match.group(2))
        except ValueError:
            raise ValueError(
                f"unparseable spec clause: {clause!r}") from None
        cmp = (info.sort_key > bound.sort_key) - \
            (info.sort_key < bound.sort_key)
        holds = {">=": cmp >= 0, "<=": cmp <= 0, ">": cmp > 0,
                 "<": cmp < 0, "==": cmp == 0, "!=": cmp != 0}[op]
        if not holds:
            return False
    return True


# ── deploy handshake (wave 62) ────────────────────────────────────
# Components register their stamp (name, version, protocol) as
# they load; a peer/deploy presents its stamps and verify_handshake
# answers compatible or names every mismatch — missing component,
# protocol drift, version outside the accepted spec.  A half-
# applied deploy is named at handshake time, not discovered as
# silent misbehavior between mismatched halves.

from dataclasses import dataclass as _dataclass


@_dataclass(frozen=True)
class ComponentStamp:
    name: str
    version: str = ""
    protocol: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "version": self.version,
                "protocol": self.protocol}


@_dataclass(frozen=True)
class HandshakeResult:
    compatible: bool
    problems: tuple[str, ...] = ()
    checked: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"compatible": self.compatible,
                "problems": list(self.problems),
                "checked": list(self.checked)}


_COMPONENTS: dict[str, ComponentStamp] = {}


def register_component(name: str, *, version: str = "",
                       protocol: int = 0) -> ComponentStamp:
    """Register (or refresh) this build's stamp for a component."""
    stamp = ComponentStamp(str(name), str(version or __version__),
                           int(protocol))
    with _LOCK:
        _COMPONENTS[stamp.name] = stamp
    return stamp


def component_stamps() -> dict[str, dict[str, Any]]:
    """This build's registered component stamps, core included."""
    with _LOCK:
        stamps = dict(_COMPONENTS)
    stamps.setdefault("core", ComponentStamp("core", __version__, 0))
    return {name: stamp.to_dict()
            for name, stamp in sorted(stamps.items())}


def verify_handshake(remote: dict[str, Any], *,
                     required: Sequence[str] | None = None,
                     version_specs: dict[str, str] | None = None
                     ) -> HandshakeResult:
    """Check a peer's component stamps against this build's.

    Every required component must be present on both sides with
    the same protocol; versions must satisfy ``version_specs``
    when given.  All mismatches are named, not just the first."""
    local = component_stamps()
    names = list(required) if required is not None else sorted(local)
    problems: list[str] = []
    for name in names:
        mine = local.get(name)
        theirs = remote.get(name) if isinstance(remote, dict) else None
        if mine is None:
            problems.append(f"{name}: not registered in this build")
            continue
        if not isinstance(theirs, dict):
            problems.append(f"{name}: missing from peer handshake")
            continue
        if int(theirs.get("protocol") or 0) != int(mine["protocol"]):
            problems.append(
                f"{name}: protocol {theirs.get('protocol')} != "
                f"this build's {mine['protocol']}")
        # Digest-carrying stamps (register_all_components): a peer
        # component whose source digest differs is a half-applied
        # deploy, named even when protocol and version match.
        mine_v, theirs_v = str(mine["version"]), \
            str(theirs.get("version") or "")
        if "+" in mine_v and "+" in theirs_v and mine_v != theirs_v:
            problems.append(
                f"{name}: source digest {theirs_v.split('+', 1)[1]} "
                f"!= this build's {mine_v.split('+', 1)[1]} "
                "(half-applied deploy)")
        spec = (version_specs or {}).get(name)
        if spec:
            try:
                if not satisfies(str(theirs.get("version") or ""), spec):
                    problems.append(
                        f"{name}: version {theirs.get('version')!r} "
                        f"outside {spec!r}")
            except ValueError:
                problems.append(
                    f"{name}: unparseable version "
                    f"{theirs.get('version')!r}")
    return HandshakeResult(compatible=not problems,
                           problems=tuple(problems),
                           checked=tuple(names))


# ── all-components census + deploy manifest (wave 64) ────────────
# The handshake above only proved components that chose to
# register.  The census is derived from the tree itself — every
# top-level package and module under the package root is a
# component, no hand-kept list to drift — and each component's
# stamp carries a digest of its own source, so a component left
# on old code by a half-applied deploy cannot present a current
# stamp: its digest is computed from the stale files themselves.
# register_all_components() registers the whole census;
# build_deploy_manifest()/verify_deploy_manifest() pin a release
# and name every missing, extra, or drifted component against it.

import hashlib as _hashlib
from pathlib import Path as _Path

#: path -> (size, mtime_ns, sha256 hex); repeat digests over an
#: unchanged tree are stat-only, so idle re-verification is cheap.
_FILE_DIGESTS: dict[str, tuple[int, int, str]] = {}


def _package_root(root: str | _Path | None) -> _Path:
    return _Path(root) if root is not None else _Path(__file__).parent


def component_census(root: str | _Path | None = None) -> tuple[str, ...]:
    """Every component in the tree: top-level packages (dirs with
    ``__init__.py``) plus top-level modules, sorted.  Derived from
    the filesystem, never a hand-kept list."""
    base = _package_root(root)
    names: list[str] = []
    for entry in sorted(base.iterdir()):
        if entry.is_dir() and (entry / "__init__.py").is_file():
            names.append(entry.name)
        elif entry.is_file() and entry.suffix == ".py" \
                and entry.name != "__init__.py":
            names.append(entry.stem)
    return tuple(names)


def _component_files(name: str, base: _Path) -> list[_Path]:
    pkg = base / name
    if pkg.is_dir():
        return sorted(p for p in pkg.rglob("*.py")
                      if "__pycache__" not in p.parts)
    module = base / f"{name}.py"
    return [module] if module.is_file() else []


def _file_digest(path: _Path) -> str:
    stat = path.stat()
    key = str(path)
    cached = _FILE_DIGESTS.get(key)
    if cached and cached[0] == stat.st_size \
            and cached[1] == stat.st_mtime_ns:
        return cached[2]
    digest = _hashlib.sha256(path.read_bytes()).hexdigest()
    with _LOCK:
        _FILE_DIGESTS[key] = (stat.st_size, stat.st_mtime_ns, digest)
    return digest


def component_digest(name: str, root: str | _Path | None = None) -> str:
    """Source digest of one component: sha256 over its sorted
    relative paths and per-file digests.  Empty string when the
    component does not exist in the tree (named, never faked)."""
    base = _package_root(root)
    files = _component_files(str(name), base)
    if not files:
        return ""
    hasher = _hashlib.sha256()
    for path in files:
        hasher.update(str(path.relative_to(base)).encode())
        hasher.update(b"\0")
        hasher.update(_file_digest(path).encode())
        hasher.update(b"\0")
    return hasher.hexdigest()


def register_all_components(
        root: str | _Path | None = None, *,
        with_digest: bool = True) -> dict[str, dict[str, Any]]:
    """Register a stamp for EVERY census component and return all
    stamps.  Explicit protocol registrations (e.g. command_claims)
    keep their protocol; census stamps carry
    ``<version>+<digest-prefix>`` when ``with_digest`` so a stale
    component is detectable by :func:`verify_handshake`."""
    base = _package_root(root)
    for name in component_census(base):
        version = __version__
        if with_digest:
            digest = component_digest(name, base)
            if digest:
                version = f"{__version__}+{digest[:12]}"
        with _LOCK:
            existing = _COMPONENTS.get(name)
            protocol = existing.protocol if existing else 0
            _COMPONENTS[name] = ComponentStamp(name, version, protocol)
    return component_stamps()


def build_deploy_manifest(
        root: str | _Path | None = None) -> dict[str, Any]:
    """Pin this tree as a release: every census component with its
    source digest and file count."""
    base = _package_root(root)
    components = {}
    for name in component_census(base):
        components[name] = {
            "version": __version__,
            "digest": component_digest(name, base),
            "files": len(_component_files(name, base)),
        }
    return {"schema": "nomorals.deploy_manifest/v1",
            "version": __version__, "components": components}


def verify_deploy_manifest(
        manifest: dict[str, Any],
        root: str | _Path | None = None) -> HandshakeResult:
    """Check a tree against a release manifest: every component
    present with the pinned digest.  Missing, extra, and drifted
    (half-applied) components are all named."""
    base = _package_root(root)
    pinned = manifest.get("components") \
        if isinstance(manifest, dict) else None
    if not isinstance(pinned, dict) or not pinned:
        return HandshakeResult(
            compatible=False,
            problems=("manifest: no components pinned",), checked=())
    census = set(component_census(base))
    problems: list[str] = []
    for name in sorted(set(pinned) - census):
        problems.append(f"{name}: in manifest, missing from tree")
    for name in sorted(census - set(pinned)):
        problems.append(f"{name}: in tree, not in manifest "
                        "(unpinned component)")
    for name in sorted(census & set(pinned)):
        want = str((pinned[name] or {}).get("digest") or "")
        got = component_digest(name, base)
        if not want or got != want:
            problems.append(
                f"{name}: source digest {got[:12] or 'none'} != "
                f"manifest {want[:12] or 'none'} (half-applied deploy)")
    return HandshakeResult(compatible=not problems,
                           problems=tuple(problems),
                           checked=tuple(sorted(census)))


def metrics() -> dict[str, Any]:
    """Version metrics: parse/compare/QA counters (in-process)."""
    with _LOCK:
        return {**_METRICS, "department": DEPARTMENT,
                "schema": SCHEMA, "version": __version__}


def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: float | None = None,
                    status: str | None = None) -> dict[str, Any]:
    """Record one version outcome; learning never breaks parsing."""
    if os.environ.get("NM_VERSION_LEARNING", "").strip() == "0":
        return {"recorded": False, "error": "learning disabled by env"}
    try:
        from .core.department_learning import record_outcome

        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"recorded": False, "error": str(exc)}


def health() -> dict[str, Any]:
    """Department health: version, metrics, learning consumption."""
    report: dict[str, Any] = {
        "department": DEPARTMENT, "schema": SCHEMA,
        # Honest: a failed QA verdict is not "ok".
        "ok": _METRICS["qa_failures"] == 0,
        "version": __version__, "version_info": str(version_info),
        "is_prerelease": version_info.is_prerelease,
        "metrics": metrics(),
        "standalone": "python -m nomorals.version",
    }
    learning: dict[str, Any] = {"department": DEPARTMENT}
    try:
        from .core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        learning["stats"] = department_learning_stats(DEPARTMENT)
        learning["evolution_targets"] = evolution_targets(5)
    except Exception as exc:  # noqa: BLE001 - honest absence
        learning["known"] = False
        learning["error"] = f"{type(exc).__name__}: {exc}"
    report["learning"] = learning
    return report


def qa_self_check() -> dict[str, Any]:
    """Standalone proof: parsing, ordering, spec gates, recovery."""
    started = time.perf_counter()
    checks: dict[str, bool] = {}
    checks["canonical"] = str(version_info) == __version__
    checks["ordering"] = (
        parse_version("2.0.0-dev").sort_key
        < parse_version("2.0.0-alpha").sort_key
        < parse_version("2.0.0-beta.2").sort_key
        < parse_version("2.0.0-rc.3").sort_key
        < parse_version("2.0.0").sort_key)
    checks["alpha_spelled_on_release_line"] = \
        str(parse_version("1.0.0-alpha")) == "1.0.0-alpha"
    checks["build_metadata_ignored"] = \
        compare_versions("3.1.4+build.9", "3.1.4") == 0
    checks["satisfies"] = satisfies("1.5", ">=1.2,<2") and \
        not satisfies("2.0.0-rc.1", ">=2")
    try:
        parse_version("not-a-version")
        checks["malformed_raises_named"] = False
    except ValueError as exc:
        checks["malformed_raises_named"] = "not-a-version" in str(exc)
    try:
        satisfies("1.0", ">=banana")
        checks["bad_spec_raises_named"] = False
    except ValueError as exc:
        checks["bad_spec_raises_named"] = "banana" in str(exc)
    checks["single_source_format"] = \
        format_version() == f"nomorals {__version__}"
    checks["unknown_arg_rejected"] = \
        _classify_args(["--bogus-qa"])[0] == "error" \
        and _classify_args(["qa", "extra"])[0] == "error" \
        and _classify_args([])[0] == "version" \
        and _classify_args(["--help"])[0] == "help"
    try:
        satisfies("1.0", "")
        checks["empty_spec_rejected"] = False
    except ValueError:
        checks["empty_spec_rejected"] = True
    try:
        VersionInfo(1, 0, 0, "banana")
        checks["invalid_info_rejected"] = False
    except ValueError:
        checks["invalid_info_rejected"] = True
    ok = all(checks.values())
    with _LOCK:
        _METRICS["qa_runs"] += 1
        _METRICS["qa_failures"] += 0 if ok else 1
        _METRICS["last_qa_ok"] = ok
    _record_outcome("qa_self_check", ok, detail=str(checks),
                    latency_ms=(time.perf_counter() - started) * 1000,
                    status=None if ok else "errored")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "metrics": metrics(),
            "standalone": "python -m nomorals.version"}



_USAGE = """usage: python -m nomorals.version [--version | -V] [--qa] [--json]

Print the nomorals version (the single source: nomorals.version).
  (no args), --version, -V   print the bare version
  --qa, qa                   run the standalone QA proof
  --json                     machine-readable answer (with --qa: the QA report)
  --help, -h                 this usage
Unknown arguments are a usage error (exit 2), never version-and-0."""


def _classify_args(args: list[str]) -> tuple[str, bool, str]:
    """(action, want_json, error) for the standalone CLI.

    Actions: ``version`` / ``qa`` / ``help`` / ``error``.  Pure,
    so QA proves the contract without printing anything.
    """
    want_json = False
    action = "version"
    seen_action = False
    for arg in args:
        if arg == "--json":
            want_json = True
        elif arg in ("--help", "-h"):
            if seen_action or want_json:
                return "error", want_json, arg
            action, seen_action = "help", True
        elif arg in ("--qa", "qa"):
            if seen_action:
                return "error", want_json, arg
            action, seen_action = "qa", True
        elif arg in ("--version", "-V"):
            if seen_action:
                return "error", want_json, arg
            action, seen_action = "version", True
        else:
            return "error", want_json, arg
    return action, want_json, ""


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone: version, QA verdict, JSON, or honest usage error."""
    args = list(sys.argv[1:] if argv is None else argv)
    if any(not isinstance(arg, str) for arg in args):
        print("nomorals.version: argv entries must be str",
              file=sys.stderr)
        return 2
    action, want_json, bad = _classify_args(args)
    if action == "error":
        print(f"nomorals.version: unknown argument: {bad}",
              file=sys.stderr)
        print(_USAGE, file=sys.stderr)
        return 2
    if action == "help":
        print(_USAGE)
        return 0
    if action == "qa":
        report = qa_self_check()
        if want_json:
            import json

            print(json.dumps(report, sort_keys=True))
        else:
            print(report)
        return 0 if report["ok"] else 1
    if want_json:
        import json

        print(json.dumps({
            "department": DEPARTMENT, "schema": SCHEMA,
            "version": __version__,
            "version_info": str(version_info),
            "is_prerelease": version_info.is_prerelease,
            "formatted": format_version(),
        }, sort_keys=True))
        return 0
    print(__version__)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
