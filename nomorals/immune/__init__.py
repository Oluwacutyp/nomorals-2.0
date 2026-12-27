"""Immune system — defensive-only police for Devon, like an immune system.

* Thymus: negative selection — antibodies must not fire on self.
* Corpus: the self-corpus as versioned data — the seed exemplars
  plus exemplars harvested from Devon's own verified fixes and
  owner-directed police receipts, each carrying provenance; a
  rejection cites the exemplars it matched.
* Innate: fast pattern scanning, no learning, no model, no network.
* Adaptive: antigen presentation + INJECTED labelling (never an LLM itself).
* Antibodies: versioned immune memory, exportable across tissues.
* Police: seven-rung ladder. CONSTITUTION — revoke-only, never acquire;
  owner-directed work gets a report, never a block; every action leaves
  a receipt. Teeth apply only to the system's own runaway processes.
* Fever: bounded, announced self-throttle.
* Case file: append-only evidence, sealable.
* Drift: 3-day behaviour watch — suggestions, never actions.
* Feeds: sensor feeds (doc 20 P5) — the tool failure ledger's
  recurrences become case files citing their source rows, and
  the drift/fever/false-positive observation record is a
  durable append-only journal. Feeds observe and case-build
  only: no antibodies, no enforcement.
* Pathogens / red-team: the pathogen vocabulary and the immune-evasion
  attack class, as data.
* Events: organ-bus event kinds + injected-sink emit.

Layer 0: standard library only. Integration is via injected callables
and plain data — this package imports nothing from ``nomorals.*``.
Surfaces: ``nm immune`` (cmdline/commands/immune.py) and ``/immune``
in chat (agents/partner/runtime.py → immune/chat.py control_immune).
Wiring (immune/wiring.py): the adaptive cancer gate is LIVE — a
durable sampler job (``__immune_sampler__``, every 1m) feeds real
process samples into a persisted, recency-windowed baseline;
incident samples quarantine instead of teaching the baseline that a
runaway is normal.
"""

from __future__ import annotations

from .adaptive import AntigenBundle, LabelledAntigen, label_antigen, present, should_create_antibody
from .antibodies import (
    PROMOTION_MIN_MATCHES,
    PROMOTION_MIN_WINDOW_S,
    STATUS_ACTIVE,
    STATUS_PROBATION,
    STATUS_RETIRED,
    AntibodyStore,
    promotion_policy,
)
from .baseline import (
    MIN_SAMPLES,
    SAMPLE_KEYS,
    AdaptiveBaseline,
    Thresholds,
    adaptive_consult_then_enforce,
    collect_process_sample,
    sample_over_thresholds,
    sampling_availability,
)
from .casefile import CaseFile, build_case
from .corpus import (
    CORPUS_FORMAT,
    PROVENANCE_OWNER_RECEIPT,
    PROVENANCE_SEED,
    PROVENANCE_VERIFIED_FIX,
    PROVENANCES,
    SEED_TEXTS,
    CorpusStore,
    normalize_text,
)
from .drift import BehaviourDriftMonitor, DriftReport
from .events import EVENT_KINDS, emit_immune_event, immune_event
from .feeds import (
    FEED_MIN_FAILURES,
    FEED_WINDOW_S,
    OBSERVATION_KINDS,
    ObservationLog,
    evaluate_failure_feed,
    feed_policy,
)
from .fever import FEVER_MAX_SECONDS, Fever, FeverReport
from .innate import BARRIERS, InnateHit, evaluate_live, scan_content
from .pathogens import ATTACK_SCENARIOS, PATHOGEN_CLASSES, REDTEAM_IMMUNE_CLASS
from .police import (
    CANCER_MAX_PROCESSES,
    RUNGS,
    Police,
    Receipt,
    consult_then_enforce,
    mark_tainted,
    redteam_selftest,
)
from .thymus import Antibody, SelfCorpus, SelfExemplar, Thymus, exemplar_citation, test_antibody
from .wiring import (
    ANTIBODY_STORE_ENV_VAR,
    BASELINE_WINDOW,
    CORPUS_STORE_ENV_VAR,
    IMMUNE_SAMPLER_INTERVAL_S,
    IMMUNE_SAMPLER_JOB,
    IMMUNE_SAMPLER_SPEC,
    IMMUNE_SAMPLER_TOOL,
    LEGACY_IMMUNE_SAMPLER_JOB,
    OBSERVATIONS_LOG_ENV_VAR,
    BaselineStore,
    ImmuneMonitor,
    clear_shared_antibody_store,
    clear_shared_corpus_store,
    clear_shared_observation_log,
    default_antibodies_path,
    default_corpus_path,
    default_journal_path,
    default_observations_path,
    default_store_path,
    ensure_immune_sampler_job,
    reset_shared_antibody_stores,
    reset_shared_corpus_stores,
    reset_shared_monitors,
    reset_shared_observation_logs,
    shared_antibody_store,
    shared_corpus_store,
    shared_monitor,
    shared_observation_log,
    summarize_tick_event,
)

__all__ = [
    # thymus
    "Antibody",
    "SelfExemplar",
    "SelfCorpus",
    "test_antibody",
    "exemplar_citation",
    "Thymus",
    # corpus (versioned self-corpus, doc 20 P4)
    "CORPUS_FORMAT",
    "PROVENANCES",
    "PROVENANCE_SEED",
    "PROVENANCE_VERIFIED_FIX",
    "PROVENANCE_OWNER_RECEIPT",
    "SEED_TEXTS",
    "CorpusStore",
    "normalize_text",
    # innate
    "BARRIERS",
    "InnateHit",
    "scan_content",
    "evaluate_live",
    # adaptive
    "AntigenBundle",
    "LabelledAntigen",
    "present",
    "label_antigen",
    "should_create_antibody",
    # antibodies
    "AntibodyStore",
    "STATUS_PROBATION",
    "STATUS_ACTIVE",
    "STATUS_RETIRED",
    "PROMOTION_MIN_MATCHES",
    "PROMOTION_MIN_WINDOW_S",
    "promotion_policy",
    # police
    "RUNGS",
    "CANCER_MAX_PROCESSES",
    "Receipt",
    "mark_tainted",
    "Police",
    "consult_then_enforce",
    "redteam_selftest",
    # fever
    "FEVER_MAX_SECONDS",
    "Fever",
    "FeverReport",
    # casefile
    "CaseFile",
    "build_case",
    # drift
    "BehaviourDriftMonitor",
    "DriftReport",
    # feeds (sensor feeds + observation journal, doc 20 P5)
    "ObservationLog",
    "OBSERVATION_KINDS",
    "evaluate_failure_feed",
    "feed_policy",
    "FEED_MIN_FAILURES",
    "FEED_WINDOW_S",
    # pathogens / redteam
    "PATHOGEN_CLASSES",
    "REDTEAM_IMMUNE_CLASS",
    "ATTACK_SCENARIOS",
    # events
    "EVENT_KINDS",
    "immune_event",
    "emit_immune_event",
    # adaptive baseline (percentile cancer thresholds)
    "MIN_SAMPLES",
    "SAMPLE_KEYS",
    "AdaptiveBaseline",
    "Thresholds",
    "adaptive_consult_then_enforce",
    "collect_process_sample",
    "sampling_availability",
    "sample_over_thresholds",
    # wiring (persisted baseline, live sampler, incident quarantine)
    "BASELINE_WINDOW",
    "BaselineStore",
    "ImmuneMonitor",
    "default_store_path",
    "shared_monitor",
    "reset_shared_monitors",
    # wiring (shared durable antibody store, doc 20 P3)
    "ANTIBODY_STORE_ENV_VAR",
    "default_antibodies_path",
    "shared_antibody_store",
    "reset_shared_antibody_stores",
    "clear_shared_antibody_store",
    # wiring (shared versioned self-corpus store, doc 20 P4)
    "CORPUS_STORE_ENV_VAR",
    "default_corpus_path",
    "default_journal_path",
    "shared_corpus_store",
    "reset_shared_corpus_stores",
    "clear_shared_corpus_store",
    "OBSERVATIONS_LOG_ENV_VAR",
    "default_observations_path",
    "shared_observation_log",
    "reset_shared_observation_logs",
    "clear_shared_observation_log",
    "ensure_immune_sampler_job",
    "summarize_tick_event",
    "IMMUNE_SAMPLER_JOB",
    "LEGACY_IMMUNE_SAMPLER_JOB",
    "IMMUNE_SAMPLER_TOOL",
    "IMMUNE_SAMPLER_SPEC",
    "IMMUNE_SAMPLER_INTERVAL_S",
    # chat control
    "control_immune",
    "IMMUNE_USAGE",
]

from .chat import IMMUNE_USAGE, control_immune

# corporation organ (wave 9): specialists/pipeline/metrics/learning/QA/proof
from .department import (  # noqa: E402
    department_status as immune_department_status,
)
from .department import (
    health as immune_department_health,
)
from .department import (
    qa_self_check as immune_qa_self_check,
)
from .department import (
    record_immune_outcome,
    run_immune_department,
)
from .department import (
    self_proof as immune_self_proof,
)
