"""Character agents: persistent entities that converse, collaborate,
and play games with the brain, the owner, and each other."""
from .character import Character, derive_ocean, OCEAN_TRAITS
from .failures import (
    Failure, record_failure, recent_failures, failure_count,
    clear_failures, format_failures,
)
from .store import CharacterStore, default_character_dir
from .dialogue import (
    Dialogue, converse, character_initiate,
    proactive_pulse, icebreakers,
)
from .match import (
    AgentSeat, MatchResult, run_agent_match, match_intro,
    character_seat_decider, register_with_engine,
    CHAR_KEY_PREFIX, BRAIN_KEY,
)
from .relationships import (
    RelationshipGraph, Edge, DIMS, BRAIN_ID, OWNER_ID,
    EVENT_DELTAS,
)
from .arcs import (
    add_belief, challenge_belief, drop_belief, milestone,
    arc_summary, arc_story, grow_from_interaction,
)
from .casting import (
    cast_for, cast_preset, cast_against, cast_for_audience,
    chemistry, ROLE_PRESETS,
)
from .ensemble import (
    Scene, run_scene, podcast_episode,
    DramaDirector, Beat, default_beats, SCENE_FORMATS,
)
from .processing import (
    process_session, SessionEvent, events_from_dialogue, decay_moods,
)
from .memory import CharacterMemory
from .voice import (
    VoiceFingerprint, fingerprint, consistency, distinctness,
    function_word_profile, style_report,
)
from .context import CharacterContextBuilder
from .learn import (
    LearnStore, LearnHandle, ScoredCandidate,
    attach, detach, get_handle,
    score_candidates, extract_features,
    DEFAULT_WEIGHTS, MAX_ENTRIES, SESSION_GRADES,
    GRADE_SOURCES, FEATURES, DECIDE_OUTCOMES,
)
from .render import (
    render_card, render_cast, render_scene, render_web, render_arc,
    THEMES,
)

__all__ = [
    "Character", "derive_ocean", "OCEAN_TRAITS",
    "Failure", "record_failure", "recent_failures", "failure_count",
    "clear_failures", "format_failures",
    "CharacterStore", "default_character_dir",
    "Dialogue", "converse", "character_initiate",
    "proactive_pulse", "icebreakers",
    "AgentSeat", "MatchResult", "run_agent_match", "match_intro",
    "character_seat_decider", "register_with_engine",
    "CHAR_KEY_PREFIX", "BRAIN_KEY",
    "RelationshipGraph", "Edge", "DIMS", "BRAIN_ID", "OWNER_ID",
    "EVENT_DELTAS",
    "add_belief", "challenge_belief", "drop_belief", "milestone",
    "arc_summary", "arc_story", "grow_from_interaction",
    "cast_for", "cast_preset", "cast_against", "cast_for_audience",
    "chemistry", "ROLE_PRESETS",
    "Scene", "run_scene", "podcast_episode",
    "DramaDirector", "Beat", "default_beats", "SCENE_FORMATS",
    "process_session", "SessionEvent", "events_from_dialogue",
    "decay_moods",
    "CharacterMemory",
    "VoiceFingerprint", "fingerprint", "consistency", "distinctness",
    "function_word_profile", "style_report",
    "CharacterContextBuilder",
    "render_card", "render_cast", "render_scene", "render_web",
    "render_arc", "THEMES",
    "LearnStore", "LearnHandle", "ScoredCandidate",
    "attach", "detach", "get_handle",
    "score_candidates", "extract_features",
    "DEFAULT_WEIGHTS", "MAX_ENTRIES", "SESSION_GRADES",
    "GRADE_SOURCES", "FEATURES", "DECIDE_OUTCOMES",
    "CharactersPipeline", "cast_batch",
    "run_characters_department", "characters_department_health",
]


# Department corporation surface (wave 10), loaded lazily so
# `python -m nomorals.characters.department` stays warning-free and
# package import never pays for the department organ.
_DEPARTMENT_EXPORTS = {'CharactersPipeline': 'CharactersPipeline', 'cast_batch': 'cast_batch', 'run_characters_department': 'run_characters_department', 'characters_department_health': 'health'}


def __getattr__(name: str):
    if name in _DEPARTMENT_EXPORTS:
        from . import department as _dept
        return getattr(_dept, _DEPARTMENT_EXPORTS[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
