"""Verification intake department: seeding specialists.

One specialist per domain, each owning its sources and its
honesty rule for what those sources can and cannot prove:
STATUS.md x provider registry agreement (llm), declared backend
tables (voice/media), binary presence (bridge), pinned census
claim (tools), plus owner-registered domains. Sources are
AST-parsed, never imported; specialists run on parallel lanes
with error isolation (a crash becomes an honest ``unknown``
row); seeds cache on source signatures with deep-copy isolation.
"""

from __future__ import annotations

import ast
import copy
import os
import threading
from pathlib import Path
from typing import Any, Iterable

from .domains import (
    DOMAINS,
    _REGISTERED_DOMAINS,
    _RISK,
    _record,
    _registry_lock,
)
from .records import Row

__all__ = ["clear_seed_cache", "repo_root", "seed_rows"]

def repo_root() -> Path:
    """The checkout root (this file is ``nomorals/verification/``)."""
    return Path(__file__).resolve().parents[2]


def _record_cmd(domain: str, name: str, status: str = "verified_live") -> str:
    return (f"nm verify-matrix record --domain {domain} --name {name} "
            f"--status {status} --result passed "
            f"--evidence '<what you ran and what you saw>'")


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return None


def _assigned_value(tree: ast.Module, varname: str) -> ast.expr | None:
    """The value node of the last module-level ``varname = ...``
    (Python semantics: the last assignment is the live one)."""
    found: ast.expr | None = None
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is not None and any(
                isinstance(t, ast.Name) and t.id == varname
                for t in targets):
            found = value
    return found


def _dict_str_keys(value: ast.expr | None) -> list[str]:
    if not isinstance(value, ast.Dict):
        return []
    return [k.value for k in value.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)]


def _tuple_strs(value: ast.expr | None) -> list[str]:
    if not isinstance(value, (ast.Tuple, ast.List)):
        return []
    return [e.value for e in value.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)]


def _tuple_first_strs(value: ast.expr | None) -> list[str]:
    """First element of each tuple in a tuple-of-tuples table."""
    if not isinstance(value, (ast.Tuple, ast.List)):
        return []
    out: list[str] = []
    for elt in value.elts:
        if isinstance(elt, (ast.Tuple, ast.List)) and elt.elts:
            first = elt.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                out.append(first.value)
    return out


def _subscript_assign_keys(tree: ast.Module, varname: str) -> list[str]:
    """Keys from ``varname["x"] = ...`` module-level statements."""
    out: list[str] = []
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if (isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == varname
                    and isinstance(target.slice, ast.Constant)
                    and isinstance(target.slice.value, str)):
                out.append(target.slice.value)
    return out


def _int_constant(tree: ast.Module, varname: str) -> int | None:
    value = _assigned_value(tree, varname)
    if isinstance(value, ast.Constant) and isinstance(value.value, int):
        return value.value
    return None


_STATUS_WORDS = {
    "verified live": "verified_live",
    "docs-verified only": "docs_verified",
    "conformance suite": "docs_verified",  # offline suite, not live
    "not verified": "unverified",
}


_REGISTRY_STATUS = {
    "live": "verified_live",
    "docs": "docs_verified",
    "conformance": "docs_verified",  # offline suite, not live
    "unverified": "unverified",
}


def _parse_status_md(text: str) -> dict[str, dict[str, str]]:
    """Provider rows from the STATUS.md markdown table."""
    rows: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or "---" in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 9 or cells[0] == "Provider":
            continue
        rows[cells[0]] = {
            "class": cells[1].strip("`"),
            "transport": cells[2],
            "verified": cells[6],
            "when": "" if cells[7] == "—" else cells[7],
            "how": cells[8],
        }
    return rows


def _parse_provider_registry(tree: ast.Module) -> dict[str, dict[str, str]]:
    """``{provider_id: {status, when, how}}`` from ProviderSpec calls."""
    out: dict[str, dict[str, str]] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "ProviderSpec"):
            continue
        kwargs = {kw.arg: kw.value for kw in node.keywords if kw.arg}

        def _str(key: str, kw: dict[str, ast.expr] = kwargs) -> str:
            value = kw.get(key)
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                return value.value
            return ""

        provider_id = _str("id")
        if not provider_id:
            continue
        verification: dict[str, str] = {}
        vnode = kwargs.get("verification")
        if isinstance(vnode, ast.Call):
            vkwargs = {kw.arg: kw.value for kw in vnode.keywords if kw.arg}
            for key in ("status", "when", "how"):
                value = vkwargs.get(key)
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    verification[key] = value.value
        out[provider_id] = verification
    return out


def _llm_rows(root: Path) -> list[Row]:
    status_path = root / "nomorals" / "llm" / "STATUS.md"
    registry_path = root / "nomorals" / "llm" / "providers" / "registry.py"
    from_md: dict[str, dict[str, str]] = {}
    try:
        from_md = _parse_status_md(status_path.read_text(encoding="utf-8"))
    except OSError:
        from_md = {}
    tree = _parse(registry_path)
    from_registry = _parse_provider_registry(tree) if tree else {}

    rows: list[Row] = []
    for name in sorted(set(from_md) | set(from_registry)):
        md = from_md.get(name)
        reg = from_registry.get(name)
        md_status = _STATUS_WORDS.get(md["verified"]) if md else None
        reg_status = (_REGISTRY_STATUS.get(reg.get("status", ""))
                      if reg else None)
        when = (md or {}).get("when", "") or (reg or {}).get("when", "")
        how = (md or {}).get("how", "") or (reg or {}).get("how", "")
        sources = []
        if md:
            sources.append("nomorals/llm/STATUS.md")
        if reg is not None:
            sources.append("nomorals/llm/providers/registry.py")

        if md_status and reg_status and md_status != reg_status:
            # Sources disagree: that is not verification of anything.
            status = "unknown"
            evidence = (
                f"CONFLICT: STATUS.md says {md['verified']!r} "
                f"({md_status}) but providers/registry.py says "
                f"{reg.get('status')!r} ({reg_status}); demoted to "
                f"unknown until reconciled. Recorded how: {how}")
            when = ""
        else:
            status = md_status or reg_status or "unknown"
            evidence = f"{how} [source: {', '.join(sources)}"
            if when:
                evidence += f"; stated when: {when}"
            evidence += "]"
            if status == "docs_verified" and (
                    "conformance" in (md or {}).get("verified", "")
                    or (reg or {}).get("status") == "conformance"):
                evidence += (" — offline conformance suite only; "
                             "explicitly not a live verification")
        if status != "verified_live":
            when = when if status == "docs_verified" else ""
        rows.append(Row(
            name=name, domain="llm", status=status, evidence=evidence,
            last_verified=when,
            how_to_verify=(
                f"make one real chat call through {name} with its "
                f"credential configured (offline pre-check: "
                f"`python -m pytest "
                f"tests/test_llm_provider_conformance.py -q`), then "
                f"record it: {_record_cmd('llm', name)}"),
            risk=_RISK["llm"],
            source="; ".join(sources),
            extra={"transport": (md or {}).get("transport", ""),
                   "provider_class": (md or {}).get("class", "")},
        ))
    return rows


def _table_rows(root: Path, rel: str, domain: str, prefix: str,
                varnames: Iterable[str], *, first_of_tuples: bool = False,
                check: str) -> list[Row]:
    tree = _parse(root / rel)
    if tree is None:
        return [Row(
            name=f"{prefix}:<unreadable>", domain=domain,
            status="unknown",
            evidence=f"{rel} could not be read/parsed at matrix-build "
                     f"time; no backend table seeded from it",
            how_to_verify=f"restore/read {rel}, then re-run "
                          f"`nm verify-matrix summary`",
            risk=_RISK[domain], source=rel)]
    names: list[str] = []
    for varname in varnames:
        value = _assigned_value(tree, varname)
        found = (_tuple_first_strs(value) if first_of_tuples
                 else _dict_str_keys(value) or _tuple_strs(value))
        found += _subscript_assign_keys(tree, varname)
        for found_name in found:
            if found_name not in names:
                names.append(found_name)
    return [Row(
        name=f"{prefix}:{name}", domain=domain, status="unknown",
        evidence=(f"declared in the backend table in {rel}; no "
                  f"verification record found in that source — "
                  f"declaration is not proof it runs here"),
        how_to_verify=(f"{check.format(name=name)}, then record it: "
                       f"{_record_cmd(domain, f'{prefix}:{name}')}"),
        risk=_RISK[domain], source=rel,
    ) for name in names]


def _voice_rows(root: Path) -> list[Row]:
    rows = _table_rows(
        root, "nomorals/voice/tts.py", "voice", "tts",
        ("BACKEND_CAPABILITIES", "_BACKENDS"),
        check="synthesize one real line with the {name} TTS backend "
              "on this machine and listen to / measure the output")
    rows += _table_rows(
        root, "nomorals/voice/stt.py", "voice", "stt",
        ("_STT_BACKENDS",),
        check="transcribe one real audio clip with the {name} STT "
              "backend on this machine and check the transcript")
    return rows


def _media_rows(root: Path) -> list[Row]:
    rows = _table_rows(
        root, "nomorals/media/videogen/registry.py", "media",
        "videogen", ("BACKENDS",),
        check="render one real clip with the {name} videogen backend "
              "on this machine and inspect the output file")
    rows += _table_rows(
        root, "nomorals/media/directed/lipsync.py", "media",
        "lipsync", ("BACKENDS",),
        check="run one real lip-sync pass with the {name} backend on "
              "this machine and inspect the output")
    rows += _table_rows(
        root, "nomorals/media/vocals.py", "media", "vocals",
        ("VOCAL_BACKENDS",), first_of_tuples=True,
        check="render one real vocal with the {name} backend on this "
              "machine and listen to / measure the output")
    return rows


_BRIDGE_SOURCE = {
    "whatsapp": "bridge/gobridge",
    "desktop": "bridge/desktopbridge",
}


def _bridge_rows(root: Path) -> list[Row]:
    bin_dir = root / "bridge" / "bin"
    try:
        binaries = sorted(p for p in bin_dir.iterdir() if p.is_file())
    except OSError:
        binaries = []
    if not binaries:
        return [Row(
            name="bridge_binaries", domain="bridge", status="unknown",
            evidence="no binaries found under bridge/bin/ at "
                     "matrix-build time (measured this run)",
            how_to_verify="build the bridges (bridge/gobridge/build.sh) "
                          "and complete one real message round-trip, "
                          f"then record it: "
                          f"{_record_cmd('bridge', 'bridge_binaries')}",
            risk=_RISK["bridge"], source="bridge/bin/")]
    rows: list[Row] = []
    for binary in binaries:
        stem = binary.name.split("-")[0]
        source_rel = _BRIDGE_SOURCE.get(stem, "")
        source_present = bool(source_rel) and (root / source_rel).is_dir()
        try:
            size = binary.stat().st_size
            executable = os.access(binary, os.X_OK)
        except OSError:
            size, executable = -1, False
        rows.append(Row(
            name=binary.name, domain="bridge", status="unknown",
            evidence=(
                f"binary present at bridge/bin/{binary.name} "
                f"({size} bytes, executable={executable}; measured "
                f"this run); source tree "
                f"{source_rel or '<unmapped>'} "
                f"{'present' if source_present else 'NOT present'}; "
                f"presence is not a functional verification — no "
                f"pairing/round-trip record found"),
            how_to_verify=(
                f"start bridge/bin/{binary.name}, pair it, and "
                f"complete one real message round-trip end to end, "
                f"then record it: "
                f"{_record_cmd('bridge', binary.name)}"),
            risk=_RISK["bridge"], source=f"bridge/bin/{binary.name}",
            extra={"size_bytes": size, "executable": executable,
                   "source_tree": source_rel,
                   "source_present": source_present},
        ))
    return rows


def _tool_rows(root: Path) -> list[Row]:
    rel = "tests/registry_census.py"
    tree = _parse(root / rel)
    claims: dict[str, int | None] = {}
    if tree is not None:
        for varname in ("TOOL_CENSUS", "NEEDS_BRAIN_CENSUS",
                        "CONTROL_COMMAND_CENSUS",
                        "PUBLIC_COMMAND_CENSUS", "SCHEMA_VERSION"):
            claims[varname] = _int_constant(tree, varname)
    claimed = claims.get("TOOL_CENSUS")
    evidence = (
        f"pinned census claim TOOL_CENSUS={claimed} in {rel} "
        f"(AST-parsed this run; other claims: "
        + ", ".join(f"{k}={v}" for k, v in claims.items()
                    if k != "TOOL_CENSUS")
        + "); the live registry was NOT built by this organ, so the "
          "live count is unknown-until-measured — the claim is not "
          "treated as verified")
    return [Row(
        name="tool_registry_census", domain="tools", status="unknown",
        evidence=evidence,
        how_to_verify=(
            "measure the live registry on a full machine: "
            "`python -c \"from nomorals.tools.registry import "
            "ToolRegistry; print(len(ToolRegistry()"
            ".register_builtins()._tools))\"` and compare against "
            f"the claim, then record it: "
            f"{_record_cmd('tools', 'tool_registry_census')}"),
        risk=_RISK["tools"], source=rel,
        extra={"claimed_tool_count": claimed,
               "live_tool_count": None,
               "live_count_status": "unknown-until-measured",
               "claims": claims},
    )]


_SEED_SOURCES = (
    "nomorals/llm/STATUS.md", "nomorals/llm/providers/registry.py",
    "nomorals/voice/tts.py", "nomorals/voice/stt.py",
    "nomorals/media/videogen/registry.py",
    "nomorals/media/directed/lipsync.py", "nomorals/media/vocals.py",
    "tests/registry_census.py",
)


_seed_cache: dict[str, Any] = {"signature": None, "rows": None}


_seed_cache_lock = threading.Lock()


def _seed_signature(base: Path) -> tuple:
    parts = []
    for rel in _SEED_SOURCES:
        try:
            stat = (base / rel).stat()
            parts.append((rel, stat.st_mtime_ns, stat.st_size))
        except OSError:
            parts.append((rel, None, None))
    try:
        bridge = tuple(sorted(
            (p.name, p.stat().st_size)
            for p in (base / "bridge" / "bin").iterdir() if p.is_file()))
    except OSError:
        bridge = ()
    with _registry_lock:
        domains = tuple(sorted(
            (name, id(spec["seeder"]), spec.get("risk", ""),
             spec.get("weight", 1))
            for name, spec in _REGISTERED_DOMAINS.items()))
    bridge_sig = []
    for name, size in bridge:
        path = base / "bridge" / "bin" / name
        try:
            stat = path.stat()
            bridge_sig.append((name, size, stat.st_mtime_ns,
                               os.access(path, os.X_OK)))
        except OSError:
            bridge_sig.append((name, size, None, False))
    return (str(base), tuple(parts), tuple(bridge_sig), domains)


def clear_seed_cache() -> None:
    """Drop the seed cache (recovery / owner-forced re-seed)."""
    with _seed_cache_lock:
        _seed_cache.update(signature=None, rows=None)


def _intake_specialists() -> list[tuple[str, Any]]:
    builtins: list[tuple[str, Any]] = [
        ("llm", _llm_rows), ("voice", _voice_rows),
        ("media", _media_rows), ("bridge", _bridge_rows),
        ("tools", _tool_rows)]
    with _registry_lock:
        registered = {name: spec["seeder"]
                      for name, spec in _REGISTERED_DOMAINS.items()}
    # An owner-registered seeder for a built-in domain replaces it
    # (owner sovereignty) — registering must never be a silent
    # no-op. New domains append in registration order.
    specialists = [(name, registered.pop(name, seeder))
                   for name, seeder in builtins]
    specialists += list(registered.items())
    return specialists


def seed_rows(root: Path | None = None, *,
              use_cache: bool = True) -> list[Row]:
    """All seeded rows from repo sources.  Read-only; no imports of
    the heavy subsystems, no network, no registry build.

    Intake specialists run on parallel lanes (registry order
    preserved — per-key ordering), one specialist's crash becomes
    an honest ``unknown`` row instead of sinking the matrix, and
    results cache on the source files' (mtime, size) signature so
    repeat summaries do not re-parse the repo.  Cached rows are
    deep copies: callers mutate rows (ledger overlay, QA) and must
    never poison the cache.
    """
    base = Path(root) if root is not None else repo_root()
    signature = _seed_signature(base) if use_cache else None
    if use_cache:
        with _seed_cache_lock:
            if _seed_cache["signature"] == signature \
                    and _seed_cache["rows"] is not None:
                return [Row.from_dict(r.to_dict())
                        for r in _seed_cache["rows"]]
    specialists = _intake_specialists()

    def _run(spec: tuple[str, Any]) -> list[Row]:
        domain, seeder = spec
        try:
            return list(seeder(base))
        except Exception as exc:  # noqa: BLE001 — isolation, honest row
            _record("seed_domain", False,
                    detail=f"errored: domain={domain} "
                           f"{type(exc).__name__}: {exc}",
                    status="errored")
            return [Row(
                name=f"{domain}:<seeder-error>", domain=domain,
                status="unknown",
                evidence=f"intake specialist for {domain} failed: "
                         f"{type(exc).__name__}: {exc}; no rows "
                         f"seeded from it this run",
                how_to_verify="fix the seeder/source, then re-run "
                              "`nm verify-matrix summary`",
                risk=_RISK.get(domain, ""), source="intake")]

    try:
        from .department import parallel_map

        per_domain = parallel_map(_run, specialists,
                                  capture_errors=True)
        # Lane-infrastructure failures rerun only the missing
        # domains — never every seeder twice (double learning /
        # double side effects).
        for index, result in enumerate(per_domain):
            if isinstance(result, dict) and result.get("ok") is False:
                per_domain[index] = _run(specialists[index])
    except Exception:  # noqa: BLE001 — lanes are an accelerator
        per_domain = [_run(spec) for spec in specialists]
    rows = [row for domain_rows in per_domain for row in domain_rows]
    if use_cache:
        with _seed_cache_lock:
            _seed_cache.update(
                signature=signature,
                rows=[Row.from_dict(r.to_dict()) for r in rows])
    return rows
