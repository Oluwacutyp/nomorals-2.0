"""Slice 8 pins: duplicate class names (census item #7).

Verified against the code on this branch (probes, not name search):

* ``TAError`` was byte-identical in 18 ``ta`` modules -> one canonical
  ``nomorals.ta.errors.TAError``; every module re-exports it (same object).
* ``CheckpointKind`` / ``CheckpointState`` were defined twice
  (connectors + accounts) -> canonical ``nomorals.core.checkpoints``;
  the canonical ``CheckpointKind`` is the superset (accounts had the
  extra ``IDENTITY`` member). The two DB-backed ``CheckpointStore``
  classes were ~250 lines of near-identical SQL -> thin subclasses of
  ``DatabaseCheckpointStore`` (same tables, signatures, row types).
  ``agents.checkpoints.CheckpointStore`` is a different job (disk/git
  coding checkpoints) and stays out of the hierarchy.
* ``ModelUnavailable`` x4 -> canonical ``nomorals.media.errors``.
* Same name, different job -> domain-prefixed renames with a
  compatibility alias where outside code imported the old name:
  ``OrchestratorPlan`` / ``CraftPlan`` / ``ThinkingPlan`` /
  ``TrainingPlan`` / ``ConsentRequest`` (was ``Plan``),
  ``AgentGoal`` / ``FinanceGoal`` (was ``Goal``),
  ``EventSubscription`` / ``BlackboardSubscription`` /
  ``StreamSubscription`` / ``DetectedSubscription`` (was
  ``Subscription``), ``ComputerSessionManager``, ``DevonSession``,
  ``EmailDraft`` / ``EmailDraftQueue``, ``PersonIdentityStore``,
  ``CraftGraphNode`` / ``PlanningGraphNode`` (+ edges),
  ``BrowserDecision``, ``AgencyTrigger``, ``OutreachStrategy``,
  ``VocalIntent``, ``ReceiptCheckpoint``, ``MissionCheckpoint``.
* Left as-is with reasons in
  ``nomorals.core.duplicate_name_registry``: ``Failure`` (slice 7:
  58 per-domain ledgers, unified at the read surface), ``Finding``,
  ``Claim``, ``Candidate``, ``Persona``, ``Theme``,
  ``DownloadResult``, ``Position``, ``Entity``, ``Critique``,
  ``Route``, ``Signal``, ``Lesson`` — module-local dataclasses with
  different fields and no shared import scope.

Standing guard: the tests at the bottom fail if a NEW duplicate class
name appears anywhere under ``nomorals/`` (except vendored template /
skill-library code) without an explicit allow-list entry, or if an
allow-listed name gains a new home file. The allow-list is
``tests/data/duplicate_class_names_allowlist.json``.
"""
import ast
import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALLOWLIST = ROOT / "tests" / "data" / "duplicate_class_names_allowlist.json"

# Vendored / generated code: app scaffolding templates and skill-library
# scripts are copied out, not imported as part of the live system.
EXCLUDED = ("nomorals/builders/templates/", "nomorals/skills/library/")

TA_MODULES = [
    "adaptive", "analyst", "backtest", "data", "feeds", "indicators",
    "macro", "math", "meta", "patterns", "pipeline", "regime", "risk",
    "sessions", "signals", "smc", "strategies", "structure",
]


def scan_duplicates():
    """{class name: sorted [relative file, ...]} for names defined in >=2 files.

    Per-file top-level class names are cached via
    core.source_index (wave 68: this scan re-parsed the whole
    package per run, 160 s recorded); a syntax-error file is a
    cached negative, exactly the old skip.
    """
    import re
    from collections import defaultdict

    from nomorals.core.source_index import cached_file_facts, python_files

    paths = [p for p in python_files(ROOT / "nomorals")
             if not any(ex in p.relative_to(ROOT).as_posix()
                        for ex in EXCLUDED)]

    def extract(_path, raw):
        try:
            tree = ast.parse(raw.decode("utf-8", errors="ignore"))
        except SyntaxError:
            return None
        names = [node.name for node in tree.body
                 if isinstance(node, ast.ClassDef)]
        return names or None

    facts = cached_file_facts(
        "duplicate-class-names", ROOT, paths,
        prefilter=re.compile(rb"(?m)^class\s"), extract=extract)
    found = defaultdict(list)
    for rel, names in facts.items():
        for name in names:
            found[name].append(rel)
    return {k: sorted(v) for k, v in found.items() if len(v) >= 2}


def load_allowlist():
    data = json.loads(ALLOWLIST.read_text())
    assert isinstance(data, dict) and data, "allow-list is empty/missing"
    return data


# ---------------------------------------------------------------- guard
def test_no_new_duplicate_class_names():
    current = scan_duplicates()
    allowed = load_allowlist()
    new_names = sorted(set(current) - set(allowed))
    assert not new_names, (
        "new duplicate class name(s) without an allow-list entry: "
        + ", ".join(
            f"{name} ({', '.join(current[name])})" for name in new_names
        )
        + ". Add an entry to tests/data/duplicate_class_names_allowlist.json "
        "with a verdict (unified / renamed / distinct + reason), or "
        "rename the new class."
    )


def test_allowlisted_names_have_no_new_homes():
    current = scan_duplicates()
    allowed = load_allowlist()
    drift = {}
    for name, entry in allowed.items():
        old_files = set(entry["files"])
        new_files = set(current.get(name, [])) - old_files
        gone_files = old_files - set(current.get(name, []))
        if new_files or gone_files:
            drift[name] = (sorted(new_files), sorted(gone_files))
    assert not drift, (
        "duplicate-name allow-list drift (new home files, or files that "
        "stopped defining the name): "
        + json.dumps(drift, indent=1)
        + ". Update tests/data/duplicate_class_names_allowlist.json."
    )


def test_registry_covers_census_worst_names():
    from nomorals.core.duplicate_name_registry import REGISTRY

    allowed = load_allowlist()
    current = scan_duplicates()
    for name, entry in REGISTRY.items():
        assert entry["verdict"] in ("unified", "renamed", "distinct", "canonical")
        assert entry["reason"], f"{name}: registry entry has no reason"
        if entry.get("canonical"):
            module_path, _, cls_name = entry["canonical"].rpartition(".")
            module = importlib.import_module(module_path)
            assert hasattr(module, cls_name), (
                f"{name}: canonical {entry['canonical']} not importable"
            )
        if name in current:
            # still duplicated somewhere: it must be allow-listed
            assert name in allowed, (
                f"{name}: still duplicated but missing from allow-list"
            )
        # else: the unification/rename resolved it entirely — no longer
        # duplicated, so no allow-list entry is needed (see the test below).


# Names the slice resolved entirely: after unification/rename they are
# defined exactly once (compat aliases are assignments, not class defs),
# so they no longer appear in the duplicate scan at all.
RESOLVED_NAMES = [
    "TAError", "CheckpointKind", "CheckpointState", "ModelUnavailable",
    "Plan", "PlanStep", "Goal", "Subscription", "SessionManager",
    "Session", "Draft", "DraftQueue", "IdentityStore", "GraphNode",
    "GraphEdge", "Trigger", "Strategy", "Intent", "Checkpoint",
]


def test_unified_and_renamed_names_no_longer_duplicated():
    current = scan_duplicates()
    still = [n for n in RESOLVED_NAMES if n in current]
    assert not still, (
        f"names this slice resolved are still duplicated: {still} "
        f"({ {n: current[n] for n in still} })"
    )


# ---------------------------------------------------------------- unifications
def test_taerror_is_one_class_everywhere():
    from nomorals.ta import errors as ta_errors

    canonical = ta_errors.TAError
    for mod in TA_MODULES:
        module = importlib.import_module(f"nomorals.ta.{mod}")
        assert module.TAError is canonical, f"nomorals.ta.{mod}.TAError is not canonical"
    with pytest.raises(ta_errors.TAError):
        raise canonical("boom")


def test_checkpoint_enums_are_one_object():
    from nomorals.accounts.creator import CheckpointKind as AcctKind
    from nomorals.accounts.creator import CheckpointState as AcctState
    from nomorals.connectors.checkpoints import CheckpointKind as ConnKind
    from nomorals.connectors.checkpoints import CheckpointState as ConnState
    from nomorals.core.checkpoints import CheckpointKind as CoreKind
    from nomorals.core.checkpoints import CheckpointState as CoreState

    assert AcctKind is ConnKind is CoreKind
    assert AcctState is ConnState is CoreState
    # the superset member accounts needed, now visible from both homes
    assert ConnKind.IDENTITY is AcctKind.IDENTITY
    assert CoreKind("identity") is CoreKind.IDENTITY
    assert {m.value for m in CoreKind} == {
        "captcha", "email_verify", "phone_2fa", "identity",
        "tos_accept", "manual_step",
    }
    assert {m.value for m in CoreState} == {
        "pending", "resolved", "expired", "cancelled",
    }


def test_checkpoint_stores_share_one_base():
    from nomorals.accounts.creator import CheckpointStore as AcctStore
    from nomorals.agents.checkpoints import CheckpointStore as AgentStore
    from nomorals.connectors.checkpoints import CheckpointStore as ConnStore
    from nomorals.core.checkpoints import DatabaseCheckpointStore

    assert issubclass(ConnStore, DatabaseCheckpointStore)
    assert issubclass(AcctStore, DatabaseCheckpointStore)
    # different job: disk/git coding checkpoints, NOT a DB human store
    assert not issubclass(AgentStore, DatabaseCheckpointStore)
    assert ConnStore.TABLE == "connector_checkpoints"
    assert AcctStore.TABLE == "account_checkpoints"


def test_checkpoint_stores_roundtrip():
    from nomorals.accounts.creator import CheckpointStore as AcctStore
    from nomorals.accounts.creator import CheckpointKind as AcctKind
    from nomorals.accounts.creator import CheckpointState as AcctState
    from nomorals.connectors.checkpoints import CheckpointKind as ConnKind
    from nomorals.connectors.checkpoints import CheckpointState as ConnState
    from nomorals.connectors.checkpoints import CheckpointStore as ConnStore
    from nomorals.core.errors import NotFound
    from nomorals.storage.db import Database

    conn = ConnStore(Database(":memory:"))
    cp = conn.create("github", ConnKind.CAPTCHA, "Prove you are human", "solve it")
    assert cp.id.startswith("chk")
    assert conn.get(cp.id).kind is ConnKind.CAPTCHA
    assert [c.id for c in conn.list_pending("github")] == [cp.id]
    assert conn.resolve(cp.id, note="done").state is ConnState.RESOLVED
    assert conn.list_pending("github") == []
    with pytest.raises(NotFound):
        conn.get("chk-nope")
    # history: default capped at 50 rows, None means no cap (no silent 500 clamp)
    assert len(conn.history("github")) == 1
    assert len(conn.history("github", limit=None)) == 1
    assert len(conn.history("github", limit=1)) == 1

    acct = AcctStore(Database(":memory:"))
    acp = acct.create(
        AcctKind.IDENTITY, "Who are you?", "supply identity", service="gmail"
    )
    assert acp.id.startswith("achk")
    assert acct.get(acp.id).kind is AcctKind.IDENTITY
    assert [c.id for c in acct.list_pending("gmail")] == [acp.id]
    assert acct.cancel(acp.id).state is AcctState.CANCELLED
    # the old connectors enum lacked IDENTITY and would have raised
    # ValueError parsing such a row; the unified enum parses it.
    row = {
        "id": "chk-x", "connector_id": "github", "kind": "identity",
        "title": "t", "instructions": "i", "state": "pending",
        "created_at": 0.0, "updated_at": 0.0, "resolved_at": None,
        "resume_state": "{}", "result_note": "",
    }
    assert ConnStore._from_row(row).kind is ConnKind.IDENTITY


def test_model_unavailable_is_one_class():
    from nomorals.media import errors as media_errors
    from nomorals.media.directed import ai_edit, animator, lipsync
    from nomorals.media.scene_intel import track

    canonical = media_errors.ModelUnavailable
    assert issubclass(canonical, RuntimeError)
    for module in (ai_edit, animator, lipsync, track):
        assert module.ModelUnavailable is canonical, module.__name__
    with pytest.raises(canonical):
        raise canonical("fake backend missing")


# ---------------------------------------------------------------- renames
RENAME_CASES = [
    # (defining module, new name, old alias)
    ("nomorals.agents.orchestrator", "OrchestratorPlan", "Plan"),
    ("nomorals.agents.orchestrator", "OrchestratorPlanStep", "PlanStep"),
    ("nomorals.agents.craftanything.agent", "CraftPlan", "Plan"),
    ("nomorals.agents.craftanything.agent", "CraftPlanStep", "PlanStep"),
    ("nomorals.cognition.thinking", "ThinkingPlan", "Plan"),
    ("nomorals.health.training", "TrainingPlan", "Plan"),
    ("nomorals.craftlibs.ai.client", "ConsentRequest", "Plan"),
    ("nomorals.hardware.robot.daemon", "DrivePlanStep", "PlanStep"),
    ("nomorals.tools.code_executor", "ExecutionPlanStep", "PlanStep"),
    ("nomorals.agents.goals", "AgentGoal", "Goal"),
    ("nomorals.finance.goals", "FinanceGoal", "Goal"),
    ("nomorals.core.events", "EventSubscription", "Subscription"),
    ("nomorals.agents.blackboard", "BlackboardSubscription", "Subscription"),
    ("nomorals.stream.hub", "StreamSubscription", "Subscription"),
    ("nomorals.finance.subscriptions", "DetectedSubscription", "Subscription"),
    ("nomorals.computer.sessions", "ComputerSessionManager", "SessionManager"),
    ("nomorals.os.session", "DevonSession", "Session"),
    ("nomorals.agents.email_triage", "EmailDraft", "Draft"),
    ("nomorals.agents.email_triage", "EmailDraftQueue", "DraftQueue"),
    ("nomorals.social.identity", "PersonIdentityStore", "IdentityStore"),
    ("nomorals.craft.graph", "CraftGraphNode", "GraphNode"),
    ("nomorals.craft.graph", "CraftGraphEdge", "GraphEdge"),
    ("nomorals.planning.graph", "PlanningGraphNode", "GraphNode"),
    ("nomorals.planning.graph", "PlanningGraphEdge", "GraphEdge"),
    ("nomorals.browser.agent", "BrowserDecision", "Decision"),
    ("nomorals.agency.proactive", "AgencyTrigger", "Trigger"),
    ("nomorals.agents.autonomy", "OutreachStrategy", "Strategy"),
    ("nomorals.voice.director", "VocalIntent", "Intent"),
    ("nomorals.browser.receipts", "ReceiptCheckpoint", "Checkpoint"),
    ("nomorals.missions.mission", "MissionCheckpoint", "Checkpoint"),
]


@pytest.mark.parametrize("module,new,old", RENAME_CASES)
def test_rename_present_and_alias_works(module, new, old):
    mod = importlib.import_module(module)
    assert hasattr(mod, new), f"{module} has no {new}"
    assert hasattr(mod, old), f"{module} lost compat alias {old}"
    assert getattr(mod, old) is getattr(mod, new), (
        f"{module}.{old} is not the {new} alias"
    )


def test_canonical_names_are_distinct_objects():
    from nomorals.agents import orchestrator as orch
    from nomorals.agents import planner
    from nomorals import goals as goals_pkg
    from nomorals.agents import goals as agent_goals
    from nomorals.finance import goals as finance_goals
    from nomorals.commerce import payments as commerce_payments
    from nomorals.core import events as core_events
    from nomorals.agents import checkpoints as agent_checkpoints
    from nomorals.missions import mission as mission_mod
    from nomorals.browser import receipts as receipts_mod

    assert planner.Plan is not orch.OrchestratorPlan
    assert planner.PlanStep is not orch.OrchestratorPlanStep
    assert goals_pkg.Goal is not agent_goals.AgentGoal
    assert goals_pkg.Goal is not finance_goals.FinanceGoal
    assert agent_goals.AgentGoal is not finance_goals.FinanceGoal
    assert commerce_payments.Subscription is not core_events.EventSubscription
    assert agent_checkpoints.Checkpoint is not mission_mod.MissionCheckpoint
    assert agent_checkpoints.Checkpoint is not receipts_mod.ReceiptCheckpoint
    # package top levels export the new names too
    from nomorals import agents as agents_pkg
    from nomorals.agents import craftanything
    from nomorals import craft as craft_pkg
    from nomorals import finance as finance_pkg
    from nomorals import health as health_pkg
    from nomorals import planning as planning_pkg
    from nomorals import stream as stream_pkg

    assert agents_pkg.OrchestratorPlan is orch.OrchestratorPlan
    assert agents_pkg.Plan is orch.OrchestratorPlan  # alias still exported
    assert craftanything.CraftPlan is not None
    assert craft_pkg.CraftGraphNode is not None
    assert craft_pkg.GraphNode is craft_pkg.CraftGraphNode
    assert finance_pkg.FinanceGoal is finance_goals.FinanceGoal
    assert health_pkg.TrainingPlan is not None
    assert planning_pkg.PlanningGraphNode is not None
    assert stream_pkg.StreamSubscription is not None


def test_orchestrator_plan_still_builds():
    from nomorals.agents.orchestrator import OrchestratorPlan
    from nomorals.agents.orchestrator import OrchestratorPlanStep
    from nomorals.agents.orchestrator import Plan  # alias
    from nomorals.agents.orchestrator import PlanStep  # alias

    assert Plan is OrchestratorPlan
    assert PlanStep is OrchestratorPlanStep
    plan = OrchestratorPlan(
        goal="demo",
        steps=[OrchestratorPlanStep(name="s", goal="g")],
        rationale="r",
    )
    assert plan.to_dict()["goal"] == "demo"
    assert plan.as_task_graph("t").name == "t"


def test_planner_plan_still_builds():
    from nomorals.agents.planner import Plan, PlanStep

    step = PlanStep(
        step_id="s1", name="n", description="d", action="search_products"
    )
    plan = Plan(plan_id="p1", goal="g", steps=[step])
    assert plan.to_dict()["plan_id"] == "p1"
