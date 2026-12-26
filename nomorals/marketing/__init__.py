"""Marketing automation, agent-native (build-map Phase 23).

Modules here run as the owner's marketing team: AEO/GEO visibility
tracking (share of answer, not rank), self-hosted send layers, etc.
"""

from .aeo import (
    AI_CRAWLER_TOKENS,
    AEOTracker,
    EngineResponse,
    Mention,
    VisibilityReport,
    citation_quality,
    classify_positioning,
    estimate_cost,
    expand_prompts,
    find_mentions,
    parse_citations,
    sentiment_score,
    site_readiness_check,
    sparkline,
)
from .briefs import (
    BriefDraft,
    BriefStore,
    ContentBrief,
    ContentScore,
    brief_quality,
    control_brief,
    control_content,
    geo_score,
    letter_grade,
)
from .competitor import (
    CompetitorReport,
    CompetitorStore,
    Pillar,
    Post,
    aeo_compare,
    analyze_cadence,
    analyze_engagement,
    analyze_hashtags,
    analyze_pillars,
    benchmark,
    best_times,
    content_gaps,
    control_competitor,
    key_insights,
    to_briefs,
    top_posts,
    viral_posts,
)
from .failures import (
    Failure,
    clear_failures,
    failure_count,
    format_failures,
    recent_failures,
    record_failure,
)
from .guardrails import (
    RULE_PRESETS,
    FiredAction,
    GuardrailStore,
    Rule,
    add_preset,
    control_guardrails,
    evaluate,
    execute_override,
    fatigue_signal,
    format_naira,
    parse_naira_kobo,
    parse_rule,
    preview,
    record_metrics,
)
from .jobs import (
    ensure_aeo_job,
    ensure_guardrails_job,
    ensure_marketing_jobs,
    ensure_send_drain_job,
    run_aeo_tick_once,
    run_guardrails_tick_once,
    run_send_drain_tick_once,
)
from .send import (
    SendEngine,
    control_send,
    deliverability_check,
    get_engine,
    parse_dsn,
    render_template,
    spam_score,
    warmup_plan,
)
from .standalone import format_status, marketing_status

__all__ = [
    "AEOTracker", "VisibilityReport", "Mention", "EngineResponse",
    "classify_positioning", "sentiment_score", "expand_prompts",
    "site_readiness_check", "citation_quality", "sparkline",
    "AI_CRAWLER_TOKENS", "parse_citations", "find_mentions", "estimate_cost",
    "SendEngine", "control_send", "get_engine", "render_template",
    "spam_score", "warmup_plan", "deliverability_check", "parse_dsn",
    "BriefStore", "ContentBrief", "ContentScore", "BriefDraft",
    "control_brief", "control_content",
    "letter_grade", "brief_quality", "geo_score",
    "GuardrailStore", "Rule", "FiredAction", "control_guardrails", "evaluate",
    "execute_override", "parse_rule", "RULE_PRESETS", "add_preset", "preview",
    "record_metrics", "fatigue_signal", "format_naira", "parse_naira_kobo",
    "Failure", "record_failure", "recent_failures", "failure_count",
    "clear_failures", "format_failures",
    "CompetitorStore", "CompetitorReport", "Post", "Pillar",
    "control_competitor", "aeo_compare",
    "analyze_pillars", "analyze_cadence", "analyze_engagement",
    "top_posts", "viral_posts", "best_times", "analyze_hashtags",
    "key_insights", "benchmark", "content_gaps", "to_briefs",
]
