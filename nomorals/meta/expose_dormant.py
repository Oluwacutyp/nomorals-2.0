"""Expose dormant organs — a verified registry, NOT a rebuild.

MORE_TO_ADD gap: expose-dormant. This module does not re-implement any
organ. It began as a registry of existing organs that worked but had
no command/client wired to them; the census rounds since then wired
most of them, so each entry now carries an honest ``status``:

* ``"wired"``   — a production entry point reaches it; ``evidence``
  names that entry-point handle.
* ``"dormant"`` — still no production entry point; ``evidence`` says so.
* ``"partial"`` — only a legacy/narrow path reaches it; the rich path
  is unwired, and ``evidence`` says which part is missing.

Current census: 45 entries — 41 wired, 2 dormant (integrations
payments, integrations MQTT), 2 partial (context engine, context
budget). Each entry names the real module, says what it does (taken
from that module's own docstring/header — verified by reading the
file), and shows how to invoke it (import path + example).

Verification: :func:`verify_all` checks every entry's file exists on
disk, that every named symbol is actually defined at that module's
top level (AST check, no import), and that status/evidence are
consistent. Entries whose file is missing are NEVER listed — they
land in :attr:`SKIPPED` with the reason. Lesson encoded here: always
read the real tree, never trust screenshots alone.

This registry never imports the target modules (no side effects, no
import cycles) — it only records paths and invocation strings. Note
the flip side: because this catalogue contains every module's dotted
name as a string literal, ``dormant_inventory`` deliberately excludes
the whole ``nomorals.meta`` package from string-reference evidence —
otherwise this file would make every entry look wired by itself.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

__all__ = [
    "Entry",
    "REGISTRY",
    "SKIPPED",
    "STATUSES",
    "entries",
    "verify_all",
    "find",
    "status_counts",
]

#: The only legal values for :attr:`Entry.status`.
STATUSES = ("wired", "dormant", "partial")

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent.parent  # repo root (nomorals/meta/ -> repo)


@dataclass(frozen=True)
class Entry:
    """One catalogued organ with its honest wiring status."""

    name: str
    module: str  # dotted import path, e.g. "nomorals.health.coach"
    path: str  # repo-relative file path
    what: str  # from the module's own docstring/header
    invoke: str  # import path + minimal example
    symbols: tuple[str, ...] = ()
    status: str = "dormant"  # one of STATUSES
    evidence: str = ""  # entry-point handle (wired/partial) or why not

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "module": self.module,
            "path": self.path,
            "what": self.what,
            "invoke": self.invoke,
            "symbols": list(self.symbols),
            "status": self.status,
            "evidence": self.evidence,
        }


def _e(name: str, module: str, what: str, invoke: str, symbols: tuple[str, ...] = ()) -> Entry:
    rel = module.replace(".", "/") + ".py"
    # ``nomorals.goals`` lives in goals/__init__.py, not goals.py.
    if module == "nomorals.goals":
        rel = "nomorals/goals/__init__.py"
    return Entry(name=name, module=module, path=rel, what=what, invoke=invoke, symbols=symbols)


# Every entry below was verified by reading the module's docstring/header
# and confirming the path exists. See verify_all() / SKIPPED.
_REGISTRY_CANDIDATES: list[Entry] = [
    # -- health/ ---------------------------------------------------------
    _e("health coach", "nomorals.health.coach",
       "Ask-your-data coaching over HealthKit / Health Connect biometrics: sleep, recovery/readiness, activity. Coaching, NOT diagnosis.",
       "from nomorals.health.coach import HealthCoach  # HealthCoach(source).ask('how did I sleep?')",
       ("HealthCoach", "guard_coaching")),
    _e("health sleep-need", "nomorals.health.coach",
       "Sleep-need estimation + sleep score vs need (functions inside coach.py, not a separate module).",
       "from nomorals.health.coach import sleep_need, sleep_score_vs_need  # sleep_need(recent_avg_hours=6.5)",
       ("sleep_need", "sleep_score_vs_need")),
    _e("health readiness", "nomorals.health.coach",
       "Readiness band advice + ReadinessPoint history (functions inside coach.py).",
       "from nomorals.health.coach import readiness_band_advice  # readiness_band_advice('low')",
       ("readiness_band_advice", "ReadinessPoint")),
    _e("health form", "nomorals.health.form",
       "Seer as form coach — video movement analysis: lift form, rep counting, gait.",
       "from nomorals.health.form import analyze_form  # analyze_form(video_path, 'squat')",
       ("analyze_form", "analyze_gait", "FormStore")),
    _e("health training", "nomorals.health.training",
       "Recovery-gated training plans + voice coaching; biometrics gate the plan.",
       "from nomorals.health.training import generate_plan, compute_readiness  # generate_plan('12-week strength')",
       ("generate_plan", "compute_readiness", "Plan")),
    _e("health drift", "nomorals.health.drift",
       "Drift detection + recovery actions — 3-day rolling watch on sleep/mood/HRV/activity, intervene before burnout.",
       "from nomorals.health.drift import DriftReport, recovery_plan  # recovery_plan(report)",
       ("DriftSignal", "DriftReport", "recovery_plan")),
    _e("health nutrition", "nomorals.health.nutrition",
       "Photo meal logging with 2-question completion; fixes photo-only undercounting.",
       "from nomorals.health.nutrition import MealLog  # MealLog().add(...)",
       ("FoodEntry", "MealDraft", "MealLog")),
    _e("health previsit", "nomorals.health.previsit",
       "Pre-visit layer — navigation, NOT diagnosis: triage routing, Nigeria price transparency.",
       "from nomorals.health.previsit import triage_route  # triage_route(symptoms)",
       ("triage_route", "Route")),
    _e("health patterns", "nomorals.health.patterns",
       "Mood-pattern detection from memory. Wellness companionship — never therapy.",
       "from nomorals.health.patterns import detect_lag_patterns  # detect_lag_patterns(timeline)",
       ("detect_lag_patterns", "Pattern")),
    _e("health challenges", "nomorals.health.challenges",
       "Photo-proof challenges + streak/squad mechanics.",
       "from nomorals.health.challenges import ChallengeStore, verify_proof_photo  # ChallengeStore().create(...)",
       ("Challenge", "Squad", "ChallengeStore")),
    _e("health timeline", "nomorals.health.timeline",
       "Patient-side health timeline — tracking only, Devon is not a doctor.",
       "from nomorals.health.timeline import HealthTimeline  # HealthTimeline().add(HealthEvent(...))",
       ("HealthTimeline", "HealthEvent")),
    # -- legal/ ----------------------------------------------------------
    _e("legal contracts", "nomorals.legal.contracts",
       "Contract risk review — letter grades + Nigerian playbooks. Legal information, never legal advice.",
       "from nomorals.legal.contracts import REVIEW_STYLES, CLAUSE_CATEGORIES, ReviewDiff  # ReviewDiff(old, new)",
       ("REVIEW_STYLES", "CLAUSE_CATEGORIES", "ReviewDiff", "Review")),
    _e("legal portfolio", "nomorals.legal.portfolio",
       "Contract portfolio — all contracts as one obligation tracker: obligations, key dates, renewals, SLA terms.",
       "from nomorals.legal.portfolio import Contract  # Contract(...).obligations",
       ("Contract", "Obligation")),
    _e("legal regulatory", "nomorals.legal.regulatory",
       "Regulatory change monitoring — CBN/SEC/NDPA/FIRS from official regulator domains; AI flags, human confirms.",
       "from nomorals.legal.regulatory import RegulatoryItem  # RegulatoryItem(...)",
       ("RegulatoryItem", "Regulator")),
    _e("legal aid", "nomorals.legal.aid",
       "Consumer legal aid — plain-language legal information in Nigerian languages, grounded in the corpus.",
       "from nomorals.legal.aid import corpus_search  # corpus_search('tenancy', language='pidgin')",
       ("corpus_search", "Answer")),
    _e("legal research", "nomorals.legal.research",
       "RAG + confidence + citations — the anti-hallucination stack over the verified legal corpus.",
       "from nomorals.legal.research import ResearchCitation  # research(query) with citations",
       ("ResearchCitation",)),
    # -- learn/ ----------------------------------------------------------
    _e("learn Socratic tutor", "nomorals.learn.tutor",
       "Socratic tutoring engine — 'guide me' withholds answers (EMT pump→hint→prompt→assertion), 'direct' teaches straight.",
       "from nomorals.learn.tutor import SocraticEngine  # SocraticEngine().turn(...)",
       ("SocraticEngine", "TutorTurn")),
    _e("learn BKT", "nomorals.learn.tutor",
       "Bayesian Knowledge Tracing posterior per skill (Corbett & Anderson 1995, pyBKT equations) + half-life forgetting.",
       "from nomorals.learn.tutor import BKT_DEFAULTS  # BKT_DEFAULTS; MasteryModel.bkt_update(...)",
       ("BKT_DEFAULTS", "MasteryModel")),
    _e("learn FSRS flashcards", "nomorals.learn.flashcards",
       "Mistake notebook — wrong answers become spaced-repetition flashcards on FSRS-lite (DSR core of FSRS-4.5).",
       "from nomorals.learn.flashcards import MistakeNotebook  # MistakeNotebook().add(mistake, correction)",
       ("MistakeNotebook", "MistakeCard", "FSRS")),
    _e("learn Ekiti tutor", "nomorals.learn.dialect",
       "Ekiti / Ilawe Ekiti dialect tutoring — flagship Yoruba dialect: conversation, debate, tonal minimal pairs.",
       "from nomorals.learn.dialect import EkitiTutor  # EkitiTutor().practice(...)",
       ("EkitiTutor", "detect_dialect_detail")),
    _e("learn WAEC/JAMB", "nomorals.learn.curriculum",
       "WAEC/JAMB curriculum alignment — syllabus codes, topic order, mapped to real WAEC syllabus structure.",
       "from nomorals.learn.curriculum import subject_topics, curriculum_order  # subject_topics('physics')",
       ("subject_topics", "curriculum_order", "SyllabusTopic")),
    _e("learn course generation", "nomorals.learn.curriculum",
       "Course generation that never starts from a bare prompt: clarify -> storyboard -> build.",
       "from nomorals.learn.curriculum import *  # course builders in nomorals.learn.curriculum",
       ("SyllabusTopic",)),
    _e("learn misconception bank", "nomorals.learn.tutor",
       "Anticipated misconceptions per question script (AutoTutor EMT expectations + misconceptions).",
       "from nomorals.learn.tutor import Misconception, Expectation  # QuestionScript(expectations=[...], misconceptions=[...])",
       ("Misconception", "Expectation", "QuestionScript")),
    # -- integrations/ ---------------------------------------------------
    _e("integrations email", "nomorals.integrations.email_integration",
       "Email integration, three backends: Gmail API (OAuth), IMAP, browser automation.",
       "from nomorals.integrations.email_integration import EmailIntegration  # EmailIntegration().inbox()",
       ("EmailIntegration", "EmailMessage")),
    _e("integrations calendar", "nomorals.integrations.calendar_integration",
       "Calendar integration: Google Calendar API (OAuth), CalDAV, browser automation fallback.",
       "from nomorals.integrations.calendar_integration import CalendarIntegration  # CalendarIntegration().agenda()",
       ("CalendarIntegration", "CalendarEvent")),
    _e("integrations payments", "nomorals.integrations.payment_integration",
       "Payments: crypto wallets, Stripe/PayPal APIs, virtual card generation.",
       "from nomorals.integrations.payment_integration import PaymentApproval  # approval-gated payments",
       ("PaymentApproval", "Wallet", "VirtualCard")),
    _e("integrations smart home", "nomorals.integrations.smarthome_integration",
       "Smart home: Home Assistant API (2000+ devices), direct device APIs (Hue, ...).",
       "from nomorals.integrations.smarthome_integration import SmartHomeIntegration  # SmartHomeIntegration().devices()",
       ("SmartHomeIntegration", "Device")),
    _e("integrations MQTT", "nomorals.integrations.mqtt_client",
       "Native MQTT client — one client, thousands of devices; Zigbee2MQTT topic grammar as device abstraction.",
       "from nomorals.integrations.mqtt_client import *  # state_topic(device), set_topic(device)",
       ("state_topic", "set_topic")),
    _e("integrations Naija shopping", "nomorals.integrations.naija_shopping",
       "Naija Shopping Engine — price tracking and deal detection across Nigerian marketplaces.",
       "from nomorals.integrations.naija_shopping import get_fx_rate  # get_fx_rate('USD')",
       ("get_fx_rate",)),
    _e("integrations digital twin", "nomorals.integrations.digital_twin",
       "Home Digital Twin — persistent queryable model of the home from entity state changes.",
       "from nomorals.integrations.digital_twin import HomeTwin  # HomeTwin().state(...)",
       ("HomeTwin", "StateEvent", "Anomaly")),
    # -- audio / documents / characters / goals / matching ---------------
    _e("audio fingerprinting", "nomorals.audio.fingerprint",
       "Devon's own audio fingerprinting + acoustic analysis — Shazam-style spectral-constellation recognition, native-first.",
       "from nomorals.audio.fingerprint import fingerprint  # fingerprint(wav_path)",
       ("fingerprint", "read_mono")),
    _e("audio pipeline", "nomorals.audio.pipeline",
       "Unified voice pipeline — capture → cleanup → transcribe → edit → multi-speaker TTS → master.",
       "from nomorals.audio.pipeline import EngineRegistry  # EngineRegistry().pipeline()",
       ("EngineRegistry",)),
    _e("documents index", "nomorals.documents.index",
       "Full-text search over parsed documents, ranked with BM25 over SQLite FTS5.",
       "from nomorals.documents.index import DocumentIndex  # DocumentIndex().add(doc); .search(q)",
       ("DocumentIndex",)),
    _e("documents summarize", "nomorals.documents.summarize",
       "Extractive summarization and keyword hooks for parsed documents.",
       "from nomorals.documents.summarize import summarize  # summarize(parsed_doc)",
       ("summarize",)),
    _e("characters", "nomorals.characters.character",
       "Character: a persistent agent entity — identity, memory, mood, goals, relationships. Not a prompt template.",
       "from nomorals.characters.character import Character  # Character(...)",
       ("Character",)),
    _e("characters ensemble", "nomorals.characters.ensemble",
       "Ensemble scenes: multiple characters in one living conversation — podcasts, roundtables.",
       "from nomorals.characters.ensemble import Scene, DramaDirector  # Scene(characters=[...])",
       ("Scene", "DramaDirector")),
    _e("goals", "nomorals.goals",
       "Goals and ideas tracking — durable per-user goals with subgoals, progress history, deadlines, reminders, templates, briefings.",
       "from nomorals.goals import GoalTracker  # GoalTracker().add(Goal(...))",
       ("GoalTracker", "Goal", "IdeaTracker")),
    _e("matching stable", "nomorals.matching.stable",
       "Stable matching mechanisms — two-sided, one-pool, allocation (Gale-Shapley). One best pairing per day.",
       "from nomorals.matching.stable import stable_match  # stable_match(prefs_a, prefs_b)",
       ("stable_match", "MatchResult")),
    _e("matching chat", "nomorals.matching.chat",
       "Chat control for /match — daily batches + stable matching. Never raises.",
       "from nomorals.matching.chat import format_batch  # format_batch(batch)",
       ("format_batch",)),
    # -- mesh / hub / native / api / context ------------------------------
    # NOTE (hardware/mesh round): "mesh node", "mesh tasks" and "hub
    # server" used to be listed here as working-but-unwired. They are
    # wired now — CLI (`nm mesh`, `nm hubserver`), brain tools
    # (`mesh`, `hub_server`) and chat (`/mesh`, `/hubserver`) — so the
    # entries were removed instead of left stale.
    _e("native biometric", "nomorals.native.biometric",
       "Phone-native biometric approval (fingerprint) for sensitive actions via Termux:API.",
       "from nomorals.native.biometric import *  # approve_with_biometric(reason)",
       ("BiometricResult", "BiometricStatus")),
    _e("api server", "nomorals.api.server",
       "HTTP API — stdlib only, so the service runs anywhere Python does. Deliberately not FastAPI.",
       "from nomorals.api.server import APIServer, Principal  # APIServer(...).serve()",
       ("Principal", "APIServer")),
    _e("api MCP server", "nomorals.api.mcp_server",
       "Model Context Protocol (MCP) server — Devon as infrastructure: memory + tool registry to external agents.",
       "from nomorals.api.mcp_server import MCPServer  # MCPServer().serve()  (stdio; or python -m nomorals.api.mcp_server --stdio)",
       ("MCPServer",)),
    _e("api ACP", "nomorals.api.acp",
       "ACP (Agent Communication Protocol) surface for Devon.",
       "from nomorals.api.acp import ACPServer, register_acp  # register_acp(api_server, ACPServer(...))",
       ("ACPServer", "register_acp")),
    _e("context engine", "nomorals.context.engine",
       "ContextEngine: token-budgeted assembly of model-call context (system, profile, project, mission, artifacts).",
       "from nomorals.context.engine import ContextEngine  # ContextEngine().build(...)",
       ("ContextEngine", "BuiltContext")),
    _e("context budget", "nomorals.context.budget",
       "Token budgets for context assembly — split a total budget across named sections, trim to fit.",
       "from nomorals.context.budget import ContextBudget  # ContextBudget(total=8000).fit(sections)  # sections: list[Section]",
       ("ContextBudget",)),
]

# ── status / evidence census ────────────────────────────────────────────────
# One row per catalogue entry, keyed by entry name. "wired" evidence is
# the production entry-point handle that reaches the organ; "partial"
# names the unwired rich path; "dormant" states there is no entry point.
_HEALTH = "wired via the health.* runtime surfaces: runtime_memory, morning_briefing, games.film, tools.autonomy"
_LEGAL = "wired via runtime.py and legal.chat"
_LEARN = "wired via runtime_memory and learn.chat"
_CHARACTERS = "wired via tools/characters"
_MATCHING = "wired via matching.chat, tools and runtime"

_STATUS_EVIDENCE: dict[str, tuple[str, str]] = {
    # health/* (11)
    "health coach": ("wired", _HEALTH),
    "health sleep-need": ("wired", _HEALTH),
    "health readiness": ("wired", _HEALTH),
    "health form": ("wired", _HEALTH),
    "health training": ("wired", _HEALTH),
    "health drift": ("wired", _HEALTH),
    "health nutrition": ("wired", _HEALTH),
    "health previsit": ("wired", _HEALTH),
    "health patterns": ("wired", _HEALTH),
    "health challenges": ("wired", _HEALTH),
    "health timeline": ("wired", _HEALTH),
    # legal/* (5)
    "legal contracts": ("wired", _LEGAL),
    "legal portfolio": ("wired", _LEGAL),
    "legal regulatory": ("wired", _LEGAL),
    "legal aid": ("wired", _LEGAL),
    "legal research": ("wired", _LEGAL),
    # learn/* (7)
    "learn Socratic tutor": ("wired", _LEARN),
    "learn BKT": ("wired", _LEARN),
    "learn FSRS flashcards": ("wired", _LEARN),
    "learn Ekiti tutor": ("wired", _LEARN),
    "learn WAEC/JAMB": ("wired", _LEARN),
    "learn course generation": ("wired", _LEARN),
    "learn misconception bank": ("wired", _LEARN),
    # integrations/* (5 wired, 2 dormant)
    "integrations email": ("wired", "wired via agents/planner"),
    "integrations calendar": ("wired", "wired via agents/planner"),
    "integrations payments": (
        "dormant",
        "no production entry point: approval-gated payments library only, "
        "nothing in runtime/tools/cmdline reaches it"),
    "integrations smart home": ("wired", "wired via tools/smarthome"),
    "integrations MQTT": (
        "dormant",
        "no production entry point: MQTT client library only, "
        "nothing in runtime/tools/cmdline reaches it"),
    "integrations Naija shopping": ("wired", "wired via tools/deals and finance"),
    "integrations digital twin": ("wired", "wired via /home and runtime_memory"),
    # audio / documents / characters / goals / matching
    "audio fingerprinting": ("wired", "wired via tools/soundtrack and cmdline"),
    "audio pipeline": ("wired", "wired via runtime_voice"),
    "documents index": ("wired", "wired via runtime, MCP and the doc CLI"),
    "documents summarize": ("wired", "wired via media/video_brief and research"),
    "characters": ("wired", _CHARACTERS),
    "characters ensemble": ("wired", _CHARACTERS),
    "goals": ("wired", "wired via tools/goalclass, cmdline and runtime_system"),
    "matching stable": ("wired", _MATCHING),
    "matching chat": ("wired", _MATCHING),
    # native / api (mesh/hub entries were removed when wired; their
    # census rows are gone too — orphan rows are a verify problem)
    "native biometric": ("wired", "wired via voice/money approval and the tool registry"),
    "api server": ("wired", "wired via `nm serve`"),
    "api MCP server": ("wired", "wired via `nm mcp`"),
    "api ACP": ("wired", "wired via api/server register_acp"),
    # context/* — legacy path only, rich path unwired
    "context engine": (
        "partial",
        "legacy-only wiring: the rich ContextEngine assembly path is "
        "not reached from the live model-call path"),
    "context budget": (
        "partial",
        "legacy-only wiring: ContextBudget.fit(sections) is not reached "
        "from the live model-call path; rich budget path unwired"),
}


def _with_status(candidate: Entry) -> Entry | None:
    """Apply the census status/evidence row, or None if uncatalogued."""
    row = _STATUS_EVIDENCE.get(candidate.name)
    if row is None:
        return None
    status, evidence = row
    return replace(candidate, status=status, evidence=evidence)


#: Verified registry — entries whose file exists on disk. Built at import.
REGISTRY: list[Entry] = []

#: Entries whose file did NOT exist on disk (or lack a status row) —
#: skipped, never listed as live.
SKIPPED: list[tuple[Entry, str]] = []

for _candidate in _REGISTRY_CANDIDATES:
    _entry = _with_status(_candidate)
    if _entry is None:
        SKIPPED.append((_candidate, "no status/evidence census row"))
    elif (_PACKAGE_ROOT / _entry.path).is_file():
        REGISTRY.append(_entry)
    else:
        SKIPPED.append((_entry, f"missing on disk: {_entry.path}"))


def entries(status: str | None = None) -> list[Entry]:
    """All verified catalogue entries, optionally filtered by status."""
    if status is None:
        return list(REGISTRY)
    # Strict types (wave 267): garbage named, never echoed.
    if not isinstance(status, str):
        raise TypeError("status must be a string or None")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    return [e for e in REGISTRY if e.status == status]


def status_counts() -> dict[str, int]:
    """Catalogue size per status, e.g. {"wired": 41, "dormant": 2, ...}."""
    counts = {status: 0 for status in STATUSES}
    for entry in REGISTRY:
        if entry.status in counts:
            counts[entry.status] += 1
    return counts


def _top_level_symbols(path: Path) -> set[str] | None:
    """Names defined at a module's top level, via AST (no import).

    Covers defs/classes, assignments, annotated assignments and
    import bindings. Returns None when the file cannot be parsed.
    """
    try:
        tree = ast.parse(path.read_bytes(), filename=path.name)
    except (OSError, SyntaxError, ValueError, MemoryError, RecursionError):
        return None
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        names.add(sub.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
    return names


def verify_all(workers: int | None = None
               ) -> tuple[list[Entry], list[tuple[Entry, str]]]:
    """Re-check every entry against disk. Returns (ok, problems).

    Beyond file existence this verifies, without importing anything:
    every named symbol is defined at the module's top level, the
    status is one of :data:`STATUSES` with non-empty evidence, wired /
    partial evidence names an entry point (it must not claim there is
    none), entry names are unique, and the path matches the module.
    """
    if workers is not None and (
            isinstance(workers, bool)
            or not isinstance(workers, int)):
        raise TypeError("workers must be an integer or None")
    ok: list[Entry] = []
    problems: list[tuple[Entry, str]] = []
    seen_names: set[str] = set()
    # AST symbol extraction on parallel lanes (deterministic verdicts:
    # results assemble in catalogue order at any width).
    from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

    from .dormant_inventory import resolve_workers

    _paths = sorted({(_PACKAGE_ROOT / _e(c.name, c.module, "", "").path)
                     for c in _REGISTRY_CANDIDATES})
    _width = resolve_workers(workers, items=max(1, len(_paths)))
    if _width == 1 or len(_paths) <= 1:
        _symbols = [_top_level_symbols(path) for path in _paths]
    else:
        with ThreadPoolExecutor(max_workers=_width,
                                thread_name_prefix="meta-verify", work_kind="cpu") as pool:
            _symbols = list(pool.map(_top_level_symbols, _paths))
    symbol_cache: dict[str, set[str] | None] = {
        str(path.relative_to(_PACKAGE_ROOT)): symbols
        for path, symbols in zip(_paths, _symbols)}
    for candidate in _REGISTRY_CANDIDATES:
        entry = _with_status(candidate)
        if entry is None:
            problems.append((candidate, "no status/evidence census row"))
            continue
        reasons: list[str] = []
        if entry.name in seen_names:
            reasons.append(f"duplicate entry name: {entry.name}")
        seen_names.add(entry.name)
        expected_path = _e(entry.name, entry.module, "", "").path
        if entry.path != expected_path:
            reasons.append(
                f"path {entry.path} does not match module {entry.module}")
        if entry.status not in STATUSES:
            reasons.append(f"invalid status: {entry.status!r}")
        if not entry.evidence.strip():
            reasons.append("empty evidence")
        elif entry.status in ("wired", "partial") and (
                "no production entry point" in entry.evidence):
            reasons.append(
                f"status {entry.status} but evidence claims no entry point")
        if not entry.symbols:
            reasons.append("no symbols recorded")
        path = _PACKAGE_ROOT / entry.path
        if not path.is_file():
            reasons.append(f"missing on disk: {entry.path}")
        else:
            defined = symbol_cache.get(entry.path)
            if defined is None:
                reasons.append(f"unparsable: {entry.path}")
            else:
                missing = [s for s in entry.symbols if s not in defined]
                if missing:
                    reasons.append(
                        f"symbols not defined in {entry.path}: "
                        + ", ".join(missing))
        if reasons:
            problems.append((entry, "; ".join(reasons)))
        else:
            ok.append(entry)
    # Orphan census rows (status for an entry that no longer exists)
    # are drift: name them instead of letting them rot silently.
    candidate_names = {c.name for c in _REGISTRY_CANDIDATES}
    for orphan in sorted(set(_STATUS_EVIDENCE) - candidate_names):
        problems.append((
            Entry(name=orphan, module="", path="", what="", invoke=""),
            "orphan status/evidence census row (no catalogue entry)"))
    return ok, problems


def find(keyword: str, status: str | None = None) -> list[Entry]:
    """Case-insensitive search over name / module / description / evidence."""
    if not isinstance(keyword, str):
        raise TypeError("keyword must be a string")
    needle = keyword.strip().lower()
    pool = entries(status)
    if not needle:
        return pool
    return [
        e for e in pool
        if needle in e.name.lower() or needle in e.module.lower()
        or needle in e.what.lower() or needle in e.evidence.lower()
        or needle in e.status
    ]
