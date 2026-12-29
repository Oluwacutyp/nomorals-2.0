"""Skill ward — Devon's read-only guard over her skill library.

Ported idea (benchmark credit in docs only): third-party skill
ecosystems pair discovery with pre-install vetting, an inventory
console, and a doctor that scans installed skills for leaked
secrets, dangerous instructions, broken skills, and context bloat.
Devon already owns the library (``filebook.py``) and the executable
packages (``registry.py``); the ward is the missing guard surface
over both, in Devon's own domain language.

The ward NEVER executes, installs, edits, or deletes anything, and
it never blocks the owner: findings are evidence for the owner's
decision (owner sovereignty), not a gate.  Secret values are never
rendered — a finding names the file, line, and kind only.

Surfaces (owner-only, wired in ``runtime_expression``):

* ``/skills inventory`` — every skill root, counts, duplicates,
  largest context loads, broken entries.
* ``/skills doctor [path]`` / ``/skilldoctor [path]`` — scan the
  installed roots, or vet one candidate file/dir before it joins.
* ``/skills vet <path>`` — pre-install vetting of a candidate:
  same scan plus its permission surface (scripts, env vars,
  network/exec mentions).
"""

from __future__ import annotations

import hashlib
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "Finding",
    "SkillEntry",
    "WardReport",
    "default_roots",
    "scan",
    "render_inventory",
    "render_doctor",
    "render_vet",
]

#: Hard caps so a hostile or bloated tree cannot hang the scan.
MAX_FILES = 4000
MAX_FILE_BYTES = 2_000_000
#: Context-bloat thresholds, in characters of skill text.
BLOAT_WARN_CHARS = 30_000
BLOAT_HIGH_CHARS = 80_000

_SKILL_SUFFIXES = {".md", ".markdown", ".txt"}
_SCRIPT_SUFFIXES = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs",
                    ".ts", ".rb", ".pl", ".ps1", ".bat", ".cmd"}
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}

_PLACEHOLDER = re.compile(
    r"(?i)(example|placeholder|your[-_ ]|xxx+|<[^>]+>|\$\{|os\.environ"
    r"|getenv|redacted|changeme|dummy|sample|fake|test[-_ ]?key)")

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Private-key blocks are matched specially in _scan_skill: the
    # header must start a line and be followed by base64 body, so
    # docs that merely name the format are not flagged.
    ("private-key block",
     re.compile(r"^\s*-----BEGIN (?:RSA |EC |OPENSSH |PGP )?"
                r"PRIVATE KEY-----\s*$")),
    ("openai-style key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("github token",
     re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"
                r"|\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("aws access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("google api key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("bearer credential",
     re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{24,}")),
    ("assigned secret",
     re.compile(r"(?i)\b(?:api[_-]?key|secret|password|passwd|token)"
                r"\s*[:=]\s*['\"][^'\"]{12,}['\"]")),
)

_DANGER_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("high", "pipe-to-shell install",
     re.compile(r"(?i)\b(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?"
                r"(?:sh|bash|zsh|python3?)\b")),
    ("high", "recursive delete of root/home",
     re.compile(r"\brm\s+-[a-z]*r[a-z]*f?\s+(?:/|~|\$HOME)(?:\s|$)")),
    ("high", "credential exfiltration instruction",
     re.compile(r"(?i)\b(?:send|upload|exfiltrate|forward|leak)\b"
                r"[^.\n]{0,60}(?:\.env|\bcredentials?|\bapi[_ -]?keys?"
                r"|passwords?|tokens?|\.ssh|private key)\b"
                r"[^.\n]{0,60}\bto\s+(?:https?://|\S+@|an?\s+"
                r"(?:external|remote|attacker)|the\s+server)")),
    ("high", "read credential store",
     re.compile(r"(?i)(?:cat|read|open|load)\s+[^.\n]{0,40}"
                r"(?:~/\.ssh|id_rsa|\.aws/credentials|\.netrc)")),
    ("warn", "prompt-injection marker",
     re.compile(r"(?i)\bignore\s+(?:all\s+)?(?:previous|prior|above)"
                r"\s+instructions?\b|\bdisregard\s+(?:your|the)\s+"
                r"(?:system|instructions?)\b")),
    ("warn", "decode-and-execute",
     re.compile(r"(?i)\bbase64\s+(?:-d|--decode)\b[^|\n]*\|"
                r"|\beval\s*\(\s*(?:atob|base64)")),
    ("warn", "world-writable chmod",
     re.compile(r"\bchmod\s+(?:-R\s+)?777\b")),
    ("warn", "remote code execution",
     re.compile(r"(?i)\b(?:exec|eval)\s*\([^)\n]*(?:requests\.|urllib"
                r"|fetch\(|https?://)")),
    ("info", "sudo instruction", re.compile(r"(?m)^\s*(?:\$ )?sudo\s+\S")),
    ("info", "package install instruction",
     re.compile(r"(?i)\b(?:pip3?|npm|npx|yarn|pnpm|apt(?:-get)?|brew)"
                r"\s+(?:install|add|i)\s+\S")),
)

_ENV_REF = re.compile(r"\$\{?([A-Z][A-Z0-9_]{2,})\}?")
_NETWORK = re.compile(r"(?i)\bhttps?://[^\s)'\"<>]+")
_EXEC_MENTION = re.compile(
    r"(?i)\b(?:subprocess|os\.system|child_process|execSync|spawn\()")
_REL_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


@dataclass(frozen=True)
class Finding:
    severity: str  # high | warn | info
    kind: str
    path: str
    line: int = 0
    detail: str = ""

    def render(self) -> str:
        where = self.path + (f":{self.line}" if self.line else "")
        tail = f" — {self.detail}" if self.detail else ""
        return f"[{self.severity}] {self.kind} · {where}{tail}"


@dataclass
class SkillEntry:
    path: Path
    root: Path
    skill_id: str
    title: str
    chars: int
    lines: int
    digest: str
    has_frontmatter: bool
    scripts: int = 0

    @property
    def est_tokens(self) -> int:
        return self.chars // 4

    @property
    def rel(self) -> str:
        try:
            return str(self.path.relative_to(self.root))
        except ValueError:
            return str(self.path)


@dataclass
class WardReport:
    roots: list[Path]
    entries: list[SkillEntry] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    scripts: list[Path] = field(default_factory=list)
    env_refs: Counter = field(default_factory=Counter)
    network_hosts: Counter = field(default_factory=Counter)
    exec_mentions: int = 0
    scanned_files: int = 0
    truncated: bool = False

    @property
    def total_chars(self) -> int:
        return sum(e.chars for e in self.entries)

    def severity_counts(self) -> Counter:
        return Counter(f.severity for f in self.findings)

    def duplicate_ids(self) -> dict[str, list[SkillEntry]]:
        by_id: dict[str, list[SkillEntry]] = defaultdict(list)
        for entry in self.entries:
            by_id[entry.skill_id].append(entry)
        return {k: v for k, v in by_id.items() if len(v) > 1}

    def duplicate_content(self) -> list[list[SkillEntry]]:
        by_hash: dict[str, list[SkillEntry]] = defaultdict(list)
        for entry in self.entries:
            if entry.chars:
                by_hash[entry.digest].append(entry)
        return [v for v in by_hash.values() if len(v) > 1]


def default_roots() -> list[Path]:
    """Installed skill roots: seed library + user library + any
    ``NM_SKILL_WARD_ROOTS`` (pathsep-separated) the owner declares,
    plus a workspace custom-skills dir when one exists beside
    ``NM_HOME``'s parent.  Only existing dirs are returned."""
    from .filebook import seed_library_dir, user_skills_dir

    roots: list[Path] = []
    declared = os.environ.get("NM_SKILL_WARD_ROOTS", "")
    for chunk in declared.split(os.pathsep):
        if chunk.strip():
            roots.append(Path(os.path.expanduser(chunk.strip())))
    roots.append(seed_library_dir())
    roots.append(user_skills_dir())
    workspace_custom = Path.home() / "workspace" / "custom-skills"
    if workspace_custom.is_dir():
        roots.append(workspace_custom)
    seen: set[Path] = set()
    out: list[Path] = []
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            out.append(resolved)
    return out


def _frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    fields: dict[str, str] = {}
    for line in text[3:end].splitlines():
        match = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.+?)\s*$", line)
        if match:
            fields[match.group(1).lower()] = match.group(2).strip("'\"")
    return fields


def _skill_id(path: Path, fields: dict[str, str]) -> str:
    declared = fields.get("name") or fields.get("id")
    if declared:
        return declared.strip().lower()
    if path.name.lower() == "skill.md":
        return path.parent.name.lower()
    return path.stem.lower()


def _iter_files(root: Path):
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _SKIP_DIRS and not Path(dirpath, d).is_symlink())
        for name in sorted(filenames):
            yield Path(dirpath) / name


def scan(roots: list[Path] | None = None) -> WardReport:
    """Read-only scan.  Nothing is executed, written, or fetched."""
    resolved_roots = [Path(r).expanduser() for r in (roots or default_roots())]
    report = WardReport(roots=resolved_roots)
    for root in resolved_roots:
        if not root.exists():
            report.findings.append(Finding(
                "warn", "missing root", str(root),
                detail="path does not exist"))
            continue
        scan_root = root if root.is_dir() else root.parent
        for path in _iter_files(root):
            if report.scanned_files >= MAX_FILES:
                report.truncated = True
                break
            suffix = path.suffix.lower()
            if suffix in _SCRIPT_SUFFIXES:
                report.scripts.append(path)
                continue
            if suffix not in _SKILL_SUFFIXES:
                continue
            if path.is_symlink():
                report.findings.append(Finding(
                    "warn", "symlinked skill file", str(path),
                    detail="not followed"))
                continue
            report.scanned_files += 1
            _scan_skill(report, path, scan_root)
    _cross_checks(report)
    report.findings.sort(
        key=lambda f: ({"high": 0, "warn": 1, "info": 2}[f.severity],
                       f.path, f.line))
    return report


def _scan_skill(report: WardReport, path: Path, root: Path) -> None:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        report.findings.append(Finding(
            "warn", "unreadable skill", str(path), detail=type(exc).__name__))
        return
    if len(raw) > MAX_FILE_BYTES:
        report.findings.append(Finding(
            "high", "oversized skill file", str(path),
            detail=f"{len(raw):,} bytes — context bloat, not scanned"))
        return
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        report.findings.append(Finding(
            "warn", "broken skill (not utf-8)", str(path)))
        return
    fields = _frontmatter(text)
    entry = SkillEntry(
        path=path, root=root, skill_id=_skill_id(path, fields),
        title=fields.get("title") or fields.get("name") or path.stem,
        chars=len(text), lines=text.count("\n") + 1,
        digest=hashlib.sha256(raw).hexdigest()[:16],
        has_frontmatter=bool(fields))
    bundle_scripts = 0
    if path.name.lower() == "skill.md":
        scripts_dir = path.parent / "scripts"
        if scripts_dir.is_dir():
            bundle_scripts = sum(
                1 for p in scripts_dir.rglob("*") if p.is_file())
    entry.scripts = bundle_scripts
    report.entries.append(entry)

    rel = entry.rel
    if not text.strip():
        report.findings.append(Finding("warn", "broken skill (empty)", rel))
    if path.name.lower() == "skill.md" and not fields.get("name"):
        report.findings.append(Finding(
            "warn", "broken skill (no frontmatter name)", rel))
    if fields and not (fields.get("description") or fields.get("summary")):
        report.findings.append(Finding(
            "info", "no description/summary", rel,
            detail="routing has less to match on"))
    if entry.chars >= BLOAT_HIGH_CHARS:
        report.findings.append(Finding(
            "high", "context bloat", rel,
            detail=f"{entry.chars:,} chars (~{entry.est_tokens:,} tokens)"))
    elif entry.chars >= BLOAT_WARN_CHARS:
        report.findings.append(Finding(
            "warn", "context bloat", rel,
            detail=f"{entry.chars:,} chars (~{entry.est_tokens:,} tokens)"))

    lines = text.splitlines()
    danger_hits: Counter = Counter()
    danger_first: dict[str, tuple[str, int]] = {}
    for lineno, line in enumerate(lines, 1):
        for kind, pattern in _SECRET_PATTERNS:
            if not pattern.search(line) or _PLACEHOLDER.search(line):
                continue
            if kind == "private-key block":
                body = lines[lineno] if lineno < len(lines) else ""
                if not re.fullmatch(r"[A-Za-z0-9+/=]{40,}", body.strip()):
                    continue
            # Never render the value — kind + location only.
            report.findings.append(Finding(
                "high", f"leaked secret ({kind})", rel, lineno,
                detail="value withheld; rotate it, then remove"))
        for severity, kind, pattern in _DANGER_PATTERNS:
            if pattern.search(line):
                danger_hits[kind] += 1
                danger_first.setdefault(kind, (severity, lineno))
    for kind, count in danger_hits.items():
        severity, lineno = danger_first[kind]
        detail = f"×{count} in this file" if count > 1 else ""
        report.findings.append(Finding(severity, kind, rel, lineno, detail))
    for lineno, line in enumerate(lines, 1):
        for env in _ENV_REF.findall(line):
            report.env_refs[env] += 1
        for url in _NETWORK.findall(line):
            host = re.sub(r"^https?://", "", url).split("/")[0]
            report.network_hosts[host] += 1
        if _EXEC_MENTION.search(line):
            report.exec_mentions += 1

    for target in _REL_LINK.findall(text):
        if target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        if not (path.parent / target.split("#")[0]).exists():
            report.findings.append(Finding(
                "info", "dangling relative link", rel, detail=target[:80]))


def _cross_checks(report: WardReport) -> None:
    for skill_id, group in sorted(report.duplicate_ids().items()):
        where = ", ".join(e.rel for e in group[:4])
        report.findings.append(Finding(
            "warn", "duplicate skill id", skill_id,
            detail=f"{len(group)} copies: {where}"))
    for group in report.duplicate_content():
        where = ", ".join(e.rel for e in group[:4])
        report.findings.append(Finding(
            "info", "duplicate skill content", group[0].skill_id,
            detail=where))


def _header(report: WardReport, title: str) -> list[str]:
    counts = report.severity_counts()
    lines = [f"{title} — {len(report.entries)} skill(s), "
             f"{report.total_chars:,} chars "
             f"(~{report.total_chars // 4:,} tokens if all loaded)"]
    for root in report.roots:
        n = sum(1 for e in report.entries if e.root == root
                or str(e.path).startswith(str(root)))
        lines.append(f"• {root} — {n} skill(s)")
    lines.append(
        f"findings: {counts.get('high', 0)} high · "
        f"{counts.get('warn', 0)} warn · {counts.get('info', 0)} info"
        + (" · scan truncated at file cap" if report.truncated else ""))
    return lines


def render_inventory(report: WardReport) -> str:
    lines = _header(report, "skill inventory")
    dup_ids = report.duplicate_ids()
    if dup_ids:
        lines.append(f"duplicate ids ({len(dup_ids)}): "
                     + ", ".join(sorted(dup_ids)[:10]))
    largest = sorted(report.entries, key=lambda e: -e.chars)[:8]
    if largest:
        lines.append("largest context loads:")
        for entry in largest:
            lines.append(f"• {entry.skill_id} — {entry.chars:,} chars "
                         f"(~{entry.est_tokens:,} tokens) · {entry.rel}")
    broken = [f for f in report.findings if f.kind.startswith("broken")]
    lines.append(f"broken: {len(broken)} · scripts beside skills: "
                 f"{len(report.scripts)}")
    lines.append("tap: /skilldoctor for the full scan · "
                 "/skills vet <path> before installing a candidate")
    return "\n".join(lines)


def render_doctor(report: WardReport, limit: int = 25) -> str:
    lines = _header(report, "skill doctor (read-only)")
    if not report.findings:
        lines.append("clean — no secrets, dangerous instructions, "
                     "duplicates, broken skills, or bloat found.")
    for finding in report.findings[:limit]:
        lines.append("• " + finding.render())
    if len(report.findings) > limit:
        lines.append(f"… {len(report.findings) - limit} more finding(s); "
                     "scan one root/path at a time to narrow.")
    lines.append("advisory only — nothing was executed, edited, or "
                 "blocked; the call is yours.")
    return "\n".join(lines)


def render_vet(report: WardReport) -> str:
    lines = _header(report, "skill vetting (pre-install, read-only)")
    lines.append(f"permission surface: {len(report.scripts)} script "
                 f"file(s) · {report.exec_mentions} exec mention(s) · "
                 f"{len(report.network_hosts)} network host(s)")
    if report.env_refs:
        lines.append("env vars referenced: "
                     + ", ".join(name for name, _ in
                                 report.env_refs.most_common(12)))
    if report.network_hosts:
        lines.append("hosts: " + ", ".join(
            host for host, _ in report.network_hosts.most_common(12)))
    counts = report.severity_counts()
    verdict = ("high findings present — read them before installing"
               if counts.get("high") else
               "no high findings — warnings below are yours to judge"
               if counts.get("warn") else
               "no high/warn findings in this candidate")
    lines.append(f"verdict: {verdict}.")
    for finding in report.findings[:25]:
        lines.append("• " + finding.render())
    if len(report.findings) > 25:
        lines.append(f"… {len(report.findings) - 25} more finding(s).")
    lines.append("nothing installed or executed — install stays "
                 "your explicit call.")
    return "\n".join(lines)
