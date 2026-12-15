"""Canonical-owner registry for duplicate class names (slice 8, census #7).

Data-only (no imports): the standing guard test
(:mod:`tests.test_slice8_duplicate_class_names`) asserts these entries
match reality. The full inventory of every duplicated name lives in
``tests/data/duplicate_class_names_allowlist.json``; this module records
the *verdict* for the census §6 worst offenders only. Slice 14 added
the nine names it unified or renamed (the other 332 live duplicates
are recorded as ``distinct`` in the allow-list itself — 319 of them
triaged in slice 14, each with its evidence note).

Verdicts:
- ``unified`` — the spellings were the same job; one canonical class
  now exists and the old homes re-export it (same object).
- ``renamed`` — same name, different job; the narrower homes now carry
  a domain-prefixed name, with the old name kept as a compatibility
  alias (same object) where outside code imported it.
- ``distinct`` — same name, different job, left as-is with the reason
  recorded (module-local, no shared import scope, no confusion risk
  found by probe).
- ``canonical`` — the home that keeps the bare name.
"""
from __future__ import annotations

REGISTRY = {
    "TAError": {
        "verdict": "unified",
        "canonical": "nomorals.ta.errors.TAError",
        "aliases": ["nomorals.ta.<module>.TAError (x18 modules)"],
        "reason": "Byte-identical two-line exception in 18 ta modules.",
    },
    "CheckpointKind": {
        "verdict": "unified",
        "canonical": "nomorals.core.checkpoints.CheckpointKind",
        "aliases": [
            "nomorals.connectors.checkpoints.CheckpointKind",
            "nomorals.accounts.creator.CheckpointKind",
        ],
        "reason": "Same enum; canonical is the superset (accounts had "
        "the extra IDENTITY member, now present for both).",
    },
    "CheckpointState": {
        "verdict": "unified",
        "canonical": "nomorals.core.checkpoints.CheckpointState",
        "aliases": [
            "nomorals.connectors.checkpoints.CheckpointState",
            "nomorals.accounts.creator.CheckpointState",
        ],
        "reason": "Identical four-member enum in both homes.",
    },
    "CheckpointStore": {
        "verdict": "unified",
        "canonical": "nomorals.core.checkpoints.DatabaseCheckpointStore",
        "aliases": [
            "nomorals.connectors.checkpoints.CheckpointStore",
            "nomorals.accounts.creator.CheckpointStore",
        ],
        "reason": "The two DB-backed stores were ~250 lines of "
        "near-identical SQL; both are now thin subclasses of the shared "
        "base (same tables, signatures, row types). The third spelling, "
        "agents.checkpoints.CheckpointStore, is DISTINCT: disk/git "
        "coding-session checkpoints, not DB human checkpoints.",
    },
    "ModelUnavailable": {
        "verdict": "unified",
        "canonical": "nomorals.media.errors.ModelUnavailable",
        "aliases": [
            "nomorals.media.directed.ai_edit.ModelUnavailable",
            "nomorals.media.directed.animator.ModelUnavailable",
            "nomorals.media.directed.lipsync.ModelUnavailable",
            "nomorals.media.scene_intel.track.ModelUnavailable",
        ],
        "reason": "One concept (neural backend not installed); the "
        "scene_intel spelling widened Exception -> RuntimeError.",
    },
    "Plan": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.planner.Plan",
        "aliases": [
            "nomorals.agents.orchestrator.OrchestratorPlan (alias Plan)",
            "nomorals.agents.craftanything.agent.CraftPlan (alias Plan)",
            "nomorals.cognition.thinking.ThinkingPlan (alias Plan)",
            "nomorals.health.training.TrainingPlan (alias Plan)",
            "nomorals.craftlibs.ai.client.ConsentRequest (alias Plan)",
        ],
        "reason": "Five different plan shapes (full lifecycle plan, "
        "lean orchestration plan, craft tool-call plan, deliberated "
        "cognition plan, training plan, consent-gated AI request). "
        "The planner's full-lifecycle Plan keeps the bare name.",
    },
    "PlanStep": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.planner.PlanStep",
        "aliases": [
            "nomorals.agents.orchestrator.OrchestratorPlanStep (alias PlanStep)",
            "nomorals.agents.craftanything.agent.CraftPlanStep (alias PlanStep)",
            "nomorals.hardware.robot.daemon.DrivePlanStep (alias PlanStep)",
            "nomorals.tools.code_executor.ExecutionPlanStep (alias PlanStep)",
        ],
        "reason": "Four different step shapes (lifecycle step, lean "
        "orchestration step, craft tool-call step, robot drive leg, "
        "execution-plan step).",
    },
    "Goal": {
        "verdict": "renamed",
        "canonical": "nomorals.goals.Goal",
        "aliases": [
            "nomorals.agents.goals.AgentGoal (alias Goal)",
            "nomorals.finance.goals.FinanceGoal (alias Goal)",
        ],
        "reason": "Three lifecycles: durable user goal (goals package), "
        "agent goal with steps/heals (agents), savings target in kobo "
        "(finance). goals/providers.py already worked around the "
        "collision by aliasing the finance Goal as SavingsGoal.",
    },
    "Subscription": {
        "verdict": "renamed",
        "canonical": "nomorals.commerce.payments.Subscription",
        "aliases": [
            "nomorals.core.events.EventSubscription (alias Subscription)",
            "nomorals.agents.blackboard.BlackboardSubscription (alias Subscription)",
            "nomorals.stream.hub.StreamSubscription (alias Subscription)",
            "nomorals.finance.subscriptions.DetectedSubscription (alias Subscription)",
        ],
        "reason": "Five jobs: billing (commerce, keeps the bare name), "
        "event-bus handler registration, reactive blackboard trigger, "
        "stream subscriber view, detected recurring charge.",
    },
    "SessionManager": {
        "verdict": "renamed",
        "canonical": "nomorals.accounts.sessions.SessionManager",
        "aliases": [
            "nomorals.computer.sessions.ComputerSessionManager (alias SessionManager)",
        ],
        "reason": "Authenticated service sessions (accounts) vs Devon "
        "computer sessions with driver clients and a control gate.",
    },
    "Session": {
        "verdict": "renamed",
        "canonical": "nomorals.accounts.sessions.Session",
        "aliases": [
            "nomorals.os.session.DevonSession (alias Session)",
        ],
        "reason": "Authenticated service session (accounts) vs one live "
        "interaction channel with Devon (os).",
    },
    "Draft": {
        "verdict": "renamed",
        "canonical": "nomorals.social.drafts.Draft",
        "aliases": [
            "nomorals.agents.email_triage.EmailDraft (alias Draft)",
        ],
        "reason": "Post draft moving draft -> review -> posted (social) "
        "vs email draft in a never-auto-send queue (agents).",
    },
    "DraftQueue": {
        "verdict": "renamed",
        "canonical": "nomorals.social.drafts.DraftQueue",
        "aliases": [
            "nomorals.agents.email_triage.EmailDraftQueue (alias DraftQueue)",
        ],
        "reason": "Same split as Draft.",
    },
    "IdentityStore": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.identities.IdentityStore",
        "aliases": [
            "nomorals.social.identity.PersonIdentityStore (alias IdentityStore)",
        ],
        "reason": "Agent identities with keys + peer reputation (agents) "
        "vs person records with cross-platform linking (social).",
    },
    "GraphNode": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.kg.GraphNode",
        "aliases": [
            "nomorals.craft.graph.CraftGraphNode (alias GraphNode)",
            "nomorals.planning.graph.PlanningGraphNode (alias GraphNode)",
        ],
        "reason": "Three graph models that cannot interoperate (knowledge "
        "graph, craft record graph, planning world graph).",
    },
    "GraphEdge": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.kg.GraphEdge",
        "aliases": [
            "nomorals.craft.graph.CraftGraphEdge (alias GraphEdge)",
            "nomorals.planning.graph.PlanningGraphEdge (alias GraphEdge)",
        ],
        "reason": "Same split as GraphNode.",
    },
    "Decision": {
        "verdict": "renamed",
        "canonical": "nomorals.decisions.journal.Decision",
        "aliases": [
            "nomorals.browser.agent.BrowserDecision (alias Decision)",
            "nomorals.agents.jev.Decision (distinct: text-classification verdict)",
        ],
        "reason": "The decisions package owns the bare name (decision "
        "journal with prediction + outcome). The browser's decided "
        "action is BrowserDecision; jev's classification verdict is "
        "module-local and left alone.",
    },
    "Trigger": {
        "verdict": "renamed",
        "canonical": "nomorals.triggers.models.Trigger",
        "aliases": [
            "nomorals.agency.proactive.AgencyTrigger (alias Trigger)",
        ],
        "reason": "Event-condition-action rule (triggers package) vs "
        "agency proactive trigger (system/kind/dedupe_key).",
    },
    "Strategy": {
        "verdict": "renamed",
        "canonical": "nomorals.games.player.decider.Strategy",
        "aliases": [
            "nomorals.agents.autonomy.OutreachStrategy (alias Strategy)",
        ],
        "reason": "Game decider Protocol (keeps the bare name) vs agent "
        "outreach strategy (silence check-in / ambient share / group "
        "post).",
    },
    "Intent": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.coremind.Intent",
        "aliases": [
            "nomorals.voice.director.VocalIntent (alias Intent)",
        ],
        "reason": "Core-mind routing decision (agents) vs the voice "
        "tuner's read of one sentence (kind/emotion/emphasis/laugh).",
    },
    "Checkpoint": {
        "verdict": "renamed",
        "canonical": "nomorals.agents.checkpoints.Checkpoint",
        "aliases": [
            "nomorals.browser.receipts.ReceiptCheckpoint (alias Checkpoint)",
            "nomorals.missions.mission.MissionCheckpoint (alias Checkpoint)",
        ],
        "reason": "Coding-session recovery point (agents, keeps the bare "
        "name) vs browser receipt step vs immutable mission snapshot.",
    },
    "Failure": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Slice 7 verdict stands: 58 per-domain failure ledgers, "
        "one namespace each, unified at the read surface by "
        "nomorals.core.failure_registry. Not the same class and not a "
        "collision — each is module-local to its ledger.",
    },
    "Finding": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Nine module-local dataclasses with different fields "
        "(continuity, contracts, paper-reader, evidence, inject, "
        "listen-back, idea-development, creation, error-scan). No "
        "shared import scope; research aggregation must qualify by "
        "package (census §6). Left as-is.",
    },
    "Claim": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Six module-local claim dataclasses with different "
        "fields (agency digestion, delegation contract claim, reverse "
        "reconstruction claim, brief claim, citation claim, grounded "
        "claim). No shared import scope. Left as-is.",
    },
    "Candidate": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Five module-local dataclasses with different fields "
        "(outcome steward, playbooks detector, union catalog, matching "
        "batch, recruitment vacancy). No shared import scope. Left as-is.",
    },
    "Persona": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Three different personas: disposable signup identity "
        "(accounts), literary-house author persona (books), partner "
        "identity + temperament (partner). No shared import scope. "
        "Left as-is.",
    },
    "Theme": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Seven per-package output themes with different fields "
        "and render methods (builders, cmdline, core, finance, media, "
        "tools, training). No shared import scope. Left as-is.",
    },
    "DownloadResult": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Four download outcomes with different fields (browser "
        "artifact, llm verified download, media pipeline result, music "
        "source result). No shared import scope. Left as-is.",
    },
    "Position": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Three different positions (debate contender, open "
        "trading position with risk plan, wisdom tradition's stance). "
        "No shared import scope. Left as-is.",
    },
    "Entity": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Three different entities (osint graph node, continuity "
        "entity, laser game entity base class). No shared import scope. "
        "Left as-is.",
    },
    "Critique": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Three different critiques (debate verdict, chapter "
        "review, render axis scores). No shared import scope. Left as-is.",
    },
    "Route": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Three different routes (jev request routing, health "
        "triage route, media-edit backend routing). No shared import "
        "scope. Left as-is.",
    },
    "Signal": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Two different signals (trading signal, partner "
        "responder signal pattern). No shared import scope. Left as-is.",
    },
    "Lesson": {
        "verdict": "distinct",
        "canonical": None,
        "aliases": [],
        "reason": "Two different lessons (failure lesson with fix + "
        "prevention, curriculum lesson with explainer + quiz). No "
        "shared import scope. Left as-is.",
    },
    # -- slice 14 (census #13): the rest of the triage -------------------
    "Citation": {
        "verdict": "renamed",
        "canonical": "nomorals.documents.citations.Citation",
        "aliases": [
            "nomorals.legal.research.ResearchCitation (alias Citation)",
        ],
        "reason": "Same name, different job: documents' Citation is an "
        "in-text citation marker (marker/style/key/section/offset); "
        "legal's is a traceable research citation (doc_id/title/section/"
        "snippet + label()). Legal's is now ResearchCitation with a "
        "compat alias; documents keeps the bare name.",
    },
    "BisectError": {
        "verdict": "unified",
        "canonical": "nomorals.agents.bisect.BisectError",
        "aliases": ["nomorals.agents.apkforge.bisect.BisectError"],
        "reason": "Bare RuntimeError marker in both homes, same job "
        "(bisect could not run). apkforge now re-exports the canonical.",
    },
    "NotEnoughData": {
        "verdict": "unified",
        "canonical": "nomorals.llm.specialists.NotEnoughData",
        "aliases": ["nomorals.llm.prompt_compiler.NotEnoughData"],
        "reason": "Bare Exception marker, same job (journal below its "
        "floor). Only specialists raises it; prompt_compiler only "
        "re-exported it, so it now re-exports the canonical.",
    },
    "ProfileError": {
        "verdict": "unified",
        "canonical": "nomorals.browser.profiles.ProfileError",
        "aliases": ["nomorals.browser.devon_browser.ProfileError"],
        "reason": "ValueError for a bad profile/store operation, same job "
        "in both browser homes. devon_browser now re-exports the "
        "canonical from the profile store.",
    },
    "TokenError": {
        "verdict": "renamed",
        "canonical": "nomorals.community.token_economy.TokenError",
        "aliases": [
            "nomorals.stream.phone_client.StreamTokenError "
            "(alias TokenError)",
        ],
        "reason": "Same name, different 'token': community's is a "
        "community-currency rule violation; stream's is a stream-grant "
        "auth-token failure (with TokenExpired/TokenInvalid subclasses). "
        "Stream's is now StreamTokenError with a compat alias; community "
        "keeps the bare name.",
    },
    "_BudgetExhausted": {
        "verdict": "unified",
        "canonical": "nomorals.research.pipeline._BudgetExhausted",
        "aliases": ["nomorals.agents.reasoning._BudgetExhausted"],
        "reason": "Private LLM-budget-exhausted sentinel, same job in "
        "both homes (raise -> degrade, never kill). The pipeline "
        "spelling carries the degradation contract in its docstring, "
        "so it is canonical; reasoning re-exports it.",
    },
    "ProbeResult": {
        "verdict": "unified",
        "canonical": "nomorals.media.stems.ProbeResult",
        "aliases": [
            "nomorals.media.vocals.ProbeResult",
            "nomorals.media.ace_step.ProbeResult",
        ],
        "reason": "Byte-identical media-backend probe dataclass "
        "(available/reason/detail/profile) in stems and vocals; "
        "ace_step's only added a 'variant' field, now folded into the "
        "canonical. builders/run.py's ProbeResult is DISTINCT: a "
        "live-server probe outcome (ok/attempts/status/elapsed).",
    },
    "TestResult": {
        "verdict": "unified",
        "canonical": "nomorals.agents.betdesk.lab.TestResult",
        "aliases": ["nomorals.agents.marketdesk.lab.TestResult"],
        "reason": "Byte-identical desk-lab test result (name/statistic/"
        "p_value/detail/skipped + ran) in betdesk and marketdesk; "
        "marketdesk now re-exports the canonical. tools/edit_loop's "
        "TestResult is a different job (a test-RUN outcome) and was "
        "renamed TestRunResult with a compat alias.",
    },
    "_NoRedirect": {
        "verdict": "unified",
        "canonical": "nomorals.tools.network._NoRedirect",
        "aliases": ["nomorals.tools.osint._NoRedirect"],
        "reason": "Byte-identical silent redirect-refuser "
        "(redirect_request returns None) in tools/network and "
        "tools/osint; osint now re-exports the canonical. "
        "media/camwall's spelling is a different job (it RAISES "
        "CamWallError) and was renamed _CamWallNoRedirect.",
    },
}

__all__ = ["REGISTRY"]
