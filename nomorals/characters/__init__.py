"""Character agents: persistent entities that converse, collaborate,
and play games with the brain, the owner, and each other."""
from .arcs import (
    add_belief,
    arc_story,
    arc_summary,
    challenge_belief,
    drop_belief,
    grow_from_interaction,
    milestone,
)
from .casting import (
    ROLE_PRESETS,
    cast_against,
    cast_for,
    cast_for_audience,
    cast_preset,
    chemistry,
)
from .character import OCEAN_TRAITS, Character, derive_ocean
from .context import CharacterContextBuilder
from .dialogue import (
    Dialogue,
    character_initiate,
    converse,
    icebreakers,
    proactive_pulse,
)
from .ensemble import (
    SCENE_FORMATS,
    Beat,
    DramaDirector,
    Scene,
    default_beats,
    podcast_episode,
    run_scene,
)
from .failures import (
    Failure,
    clear_failures,
    failure_count,
    format_failures,
    recent_failures,
    record_failure,
)
from .learn import (
    DECIDE_OUTCOMES,
    DEFAULT_WEIGHTS,
    FEATURES,
    GRADE_SOURCES,
    MAX_ENTRIES,
    SESSION_GRADES,
    LearnHandle,
    LearnStore,
    ScoredCandidate,
    attach,
    detach,
    extract_features,
    get_handle,
    score_candidates,
)
from .match import (
    BRAIN_KEY,
    CHAR_KEY_PREFIX,
    AgentSeat,
    MatchResult,
    character_seat_decider,
    match_intro,
    register_with_engine,
    run_agent_match,
)
from .memory import CharacterMemory
from .processing import (
    SessionEvent,
    decay_moods,
    events_from_dialogue,
    process_session,
)
from .relationships import (
    BRAIN_ID,
    DIMS,
    EVENT_DELTAS,
    OWNER_ID,
    Edge,
    RelationshipGraph,
)
from .render import (
    THEMES,
    render_arc,
    render_card,
    render_cast,
    render_scene,
    render_web,
)
from .store import CharacterStore, default_character_dir
from .voice import (
    VoiceFingerprint,
    consistency,
    distinctness,
    fingerprint,
    function_word_profile,
    style_report,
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
