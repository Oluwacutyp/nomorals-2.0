"""Universal always-learning substrate — one learner for every module.

``nomorals/learning/`` is the substrate the whole system learns
through.  It extends the living-learning spine (``cog_*`` tables,
``digest_for_brain``, ``policy_weight``) instead of building a
parallel stack: learned skills are journaled as outcomes and
promoted as transferable strategies, so the brain consumes them
live every turn.

The pipeline (``UniversalLearner.learn``):

    RESEARCH -> EXTRACT -> IMPLEMENT -> VERIFY -> RECORD

A skill that cannot run is NOT learned — the learner refuses to
claim it and records the refusal.  No caps anywhere (0 = unlimited,
user-configurable); no fixed topic list anywhere — the hourly tick
picks the next capability area itself from module interests and its
own research frontier.

Plug a module in with one call + one verify function::

    from nomorals.learning import register_module

    def verify_video_skill(skill: dict) -> dict:
        ...  # actually RUN the skill; return {"ok": bool, "evidence": str}

    register_module(
        "video",
        interests=["video editing effects", "ffmpeg filters"],
        verify=verify_video_skill,
    )

See ``docs/LEARNING_SUBSTRATE.md`` for the full pattern.
"""

from __future__ import annotations

from .config import default_registry_path, learn_config
from .learner import UniversalLearner, feed_to_spine, get_learner
from .registry import (
    LearnedRegistry,
    ModuleRegistration,
    list_modules,
    register_module,
    resolve_callable,
    sync_modules,
)
from .research import Source, default_research, research_queries
from .tick import (
    LEARN_TICK_JOB,
    LEARN_TICK_TOOL,
    choose_next_area,
    ensure_learn_tick_job,
    run_learning_tick,
)

__all__ = [
    "LEARN_TICK_JOB",
    "LEARN_TICK_TOOL",
    "LearnedRegistry",
    "ModuleRegistration",
    "Source",
    "UniversalLearner",
    "choose_next_area",
    "default_registry_path",
    "default_research",
    "ensure_learn_tick_job",
    "feed_to_spine",
    "get_learner",
    "learn_config",
    "list_modules",
    "register_module",
    "research_queries",
    "resolve_callable",
    "run_learning_tick",
    "sync_modules",
]
