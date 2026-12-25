"""Error-handling scanner: find every place the codebase mishandles errors.

``scan(paths)`` walks Python sources with the AST and reports findings:

* E101 bare ``except:`` — catches everything including KeyboardInterrupt.
* E102 ``except BaseException`` — same problem, spelled out.
* E103 swallowed exception — the ``except`` body is just ``pass``.
* E104 ignored exception — a broad ``except`` that never touches the
  exception value (no logging, no classify, no re-raise, no record).
  A logging call with ``exc_info=True`` counts as logging even when
  the handler never binds or names the exception value.
* E105 ``except`` tuple that redundantly includes ``Exception``
  alongside specific types.
* E106 ``except KeyboardInterrupt`` — almost always wrong; let it
  propagate or catch it deliberately at the top level.

The scanner is descriptive, not a gate: it reports, it never rewrites.
Run ``python -m nomorals.tools.error_scan [paths...]`` for a report,
or ``scan()`` for machine-readable findings.

``--ratchet`` is the gate face: ``error-ratchet.json`` at the repo root
records ceilings for the error rules (E101 stays 0; E102/E103 at their
measured standing debt, E103 also per department) and the gate fails
when debt grows, a new department appears, a ceiling goes stale, a
file cannot be parsed, or the scanner version drifts. Green means
"debt did not grow" (``ok_at_ceiling``), never "clean".
``--ratchet --update`` tightens only: it refuses to raise any ceiling.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["Finding", "ScanReport", "scan", "check_ratchet",
           "update_ratchet", "main", "register", "SCANNER_VERSION"]

# Bump whenever detection semantics change: counts across scanner
# versions are not comparable, so a version mismatch is drift, not a
# verdict. Version 1 includes except* (TryStar) handlers.
SCANNER_VERSION = 1

RATCHET_FILE = "error-ratchet.json"
RATCHET_RULES = ("E101", "E102", "E103")
RATCHET_PATHS = ["nomorals/"]
RATCHET_EXCLUDE = ["nomorals/voice/rvc_runtime", "nomorals/voice/vits"]

SEVERITY = {"E101": "error", "E102": "error", "E103": "error",
            "E104": "warning", "E105": "info", "E106": "warning"}

MESSAGES = {
    "E101": "bare except: catches KeyboardInterrupt/SystemExit too",
    "E102": "except BaseException: catches KeyboardInterrupt/SystemExit too",
    "E103": "swallowed exception: except body is just 'pass'",
    "E104": "broad except ignores the exception value entirely",
    "E105": "redundant except tuple: specific types already covered by Exception",
    "E106": "except KeyboardInterrupt: let it propagate unless this is a deliberate top-level shutdown hook",
}


@dataclass
class Finding:
    rule: str
    file: str
    line: int
    col: int
    message: str
    severity: str = field(init=False)
    context: str = ""

    def __post_init__(self) -> None:
        self.severity = SEVERITY[self.rule]

    def to_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "severity": self.severity, "file": self.file,
                "line": self.line, "col": self.col, "message": self.message,
                "context": self.context}


@dataclass
class ScanReport:
    findings: list[Finding]
    files_scanned: int
    files_failed: int
    elapsed_s: float

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "files_scanned": self.files_scanned,
                "files_failed": self.files_failed,
                "elapsed_s": round(self.elapsed_s, 2),
                "findings": [f.to_dict() for f in self.findings]}


def _handler_names(node: ast.ExceptHandler) -> list[str]:
    """Resolve the exception names in an except clause to dotted strings."""
    if node.type is None:
        return []
    names: list[str] = []

    def dotted(n: ast.AST) -> str:
        if isinstance(n, ast.Name):
            return n.id
        if isinstance(n, ast.Attribute):
            return dotted(n.value) + "." + n.attr
        return "?"

    target = node.type
    if isinstance(target, ast.Tuple):
        return [dotted(e) for e in target.elts]
    return [dotted(target)]


def _is_broad(names: list[str]) -> bool:
    return any(n in ("Exception", "BaseException") or n.endswith(".Exception")
               for n in names)


def _body_uses_exception(body: list[ast.stmt], exc_name: str | None) -> bool:
    """True if the handler body references, records, or re-raises the error."""
    if not body:
        return False
    for stmt in ast.walk(ast.Module(body=body, type_ignores=[])):
        if isinstance(stmt, ast.Raise):
            return True  # re-raise (bare or chained) is honest
        if isinstance(stmt, ast.Name) and exc_name and stmt.id == exc_name:
            return True
        if isinstance(stmt, ast.Call):
            func = stmt.func
            fname = ""
            if isinstance(func, ast.Attribute):
                fname = func.attr
            elif isinstance(func, ast.Name):
                fname = func.id
            # logging it, classifying it, or recording it counts as handling
            if fname in {"classify", "error", "warning", "exception", "critical",
                         "mark_failed", "record", "report",
                         "record_failure", "record_outcome"}:
                return True
            # A call carrying exc_info=True preserves the traceback in
            # the log, so the handler is honest even when it never binds
            # or names the exception value (the debug-honest shape:
            # ``_log.debug(..., exc_info=True)``). Keywords are walked
            # ALWAYS — bound or unbound handler, any nesting — never
            # gated on the bound name: gating on it hid every unbound
            # debug-honest site. Plain logging WITHOUT exc_info is not
            # widened here: it still flags.
            for kw in stmt.keywords:
                if (kw.arg == "exc_info" and isinstance(kw.value, ast.Constant)
                        and kw.value.value is True):
                    return True
    return False


# ruff codes the codebase already uses to mark deliberate catches, mapped to
# our rules.  A bare "# noqa" suppresses everything on that line.
_NOQA_MAP = {"BLE001": ("E101", "E102", "E103", "E104"),  # blind except (whole handler accepted)
             "S110": ("E103",),                   # try-except-pass
             "B110": ("E103",)}                    # try-except-pass (bugbear)


def _noqa_suppresses(line: str, rule: str) -> bool:
    # find "noqa" anywhere inside a trailing comment, e.g.
    # "# noqa: BLE001", "# noqa", "# pragma: no cover, noqa: E103"
    m = re.search(r"#.*?\bnoqa\b(.*)$", line)
    if not m:
        return False
    tail = m.group(1).strip()
    if not tail.startswith(":"):
        return True  # bare "noqa" suppresses all
    codes = [c.strip().split()[0] for c in tail[1:].split(",") if c.strip()]
    for code in codes:
        if code == rule or rule in _NOQA_MAP.get(code, ()):
            return True
    return False


class _Visitor(ast.NodeVisitor):
    def __init__(self, path: str, source_lines: list[str]) -> None:
        self.path = path
        self.lines = source_lines
        self.findings: list[Finding] = []

    def _add(self, rule: str, node: ast.AST) -> None:
        line = getattr(node, "lineno", 1)
        ctx = self.lines[line - 1].strip() if 0 < line <= len(self.lines) else ""
        # the author already reviewed this catch: don't re-flag it
        if _noqa_suppresses(self.lines[line - 1] if 0 < line <= len(self.lines) else "", rule):
            return
        self.findings.append(Finding(rule=rule, file=self.path, line=line,
                                     col=getattr(node, "col_offset", 0),
                                     message=MESSAGES[rule], context=ctx))

    def visit_Try(self, node: ast.Try) -> None:
        self._visit_handlers(node)

    def visit_TryStar(self, node: ast.TryStar) -> None:
        self._visit_handlers(node)

    def _visit_handlers(self, node: ast.Try | ast.TryStar) -> None:
        for handler in node.handlers:
            names = _handler_names(handler)
            if handler.type is None:
                self._add("E101", handler)
                continue
            if "BaseException" in names:
                # A BaseException handler that re-raises (rollback-
                # then-raise) does not swallow KeyboardInterrupt/
                # SystemExit — it is honest, not E102. Merely
                # naming/logging the value still swallows them.
                if not any(isinstance(n, ast.Raise)
                           for stmt in handler.body
                           for n in ast.walk(stmt)):
                    self._add("E102", handler)
                continue
            if "KeyboardInterrupt" in names:
                self._add("E106", handler)
            broad = _is_broad(names)
            if broad and len(names) > 1:
                self._add("E105", handler)
            body = handler.body
            if len(body) == 1 and isinstance(body[0], ast.Pass):
                self._add("E103", handler)
            elif broad and not _body_uses_exception(body, handler.name):
                self._add("E104", handler)
        self.generic_visit(node)


def _git_tracked_files(root: Path) -> set[Path] | None:
    """Resolved paths in the git index for the work tree holding
    ``root``, or None when git cannot answer (not a work tree, git
    missing) — callers then keep the plain filesystem walk."""
    try:
        top = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=30)
        if top.returncode != 0:
            return None
        toplevel = Path(top.stdout.strip())
        proc = subprocess.run(
            ["git", "-C", str(toplevel), "ls-files", "-z"],
            capture_output=True, timeout=60)
        if proc.returncode != 0:
            return None
        names = proc.stdout.decode("utf-8", "replace").split("\0")
        return {(toplevel / name).resolve() for name in names if name}
    except (OSError, subprocess.TimeoutExpired):
        return None


def _iter_py_files(paths: list[str],
                   tracked_only: bool = False) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file() and p.suffix == ".py":
            files.append(p)
        elif p.is_dir():
            files.extend(sorted(p.rglob("*.py")))
    # skip vendored / generated code: not ours to fix
    files = [f for f in files
             if "vendor" not in f.parts and "node_modules" not in f.parts
             and "__pycache__" not in f.parts]
    if tracked_only and files:
        # The tracked tree is what an install actually runs: untracked
        # strays on disk (scratch modules, half-written experiments)
        # are not part of the codebase and must not be scanned as if
        # they were. If git cannot answer for any root, keep the full
        # walk — the scan is descriptive, never a gate.
        tracked: set[Path] = set()
        for raw in paths:
            found = _git_tracked_files(Path(raw))
            if found is None:
                return files
            tracked |= found
        files = [f for f in files if f.resolve() in tracked]
    return files


def scan(paths: list[str] | None = None,
         repo: str | None = None,
         *, tracked_only: bool = False) -> ScanReport:
    """Scan Python sources for error-handling problems. Never rewrites code.

    With ``tracked_only=True`` the file set is restricted to the git
    index (the tracked tree), so untracked files sitting in the scanned
    directories are ignored.
    """
    started = time.perf_counter()
    roots = paths or ([repo] if repo else ["."])
    py_files = _iter_py_files(roots, tracked_only=tracked_only)
    return _scan_files(py_files, started)


def _scan_files(py_files: list[Path], started: float) -> ScanReport:
    findings: list[Finding] = []
    failed = 0
    for path in py_files:
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=str(path))
        except (SyntaxError, UnicodeDecodeError, OSError) as exc:
            failed += 1
            _log.warning("error_scan: cannot parse %s: %s", path, exc)
            continue
        visitor = _Visitor(str(path), text.splitlines())
        visitor.visit(tree)
        findings.extend(visitor.findings)
    findings.sort(key=lambda f: (f.file, f.line))
    return ScanReport(findings=findings, files_scanned=len(py_files),
                      files_failed=failed,
                      elapsed_s=time.perf_counter() - started)


def _department(file: str) -> str:
    """First path component under ``nomorals/`` (the paydown tranche
    shape); files directly in the package are ``(root)``."""
    parts = Path(file).parts
    if "nomorals" in parts:
        rest = parts[parts.index("nomorals") + 1:]
        if len(rest) > 1:
            return rest[0]
    return "(root)"


def _ratchet_live(root: Path, paths: list[str],
                  exclude: list[str]) -> tuple[dict[str, int], dict[str, int], int, int]:
    """Live error-rule counts + E103 per department, vendored excluded."""
    py_files = _iter_py_files([str(root / p) for p in paths])
    excluded = tuple(str(root / e) for e in exclude)
    py_files = [f for f in py_files
                if not str(f).startswith(excluded)]
    report = _scan_files(py_files, time.perf_counter())
    live = {rule: 0 for rule in RATCHET_RULES}
    by_dept: dict[str, int] = {}
    for f in report.findings:
        if f.rule in live:
            live[f.rule] += 1
        if f.rule == "E103":
            dept = _department(f.file)
            by_dept[dept] = by_dept.get(dept, 0) + 1
    return live, by_dept, report.files_scanned, report.files_failed


def _load_ratchet(root: Path) -> tuple[dict[str, Any] | None, str]:
    path = root / RATCHET_FILE
    if not path.is_file():
        return None, f"baseline missing: {RATCHET_FILE} not found"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"baseline malformed: {exc}"
    if not isinstance(record, dict):
        return None, "baseline malformed: top level is not an object"
    return record, ""


def check_ratchet(repo: str | None = None) -> dict[str, Any]:
    """Error-debt ratchet verdict against ``error-ratchet.json``.

    ``ok_at_ceiling`` means standing debt did not grow and no ceiling
    is stale — never that the tree is clean; ``detail`` always names
    the standing debt. Scanner-version or paths/exclude mismatch is
    drift (counts not comparable), reported instead of a verdict.
    """
    root = Path(repo or ".")
    result: dict[str, Any] = {
        "ok_at_ceiling": False, "ceilings": {}, "live": {},
        "e103_by_department": {}, "live_e103_by_department": {},
        "overruns": [], "unrecorded": [], "stale_ceilings": [],
        "scanner_drift": False, "files_scanned": 0, "files_failed": 0,
        "total_error_debt": 0, "detail": "",
    }
    record, error = _load_ratchet(root)
    if record is None:
        result["scanner_drift"] = True
        result["detail"] = error
        return result
    if (record.get("scanner_version") != SCANNER_VERSION
            or record.get("paths") != RATCHET_PATHS
            or record.get("exclude") != RATCHET_EXCLUDE):
        result["scanner_drift"] = True
        result["detail"] = (
            "scanner drift: baseline records scanner_version="
            f"{record.get('scanner_version')!r} paths={record.get('paths')!r} "
            f"exclude={record.get('exclude')!r}; this scanner is version "
            f"{SCANNER_VERSION} paths={RATCHET_PATHS!r} "
            f"exclude={RATCHET_EXCLUDE!r} — re-baseline deliberately, "
            "never by --update")
        return result
    ceilings = record.get("ceilings") or {}
    dept_ceilings = record.get("e103_by_department") or {}
    if not all(isinstance(ceilings.get(r), int) for r in RATCHET_RULES):
        result["scanner_drift"] = True
        result["detail"] = "baseline malformed: ceilings must record E101/E102/E103"
        return result
    live, by_dept, scanned, failed = _ratchet_live(
        root, RATCHET_PATHS, RATCHET_EXCLUDE)
    result.update({"ceilings": dict(ceilings), "live": live,
                   "e103_by_department": dict(dept_ceilings),
                   "live_e103_by_department": by_dept,
                   "files_scanned": scanned, "files_failed": failed,
                   "total_error_debt": sum(live.values())})
    for rule in RATCHET_RULES:
        if live[rule] > ceilings[rule]:
            result["overruns"].append(
                {"rule": rule, "ceiling": ceilings[rule], "actual": live[rule]})
        elif live[rule] < ceilings[rule]:
            result["stale_ceilings"].append(
                {"rule": rule, "ceiling": ceilings[rule], "actual": live[rule]})
    for dept, count in sorted(by_dept.items()):
        if dept not in dept_ceilings:
            result["unrecorded"].append(
                {"department": dept, "ceiling": 0, "actual": count})
        elif count > dept_ceilings[dept]:
            result["overruns"].append(
                {"department": dept, "ceiling": dept_ceilings[dept],
                 "actual": count})
        elif count < dept_ceilings[dept]:
            result["stale_ceilings"].append(
                {"department": dept, "ceiling": dept_ceilings[dept],
                 "actual": count})
    for dept, ceiling in sorted(dept_ceilings.items()):
        if dept not in by_dept and ceiling > 0:
            result["stale_ceilings"].append(
                {"department": dept, "ceiling": ceiling, "actual": 0})
    result["ok_at_ceiling"] = not (
        result["overruns"] or result["unrecorded"]
        or result["stale_ceilings"] or failed)
    bits = [f"E103 debt at ceiling: {live['E103']} across "
            f"{len(by_dept)} departments (not zero)"
            if live["E103"] else "E103 debt: 0",
            f"E102 debt: {live['E102']}", f"E101: {live['E101']}"]
    if result["overruns"]:
        bits.append("overruns: " + ", ".join(
            f"{o.get('rule') or o.get('department')} {o['actual']}>{o['ceiling']}"
            for o in result["overruns"]))
    if result["unrecorded"]:
        bits.append("unrecorded departments: " + ", ".join(
            f"{o['department']} ({o['actual']})" for o in result["unrecorded"]))
    if result["stale_ceilings"]:
        bits.append("stale ceilings (tighten with --ratchet --update): "
                    + ", ".join(
                        f"{o.get('rule') or o.get('department')} "
                        f"{o['actual']}<{o['ceiling']}"
                        for o in result["stale_ceilings"]))
    if failed:
        bits.append(f"{failed} files could not be parsed")
    result["detail"] = "; ".join(bits)
    return result


def update_ratchet(repo: str | None = None) -> dict[str, Any]:
    """Tighten the baseline to live counts. Refuses — no write — when
    any live count exceeds its ceiling, a department is unrecorded,
    files failed to parse, or the baseline is missing/drifted:
    ``--update`` can never bless new debt or raise a ceiling. Initial
    baseline creation is a reviewed claim diff, not this flag."""
    root = Path(repo or ".")
    verdict = check_ratchet(str(root))
    if verdict["scanner_drift"] or verdict["overruns"] \
            or verdict["unrecorded"] or verdict["files_failed"]:
        verdict["updated"] = False
        verdict["detail"] = ("update refused (tighten-only): "
                             + verdict["detail"])
        return verdict
    record, _ = _load_ratchet(root)
    assert record is not None  # check_ratchet passed the load
    record["ceilings"] = {rule: verdict["live"][rule]
                          for rule in RATCHET_RULES}
    record["e103_by_department"] = dict(
        sorted(verdict["live_e103_by_department"].items()))
    record["total_error_debt"] = verdict["total_error_debt"]
    (root / RATCHET_FILE).write_text(
        json.dumps(record, indent=2, sort_keys=False) + "\n",
        encoding="utf-8")
    verdict["updated"] = True
    verdict["ok_at_ceiling"] = True
    verdict["stale_ceilings"] = []
    return verdict



def format_report(report: ScanReport) -> str:
    from . import _style as _style

    lines = [_style.banner(
        f"error_scan — {report.files_scanned} files, "
        f"{len(report.findings)} findings ({len(report.errors)} errors)",
        sub=f"completed in {report.elapsed_s:.1f}s")]
    if report.files_failed:
        lines.append(_style.status_line(
            _style.WARN,
            f"{report.files_failed} files could not be parsed"))
    current = ""
    for f in report.findings:
        if f.file != current:
            current = f.file
            lines.append("")
            lines.append(_style.colorize(current, "heading"))
        status = _style.FAIL if f.severity == "error" else _style.WARN
        lines.append(_style.status_line(
            status, f"{f.line}:{f.col} [{f.rule}] {f.message}"))
        if f.context:
            lines.append(_style.colorize(f"      > {f.context}", "dim"))
    if not report.findings:
        lines.append(_style.status_line(_style.OK, "clean: no error-handling "
                                                   "problems found"))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = (argv if argv is not None else sys.argv[1:])
    if "--ratchet" in args:
        verdict = (update_ratchet() if "--update" in args
                   else check_ratchet())
        if "--json" in args:
            print(json.dumps(verdict, indent=2))
        else:
            print(f"error-ratchet: {verdict['detail']}")
            print("ok_at_ceiling" if verdict["ok_at_ceiling"]
                  else "FAIL")
        if verdict["scanner_drift"]:
            return 2
        return 0 if verdict["ok_at_ceiling"] else 1
    paths = [a for a in args if not a.startswith("-")]
    as_json = "--json" in args
    report = scan(paths or None)
    if as_json:
        import json
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(format_report(report))
    return 0 if report.ok else 1


def register(registry: Any) -> None:
    """Attach the error scanner to a registry."""
    from ..core.policy import Capability

    @registry.register(
        "error_scan",
        description=("Static error-handling scan: finds bare except, "
                     "swallowed exceptions, ignored broad catches, "
                     "BaseException/KeyboardInterrupt traps. Returns "
                     "{ok, files_scanned, findings}. Read-only, never "
                     "rewrites code."),
        capability=Capability.FS_READ,
    )
    def _error_scan(paths: list[str] | None = None,
                    repo: str | None = None) -> dict[str, Any]:
        return scan(paths, repo).to_dict()


if __name__ == "__main__":
    sys.exit(main())
