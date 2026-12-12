"""Show composer — assemble episodes from caller-supplied segments.

One package, three layers, all exported here (the old ``__init__``
exported only the composer, so the store and the scheduler were
imported directly from their modules): the composer
(:mod:`nomorals.shows.composer`), the durable store
(:mod:`nomorals.shows.store`), and the autonomous scheduler
(:mod:`nomorals.shows.scheduling`).
"""

from .composer import WORDS_PER_MINUTE, Episode, Show, compose_episode, publish_episode
from .scheduling import (
    SHOW_SCHEDULE_JOB,
    SHOW_SCHEDULE_SPEC,
    SHOW_SCHEDULE_TOOL,
    ParsedSchedule,
    build_show_segments,
    due_slots,
    ensure_show_schedule_job,
    max_catchup_episodes,
    max_interval_seconds,
    max_pulse_segments,
    max_research_segments,
    max_segment_chars,
    parse_schedule,
    run_show_schedule_tick_once,
    schedule_error,
)
from .store import ShowStore, default_shows_path

__all__ = [
    "WORDS_PER_MINUTE",
    "Episode",
    "SHOW_SCHEDULE_JOB",
    "SHOW_SCHEDULE_SPEC",
    "SHOW_SCHEDULE_TOOL",
    "ParsedSchedule",
    "Show",
    "ShowStore",
    "build_show_segments",
    "compose_episode",
    "default_shows_path",
    "due_slots",
    "ensure_show_schedule_job",
    "max_catchup_episodes",
    "max_interval_seconds",
    "max_pulse_segments",
    "max_research_segments",
    "max_segment_chars",
    "parse_schedule",
    "publish_episode",
    "run_show_schedule_tick_once",
    "schedule_error",
]
