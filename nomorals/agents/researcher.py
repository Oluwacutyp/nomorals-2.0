"""Always-on research & suggestion engine.

One top-level agent, many sub-agents: a :class:`DomainResearcher` per topic
area, each with its own curated topic bank. The three major domains:

* **lifestyle** — fitness, food, travel, money, home, wellness
* **tech**      — web, networking, data, AI, automation, systems
* **cyber**     — both sides, on purpose: good (defence, privacy tooling,
  security research, bug bounties) and dark (ransomware post-mortems,
  threat-actor TTPs, incident write-ups, honeypot findings). Research is
  research: public reporting, analysed and summarised — never acted on.

Cycle: pick a sub-agent → pick a fresh topic → research (search engine) →
digest → ONE actionable suggestion (model-sourced when a live model is
answering, extractive otherwise) → ``research_log`` → notifier to the owner
(daily-capped, feature-gated).
"""

from __future__ import annotations

import json
import random
import re
import time
import threading
from typing import Any, Sequence

from ..llm.brain import brain_for
from ..core.ids import min_unique_prefix_len, new_id, resolve_id_prefix
from .features import feature_enabled
from .search.engine import SearchEngine

__all__ = [
    "DOMAINS", "DomainResearcher", "ResearchAgent", "DEFAULT_FEEDS_PLACEHOLDER",
    "score_idea", "actionability", "novelty", "signal_strength", "freshness",
    "is_code_actionable",
]

# ── idea quality scoring ─────────────────────────────────────────────────────
# The old engine notified on every cycle, so the owner's channel got "one
# thing worth reading" spam. The fix is a quality gate: every proposal gets a
# 0..1 composite score from four measurable dimensions, and only ideas that
# clear the bar (with real novelty) reach the owner. Low ideas are still
# logged — the pipeline needs the full distribution to stay honest.

_ACTION_VERBS = (
    "add", "deploy", "switch", "enable", "adopt", "try", "build", "write",
    "test", "run", "configure", "set up", "replace", "upgrade", "move",
    "install", "automate", "script", "rotate", "pin", "block", "monitor",
    "budget", "schedule", "batch", "precompute", "refactor", "migrate",
    "profile", "benchmark", "cache", "quantize", "version", "split", "merge",
    "alert", "flag", "cap", "isolate", "snapshot", "backup", "prune", "tune",
)
_GENERIC_PHRASES = (
    "worth reading", "worth a look", "keep an eye on", "stay tuned",
    "might be interesting", "consider looking into", "in the news",
    "people are talking about", "trending topic",
)


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    stop = {"the", "and", "that", "this", "with", "from", "for", "about",
            "how", "what", "why", "are", "was", "will", "your", "you", "one"}
    return {w for w in words if w not in stop}


def novelty(topic: str, recent_topics: Sequence[str]) -> float:
    """1.0 when the topic shares no substance with anything recently done."""
    mine = _tokens(topic)
    if not mine or not recent_topics:
        return 0.6 if recent_topics else 1.0
    best = 0.0
    for other in recent_topics[:24]:
        theirs = _tokens(other)
        if not theirs:
            continue
        overlap = len(mine & theirs) / len(mine | theirs)  # jaccard
        best = max(best, overlap)
    return max(0.0, 1.0 - best)


def actionability(suggestion: str) -> float:
    """Concrete + imperative scores high; vague platitudes score zero."""
    text = (suggestion or "").strip()
    if not text:
        return 0.0
    low = text.lower()
    score = 0.0
    if any(re.search(rf"\b{re.escape(v)}\b", low) for v in _ACTION_VERBS):
        score += 0.5
    if len(re.findall(r"\d", low)) >= 1:  # a number = a specific target
        score += 0.2
    if 40 <= len(text) <= 320:
        score += 0.15
    elif len(text) < 20:
        score -= 0.1
    if any(p in low for p in _GENERIC_PHRASES):
        score -= 0.35
    return max(0.0, min(1.0, score))


def signal_strength(digest: str, sources: Any) -> float:
    """Does the research actually contain substance?"""
    text = (digest or "").strip()
    if not text:
        return 0.0
    score = 0.0
    score += 0.3 if len(text) >= 400 else (0.15 if len(text) >= 150 else 0.0)
    domains: set[str] = set()
    count = 0
    if isinstance(sources, list):
        for item in sources[:8]:
            url = str((item or {}).get("url") or (item or {}).get("link") or "")
            count += 1
            m = re.match(r"https?://([^/]+)/?", url)
            if m:
                domains.add(m.group(1).removeprefix("www."))
    if count >= 3:
        score += 0.2
    if len(domains) >= 3:  # independent sources, not one site echoed x3
        score += 0.2
    if len(re.findall(r"\d{2,}", text)) >= 3:  # numbers = facts, not vibes
        score += 0.1
    return max(0.0, min(1.0, score))


def freshness(sources: Any, digest: str) -> float:
    """Recent material outranks evergreen padding (2025/2026 markers)."""
    now_year = time.gmtime().tm_year
    haystacks: list[str] = []
    if isinstance(sources, list):
        for item in sources[:8]:
            haystacks.append(json.dumps(item, ensure_ascii=False)[:400])
    haystacks.append((digest or "")[:2000])
    blob = " ".join(haystacks)
    if not blob:
        return 0.5
    recent = len(re.findall(rf"20{now_year - 1:02d}|{now_year}", blob))
    return max(0.0, min(1.0, 0.2 + 0.2 * min(recent, 5)))


def score_idea(topic: str, suggestion: str, digest: str,
               sources: Any, recent_topics: Sequence[str]) -> dict[str, float]:
    """Composite 0..1 quality score with the per-dimension breakdown."""
    a = actionability(suggestion)
    n = novelty(topic, recent_topics)
    s = signal_strength(digest, sources)
    f = freshness(sources, digest)
    total = 0.35 * a + 0.25 * n + 0.20 * s + 0.20 * f
    return {
        "total": round(total, 3),
        "actionability": round(a, 3),
        "novelty": round(n, 3),
        "signal": round(s, 3),
        "freshness": round(f, 3),
    }


_CODE_AUTHORSHIP = (
    "build", "write", "add", "implement", "create", "extend", "refactor",
    "automate", "a tool", "a script", "a command", "a function", "a module",
    "a cli", "parse", "export", "wire up", "wire", "patch", "scaffold",
)
_SOFTWARE_NOUN = re.compile(
    r"\b(nomorals|the repo|the codebase|the agent|the cli|tool|module|"
    r"function|file|command|test|api|server|pipeline|fetcher|scheduler|"
    r"worker|queue|cache|config|endpoint|handler|daemon|service|parser|"
    r"limiter|router|gateway|bridge|script|class|method|flag|cli)\b")


def is_code_actionable(suggestion: str) -> bool:
    """Can the coding bot plausibly turn this into a working code change?

    'Add a rate limiter to the fetcher' → yes. 'Try a new sleep schedule' →
    no, that's for the owner, not the compiler. We require BOTH a
    code-authorship signal and a software noun, so lifestyle advice that
    happens to use the word 'run' or 'test' never triggers auto-apply.
    """
    low = (suggestion or "").lower()
    if not any(re.search(rf"\b{re.escape(v)}\b", low) for v in _CODE_AUTHORSHIP):
        return False
    return bool(_SOFTWARE_NOUN.search(low))


class DomainResearcher:
    """One sub-agent: a topic area with its own bank and suggestion style."""

    def __init__(self, domain: str, name: str, topics: tuple[str, ...],
                 suggestion_style: str) -> None:
        self.domain = domain
        self.name = name
        self.topics = topics
        self.suggestion_style = suggestion_style

    def pick_topic(self, used: set[str], rng: random.Random) -> str:
        fresh = [t for t in self.topics if t not in used]
        pool = fresh or list(self.topics)
        return rng.choice(pool)

    def suggest_prompt(self, topic: str, digest: str) -> str:
        return (
            f"You are a {self.domain} researcher for a busy operator. "
            f"Topic: {topic}. Digest:\n{digest[:3000]}\n\n"
            f"Write ONE concrete, actionable suggestion ({self.suggestion_style}) "
            "in at most two sentences. Plain text, no preamble, no bullet lists."
        )


DOMAINS: dict[str, tuple[DomainResearcher, ...]] = {
    "lifestyle": (
        DomainResearcher("lifestyle", "fitness", (
            "zone 2 training and why it beats all-or-nothing cardio",
            "protein targets for strength training in 2026",
            "sleep hygiene: the interventions that actually move the needle",
            "progressive overload: how to structure a 3-day split",
            "walking volume and metabolic health: what the data says",
            "mobility work that takes 10 minutes and pays off",
        ), "one habit change you can start this week"),
        DomainResearcher("lifestyle", "food", (
            "batch cooking: the 30-minute template that actually holds",
            "umami: how to make cheap food taste expensive",
            "meal prepping on a small kitchen and a tight budget",
            "fermentation basics: what a beginner can safely make",
            "reading nutrition labels like an engineer, not a marketer",
            "air fryer vs oven: where each genuinely wins",
        ), "one recipe or swap to try this week"),
        DomainResearcher("lifestyle", "travel", (
            "shoulder season travel: when prices crater but weather holds",
            "the 24-hour layover: what's actually worth doing",
            "carry-on only: the packing system that survives 10 days",
            "how frequent flyer miles actually work in 2026",
            "border wait times and the data behind the quiet gates",
            "digital nomad visas: what's real and what's marketing",
        ), "one booking or route decision made easier"),
        DomainResearcher("lifestyle", "money", (
            "high-yield savings vs money markets in a rate-cut cycle",
            "index funds: the boring math that beats 95% of active picks",
            "emergency funds: how big is actually enough",
            "credit utilization: the number that quietly moves your score",
            "negotiating salaries: the levers that work in 2026",
            "the real cost of 'buy now pay later' over five years",
        ), "one money move with clear expected value"),
        DomainResearcher("lifestyle", "home", (
            "home maintenance: the 6 things that fail silently first",
            "insulation upgrades ranked by cost per saved degree",
            "smart home: the devices that earn their place",
            "water leaks: how to find the ones you can't see",
            "generators and surge protection for unreliable grids",
            "the ventilation mistakes that ruin new builds",
        ), "one fix or check to do before it becomes expensive"),
        DomainResearcher("lifestyle", "wellness", (
            "cold exposure: what's real, what's vibes",
            "breathwork protocols with actual evidence",
            "screen time and sleep: the boundary that works",
            "daily stand-up with yourself: the 5-minute version",
            "micro-breaks and the ultradian rhythm",
            "journaling formats that survive a busy month",
        ), "one small protocol worth trying for a week"),
    ),
    "tech": (
        DomainResearcher("tech", "web", (
            "HTTP/3 in production: what still breaks in the wild",
            "edge rendering vs SSR: where each one actually wins",
            "the state of web auth: passkeys, WebAuthn, and the gaps",
            "browser caching in 2026: why your CDN bill still surprises you",
            "webAssembly on the frontend: real wins vs demos",
            "how modern bundlers decide what to ship",
        ), "one architecture or tooling decision clarified"),
        DomainResearcher("tech", "networking", (
            "WPA3 and the attacks that still work anyway",
            "how BGP hijacks happen: the 2026 write-ups",
            "home lab routing: OPNsense, pfSense, or OpenWrt",
            "DNS privacy: DoH, DoT, and what they hide from whom",
            "10G at the desktop: what the bottleneck actually is",
            "how cellular data planes work under the hood",
        ), "one network decision made with real numbers"),
        DomainResearcher("tech", "data", (
            "vector databases: the indexes that work for RAG",
            "SQLite at scale: the patterns that hold to a million rows",
            "data lakes into data swamps: the failure modes",
            "feature stores: where the complexity actually lives",
            "streaming vs batch: choosing without religion",
            "the economics of storage tiers in 2026",
        ), "one data decision with the trade-offs named"),
        DomainResearcher("tech", "ai", (
            "mixture-of-experts: why inference got cheap",
            "small language models that beat big ones on narrow tasks",
            "RLHF vs DPO: what the loops optimize and where they lie",
            "prompt caching and KV reuse: the engineering that saves money",
            "local LLMs on a phone: what actually fits",
            "evals: how to know your model change was an improvement",
        ), "one model or pipeline decision backed by numbers"),
        DomainResearcher("tech", "automation", (
            "idempotent pipelines: why your retry logic is lying to you",
            "flaky tests: the triage that kills them for good",
            "self-healing infrastructure and where it backfires",
            "the design of dead-letter queues that don't rot",
            "CI on a budget: what a small team actually needs",
            "feature flags without config drift",
        ), "one automation fix that removes a recurring fire"),
        DomainResearcher("tech", "systems", (
            "how Linux namespaces compose into a container cage",
            "NUMA and the lies multi-socket servers tell",
            "JIT compilation: speed of compile vs speed of code",
            "the page cache and how it evicts",
            "memory barriers and why ARM code surprises x86 devs",
            "io_uring: what changed and what it costs",
        ), "one systems concept that makes the next incident predictable"),
    ),
    "cyber": (
        DomainResearcher("cyber", "threats", (
            "the latest ransomware post-mortems: what the public reports share",
            "threat-actor TTPs this quarter from public threat intel",
            "how initial access brokers actually operate (public reporting)",
            "supply chain attacks: the 2025-26 public incidents",
            "credential stuffing defence: the layered playbook",
            "phishing kits in 2026: what the public analyses show",
        ), "one defensive measure worth adopting this week"),
        DomainResearcher("cyber", "defence", (
            "eBPF in the security stack: what it finally made possible",
            "passkeys at the org level: the migration that works",
            "zero-trust for small teams: the realistic version",
            "SIEM without the 10k-seat contract",
            "incident response playbooks: the ones that survive a real night",
            "security awareness that isn't a compliance checkbox",
        ), "one control to add that costs little and pays a lot"),
        DomainResearcher("cyber", "research", (
            "bug bounty write-ups: the classes of bugs that still pay",
            "honeypot findings: what attackers tried this quarter",
            "malware analysis: the techniques in recent public dissections",
            "OSINT methods from public research (and their limits)",
            "privacy tooling: what's real vs marketing",
            "CTF write-ups: the tricks that transfer to defence",
        ), "one technique to test on your own systems"),
        DomainResearcher("cyber", "dark", (
            "what the dark web marketplaces are actually selling this quarter",
            "stolen-data trade patterns from public takedowns and reporting",
            "scam infrastructure: how the kits are built and sold publicly",
            "the economics of carding operations from public court records",
            "botnet anatomy from public takedown reports",
            "exploit brokers and the public side of that economy",
        ), "one red flag to add to your monitoring"),
    ),
}


class ResearchAgent:
    """Top-level agent: rotates sub-agents, journals everything, notifies."""

    def __init__(self, context: Any, notifier: Any = None) -> None:
        self.context = context
        self.settings = getattr(context, "settings", None)
        self.db = getattr(context, "db", None)
        self.notifier = notifier
        self.rng = random.Random()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ── domain helpers ───────────────────────────────────────────────────────
    def _domains(self) -> tuple[str, ...]:
        raw = getattr(self.settings, "research", None)
        wanted = [d.strip() for d in (getattr(raw, "domains", "") or "lifestyle,tech,cyber").split(",") if d.strip()]
        return tuple(d for d in wanted if d in DOMAINS) or ("lifestyle", "tech", "cyber")

    def _log(self):
        """The seam-backed research_log table (Mongo P3), or None on
        the SQLite default, where the native statements run unchanged."""
        from ..storage.rowstore import attached_rows
        return attached_rows(self.db, "research_log")

    def _used_topics(self, domain: str) -> set[str]:
        used: set[str] = set()
        if self.db is None:
            return used
        try:
            log = self._log()
            if log is not None:
                rows = log.find({"domain": domain})[:200]
            else:
                rows = self.db.query(
                    "SELECT topic FROM research_log WHERE domain = ? LIMIT 200", (domain,)
                )
            for row in rows:
                used.add(str(row.get("topic", "")))
        except Exception:  # noqa: BLE001
            pass
        return used

    def _model_suggestion(self, prompt: str) -> str:
        router = getattr(self.context, "router", None)
        if router is None:
            return ""
        from ..llm.base import Message

        try:
            response = brain_for(self.context).chat([Message(role="user", content=prompt)], task_kind="research")
            text = (getattr(response, "text", "") or "").strip()
            if getattr(response, "error", None):
                return ""
            return text
        except Exception:  # noqa: BLE001
            return ""

    # ── one cycle ────────────────────────────────────────────────────────────
    def run_cycle(self, domain: str | None = None) -> dict[str, Any]:
        started = time.monotonic()
        domains = self._domains()
        dom = domain or self.rng.choice(domains)
        researchers = DOMAINS[dom]
        researcher = self.rng.choice(researchers)
        topic = researcher.pick_topic(self._used_topics(dom), self.rng)
        try:
            pages = 3
            raw = getattr(self.settings, "research", None)
            pages = max(1, min(int(getattr(raw, "research_pages", 3)), 8))
            report = SearchEngine(self.context).run(topic, mode="quick", pages=pages)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "domain": dom, "topic": topic, "error": f"research failed: {exc}"}
        digest = str(report.get("summary") or "").strip()
        pages_read = report.get("pages_read") or []
        n_pages = len(pages_read) if isinstance(pages_read, (list, tuple)) \
            else int(pages_read or 0)
        if not digest or n_pages == 0:
            return {"ok": False, "domain": dom, "topic": topic,
                    "error": "research returned nothing readable"}
        suggestion = self._model_suggestion(researcher.suggest_prompt(topic, digest))
        if not suggestion:
            first = next((line.strip() for line in digest.splitlines() if line.strip()), digest[:200])
            suggestion = f"worth 10 minutes: {first[:180]}"

        sources = report.get("results", [])[:6]
        scores = score_idea(topic, suggestion, digest, sources,
                            self._recent_topics())
        # The value gate: the owner's channel is precious. An idea only gets
        # pushed when it scores well AND is actually new — repeats of what
        # was already delivered are the failure mode that makes people mute
        # the whole feature.
        valuable = (scores["total"] >= self._notify_threshold()
                    and scores["novelty"] >= 0.3)
        # wave 85: the reasoning agent critiques anything about to be
        # pushed — a concrete weakness demotes the idea to pending so the
        # owner's channel only gets ideas that survive a sharp review.
        if valuable:
            critique = self._reasoning_critique(topic, suggestion)
            if critique:
                scores = dict(scores)
                scores["total"] = round(max(0.0, scores["total"] - 0.2), 3)
                scores["reasoning_note"] = critique
                valuable = (scores["total"] >= self._notify_threshold()
                            and scores["novelty"] >= 0.3)
        if valuable and self._under_cap() and self.notifier is not None:
            status = "notified"
            delivered = 1
        elif valuable:
            status = "pending"  # valuable but over the daily cap — wait in line
            delivered = 0
        else:
            status = "skipped"  # logged, never pushed
            delivered = 0

        rid = new_id()
        journaled = True
        if self.db is not None:
            try:
                log = self._log()
                if log is not None:
                    log.put({
                        "id": rid, "domain": dom, "topic": topic,
                        "digest": digest[:4000], "suggestion": suggestion,
                        "sources": json.dumps(sources, ensure_ascii=False),
                        "delivered": delivered, "created_at": time.time(),
                        "score": scores["total"],
                        "score_detail": json.dumps(scores,
                                                   ensure_ascii=False),
                        "status": status})
                else:
                    with self.db.transaction():
                        self.db.execute(
                            "INSERT INTO research_log (id, domain, topic, digest, suggestion, sources, "
                            "delivered, created_at, score, score_detail, status) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (rid, dom, topic, digest[:4000], suggestion,
                             json.dumps(sources, ensure_ascii=False),
                             delivered, time.time(),
                             scores["total"], json.dumps(scores, ensure_ascii=False), status),
                        )
            except Exception as exc:  # noqa: BLE001
                assert isinstance(exc, Exception)
                journaled = False
        if status == "notified":
            self.notifier.publish(
                "research",
                f"research ({dom}/{researcher.name}) score {scores['total']:.2f}: {topic[:60]}",
                f"suggestion: {suggestion}\ndigest: {digest[:900]}",
                output_meta={"topic": topic, "domain": dom},
                alert_hints={"notice": True,
                             "subject": f"research {dom}/{topic[:60]}"},
            )
        if (status == "notified" and journaled and self._auto_apply_enabled()
                and dom == "tech" and scores["total"] >= self._auto_apply_threshold()
                and is_code_actionable(suggestion)):
            self._apply_in_background(
                rid, self._apply_task(topic, suggestion, digest),
                self._apply_filename(rid),
            )
        return {"ok": True, "domain": dom, "researcher": researcher.name, "topic": topic,
                "suggestion": suggestion, "score": scores["total"],
                "status": ("notified-unlogged"
                           if status == "notified" and not journaled
                           else status),
                "seconds": round(time.monotonic() - started, 1)}

    # ── wave 85: the reasoning layer in the research loop ──────────────────
    def _reasoning_critique(self, topic: str, suggestion: str) -> str:
        """One bounded adversarial pass over a would-be notification.

        Returns the concrete weakness when the idea is weak, ``""`` when
        it stands (or reasoning is off / budget exhausted) — a critique
        must never block a research cycle.
        """
        try:
            from .reasoning import ReasoningAgent, reasoning_permitted

            # pass #67: the caller already tiered by structure — this
            # pass only fires for an item that scored worth notifying —
            # so the owner's mode is the only gate.  The bare
            # reasoning_enabled() call made the critique dead code in
            # auto mode (complex_ok defaults False).
            if not reasoning_permitted(self.context):
                return ""
            agent = ReasoningAgent(self.context)
            verdict = agent.advise(
                "Critique this research suggestion that is about to be "
                "pushed to the owner's notification channel. Be sharp: "
                "vague, generic, not actionable, or already-known ideas "
                "fail. Topic: " + topic[:160] + ". Suggestion: " +
                suggestion[:300] + ". Reply with one short sentence — "
                "either 'ok' or the concrete weakness.",
                focus="critique", max_tokens=160,
            )
        except Exception:  # noqa: BLE001 — critique is a bonus, never a gate
            return ""
        verdict = (verdict or "").strip()
        if not verdict or verdict.lower().startswith("ok"):
            return ""
        return verdict[:200]

    # ── proposal pipeline (score → approve → auto-apply) ───────────────────
    def _notify_threshold(self) -> float:
        raw = getattr(self.settings, "research", None)
        return max(0.0, min(1.0, float(getattr(raw, "notify_threshold", 0.55) or 0.55)))

    def _auto_apply_enabled(self) -> bool:
        raw = getattr(self.settings, "research", None)
        return bool(getattr(raw, "auto_apply", True))

    def _auto_apply_threshold(self) -> float:
        raw = getattr(self.settings, "research", None)
        return max(0.0, min(1.0, float(getattr(raw, "auto_apply_threshold", 0.8) or 0.8)))

    def _recent_topics(self, *, limit: int = 24) -> list[str]:
        if self.db is None:
            return []
        try:
            log = self._log()
            if log is not None:
                rows = log.all()
                rows.sort(key=lambda r: r.get("created_at") or 0,
                          reverse=True)
                rows = rows[:limit]
            else:
                rows = self.db.query(
                    "SELECT topic FROM research_log ORDER BY created_at DESC LIMIT ?", (limit,))
            return [str(row.get("topic", "")) for row in rows]
        except Exception:  # noqa: BLE001
            return []

    def list_proposals(self, limit: int = 5, status: str = "") -> list[dict[str, Any]]:
        """Pending-first view of the proposal queue, best score on top."""
        if self.db is None:
            return []
        lim = max(1, min(int(limit), 50))
        log = self._log()
        if log is not None:
            cols = ("id", "domain", "topic", "suggestion", "score",
                    "status", "delivered", "created_at")
            rows = log.find({"status": status} if status else None)
            if status:
                rows.sort(key=lambda r: (-(r.get("score") or 0),
                                         -(r.get("created_at") or 0)))
            else:
                rank = {"pending": 0, "notified": 1}
                rows.sort(key=lambda r: (
                    rank.get(str(r.get("status")), 2),
                    -(r.get("score") or 0),
                    -(r.get("created_at") or 0)))
            return [{k: r.get(k) for k in cols} for r in rows[:lim]]
        if status:
            rows = self.db.query(
                "SELECT id, domain, topic, suggestion, score, status, delivered, created_at "
                "FROM research_log WHERE status = ? ORDER BY score DESC, created_at DESC LIMIT ?",
                (status, lim))
        else:
            rows = self.db.query(
                "SELECT id, domain, topic, suggestion, score, status, delivered, created_at "
                "FROM research_log ORDER BY "
                "CASE status WHEN 'pending' THEN 0 WHEN 'notified' THEN 1 ELSE 2 END, "
                "score DESC, created_at DESC LIMIT ?", (lim,))
        return [dict(r) for r in rows]

    def resolve_proposal(self, ref: str) -> dict[str, Any] | None:
        """Resolve an id or 'latest' to one proposal row.

        Compatibility wrapper — returns the row or None. Use
        :meth:`resolve_proposal_detailed` when the caller needs to tell
        "no match" apart from "ambiguous".
        """
        row, _err = self.resolve_proposal_detailed(ref)
        return row

    @staticmethod
    def _like_escape(text: str) -> str:
        """Escape SQL LIKE wildcards so a ref is matched literally."""
        return (text.replace("\\", "\\\\")
                     .replace("%", "\\%")
                     .replace("_", "\\_"))

    def resolve_proposal_detailed(
            self, ref: str) -> tuple[dict[str, Any] | None, str]:
        """Resolve an id, id prefix, or 'latest'/'last' to one proposal row.

        Returns ``(row, "")`` on success or ``(None, message)`` when the
        reference is missing, unknown, or ambiguous. Resolution order:
        exact id → 'latest'/'last' → unique id prefix. An id prefix
        matching 2+ rows never resolves — the message lists the candidates
        and the minimum id-prefix length that disambiguates them.
        """
        if self.db is None or not (ref or "").strip():
            return None, "no such proposal (ids: try /research ideas)"
        ref = ref.strip()
        cols = ("id, domain, topic, suggestion, digest, score, status, "
                "created_at")
        col_names = ("id", "domain", "topic", "suggestion", "digest",
                     "score", "status", "created_at")
        log = self._log()
        if log is not None:
            if ref in {"latest", "last"}:
                all_rows = log.all()
                if not all_rows:
                    return None, ("no such proposal "
                                  "(ids: try /research ideas)")
                latest = max(all_rows,
                             key=lambda r: r.get("created_at") or 0)
                return {k: latest.get(k) for k in col_names}, ""
            exact = log.get(ref)
            if exact is not None:
                return {k: exact.get(k) for k in col_names}, ""
            rows = [{k: r.get(k) for k in col_names}
                    for r in log.all()
                    if str(r.get("id") or "").lower().startswith(
                        ref.lower())]
            rows.sort(key=lambda r: str(r.get("id")))
        elif ref in {"latest", "last"}:
            row = self.db.query_one(
                f"SELECT {cols} FROM research_log "
                "ORDER BY created_at DESC LIMIT 1")
            if row is None:
                return None, "no such proposal (ids: try /research ideas)"
            return dict(row), ""
        # exact id wins — even when the full id is also a prefix of another
        if log is None:
            row = self.db.query_one(
                f"SELECT {cols} FROM research_log WHERE id = ?", (ref,))
            if row is not None:
                return dict(row), ""
            rows = self.db.query(
                f"SELECT {cols} FROM research_log WHERE id LIKE ? ESCAPE '\\' "
                "ORDER BY id",
                (self._like_escape(ref) + "%",)) or []
        if not rows:
            return None, "no such proposal (ids: try /research ideas)"
        by_id = {str(r["id"]): dict(r) for r in rows}
        res = resolve_id_prefix(ref, by_id)
        if res.outcome in ("exact", "unique"):
            # "exact" covers case-variant full ids: SQLite LIKE is ASCII
            # case-insensitive, so the row is in the LIKE result set
            return by_id[res.matches[0]], ""
        if res.outcome != "ambiguous" or not res.matches:
            # unreachable: the LIKE query already matched these rows
            return None, "no such proposal (ids: try /research ideas)"
        # ambiguous — never pick one; list candidates + disambiguation length
        ids = list(res.matches)
        lines = [f"{ref!r} is ambiguous — matches {len(ids)} proposals:"]
        for r in rows[:8]:
            lines.append(f"  {r['id']} [{r['status']}] "
                         f"{str(r['topic'])[:60]}")
        if len(rows) > 8:
            lines.append(f"  … +{len(rows) - 8} more")
        lines.append(f"use a longer id prefix (at least "
                     f"{min_unique_prefix_len(ids)} characters) — "
                     f"/research ideas shows the ids.")
        return None, "\n".join(lines)

    def _set_status(self, rid: str, status: str) -> bool:
        """Write a proposal status row; True when the row was updated.

        Callers that report the transition to the owner MUST check the
        return: reporting "approved"/"denied" on a failed write is a false
        confirmation — the row still carries the old status.
        """
        if self.db is None:
            return False
        try:
            log = self._log()
            if log is not None:
                # Native parity: an UPDATE over zero rows still returns
                # True (the statement ran); only an exception is False.
                log.update(rid, {"status": status})
                return True
            self.db.execute("UPDATE research_log SET status = ? WHERE id = ?", (status, rid))
            return True
        except Exception as exc:  # noqa: BLE001
            assert isinstance(exc, Exception)
            return False

    def approve(self, ref: str) -> str:
        """Approve a proposal; tech + code-actionable proposals start applying."""
        row, err = self.resolve_proposal_detailed(ref)
        if row is None:
            return err
        if row.get("status") in {"applied", "applying"}:
            return f"already {'applied' if row['status'] == 'applied' else 'applying'}: {row['topic'][:60]}"
        if not self._set_status(row["id"], "approved"):
            return "couldn't update proposal status — try again"
        if row.get("domain") == "tech" and is_code_actionable(row.get("suggestion", "")):
            self._apply_in_background(
                row["id"],
                self._apply_task(row.get("topic", ""), row.get("suggestion", ""),
                                 row.get("digest", "")),
                self._apply_filename(row["id"]),
            )
            return f"approved & applying in the background: {row['topic'][:70]}"
        return f"approved (not auto-applicable — keep it as a suggestion): {row['topic'][:70]}"

    def deny(self, ref: str) -> str:
        row, err = self.resolve_proposal_detailed(ref)
        if row is None:
            return err
        if not self._set_status(row["id"], "denied"):
            return "couldn't update proposal status — try again"
        return f"denied: {row['topic'][:70]}"

    def _apply_filename(self, rid: str) -> str:
        return f"research/auto_{rid[:8]}.py"

    def _apply_task(self, topic: str, suggestion: str, digest: str) -> str:
        return (
            "Implement this improvement to the NoMorals repo. It was suggested by the "
            f"research engine (topic: {topic}).\n\n"
            f"Suggestion: {suggestion}\n\n"
            f"Research context:\n{digest[:1500]}\n\n"
            "Rules: keep it small and self-contained — one Python file. Make it a real, "
            'importable, runnable module (no placeholders). Under an `if __name__ == '
            '"__main__":` guard add a self-check that exits non-zero if the module is broken. '
            "No network access, no third-party packages beyond the stdlib and the nomorals "
            "package itself."
        )

    def _apply_in_background(self, rid: str, task: str, filename: str) -> None:
        def _work() -> None:
            from .coding import CodingAgent

            self._set_status(rid, "applying")
            try:
                result = CodingAgent(self.context).run(
                    task, filename=filename, max_iterations=3, timeout=60.0)
                status = "applied" if result.ok else "apply_failed"
                detail = (result.output if result.ok else result.error)[:2000]
            except Exception as exc:  # noqa: BLE001 - journal, never crash the loop
                status, detail = "apply_failed", str(exc)[:2000]
            if self.db is not None:
                try:
                    self.db.execute(
                        "UPDATE research_log SET status = ?, applied_at = ?, apply_result = ? "
                        "WHERE id = ?", (status, time.time(), detail, rid))
                except Exception:  # noqa: BLE001
                    pass

        threading.Thread(target=_work, name=f"research-apply-{rid[:8]}", daemon=True).start()

    def _under_cap(self) -> bool:
        cap = 3
        raw = getattr(self.settings, "research", None)
        cap = int(getattr(raw, "daily_suggestion_cap", 3))
        if self.db is None:
            return cap > 0
        try:
            today = time.time() - 86400
            row = self.db.query_one(
                "SELECT COUNT(*) AS n FROM research_log WHERE delivered = 1 AND created_at > ?",
                (today,),
            )
            return int(row.get("n", 0)) < cap
        except Exception:  # noqa: BLE001
            return True

    # ── background loop ──────────────────────────────────────────────────────
    def start_loop(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return False
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.is_set():
                try:
                    raw = getattr(self.settings, "research", None)
                    if getattr(raw, "enabled", False) and feature_enabled(self.context, "research"):
                        self.run_cycle()
                except Exception:  # noqa: BLE001 - the loop must never die
                    pass
                hours = 12.0
                raw = getattr(self.settings, "research", None)
                hours = max(0.05, float(getattr(raw, "interval_hours", 12.0)))
                self._stop.wait(hours * 3600.0)

        self._thread = threading.Thread(target=_loop, name="research-loop", daemon=True)
        self._thread.start()
        return True

    def stop_loop(self) -> None:
        self._stop.set()

    def loop_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
