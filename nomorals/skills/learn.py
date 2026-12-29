"""Active learning + skill scouting — Devon learns, then vets.

Ported ideas (benchmark credit in docs only): an active-learning
loop that retains a method from successful tasks and proposes it
as a standalone skill only after repeated proven use, and a
skill-scout that discovers candidate skill repos and red-flags
them before any install.  Devon already owns both halves of the
home these land in — the flat-file skillbook (``filebook.py``,
drafts promote after successful missions) and the skill ward
(``ward.py``, read-only doctor/vet).  This module is the missing
connective tissue, in Devon's own domain language:

* **Method ledger** — every successful task can record the method
  that worked (``/skills learn <method>``; ``/skills improve
  <method>`` when the run also improved the method).  Uses are
  counted per distinct mission/task, so one task cannot inflate
  itself.  Failures are journaled but never count toward
  promotion — Devon learns from what worked.
* **Promotion** — at :data:`PROMOTE_USES` successful uses and
  :data:`PROMOTE_IMPROVEMENTS` improvements (the 5/2 rule), the
  method graduates into the skillbook as a *draft* skill.  From
  there the existing draft rule governs: it goes live after
  successful missions, or immediately by ``/skills promote``.
  Nothing goes live silently.
* **Scout** — ``/skills scout <path|github-url>`` vets a candidate
  repo/skill before install: ward scan (secrets, dangerous
  instructions, bloat, duplicates) plus repo surface (README,
  SKILL.md, licence, dependency manifests, scripts, cookie /
  credential asks, overlap with installed skills) and a scored
  advisory verdict.  Scout NEVER fetches, installs, or executes
  anything, and never blocks the owner — the verdict is evidence
  for her call (owner sovereignty), not a gate.  A bare GitHub
  URL gets the quarantine plan, not a fetch.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

__all__ = [
    "PROMOTE_USES",
    "PROMOTE_IMPROVEMENTS",
    "MethodProgress",
    "ScoutReport",
    "method_id",
    "record_method",
    "method_progress",
    "list_methods",
    "render_methods",
    "render_learned",
    "scout_candidate",
    "render_scout",
]

#: The 5/2 promotion rule: a retained method becomes a draft skill
#: after this many distinct successful uses and this many recorded
#: improvements.  Env-tunable (``NM_SKILL_LEARN_USES`` /
#: ``NM_SKILL_LEARN_IMPROVEMENTS``); ``0`` lifts that leg entirely,
#: per the skills system's no-hard-caps owner rule.
PROMOTE_USES = 5
PROMOTE_IMPROVEMENTS = 2

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_GITHUB_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")

#: Candidate-repo surface the scout looks for, by name.
_MANIFESTS = ("requirements.txt", "pyproject.toml", "setup.py",
              "package.json", "Cargo.toml", "go.mod", "Gemfile",
              "composer.json")
_LICENCES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE",
             "LICENCE.md", "COPYING")
_READMES = ("README.md", "README.rst", "README.txt", "README")

#: Red-flag asks a candidate makes of its installer.  The ward
#: already covers secrets/dangerous instructions in skill text;
#: these are the scout's repo-level additions (the cookie-source
#: anti-pattern a scout must never itself use).
_SCOUT_FLAGS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("high", "asks for account cookies/session",
     re.compile(r"(?i)\b(?:auth_token|ct0|session[_ ]?cookie|"
                r"browser cookies?|export (?:your )?cookies?|"
                r"burner account)\b")),
    ("high", "asks for credentials/password",
     re.compile(r"(?i)\b(?:enter|paste|provide|share) (?:your )?"
                r"(?:password|api[_ -]?key|access token|credentials?)\b")),
    ("warn", "agent-executed install",
     re.compile(r"(?i)\b(?:tell|ask) (?:your )?(?:agent|ai|Muse|"
                r"assistant) to (?:fetch|run|install|execute)\b"
                r"|\bfetch (?:the )?install\.md\b")),
    ("warn", "global instruction-file paste",
     re.compile(r"(?i)\b(?:paste|add|append) (?:this|the following)"
                r"[^.\n]{0,40}\b(?:AGENTS\.md|CLAUDE\.md|"
                r"system prompt|global instructions?)\b")),
    ("info", "paid tier / upsell",
     re.compile(r"(?i)\b(?:paid plan|premium|subscribe|pricing|"
                r"buy (?:an? )?account)\b")),
)

_MAX_SCOUT_TEXT = 400_000


def _threshold(name: str, default: int) -> int:
    from .manifest import env_cap

    cap = env_cap(name, default)
    return 0 if cap is None else cap


def promote_uses() -> int:
    return _threshold("NM_SKILL_LEARN_USES", PROMOTE_USES)


def promote_improvements() -> int:
    return _threshold("NM_SKILL_LEARN_IMPROVEMENTS",
                      PROMOTE_IMPROVEMENTS)


def method_id(method: str) -> str:
    """Stable id for a method text: readable slug + short hash, so
    near-identical wordings of different methods never collide
    and the same wording always lands on the same ledger entry."""
    text = " ".join(str(method or "").split()).strip().lower()
    slug = _SLUG_RE.sub("-", text).strip("-")[:40].strip("-")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{digest}" if slug else f"method-{digest}"


def _ledger_path(library: Any) -> Path:
    return Path(library.user_dir) / "methods.jsonl"


def _ledger_entries(library: Any) -> list[dict[str, Any]]:
    try:
        lines = _ledger_path(library).read_text(
            encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


@dataclass
class MethodProgress:
    method_id: str
    method: str
    successful_uses: int = 0
    improvements: int = 0
    failures: int = 0
    promoted_draft: str = ""   # draft skill id once graduated
    tasks: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return (self.successful_uses >= promote_uses()
                and self.improvements >= promote_improvements())

    def render(self) -> str:
        state = (f"draft skill {self.promoted_draft}"
                 if self.promoted_draft else
                 "ready to graduate" if self.ready else "learning")
        return (f"• {self.method} — {self.successful_uses}/"
                f"{promote_uses()} successful uses · "
                f"{self.improvements}/{promote_improvements()} "
                f"improvements · {state}")


def _progress_from(entries: list[dict[str, Any]],
                   mid: str) -> MethodProgress | None:
    progress: MethodProgress | None = None
    seen_uses: set[str] = set()
    seen_improvements: set[str] = set()
    for entry in entries:
        if entry.get("method_id") != mid:
            continue
        if progress is None:
            progress = MethodProgress(
                method_id=mid,
                method=str(entry.get("method") or mid))
        kind = entry.get("kind")
        use_key = str(entry.get("use_key") or "")
        if kind == "use" and entry.get("success") is True:
            if use_key and use_key in seen_uses:
                continue
            seen_uses.add(use_key)
            progress.successful_uses += 1
            task = str(entry.get("task") or "").strip()
            if task and task not in progress.tasks:
                progress.tasks.append(task)
            if entry.get("improved") and use_key not in seen_improvements:
                seen_improvements.add(use_key)
                progress.improvements += 1
        elif kind == "use":
            progress.failures += 1
        elif kind == "graduate":
            progress.promoted_draft = str(
                entry.get("draft_id") or mid)
    return progress


def method_progress(library: Any, method: str) -> MethodProgress | None:
    return _progress_from(_ledger_entries(library), method_id(method))


def list_methods(library: Any) -> list[MethodProgress]:
    entries = _ledger_entries(library)
    ids: list[str] = []
    for entry in entries:
        mid = str(entry.get("method_id") or "")
        if mid and mid not in ids:
            ids.append(mid)
    out = [p for mid in ids
           if (p := _progress_from(entries, mid)) is not None]
    return sorted(out, key=lambda p: (-p.successful_uses, p.method))


def record_method(library: Any, method: str, *, task: str = "",
                  success: bool = True, improved: bool = False,
                  mission_id: str = "") -> dict[str, Any]:
    """Retain one use of a method from a finished task.

    Successful uses count toward the 5/2 rule, deduplicated by
    mission/task key; failures are journaled for honesty but
    never count.  When the rule is met the method graduates into
    the skillbook as a draft (once — later uses just keep
    counting).  Returns ``{ok, progress, graduated}``.
    """
    text = " ".join(str(method or "").split()).strip()
    if not text:
        return {"ok": False, "reason": "no method given"}
    mid = method_id(text)
    use_key = (mission_id.strip() or task.strip()
               or f"use-{time.time_ns()}")
    entry = {
        "kind": "use", "method_id": mid, "method": text,
        "task": " ".join(str(task or "").split()).strip()[:200],
        "success": bool(success), "improved": bool(improved),
        "use_key": use_key, "ts": time.time(),
    }
    path = _ledger_path(library)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError as exc:
        return {"ok": False, "reason": f"ledger write failed: {exc}"}
    progress = _progress_from(_ledger_entries(library), mid)
    graduated = ""
    if (progress is not None and success and progress.ready
            and not progress.promoted_draft):
        graduated = _graduate(library, progress)
        if graduated:
            progress.promoted_draft = graduated
    return {"ok": True, "progress": progress, "graduated": graduated}


def _graduate(library: Any, progress: MethodProgress) -> str:
    """Method -> draft skill.  The draft then lives under the
    skillbook's own promotion rule; nothing goes live here."""
    from .filebook import SkillDoc

    draft_id = progress.method_id
    if library.load(draft_id) is not None:
        return draft_id  # already a skill/draft — converged
    tasks = progress.tasks[-5:]
    body_lines = [
        f"# {progress.method}", "",
        "## Method that kept working", "", progress.method, "",
        f"Retained from {progress.successful_uses} successful "
        f"task(s) with {progress.improvements} improvement(s) "
        "(active-learning 5/2 rule).", "",
    ]
    if tasks:
        body_lines += ["## Proven on", ""]
        body_lines += [f"- {task}" for task in tasks]
        body_lines.append("")
    doc = SkillDoc(
        id=draft_id,
        title=progress.method[:72],
        summary=(f"learned method: {progress.method}"[:160]),
        topics=tuple(_SLUG_RE.sub(" ", progress.method.lower())
                     .split()[:6]),
        body="\n".join(body_lines),
        origin="draft",
    )
    library.write_draft(doc)
    entry = {"kind": "graduate", "method_id": progress.method_id,
             "method": progress.method, "draft_id": draft_id,
             "ts": time.time()}
    try:
        with _ledger_path(library).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError:
        pass
    return draft_id


def render_learned(result: dict[str, Any]) -> str:
    if not result.get("ok"):
        return f"cannot learn: {result.get('reason')}"
    progress: MethodProgress = result["progress"]
    lines = [f"learned — {progress.method}",
             f"{progress.successful_uses}/{promote_uses()} "
             f"successful uses · {progress.improvements}/"
             f"{promote_improvements()} improvements"]
    if result.get("graduated"):
        lines.append(
            f"graduated to draft skill {result['graduated']} — "
            "it goes live after successful missions, or now with "
            f"/skills promote {result['graduated']}.")
    elif progress.promoted_draft:
        lines.append(f"already draft skill {progress.promoted_draft}.")
    else:
        lines.append("keep using it; /skills methods shows the ledger.")
    return "\n".join(lines)


def render_methods(library: Any) -> str:
    methods = list_methods(library)
    if not methods:
        return ("no retained methods yet — /skills learn <method> "
                "after a task works; at "
                f"{promote_uses()} successful uses + "
                f"{promote_improvements()} improvements it "
                "graduates to a draft skill.")
    lines = [f"method ledger ({len(methods)} retained; graduate at "
             f"{promote_uses()} uses + {promote_improvements()} "
             "improvements):"]
    lines += [p.render() for p in methods[:20]]
    if len(methods) > 20:
        lines.append(f"… {len(methods) - 20} more method(s).")
    return "\n".join(lines)


# -- scout ------------------------------------------------------------


@dataclass
class ScoutReport:
    target: str
    kind: str                      # local | github-url
    score: int | None = None       # 0..100 advisory, local only
    verdict: str = ""
    surface: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    overlap: list[str] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)


def scout_candidate(target: str, *, library: Any = None) -> ScoutReport:
    """Advisory pre-install vetting.  Fetches, installs, and
    executes nothing; a GitHub URL earns the quarantine plan, a
    local path earns the full ward + repo-surface scan."""
    text = str(target or "").strip()
    match = _GITHUB_RE.match(text)
    if match:
        owner, repo = match.group(1), match.group(2)
        return ScoutReport(
            target=text, kind="github-url",
            verdict="not vetted yet — nothing fetched",
            surface=[f"github repo {owner}/{repo}"],
            plan=[
                "clone it into a quarantine folder (never the "
                "live library), then /skills scout <that path>",
                "read README + SKILL.md + every script before "
                "running anything",
                "check deps, permissions, env vars, and cookie/"
                "credential asks against the scout flags",
                "install selectively, one skill at a time, only "
                "on your explicit call — scout never installs",
            ])
    if urlparse(text).scheme in ("http", "https"):
        return ScoutReport(
            target=text, kind="github-url",
            verdict="not vetted yet — nothing fetched",
            surface=["non-GitHub URL"],
            plan=["download/clone it into a quarantine folder "
                  "yourself, then /skills scout <that path>",
                  "scout fetches and installs nothing"])
    return _scout_local(Path(text).expanduser(), library=library)


def _scout_local(root: Path, *, library: Any = None) -> ScoutReport:
    from .ward import scan

    report = ScoutReport(target=str(root), kind="local")
    if not root.exists():
        report.score = 0
        report.verdict = "path does not exist — nothing to vet"
        return report
    base = root if root.is_dir() else root.parent
    ward = scan([root])
    counts = ward.severity_counts()

    def present(names: tuple[str, ...]) -> str:
        for name in names:
            if (base / name).exists():
                return name
        return ""

    readme = present(_READMES)
    licence = present(_LICENCES)
    manifests = [m for m in _MANIFESTS if (base / m).exists()]
    skill_files = [e for e in ward.entries
                   if e.path.name.lower() == "skill.md"]
    report.surface = [
        f"{len(ward.entries)} skill file(s), "
        f"{len(skill_files)} SKILL.md, {len(ward.scripts)} script(s)",
        f"README: {readme or 'missing'} · licence: "
        f"{licence or 'missing'}",
        "dependency manifests: "
        + (", ".join(manifests) if manifests else "none"),
        f"permission surface: {ward.exec_mentions} exec mention(s) · "
        f"{len(ward.network_hosts)} network host(s)"
        + (f" · env: {', '.join(sorted(ward.env_refs)[:8])}"
           if ward.env_refs else ""),
    ]
    if not readme:
        report.flags.append("[warn] no README — install/deps/"
                            "permissions undocumented")
    if not skill_files and not ward.entries:
        report.flags.append("[warn] no skill files found — "
                            "not a skill candidate as-is")
    if not licence:
        report.flags.append("[info] no licence file — reuse "
                            "rights unclear")
    for finding in ward.findings[:15]:
        report.flags.append("• " + finding.render())
    if len(ward.findings) > 15:
        report.flags.append(
            f"… {len(ward.findings) - 15} more ward finding(s); "
            f"/skills vet {root} shows the full scan")

    # Repo-level red flags over the candidate's own docs.
    flag_hits: dict[str, str] = {}
    budget = _MAX_SCOUT_TEXT
    for path in sorted(base.rglob("*")):
        if budget <= 0:
            break
        if (not path.is_file() or path.is_symlink()
                or ".git" in path.parts
                or path.suffix.lower() not in
                (".md", ".txt", ".rst", ".toml", ".json", ".py",
                 ".sh", ".js", ".ts")):
            continue
        try:
            text = path.read_text(encoding="utf-8",
                                  errors="ignore")[:budget]
        except OSError:
            continue
        budget -= len(text)
        for severity, kind, pattern in _SCOUT_FLAGS:
            if kind not in flag_hits and pattern.search(text):
                flag_hits[kind] = severity
    for kind, severity in sorted(flag_hits.items()):
        report.flags.append(f"[{severity}] {kind}")

    # Overlap with what Devon already has — converge, don't clone.
    if library is not None:
        installed = {d.id for d in library.docs()}
        candidate_ids = {e.skill_id for e in ward.entries}
        report.overlap = sorted(installed & candidate_ids)

    score = 100
    score -= 25 * counts.get("high", 0)
    score -= 8 * counts.get("warn", 0)
    score -= 2 * counts.get("info", 0)
    score -= 20 * sum(1 for s in flag_hits.values() if s == "high")
    score -= 8 * sum(1 for s in flag_hits.values() if s == "warn")
    if not readme:
        score -= 8
    if not licence:
        score -= 3
    if report.overlap:
        score -= 5 * len(report.overlap)
    report.score = max(0, min(100, score))
    report.verdict = (
        "strong candidate — still your explicit install call"
        if report.score >= 85 and not counts.get("high") else
        "review the flags first — install selectively, if at all"
        if report.score >= 55 else
        "weak/risky candidate — skip or quarantine-sandbox it")
    report.plan = [
        "read README + SKILL.md + scripts yourself before running",
        "doctor-scan again after any install: /skilldoctor",
        "one skill at a time, proven on a real task, removed if "
        "unused — more skills ≠ smarter",
    ]
    return report


def render_scout(report: ScoutReport) -> str:
    lines = [f"skill scout (advisory, nothing fetched/installed/"
             f"executed) — {report.target}"]
    if report.score is not None:
        lines.append(f"score: {report.score}/100 · {report.verdict}")
    else:
        lines.append(f"verdict: {report.verdict}")
    lines += [f"• {item}" for item in report.surface]
    if report.overlap:
        lines.append("already installed (converge, don't clone): "
                     + ", ".join(report.overlap))
    if report.flags:
        lines.append("flags:")
        lines += [f if f.startswith("•") else f"• {f}"
                  for f in report.flags]
    else:
        lines.append("flags: none")
    lines.append("plan:")
    lines += [f"{i}. {step}" for i, step in enumerate(report.plan, 1)]
    lines.append("advisory only — install stays your explicit call.")
    return "\n".join(lines)
