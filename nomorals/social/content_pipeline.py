"""Research → draft → schedule content pipeline (build-map #45).

Devon's unfair advantage, composed from #42-44 + the research pipeline:

    "what's working in my niche this week?"
        → research (bounded budget)
        → 5-7 drafts in the owner's voice (#44 VoiceProfile)
        → virality-scored (#44)
        → queued for review (#43 DraftQueue — default asks, never auto-posts)
        → scheduled at the audience's REAL optimal windows (engagement curve
           from social_posts, never generic "best times" advice)

Composition only — no duplicated logic. Research is budget-bounded.
Nothing posts without the owner's explicit override (#43 rule).
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "PipelineDraft",
    "PipelineResult",
    "optimal_windows",
    "weekly_content",
    "set_cell_factory",
    "set_findings_feed",
    "install_weekly_content_job",
    "FALLBACK_WINDOWS",
    "CONTENT_MIX",
    "DEFAULT_PLATFORMS",
    "classify_pillar",
    "mix_report",
]

#: Fallback posting windows (dow 0=Mon, hour 24h) used only when there is
#: NO engagement data at all. Documented as fallback, not advice.
#: Tue-Thu 9:00 and 18:00 — sensible defaults, nothing more.
FALLBACK_WINDOWS: list[tuple[int, int]] = [
    (1, 9), (1, 18), (2, 9), (2, 18), (3, 9), (3, 18),
]

#: Metrics keys that count as "engagement" across adapters.
_ENGAGEMENT_KEYS = (
    "likes", "favorites", "favourites", "reposts", "reblogs",
    "replies", "comments", "shares", "quotes", "bookmarks",
    "impressions", "views", "engagement", "reach", "saves",
)

#: Default research budget for one weekly run (USD). Bounded, always.
DEFAULT_RESEARCH_BUDGET_USD = 1.0

#: The weekly run's default platform set (WS3 P3): the owner's REAL
#: surfaces, LinkedIn first — the surfaces his accounts actually post
#: to — replacing the old x-only default. Every production caller
#: (the social tool, the weekly job) passes no platform set, so this
#: tuple IS the production default. The fan-out queues one review
#: draft per platform per text, each carrying that platform's own
#: adapt_tone-shaped text (see the queue loop in weekly_content).
DEFAULT_PLATFORMS: tuple[str, ...] = (
    "linkedin", "x", "telegram", "whatsapp-status",
    "instagram", "facebook", "threads")

#: The delivery-cell factory (WS3 P6). The composition root
#: (``agents/context.py``) installs a factory that builds a content
#: delivery cell (``agents/content_cell.py`` — an L5 organ this L4
#: module may not import) for a weekly run. Without a factory (CLI,
#: tests) the pipeline runs exactly as it always has — research →
#: drafts → review queue, no contract — and with one, the run is a
#: contract: findings enter a claim ledger with their provenance,
#: a skeptic gate keeps untraced numbers out of the queue, and
#: every queued draft gets a receipt (contract → draft → post →
#: metrics). The factory is called ``factory(db, niche)`` and
#: returns a cell object or None.
_CELL_FACTORY: Callable[..., Any] | None = None


def set_cell_factory(factory: Callable[..., Any] | None) -> None:
    """Install (or clear, with None) the weekly run's cell factory."""
    global _CELL_FACTORY
    _CELL_FACTORY = factory


#: The exploration findings feed (WS4 P5, contract 1). The
#: composition root (``agents/context.py``) installs a callable
#: built by ``media/explore/feed.py`` — an L4 peer this module
#: still does not import — that projects exploration's current
#: trend claims into this pipeline's finding shape. A run whose
#: caller did not inject ``findings=`` APPENDS the feed's findings
#: to its own research (exploration widens the evidence base; it
#: never displaces research, and an explicit injection bypasses
#: the feed entirely). Without an installed feed (CLI, tests) the
#: pipeline runs exactly as before.
_FINDINGS_FEED: Callable[..., Any] | None = None


def set_findings_feed(feed: Callable[..., Any] | None) -> None:
    """Install (or clear, with None) the exploration findings feed."""
    global _FINDINGS_FEED
    _FINDINGS_FEED = feed


@dataclass
class PipelineDraft:
    """One draft produced by the pipeline."""

    content: str
    platform: str
    virality: float
    virality_grade: str
    finding_title: str = ""
    finding_url: str = ""
    scheduled_for: float = 0.0  # unix ts, 0 = unscheduled
    draft_id: str = ""
    weak: bool = False  # flagged, never silently dropped
    pillar: str = ""  # content-mix pillar: educate|proof|engage|promo
    #: WS3 P3 fan-out: the per-platform adapt_tone text queued for
    #: review, and the queued DraftQueue draft id per platform.
    #: ``draft_id`` stays the primary (first platform's) id.
    platform_texts: dict[str, str] = field(default_factory=dict)
    draft_ids: dict[str, str] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """Everything one weekly run produced."""

    niche: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    drafts: list[PipelineDraft] = field(default_factory=list)
    windows: list[datetime] = field(default_factory=list)
    windows_from_data: bool = False
    message: str = ""
    seconds: float = 0.0
    #: WS3 P6 delivery-cell record: the run's contract ("" when no
    #: cell was wired), the drafts the skeptic gate blocked (each
    #: {"content", "reason"}), and one receipt per queued draft.
    contract_id: str = ""
    blocked: list[dict[str, Any]] = field(default_factory=list)
    receipts: list[dict[str, Any]] = field(default_factory=list)


# ── 1. optimal windows from real engagement data ────────────────────────────


def _engagement_of(metrics: Any) -> float:
    """Extract an engagement number from a post's metrics JSON."""
    if not metrics:
        return 0.0
    if isinstance(metrics, str):
        try:
            metrics = json.loads(metrics)
        except Exception:  # noqa: BLE001
            return 0.0
    if not isinstance(metrics, dict):
        return 0.0
    total = 0.0
    for key in _ENGAGEMENT_KEYS:
        val = metrics.get(key)
        if isinstance(val, (int, float)):
            total += val
    return total


def optimal_windows(
    db: Any,
    *,
    days: int = 90,
    n: int = 5,
    now: datetime | None = None,
    platform: str = "",
) -> tuple[list[datetime], bool]:
    """Compute the audience's optimal posting windows from REAL data.

    Groups past posted posts by (day-of-week, hour), ranks by average
    engagement, and returns the next ``n`` upcoming datetimes at the top
    windows. Returns ``(windows, from_data)`` — ``from_data`` is False
    when falling back to :data:`FALLBACK_WINDOWS` (no engagement data).

    ``platform`` scopes the read to ONE platform's own posts: a
    shop's Instagram windows must come from Instagram engagement,
    never from X's — mixing platforms would rank windows on an
    audience that never sees the post. With no data for that
    platform, the answer is the documented fallback with
    ``from_data`` False, never another platform's numbers dressed
    up as this one's.
    """
    now = now or datetime.now()
    cutoff = time.time() - days * 86400
    buckets: dict[tuple[int, int], list[float]] = {}
    from_data = False
    try:
        sql = ("SELECT posted_at, metrics FROM social_posts "
               "WHERE posted_at IS NOT NULL AND posted_at > ? "
               "AND status = 'posted'")
        params: list[Any] = [cutoff]
        if platform:
            sql += " AND platform = ?"
            params.append(platform)
        rows = db.query(sql, tuple(params))
        for row in rows:
            try:
                posted = row["posted_at"]
                dt = datetime.fromtimestamp(float(posted))
            except Exception:  # noqa: BLE001 - bad row, skip
                continue
            eng = _engagement_of(row["metrics"] if "metrics" in row.keys()
                                 else None)
            buckets.setdefault((dt.weekday(), dt.hour), []).append(eng)
    except Exception as exc:  # noqa: BLE001 - no table / bad db → fallback
        _log.debug("optimal_windows query failed, using fallback: %s", exc)
        buckets = {}

    ranked: list[tuple[int, int]] = []
    if buckets:
        scored = sorted(
            buckets.items(),
            key=lambda kv: (sum(kv[1]) / len(kv[1]), len(kv[1])),
            reverse=True,
        )
        ranked = [dow_hour for dow_hour, _ in scored[:n]]
        from_data = True
    else:
        ranked = list(FALLBACK_WINDOWS[:n])

    windows: list[datetime] = []
    for dow, hour in ranked:
        delta_days = (dow - now.weekday()) % 7
        candidate = (now + timedelta(days=delta_days)).replace(
            hour=hour, minute=0, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=7)
        windows.append(candidate)
    windows.sort()
    return windows[:n], from_data


# ── 2. research (bounded) ────────────────────────────────────────────────────


def _default_research(
    niche: str,
    rctx: Any,
    *,
    budget_usd: float = DEFAULT_RESEARCH_BUDGET_USD,
) -> list[dict[str, Any]]:
    """Run a bounded ResearchJob on the niche. Never raises."""
    try:
        from ..core.ids import new_id
        from ..research.pipeline import ResearchBudget, ResearchContext, ResearchJob, run_job
        job = ResearchJob(
            id=new_id("research"),
            topic=f"what's working in {niche} this week",
            queries=[
                f"what's trending in {niche} this week",
                f"{niche} viral posts formats 2026",
                f"{niche} news this week",
            ],
            budget_usd=budget_usd,
            max_results=6,
            fetch_top=1,
        )
        ctx = rctx if isinstance(rctx, ResearchContext) else ResearchContext(
            db=getattr(rctx, "db", None), registry=getattr(rctx, "registry", None))
        budget = ResearchBudget(limit_usd=budget_usd)
        findings = run_job(job, ctx, budget=budget)
        return [
            {"title": f.title, "snippet": f.snippet, "url": f.url}
            for f in findings
        ]
    except Exception as exc:  # noqa: BLE001 - research is best-effort
        _log.warning("pipeline research failed: %s", exc)
        return []


# ── 3. drafting ─────────────────────────────────────────────────────────────


def _template_draft(finding: dict[str, Any], variant: int = 0) -> str:
    """Honest structured drafts from a finding (no-LLM fallback).

    ``variant`` rotates the angle so one finding yields several distinct
    drafts: 0 = news hook, 1 = contrarian take, 2 = practical implication.
    """
    title = (finding.get("title") or "").strip()
    snippet = (finding.get("snippet") or "").strip()
    if len(snippet) > 160:
        snippet = snippet[:157].rsplit(" ", 1)[0] + "…"
    url = (finding.get("url") or "").strip()
    suffix = f"\n{url}" if url else ""
    v = variant % 3
    if v == 0:
        body = f"🔥 {title}" if title else "Worth your attention:"
        if snippet:
            body += f"\n\n{snippet}"
        body += "\n\nWhat's your take — hype or real shift?"
    elif v == 1:
        body = f"Unpopular opinion on \"{title}\":" if title else \
            "Unpopular opinion:"
        body += ("\n\nEveryone's excited. I'm watching what breaks first. "
                 "The second-order effects are where the real story is.")
        body += "\n\nAgree or am I wrong?"
    else:
        body = "Here's what this actually means for you:\n\n" if title else ""
        if title:
            body = f"\"{title}\"\n\nHere's what this actually means for you:\n\n"
        if snippet:
            body += f"{snippet}\n\n"
        body += "The winners won't be the ones who read about it — they'll be the ones who act on it this week."
    return body + suffix


def _llm_draft(
    finding: dict[str, Any],
    voice_brief: str,
    llm_fn: Callable[[str], str],
    variant: int = 0,
) -> str:
    angles = ("a news-style hook", "a contrarian take", "a practical implication")
    prompt = (
        "Write ONE social media post draft (no preamble, no quotes around it) "
        f"about this: {(finding.get('title') or '').strip()} — "
        f"{(finding.get('snippet') or '').strip()[:300]}. "
        f"Angle: {angles[variant % 3]}. "
        f"Write it in this voice: {voice_brief}. "
        "Keep it under 240 characters. End with a question or CTA."
    )
    try:
        text = (llm_fn(prompt) or "").strip()
    except Exception as exc:  # noqa: BLE001
        _log.warning("pipeline llm draft failed: %s", exc)
        text = ""
    return text


def _generate_drafts(
    findings: list[dict[str, Any]],
    profile: Any,
    *,
    llm_fn: Callable[[str], str] | None = None,
    platforms: Sequence[str] = ("x",),
    min_drafts: int = 5,
    max_drafts: int = 7,
) -> list[str]:
    """5-7 draft texts from findings, shaped toward the voice profile."""
    from .voice import apply_voice
    drafts: list[str] = []
    pool = list(findings) or [{"title": "", "snippet": "", "url": ""}]
    i = 0
    while len(drafts) < max_drafts and i < len(pool) * 3:
        finding = pool[i % len(pool)]
        variant = i // len(pool)
        i += 1
        if llm_fn is not None and finding.get("title"):
            text = _llm_draft(finding, profile.describe(), llm_fn, variant)
            if not text:
                text = _template_draft(finding, variant)
        else:
            text = _template_draft(finding, variant)
            # Rule-based voice shaping (honest fallback, documented in voice.py).
            try:
                text = apply_voice(text, profile)
            except Exception:  # noqa: BLE001
                pass
        text = text.strip()
        if text and text not in drafts:
            drafts.append(text)
    # Pad with generic drafts if findings were thin — marked honestly.
    _PADS = [
        "Building in public this week — what's one thing you shipped "
        "that you're proud of? Drop it below 👇",
        "What's the hardest lesson you learned building your thing? "
        "Mine: nobody cares until it works. Then everyone has opinions.",
        "Quick question for builders: what's your current bottleneck — "
        "time, money, or distribution? Be honest.",
        "Shipped > perfect. What are you shipping this week?",
        "The gap between idea and execution is just reps. "
        "What's one rep you're doing today?",
    ]
    pi = 0
    while len(drafts) < min_drafts and pi < len(_PADS):
        pad = _PADS[pi]
        pi += 1
        if pad not in drafts:
            drafts.append(pad)
    return drafts[:max_drafts]


# ── 3b. content mix ─────────────────────────────────────────────────────────
# A calendar tells you WHEN to post; the mix tells you WHAT KIND. Industry
# practice (5:3:2 rule; Ava Morgan's 40/25/20/15): a batch that is 7 promo
# posts in a row quietly tanks reach and trust. The pipeline tags every
# draft with a pillar and reports the balance — the owner sees the skew
# before anything is scheduled.

#: Pillars → target share of a batch.
CONTENT_MIX: dict[str, dict[str, object]] = {
    "educate": {"share": 0.40, "label": "Educational",
                "desc": "how-tos, tips, explainers that solve a real problem"},
    "proof": {"share": 0.25, "label": "Proof & trust",
              "desc": "wins, testimonials, behind-the-scenes process"},
    "engage": {"share": 0.20, "label": "Engagement",
               "desc": "questions, polls, opinions that invite conversation"},
    "promo": {"share": 0.15, "label": "Promotional",
              "desc": "direct offers or product mentions"},
}

_PILLAR_SIGNALS: dict[str, tuple[str, ...]] = {
    "educate": ("how to", "how i", "tutorial", "guide", "tips", "tip:",
                "step", "learn", "explains", "here's how", "mistake to avoid"),
    "proof": ("shipped", "won", "result", "testimonial", "case study",
              "behind the scenes", "we built", "just launched", "milestone"),
    "engage": ("what's your", "what is your", "thoughts?", "agree?",
               "poll", "unpopular opinion", "hot take", "drop it below",
               "be honest"),
    "promo": ("buy", "discount", "sale", "offer ends", "link in bio",
              "sign up", "get started", "free trial", "pricing", "% off"),
}


def classify_pillar(text: str) -> str:
    """Heuristic pillar tag for a draft. Documented as heuristic, not truth.

    Signal-count per pillar; ties break educate > engage > proof > promo
    (audience-first ordering). Pure, testable.
    """
    low = (text or "").lower()
    if not low.strip():
        return "engage"
    scores = {p: sum(1 for s in sigs if s in low)
              for p, sigs in _PILLAR_SIGNALS.items()}
    best = max(scores.values())
    if best == 0:
        # Questions engage; statements without signals default to educate.
        return "engage" if "?" in low else "educate"
    for pillar in ("educate", "engage", "proof", "promo"):
        if scores[pillar] == best:
            return pillar
    return "educate"


def mix_report(drafts: Sequence[PipelineDraft]) -> dict[str, Any]:
    """Pillar balance of a batch vs the target mix.

    Returns ``{"counts", "shares", "targets", "starved", "overfed",
    "verdict"}`` — ``starved`` pillars are below half their target share
    and should get the next drafts; ``overfed`` are 1.5× over theirs.
    """
    drafts = list(drafts or [])
    counts = {p: 0 for p in CONTENT_MIX}
    for d in drafts:
        pillar = getattr(d, "pillar", "") or classify_pillar(d.content)
        d.pillar = pillar  # stamp it for the queue metadata
        counts[pillar] = counts.get(pillar, 0) + 1
    n = max(1, len(drafts))
    shares = {p: counts[p] / n for p in CONTENT_MIX}
    targets = {p: float(CONTENT_MIX[p]["share"]) for p in CONTENT_MIX}
    starved = [p for p in CONTENT_MIX
               if shares[p] < 0.5 * targets[p] and len(drafts) >= 4]
    overfed = [p for p in CONTENT_MIX
               if shares[p] > 1.5 * targets[p] and counts[p] >= 2]
    if starved:
        verdict = ("batch is starved on "
                   + ", ".join(str(CONTENT_MIX[p]["label"]) for p in starved)
                   + " — add drafts there before scheduling")
    elif overfed:
        verdict = ("batch is heavy on "
                   + ", ".join(str(CONTENT_MIX[p]["label"]) for p in overfed)
                   + " — consider swapping one out")
    else:
        verdict = "batch mix looks balanced"
    return {"counts": counts, "shares": {p: round(s, 2) for p, s in shares.items()},
            "targets": targets, "starved": starved, "overfed": overfed,
            "verdict": verdict}


# ── 4. the pipeline ─────────────────────────────────────────────────────────


def weekly_content(
    niche: str,
    *,
    db: Any = None,
    queue: Any = None,
    voice_profile: Any = None,
    platforms: Sequence[str] = DEFAULT_PLATFORMS,
    llm_fn: Callable[[str], str] | None = None,
    findings: list[dict[str, Any]] | None = None,
    rctx: Any = None,
    scheduler: Any = None,
    research_budget_usd: float = DEFAULT_RESEARCH_BUDGET_USD,
    min_drafts: int = 5,
    max_drafts: int = 7,
    weak_threshold: float = 40.0,
    cell: Any = None,
) -> PipelineResult:
    """Run the full loop: research → draft → score → queue → schedule.

    Drafts are queued for REVIEW (default per #43) — never auto-posted.
    ``findings`` injects research (tests); otherwise a bounded ResearchJob
    runs when ``rctx`` is given; otherwise honest generic templates.

    Fan-out (WS3 P3): each scored text is queued ONCE PER PLATFORM in
    ``platforms`` (default: the owner's real surfaces,
    :data:`DEFAULT_PLATFORMS`), and every queued draft carries that
    platform's own text — :func:`...tone.adapt_tone` applied at the
    fan-out, so the owner reviews the exact words each surface will
    post. The returned ``PipelineResult.drafts`` still holds one
    entry per source text (primary platform first), with the
    per-platform texts and draft ids on it.
    """
    from .drafts import DraftQueue, schedule_post
    from .tone import adapt_tone
    from .voice import VoiceProfile, virality_score

    started = time.perf_counter()
    niche = (niche or "").strip() or "general"

    # Research (bounded).
    found = list(findings) if findings is not None else []
    if findings is None and rctx is not None:
        found = _default_research(niche, rctx, budget_usd=research_budget_usd)

    # Exploration feed (WS4 P5, contract 1): the installed feed's
    # current trend claims join the evidence base AFTER the run's
    # own research — appended, deduplicated on (title, url), and
    # never a reason the run fails. An explicit findings=
    # injection is the caller's evidence base and bypasses the
    # feed entirely.
    if findings is None and _FINDINGS_FEED is not None:
        try:
            extra = list(_FINDINGS_FEED(niche) or [])
        except Exception as exc:  # noqa: BLE001 - feed never gates
            _log.warning("exploration findings feed failed: %s", exc)
            extra = []
        seen = {(str(f.get("title") or "").strip().lower(),
                 str(f.get("url") or "")) for f in found}
        for item in extra:
            if not isinstance(item, dict):
                continue
            key = (str(item.get("title") or "").strip().lower(),
                   str(item.get("url") or ""))
            if key in seen:
                continue
            seen.add(key)
            found.append(item)

    # Delivery cell (WS3 P6): with a cell wired — injected here, or
    # built by the composition-installed factory when a database is
    # present — the run is a contract. Findings enter the claim
    # ledger with their provenance before anything is drafted from
    # them. A cell failure degrades that step, never the batch.
    run_cell = cell
    if run_cell is None and db is not None and _CELL_FACTORY is not None:
        try:
            run_cell = _CELL_FACTORY(db, niche)
        except Exception as exc:  # noqa: BLE001 - cell never gates
            _log.warning("content cell factory failed: %s", exc)
            run_cell = None

    def _cell_do(fn: Callable[[Any], Any], default: Any = None) -> Any:
        if run_cell is None:
            return default
        try:
            return fn(run_cell)
        except Exception as exc:  # noqa: BLE001 - degrade, not die
            _log.warning("content cell step failed: %s", exc)
            return default

    if run_cell is not None:
        _cell_do(lambda c: (c.begin(), c.research(found)))

    # Voice profile.
    profile = voice_profile
    if profile is None:
        try:
            profile = VoiceProfile.load()
        except Exception:  # noqa: BLE001
            profile = VoiceProfile()

    # Draft in the owner's voice.
    texts = _generate_drafts(
        found, profile, llm_fn=llm_fn, platforms=platforms,
        min_drafts=min_drafts, max_drafts=max_drafts)

    # Score each draft (past winners from engagement data when available).
    past_winners = _past_winners(db) if db is not None else None
    scored: list[PipelineDraft] = []
    for text in texts:
        platform = platforms[0] if platforms else "x"
        try:
            vs = virality_score(text, platform=platform,
                                past_winners=past_winners)
        except Exception:  # noqa: BLE001
            from .voice import ViralityScore as _VS
            vs = _VS(50.0, ["scoring unavailable"])
        scored.append(PipelineDraft(
            content=text, platform=platform,
            virality=vs.score, virality_grade=vs.grade,
            weak=vs.score < weak_threshold,
        ))
    # Strongest first; the weakest are flagged, never silently dropped.
    scored.sort(key=lambda d: d.virality, reverse=True)
    for idx, d in enumerate(scored):
        if found and idx < len(found):
            d.finding_title = str(found[idx].get("title", ""))
            d.finding_url = str(found[idx].get("url", ""))

    # Skeptic gate (WS3 P6): with a cell wired, every drafted text
    # is challenged against the run's evidence base before it can
    # queue — a number the research never stated blocks the draft.
    # Blocked drafts are recorded on the result, never silently
    # dropped and never queued.
    blocked: list[dict[str, Any]] = []
    if run_cell is not None:
        basis = "\n".join(
            f"{f.get('title') or ''}\n{f.get('snippet') or ''}\n"
            f"{f.get('url') or ''}" for f in found)
        survivors: list[PipelineDraft] = []
        for d in scored:
            objection = _cell_do(
                lambda c, d=d: c.review(
                    d.content, basis=basis,
                    fit=f"virality {d.virality:.0f} ({d.virality_grade})"))
            if objection:
                blocked.append({"content": d.content,
                                "reason": str(objection)})
            else:
                survivors.append(d)
        scored = survivors

    # Optimal windows from real engagement data.
    windows: list[datetime] = []
    windows_from_data = False
    if db is not None:
        try:
            windows, windows_from_data = optimal_windows(
                db, n=max(len(scored), 1))
        except Exception:  # noqa: BLE001
            _log.debug("optimal_windows failed", exc_info=True)
    if not windows:
        windows, windows_from_data = optimal_windows(
            _NullDB(), n=max(len(scored), 1))

    # Content-mix balance: tag pillars, report the skew, stamp metadata.
    mix = mix_report(scored)
    _log.info("weekly content mix for %s: %s", niche, mix["verdict"])

    # ═══ WS3 P3 FAN-OUT REGION (flagged for the parent's stack) ═══
    # Queue for review + schedule at the windows (round-robin). Each
    # source text fans out to ONE queued draft PER PLATFORM, and each
    # queued draft carries that platform's own adapt_tone text — the
    # owner reviews the exact words each surface will post. Every
    # platform draft of one text shares the text's window and carries
    # a common fanout_group stamp in its metadata. Scheduling is
    # once per scored draft (per fanout group): the first platform's
    # row arms the group through schedule_post, and a scheduler-side
    # failure falls back to q.schedule only when the queue does not
    # already show the draft scheduled; the sibling rows stay in
    # review. (schedule_post refuses a scheduler without
    # schedule_once BEFORE any state moves, so the fallback — not
    # schedule_post itself — does the queueing when the scheduler
    # cannot arm the group.)
    q = queue or DraftQueue()
    fan_platforms = list(platforms) if platforms else ["x"]
    for i, d in enumerate(scored):
        win = windows[i % len(windows)]
        win_ts = win.timestamp()
        try:
            d.platform_texts = {
                p: adapt_tone(d.content, p, llm_fn=llm_fn)
                for p in fan_platforms}
            if run_cell is not None:
                # The skeptic gate covers the text that actually
                # QUEUES (WS3 P6): adapt_tone may rewrite through
                # the model, so each platform text is challenged
                # on its own before it can become a draft. A
                # blocked platform text never queues; the block is
                # recorded beside the source-level ones.
                kept_texts: dict[str, str] = {}
                for p, text_p in d.platform_texts.items():
                    fit_text = (f"virality {d.virality:.0f}"
                                f" ({d.virality_grade}) · {p}")
                    objection = _cell_do(
                        lambda c, t=text_p, f=fit_text: c.review(
                            t, basis=basis, fit=f))
                    if objection:
                        blocked.append({
                            "content": text_p, "platform": p,
                            "reason": str(objection)})
                    else:
                        kept_texts[p] = text_p
                d.platform_texts = kept_texts
            group = "ws3fan:" + hashlib.sha256(
                d.content.encode("utf-8")).hexdigest()[:12]
            # WS4 P5 (contracts 1+3): when the draft's aligned
            # finding is an exploration claim, the claim identity
            # rides the draft's metadata — it is what the
            # measurement spine joins a measured post back to its
            # claim with — and a verified artifact citation rides
            # with it (the artifact store's own id + URI; media by
            # citation, never copied bytes). WS4 P6: the claim's
            # beat + beat origin ride too, so a draft descending
            # from the trading beat is identifiable as one.
            # Findings that are not claims stamp nothing extra.
            claim_meta: dict[str, Any] = {}
            if i < len(found) and isinstance(found[i], dict):
                src = found[i]
                if src.get("claim_key"):
                    claim_meta = {
                        "claim_key": str(src.get("claim_key") or ""),
                        "claim_id": str(src.get("claim_id") or ""),
                        "claim_kind": str(src.get("claim_kind") or ""),
                    }
                    if src.get("beat"):
                        claim_meta["beat"] = str(src.get("beat") or "")
                    if src.get("beat_origin"):
                        claim_meta["beat_origin"] = str(
                            src.get("beat_origin") or "")
                    if src.get("artifact_id"):
                        claim_meta["artifact_id"] = str(
                            src.get("artifact_id") or "")
                        claim_meta["artifact_uri"] = str(
                            src.get("artifact_uri") or "")
            # One schedule attempt per scored draft (per fanout group):
            # the first platform's row arms the group; the sibling
            # rows stay in review. Without this the fallback re-runs
            # q.schedule once per platform row (24 calls for 6 drafts):
            # each row is a new draft id, so the per-row "already
            # scheduled" guard can never see the siblings.
            group_scheduled = False
            for p in list(d.platform_texts):
                draft = q.create_draft(
                    d.platform_texts[p], platforms=[p],
                    metadata={"niche": niche,
                              "virality": round(d.virality, 1),
                              "grade": d.virality_grade,
                              "finding_url": d.finding_url,
                              "pillar": d.pillar or classify_pillar(d.content),
                              "pipeline": "weekly_content",
                              "platform": p,
                              "fanout_group": group,
                              **claim_meta})
                q.propose(draft.id)  # → pending_review: Devon asks, never auto-posts
                d.draft_ids[p] = draft.id
                if group_scheduled:
                    continue
                if scheduler is not None:
                    try:
                        # Arms for real on BOTH scheduler shapes
                        # now (schedule_once, or the agents
                        # scheduler's one-shot __draft_post__
                        # tool job) and moves the draft to
                        # scheduled only once armed.
                        schedule_post(scheduler, q, draft.id, win_ts,
                                      platforms=[p])
                        group_scheduled = True
                    except Exception as exc:  # noqa: BLE001 - scheduler optional
                        # Nothing armed it: the draft stays in
                        # pending_review (honest), never
                        # scheduled-but-dead.
                        _log.debug("schedule_post failed (%s); "
                                   "draft stays in review", exc)
                        group_scheduled = True
                else:
                    # No scheduler: proposed window only; the
                    # draft stays in review until a scheduler
                    # arms it.
                    group_scheduled = True
            d.draft_id = d.draft_ids.get(fan_platforms[0], "")
            d.scheduled_for = win_ts
        except Exception as exc:  # noqa: BLE001 - one bad draft ≠ dead pipeline
            _log.warning("pipeline draft %d failed: %s", i, exc)
    # ═══ END WS3 P3 FAN-OUT REGION ═══

    # Delivery steward's closing record (WS3 P6): one receipt per
    # queued draft, the delivery claim, sign-off + completion — the
    # chain contract → draft ids → post ids → metric rows, readable
    # per piece through agents/content_cell.receipt_chain.
    contract_id = ""
    receipts: list[dict[str, Any]] = []
    cell_note = ""
    if run_cell is not None:
        pieces: list[dict[str, Any]] = []
        for d in scored:
            for p, did in (d.draft_ids or {}).items():
                pieces.append({
                    "platform": p, "draft_id": did,
                    "text": d.platform_texts.get(p, d.content)})
        outcome = _cell_do(lambda c: c.landed(pieces)) or {}
        contract_id = str(
            outcome.get("contract_id")
            or getattr(run_cell, "contract_id", "") or "")
        receipts = list(outcome.get("receipts") or [])
        cell_note = str(outcome.get("note") or "")

    message = _batch_message(niche, scored, windows, windows_from_data)
    if blocked:
        message += (
            f"\n\n🚫 {len(blocked)} draft(s) blocked by the"
            " fact-check — they stated numbers this week's research"
            " never gave. They were not queued.")
    if cell_note:
        message += f"\n🧾 {cell_note}"
    return PipelineResult(
        niche=niche, findings=found, drafts=scored, windows=windows,
        windows_from_data=windows_from_data, message=message,
        seconds=time.perf_counter() - started,
        contract_id=contract_id, blocked=blocked, receipts=receipts)


class _NullDB:
    """DB that answers nothing — forces the documented fallback windows."""

    def query(self, *args: Any, **kwargs: Any) -> list:
        return []


def _past_winners(db: Any, *, limit: int = 5) -> list[str] | None:
    """Top-engagement past post contents for virality novelty comparison."""
    try:
        rows = db.query(
            "SELECT content, metrics FROM social_posts "
            "WHERE status = 'posted' ORDER BY created_at DESC LIMIT 200")
    except Exception:  # noqa: BLE001
        return None
    scored = []
    for row in rows:
        try:
            keys = row.keys()
            content = row["content"] if "content" in keys else ""
        except Exception:  # noqa: BLE001
            continue
        eng = _engagement_of(row["metrics"] if "metrics" in keys else None)
        if content:
            scored.append((eng, str(content)))
    scored.sort(key=lambda t: t[0], reverse=True)
    winners = [c for _, c in scored[:limit] if c]
    return winners or None


def _batch_message(
    niche: str,
    drafts: list[PipelineDraft],
    windows: list[datetime],
    from_data: bool,
) -> str:
    lines = [
        f"📰 This week's content for *{niche}*: "
        f"{len(drafts)} drafts ready for review.",
        "",
    ]
    for i, d in enumerate(drafts, 1):
        preview = d.content[:90].replace("\n", " ")
        if len(d.content) > 90:
            preview += "…"
        when = (datetime.fromtimestamp(d.scheduled_for).strftime("%a %H:%M")
                if d.scheduled_for else "unscheduled")
        flag = " ⚠️ weak" if d.weak else ""
        lines.append(
            f"{i}. [virality {d.virality:.0f} {d.virality_grade}]{flag} "
            f"⏰ {when}\n   {preview}")
    lines.append("")
    lines.append(
        "Scheduled at your audience's best windows "
        + ("(from your engagement data)" if from_data
           else "(fallback windows — no engagement data yet)")
        + ". Say the word and I'll post one, or tap a draft to review.")
    mix = mix_report(drafts)
    pillar_bits = ", ".join(
        f"{p}: {mix['counts'][p]}" for p in ("educate", "proof", "engage", "promo"))
    lines.append(f"\n📊 content mix — {pillar_bits}. {mix['verdict']}.")
    return "\n".join(lines)


# ── 5. weekly cron ───────────────────────────────────────────────────────────


def install_weekly_content_job(
    scheduler: Any,
    niche: str,
    *,
    cron: str = "0 8 * * MON",
    task_id: str = "social.weekly_content",
    present_fn: Callable[[str], Any] | None = None,
    pipeline_kwargs: dict[str, Any] | None = None,
) -> Any:
    """Register the weekly pipeline run.

    Each run presents the batch for review — it never auto-posts
    (respects the #43 rule). ``present_fn(message)`` delivers the batch
    (chat send, …); without it the result is logged.
    Follows the ``install_evergreen_job`` pattern from voice.py.
    """
    kwargs = dict(pipeline_kwargs or {})
    from ..scheduler.ensure import is_canonical_scheduler

    if is_canonical_scheduler(scheduler):
        # Canonical stack: delegate to the live boot registrar
        # (weekly content tool job, review batch, never auto-posts).
        from .jobs import ensure_weekly_content_jobs

        return ensure_weekly_content_jobs(scheduler)

    def _fire(**params: Any) -> Any:
        result = weekly_content(niche, **kwargs)
        _log.info("weekly content: %d drafts for %s (%.1fs)",
                  len(result.drafts), niche, result.seconds)
        if present_fn is not None:
            try:
                res = present_fn(result.message)
                if hasattr(res, "__await__"):
                    return res
            except Exception as exc:  # noqa: BLE001
                _log.warning("weekly content present_fn failed: %s", exc)
        return result

    async def _fire_async(**params: Any) -> Any:
        return _fire(**params)

    if hasattr(scheduler, "register_action"):
        try:
            scheduler.register_action(task_id, _fire_async)
        except Exception:  # noqa: BLE001
            _log.debug("register_action failed", exc_info=True)
    import asyncio
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        return loop.create_task(
            scheduler.schedule_cron(task_id, cron, task_id))
    _log.info("weekly content job registered (cron %s); schedule when a loop runs",
              cron)
    return None
