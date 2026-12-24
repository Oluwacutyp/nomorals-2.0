"""Prompt 04 — morning briefing: the overnight digest.

One concise briefing every morning: what happened overnight, what needs
attention today, what's worth knowing.  Composed from pluggable sections,
personalized by explicit topics (no implicit profiling in v1), delivered
through the Notifier.

Composition (survey-first, per the standing rule):
- ``NewsAgent`` (agents/news.py) — RSS digest, consumed not replaced.
- ``Notifier`` (agents/notifier.py) — durable multi-channel delivery.
- Prompt 03 watchers — held ``info`` alerts via ``WatcherStore.held_alerts()``
  / ``mark_digested()``; repo activity via held repo-kind alerts.
- ``Scheduler`` (agents/scheduler.py) — one durable ``briefing`` job,
  ``daily HH:MM`` in the owner's timezone.
- Prompt 05 rooms — dirty/stale room flags in their own section.
- Markets — ``MarketDataProvider`` protocol; the shipped provider reuses
  the CoinGecko keyless pattern from the watchers ``price`` kind.

The briefing is READ-ONLY over the owner's data: it summarizes, it never
acts.  ``nomorals/agents/brief.py`` is the *mission* briefing agent and is
unrelated — this module is deliberately named ``morning_briefing.py``.
"""

from __future__ import annotations

import abc
import contextlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

from ..core.ids import new_id
from ..core.limits import register_cap, take
from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from ..social.chat.present import SIGNPOSTS
from .morning_briefing_failures import record_failure

_log = get_logger(__name__)

#: summary sizing budget (~600 words / 40 lines): converted to the
#: per-section line budgets by adaptive_section_budget.  NOT a cap on
#: what a briefing may carry — the complete story list rides the
#: pulse's own uncapped story segments (F6); this sizes the summary
#: sections only.  Registered cap (slice 23); 0 = unlimited (every
#: section gets its 15-line ceiling).
MAX_WORDS = register_cap(
    "NM_AGENTS_BRIEFING_MAX_WORDS", 600, area="agents",
    what="word budget sizing briefing summary sections (0 = unlimited)",
)
#: anti-monopoly: max items from a single source per section.
#: Registered cap (slice 23); 0 = unlimited (all items per source).
MAX_PER_SOURCE = register_cap(
    "NM_AGENTS_BRIEFING_MAX_PER_SOURCE", 3, area="agents",
    what="most items from one source per briefing section (0 = unlimited)",
)
#: scheduler job name (idempotent by name)
BRIEFING_JOB_NAME = "briefing"
#: avg words assumed per rendered line when sizing adaptive section budgets
_AVG_WORDS_PER_LINE = 18


def adaptive_section_budget(ctx: Any, priorities: list[int]) -> list[int]:
    """Per-section item budgets that adapt to the briefing, replacing the
    old hardcoded ``[:8]``-style clips.

    The owner's total word cap (``MAX_WORDS``) is converted to a line
    budget and split across sections by engagement-adjusted priority —
    alerts get the most room, self-check the least.  The owner can
    override everything with the ``max_items_per_section`` briefing pref.
    Floor/ceiling are anti-runaway safety bounds, not quality knobs.
    """
    n = len(priorities)
    if n == 0:
        return []
    pref = _prefs(ctx).get("max_items_per_section")
    if pref:
        try:
            flat = max(2, min(40, int(pref)))
            return [flat] * n
        except (TypeError, ValueError) as exc:
            _log.debug("invalid max_items_per_section pref %r (%s); using defaults",
                       pref, exc)
    slots = (MAX_WORDS // _AVG_WORDS_PER_LINE if MAX_WORDS
             else 15 * n)
    weights = [1.0 / max(1.0, p / 10.0) for p in priorities]
    total = sum(weights) or 1.0
    return [max(3, min(15, int(round(w / total * slots))))
            for w in weights]


# ── data ─────────────────────────────────────────────────────────────────

@dataclass
class BriefingSection:
    """One rendered section of the briefing."""
    name: str
    title: str
    priority: int
    source: str = ""
    items: list[dict[str, Any]] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)

    def render_text(self) -> str:
        from .render import banner, bullets, truncate

        head = banner(self.title)
        # items are pre-clipped to the adaptive section budget by the
        # composer; no fixed [:N] slice here
        body = self.lines or [truncate(str(i.get("title", "")), 160)
                              for i in self.items]
        return head + "\n" + bullets(body) if body else head

    def render_items(self) -> list[dict[str, Any]]:
        return self.items

    def word_count(self) -> int:
        return len(self.render_text().split())


@dataclass
class Briefing:
    id: str
    date: str
    sections: list[BriefingSection]
    generated_at: float
    generation_ms: float
    late: bool = False
    truncated_note: str = ""

    def word_count(self) -> int:
        n = sum(s.word_count() for s in self.sections)
        return n + (len(self.truncated_note.split()) if self.truncated_note
                    else 0)

    def render_text(self) -> str:
        from .render import banner, truncate

        parts = [banner(
            f"Morning briefing — {self.date}"
            + (" (late — Devon was down at briefing time)" if self.late
               else ""), "☀️")]
        for s in self.sections:
            parts.append("")
            parts.append(s.render_text())
        if self.truncated_note:
            parts.append("")
            parts.append(f"_…{truncate(self.truncated_note, 200)}_")
        return "\n".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "date": self.date, "late": self.late,
            "generated_at": self.generated_at,
            "generation_ms": self.generation_ms,
            "word_count": self.word_count(),
            "truncated_note": self.truncated_note,
            "sections": [
                {"name": s.name, "title": s.title, "priority": s.priority,
                 "source": s.source, "items": s.items, "lines": s.lines}
                for s in self.sections],
        }


# ── settings helpers ─────────────────────────────────────────────────────

def _briefing_settings(context: Any) -> Any:
    return getattr(getattr(context, "settings", None), "briefing", None)


def briefing_time(context: Any) -> str:
    """Daily briefing time HH:MM from settings (default 07:00)."""
    return str(_prefs(context).get("time") or "07:00")


def briefing_topics(context: Any) -> list[str]:
    topics = _prefs(context).get("topics", [])
    return [str(t) for t in (topics or []) if str(t).strip()]


def _prefs(context: Any) -> dict[str, Any]:
    """Unified briefing prefs: settings.briefing namespace first, then a
    JSON sidecar next to the workspace dir.  Counts only, no content."""
    out: dict[str, Any] = {"topics": [], "symbols": [],
                           "pinned_sections": [], "time": "07:00",
                           "max_items_per_section": None}
    bs = _briefing_settings(context)
    if bs is not None and hasattr(bs, "__dict__"):
        for k in out:
            v = getattr(bs, k, None)
            if v:
                if k == "max_items_per_section":
                    out[k] = v  # scalar owner override, not a list
                else:
                    out[k] = v if k == "time" else list(v)
        return out
    try:
        from pathlib import Path
        sidecar = (Path(context.settings.workspace_dir)
                   / "briefing_prefs.json")
        if sidecar.is_file():
            import json as _json
            out.update(_json.loads(sidecar.read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing._prefs.sidecar", exc)
    return out


def _save_prefs(context: Any, prefs: dict[str, Any]) -> None:
    bs = _briefing_settings(context)
    if bs is not None and hasattr(bs, "__dict__"):
        for k, v in prefs.items():
            setattr(bs, k, v)
        return
    try:
        import json as _json
        from pathlib import Path
        sidecar = (Path(context.settings.workspace_dir)
                   / "briefing_prefs.json")
        sidecar.write_text(_json.dumps(prefs, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing._save_prefs.write", exc)


def _owner_tz(context: Any) -> str:
    settings = getattr(context, "settings", None)
    for attr in ("timezone", "tz", "owner_timezone"):
        tz = getattr(settings, attr, None) if settings else None
        if tz:
            return str(tz)
    partner = getattr(settings, "partner", None) if settings else None
    for attr in ("timezone", "tz"):
        tz = getattr(partner, attr, None) if partner else None
        if tz:
            return str(tz)
    import os
    return os.environ.get("TZ", "UTC")

# ── market data provider ─────────────────────────────────────────────────
# The ``MarketDataProvider`` protocol lives in
# ``nomorals/integrations/sentinel_bridge.py`` — it was defined there
# explicitly for the briefing to depend on (Prompt 07 / FinancialExpert
# plugs a richer Sentinel-backed provider in later).  Reused here per the
# standing survey-first rule; NOT redefined.

try:
    from ..integrations.sentinel_bridge import MarketDataProvider as _MarketDataProvider
except Exception:  # noqa: BLE001 — integrations optional in some builds
    _MarketDataProvider = None  # type: ignore[assignment]

#: the protocol the briefing's markets section programs against
MarketDataProvider = _MarketDataProvider


class CoinGeckoMarketProvider:
    """Keyless CoinGecko ``simple/price`` quotes — the same pattern the
    watchers ``price`` kind uses in-repo.  Read-only, no key needed.

    Implements the shared ``MarketDataProvider`` protocol (structural:
    ``quote(symbol, market="crypto")`` + ``overnight_movers``)."""

    _SYMBOL_MAP = {
        "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana",
        "BNB": "binancecoin", "XRP": "ripple", "ADA": "cardano",
        "DOGE": "dogecoin", "TON": "the-open-network", "TRX": "tron",
        "USDT": "tether", "USDC": "usd-coin",
    }

    def __init__(self, context: Any) -> None:
        self.context = context

    def _client(self) -> Any:
        from ..core.http import HttpClient
        settings = getattr(self.context, "settings", None)
        tools = getattr(settings, "tools", None)
        return HttpClient(
            timeout=getattr(tools, "http_timeout", 15.0),
            user_agent=getattr(tools, "user_agent", "NoMoralsCore/0.1"),
            proxy_url=getattr(tools, "proxy_url", ""),
        )

    def quote(self, symbol: str,
              market: str = "crypto") -> dict[str, Any] | None:
        sym = (symbol or "").strip().upper()
        cg_id = self._SYMBOL_MAP.get(sym)
        if not cg_id:
            return None
        try:
            resp = self._client().get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={"ids": cg_id, "vs_currencies": "usd",
                        "include_24hr_change": "true"},
            )
            data = resp.json().get(cg_id, {})
            price = data.get("usd")
            if price is None:
                return None
            return {"symbol": sym, "price": float(price),
                    "change_pct_24h": data.get("usd_24h_change")}
        except Exception as exc:  # noqa: BLE001 — one bad quote ≠ no briefing
            _log.debug("market quote failed for %s: %s", sym, exc)
            return None

    def overnight_movers(self, symbols: list[str],
                         market: str = "crypto") -> list[dict[str, Any]]:
        """Quotes sorted by absolute overnight change, descending."""
        quotes = []
        for sym in symbols:
            try:
                q = self.quote(sym, market=market)
            except Exception as exc:  # noqa: BLE001
                record_failure("morning_briefing.CoinGeckoMarketProvider.overnight_movers.quote", exc)
                q = None
            if q:
                quotes.append(q)
        def _abs_chg(q: dict[str, Any]) -> float:
            chg = q.get("change_pct_24h")
            return abs(chg) if isinstance(chg, (int, float)) else 0.0
        quotes.sort(key=_abs_chg, reverse=True)
        return quotes


# ── section providers ────────────────────────────────────────────────────

class _Provider(abc.ABC):
    """Base: ``collect(ctx, since) -> BriefingSection | None``.

    Abstract — subclass and implement :meth:`collect`.  Instantiating
    the base directly fails fast instead of blowing up at briefing time.
    """
    name = "base"
    title = "Base"
    priority = 999

    @abc.abstractmethod
    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        """Build this provider's briefing section, or None to omit it."""


def _watcher_store(ctx: Any) -> Any | None:
    try:
        from .watchers import WatcherStore
        return WatcherStore(getattr(ctx, "db", None))
    except Exception:  # noqa: BLE001 — watchers optional
        return None


class OvernightAlertsProvider(_Provider):
    """Held ``info`` watcher digest items since the last briefing."""
    name = "alerts"
    title = "Overnight alerts"
    priority = 10

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        store = _watcher_store(ctx)
        if store is None:
            return None
        try:
            held = store.held_alerts()
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.OvernightAlertsProvider.collect.held_alerts", exc)
            return None
        # repo-kind alerts belong to the repos section — don't double-claim
        try:
            repo_ids = {w.id for w in store.list()
                        if (w.kind or "") == "repo"}
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.OvernightAlertsProvider.collect.repo_ids", exc)
            repo_ids = set()
        fresh = [a for a in held
                 if float(a.get("created_at") or 0) >= since
                 and (a.get("severity") or "info") == "info"
                 and a.get("watcher_id") not in repo_ids]
        if not fresh:
            return None
        # anti-monopoly: max 3 per watcher
        by_w: dict[str, list] = {}
        for a in fresh:
            by_w.setdefault(a.get("watcher_id", "?"), []).append(a)
        items = []
        for wid, alerts in by_w.items():
            for a in take(alerts, MAX_PER_SOURCE):
                items.append({
                    "id": a.get("id"), "title": a.get("title", ""),
                    "body": (a.get("body", "") or "")[:300],
                    "watcher_id": wid,
                    "created_at": a.get("created_at"),
                })
        if not items:
            return None
        # mark consumed — the briefing owns these now
        try:
            store.mark_digested([i["id"] for i in items if i.get("id")])
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.OvernightAlertsProvider.collect.mark_digested", exc)
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="watchers",
            items=items,
            lines=[f"• {i['title']}" for i in items])  # budget applied by composer


class CalendarProvider(_Provider):
    """Today's agenda.  Best-effort: renders nothing when no calendar
    is configured — never an error, never 'not connected' noise."""
    name = "calendar"
    title = "Today"
    priority = 20

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        events = self._today(ctx)
        if not events:
            return None
        items = [{"id": f"cal-{n}", "title": e.get("title", ""),
                  "body": e.get("when", "")} for n, e in enumerate(events)]  # budget applied by composer
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="calendar", items=items,
            lines=[f"• {e.get('when', '')} — {e.get('title', '')}"
                   for e in events])  # budget applied by composer

    def _today(self, ctx: Any) -> list[dict[str, Any]]:
        # try known calendar surfaces; all optional
        tools = getattr(ctx, "tools", None)
        if tools is not None:
            for tool_name, action in (("calendar", "agenda"),
                                      ("google_calendar", "today")):
                try:
                    out = tools.call(tool_name, action=action)
                    if getattr(out, "ok", False):
                        val = out.value
                        if isinstance(val, dict):
                            evs = val.get("events") or val.get("items")
                            if evs:
                                return list(evs)[:10]
                        if isinstance(val, list) and val:
                            return list(val)[:10]
                except Exception:  # noqa: BLE001 — optional surface
                    continue
        cal = getattr(ctx, "calendar", None)
        if cal is not None:
            try:
                evs = cal.list_events() if hasattr(cal, "list_events") else []
                return list(evs or [])[:10]
            except Exception as exc:  # noqa: BLE001
                record_failure("morning_briefing.CalendarProvider._today.list_events", exc)
        return []


def _people_dir(ctx: Any) -> Any:
    """People pages dir: settings override, else ~/.devon/people."""
    settings = getattr(ctx, "settings", None)
    override = getattr(settings, "people_dir", None) if settings else None
    if override:
        return override
    try:
        override = _prefs(ctx).get("people_dir")
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing._people_dir.prefs", exc)
        override = None
    if override:
        return override
    from pathlib import Path as _Path
    return _Path.home() / ".devon" / "people"


class PeopleProvider(_Provider):
    """Relationship cadence: who you're neglecting, upcoming birthdays.
    Quiet (None) when there's nothing to say. Neglect nudges run through
    DeliveryScorer so she doesn't nag; capped at 2 per briefing."""
    name = "people"
    title = "People"
    priority = 25
    _MAX_NUDGES = 2
    _MIN_SCORE = 0.35

    def __init__(self) -> None:
        # Persistent scorer: repeat_cooldown is the anti-nag memory across
        # briefings — a fresh scorer per collect() would never trigger it.
        try:
            from ..memory.delivery import DeliveryScorer
            self._scorer: Any = DeliveryScorer()
        except Exception:  # noqa: BLE001 — scorer optional, nudges still work
            self._scorer = None

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            from .proactive import RelationshipCadence
        except Exception:  # noqa: BLE001 — optional surface
            return None
        try:
            cadence = RelationshipCadence(people_dir=_people_dir(ctx))
            now = time.time()
            nudges = cadence.neglected(now, limit=6)
            bdays = cadence.upcoming_birthdays(now, within_days=14)
        except Exception as exc:  # noqa: BLE001 — never sink the briefing
            _log.debug("people provider skipped: %s", exc)
            return None

        lines: list[str] = []
        if nudges:
            scored = self._score_nudges(nudges)
            for nudge in scored[: self._MAX_NUDGES]:
                lines.append(f"• {nudge.text()}")
            # anti-nag: what we surfaced now scores low next briefing
            if self._scorer is not None:
                self._scorer.mark_surfaced_many(
                    [f"people-neglect-{n.name}" for n in scored[: self._MAX_NUDGES]])
        for b in bdays[: self._MAX_NUDGES]:
            lines.append(f"• 🎂 {b.text()}")
        if not lines:
            return None
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="relationship-cadence", lines=lines)

    def _score_nudges(self, nudges: list[Any]) -> list[Any]:
        """DeliveryScorer pass over neglect nudges; drops low scores."""
        if self._scorer is None:
            return list(nudges)

        class _Candidate:
            def __init__(self, n: Any) -> None:
                self.id = f"people-neglect-{n.name}"
                self.content = n.text()
                # close relationships earn delivery leeway
                self.importance = {"close": 0.9, "normal": 0.6,
                                   "distant": 0.4}.get(n.closeness, 0.5)

        scored = self._scorer.score([_Candidate(n) for n in nudges])
        ok_ids = {s.memory_id for s in scored if s.score >= self._MIN_SCORE}
        kept = [n for n in nudges if f"people-neglect-{n.name}" in ok_ids]
        # preserve scorer ranking
        rank = {s.memory_id: i for i, s in enumerate(scored)}
        kept.sort(key=lambda n: rank.get(f"people-neglect-{n.name}", 999))
        return kept


class MarketsProvider(_Provider):
    """Market snapshot for the owner's followed symbols (settings list;
    empty list = section hidden)."""
    name = "markets"
    title = "Markets"
    priority = 30

    def __init__(self, provider: Any | None = None) -> None:
        self._provider = provider

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        symbols = [s for s in (str(x).strip().upper()
                               for x in (_prefs(ctx).get("symbols", []) or []))
                   if s]
        if not symbols:
            return None
        prov = self._provider or CoinGeckoMarketProvider(ctx)
        items = []
        for sym in symbols[:10]:
            try:
                q = prov.quote(sym)
            except Exception as exc:  # noqa: BLE001
                record_failure("morning_briefing.MarketsProvider.collect.quote", exc)
                q = None
            if q:
                items.append({"id": f"mkt-{sym}", "title": sym,
                              "body": json.dumps(q, default=str), **q})
        if not items:
            return None
        lines = []
        for q in items:
            chg = q.get("change_pct_24h")
            chg_s = f" ({chg:+.1f}% 24h)" if isinstance(chg, (int, float)) else ""
            lines.append(f"• {q['symbol']}: ${q['price']:,.2f}{chg_s}")
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="markets", items=items, lines=lines)


class RepoProvider(_Provider):
    """Overnight repo activity from held repo-kind watcher alerts."""
    name = "repos"
    title = "Repos"
    priority = 40

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        store = _watcher_store(ctx)
        if store is None:
            return None
        try:
            held = store.held_alerts()
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.RepoProvider.collect.held_alerts", exc)
            return None
        # repo-kind alerts: match watcher kind via the store's listing
        try:
            watchers = store.list()
            repo_ids = {w.id for w in watchers
                        if (w.kind or "") == "repo"}
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.RepoProvider.collect.repo_ids", exc)
            repo_ids = set()
        fresh = [a for a in held
                 if float(a.get("created_at") or 0) >= since
                 and a.get("watcher_id") in repo_ids]
        if not fresh:
            return None
        by_w: dict[str, list] = {}
        for a in fresh:
            by_w.setdefault(a.get("watcher_id", "?"), []).append(a)
        items = []
        for wid, alerts in by_w.items():
            for a in take(alerts, MAX_PER_SOURCE):
                items.append({
                    "id": a.get("id"), "title": a.get("title", ""),
                    "body": (a.get("body", "") or "")[:300],
                    "watcher_id": wid})
        try:
            store.mark_digested([i["id"] for i in items if i.get("id")])
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.RepoProvider.collect.mark_digested", exc)
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="watchers:repo",
            items=items,
            lines=[f"• {i['title']}" for i in items])  # budget applied by composer

class NewsProvider(_Provider):
    """Top news FILTERED by the owner's explicit topics (settings list).

    Highlights are picked from the news delivery ledger's UNDELIVERED
    set (F6) — never from a recency window — so a briefing never
    re-shows a story another surface already delivered.  This section
    is the summary; the COMPLETE undelivered list is delivered by the
    pulse's own story segments, so the per-source pick and the
    section budget below size the highlights only — they no longer
    decide which stories the owner ever sees."""
    name = "news"
    title = "Worth knowing"
    priority = 50

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        topics = briefing_topics(ctx)
        try:
            from .news import NewsAgent, publisher_of
            agent = NewsAgent(ctx)
            items = agent.undelivered()
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.NewsProvider.collect.agent", exc)
            return None
        # Owner-language delivery (translation organ): localize BEFORE
        # the topic filter — the owner's topics are in his language, so
        # a French story on his beat only matches once it reads in his
        # language.  Localized copies keep the original headline for
        # the small secondary line below.
        if items:
            try:
                from ..llm.translate import localize_news_rows

                items = localize_news_rows(ctx, items)
            except Exception as exc:  # noqa: BLE001
                record_failure(
                    "morning_briefing.NewsProvider.collect.localize", exc)
        if topics:
            lowered = [t.lower() for t in topics]
            items = [i for i in items
                     if any(t in f"{i.get('title', '')} "
                                    f"{i.get('summary', '')}".lower()
                            for t in lowered)]
        # anti-monopoly: max 3 per source — keyed on the PUBLISHER
        # (pass #83): the same outlet arriving via two carrying feeds
        # counts once, and distinct publishers sharing one aggregator
        # feed no longer share a single slot.  Legacy rows without
        # attribution key on their feed name, exactly as before.
        by_src: dict[str, list] = {}
        for i in items:
            by_src.setdefault(publisher_of(i) or "?", []).append(i)
        picked = []
        for src, src_items in by_src.items():
            for i in take(src_items, MAX_PER_SOURCE):
                picked.append({
                    "id": f"news-{i.get('id', '')}",
                    "title": i.get("title", ""),
                    "body": (i.get("summary", "") or "")[:300],
                    "url": i.get("url", ""),
                    "source": src,
                    "title_original": i.get("title_original", "")})
        if not picked:
            return None
        lines: list[str] = []
        for i in picked:
            lines.append(f"• {i['title']} ({i['source']})")
            original = str(i.get("title_original") or "").strip()
            if original and original != i["title"]:
                lines.append(f"  ◦ original: {original}")
        # no fixed clip: the composer sizes this section adaptively
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="news",
            items=picked,
            lines=lines)


class RoomsProvider(_Provider):
    """Project-room flags: dirty rooms (crashed sessions needing review)
    and stale rooms (idle > N days).  Prompt 05 integration."""
    name = "rooms"
    title = "Project rooms"
    priority = 60

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            from pathlib import Path

            from ..workspace.rooms import RoomManager
            root = Path(ctx.settings.workspace_dir)
            mgr = RoomManager(root, db=ctx.db)
            rooms = mgr.list()
            if rooms is None:
                # omission consumer: a store failure omits the rooms
                # section entirely — the briefing makes no claim
                # about rooms either way, so None == [] here.
                return None
            stale_list = mgr.stale_rooms()
            if stale_list is None:
                return None
            stale_slugs = {r.slug for r in stale_list}
        except Exception:  # noqa: BLE001 — rooms optional
            return None
        dirty = [r for r in rooms if r.dirty and r.status == "active"]
        stale = [r for r in rooms
                 if r.slug in stale_slugs and r.status == "active"]
        if not dirty and not stale:
            return None
        items, lines = [], []
        for r in dirty:  # budget applied by composer
            items.append({"id": f"room-{r.slug}", "title": r.title,
                          "body": f"dirty — crashed session, needs review "
                                  f"(blockers: {', '.join(r.blockers[:2])})",
                          "slug": r.slug})
            lines.append(f"• ⚠️ {r.title}: crashed session needs review")
        for r in stale:  # budget applied by composer
            items.append({"id": f"room-{r.slug}", "title": r.title,
                          "body": "idle > 30 days — archive?",
                          "slug": r.slug})
            lines.append(f"• 💤 {r.title}: idle — archive?")
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="rooms", items=items, lines=lines)


class DevonSelfProvider(_Provider):
    """Devon's own overnight status, one line each max: improvement-loop
    edits, watcher stats, scheduler health, failed jobs."""
    name = "devon"
    title = "Devon self-check"
    priority = 100

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        lines, items = [], []
        db = getattr(ctx, "db", None)

        # improvement loop (Prompt 01)
        try:
            row = db.query_one(
                "SELECT COUNT(*) AS n FROM skill_edits "
                "WHERE created_at >= ? AND status='applied'", (since,)) \
                if db else None
            n = (row["n"] if row else 0) or 0
            if n:
                lines.append(f"• 🔧 {n} skill self-improvement edit(s) applied")
        except Exception as exc:  # noqa: BLE001 — table may not exist
            # AA-72: the section is still omitted, but the failure is
            # recorded like its sibling probes below — a locked or
            # corrupt DB must not read as "no edits, nothing wrong".
            record_failure("morning_briefing.DevonSelfProvider.collect.skill_edits", exc)

        # watcher stats (Prompt 03) — only when there's something to say
        try:
            store = _watcher_store(ctx)
            if store is not None:
                held = len(store.held_alerts())
                watchers = store.list_watchers()
                active = sum(1 for w in watchers
                             if w.get("status") == "active")
                if active or held:
                    lines.append(
                        f"• 👁 {active} watcher(s) active, "
                        f"{held} held for digest")
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.DevonSelfProvider.collect.watcher_stats", exc)

        # scheduler health: failed jobs since last briefing (only)
        try:
            from .scheduler import Scheduler
            sched = Scheduler(ctx)
            jobs = sched.list_jobs()
            failed = [j for j in jobs
                      if str(j.get("last_status") or "") == "failed"
                      and float(j.get("last_run_at") or 0) >= since]
            for j in failed[:3]:
                lines.append(f"• 🚨 job failed: {j.get('name', '?')}")
                items.append({"id": f"job-{j.get('id')}",
                              "title": j.get("name", ""),
                              "body": str(j.get("last_error") or "")[:200]})
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.DevonSelfProvider.collect.scheduler", exc)

        if not lines:
            return None
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="devon", items=items, lines=lines)


class ResearchProvider(_Provider):
    """Upgrade-queue research: proposed upgrades awaiting the owner's
    review, plus what was approved/denied in the last 24h.  Never raises —
    a research hiccup must not sink the morning briefing."""
    name = "research"
    title = "Research upgrades"
    priority = 70

    _DECIDED_STATUSES = ("approved", "denied")

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — research is optional
            _log.debug("research briefing provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            from .upgrade_queue import UpgradeQueue
        except Exception:  # noqa: BLE001 — queue module may not exist yet
            _log.debug("research provider: no upgrade_queue module")
            return None
        queue = self._open_queue(UpgradeQueue, ctx)
        if queue is None:
            return None
        try:
            proposed = list(queue.list(status="proposed", limit=5) or [])
        except Exception:  # noqa: BLE001 — table may not exist yet
            _log.debug("research provider: upgrade queue list failed")
            return None
        decided = self._recently_decided(queue)
        if not proposed and not decided:
            return None
        items, lines = [], []
        if proposed:
            lines.append(f"• {len(proposed)} upgrade proposal(s) await your "
                         f"review")
            for p in proposed:
                title = str(p.get("title") or p.get("id") or "(untitled)")
                reason = str(p.get("rationale") or p.get("summary")
                             or p.get("reason") or "")
                items.append({"id": f"uq-{p.get('id', '')}",
                              "title": title, "body": reason[:300]})
                line = f"  - {title}"
                if reason:
                    line += f" — {reason[:90]}"
                lines.append(line)
        for status in self._DECIDED_STATUSES:
            hits = decided.get(status, [])
            if hits:
                verb = "implementing" if status == "approved" else "rejected"
                lines.append(f"• {status}: {len(hits)} ({verb})")
                for p in hits:  # budget applied by composer
                    title = str(p.get("title") or p.get("id") or "")
                    lines.append(f"  - {title[:90]}")
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="upgrade_queue", items=items, lines=lines)

    @staticmethod
    def _open_queue(UpgradeQueue: Any, ctx: Any) -> Any | None:
        """Construct the queue without knowing its signature: prefer a
        context-taking constructor, fall back to no-arg."""
        try:
            return UpgradeQueue(ctx)
        except TypeError:
            _log.debug("research provider: ctx-taking ctor rejected, "
                       "trying no-arg")
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.ResearchProvider._open_queue.ctx_ctor", exc)
            _log.debug("research provider: queue construction failed")
            return None
        try:
            return UpgradeQueue()
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.ResearchProvider._open_queue.noarg_ctor", exc)
            _log.debug("research provider: no-arg queue construction failed")
            return None

    def _recently_decided(self, queue: Any) -> dict[str, list[dict]]:
        """proposals decided in the last 24h, per status (best-effort)."""
        cutoff = time.time() - 86400
        out: dict[str, list[dict]] = {}
        for status in self._DECIDED_STATUSES:
            try:
                rows = list(queue.list(status=status, limit=50) or [])
            except Exception as exc:  # noqa: BLE001
                record_failure("morning_briefing.ResearchProvider._recently_decided.list", exc)
                continue
            fresh = []
            for r in rows:
                ts = (r.get("decided_at") or r.get("updated_at")
                      or r.get("approved_at") or r.get("denied_at") or 0)
                try:
                    ts = float(ts or 0)
                except (TypeError, ValueError):
                    ts = 0.0
                if ts >= cutoff:
                    fresh.append(r)
            if fresh:
                out[status] = fresh
        return out


class StatusRadarProvider(_Provider):
    """Status/story radar (census §6 #3): pattern briefs from the
    personal vault — who posts a lot, who went quiet, running
    themes.  Never raises — a radar hiccup must not sink the
    morning briefing.  Absent when the vault holds nothing to
    brief on (the house rule: never pad)."""
    name = "status_radar"
    title = "📡 Status radar"
    priority = 35  # beside People (25): people patterns, after cadence

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — radar is optional
            _log.debug("status radar provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        from pathlib import Path

        from ..social.status_radar import (
            build_brief,
            load_journal_rows,
            render_brief,
        )

        ws = getattr(getattr(ctx, "settings", None),
                     "workspace_dir", "") or ""
        if not ws:
            return None
        journal = (Path(ws) / "data" / "social" / "personal"
                   / "journal.jsonl")
        if not journal.exists():
            return None
        rows = load_journal_rows(journal)
        brief = build_brief(rows, now=time.time())
        if brief.total == 0:
            return None
        lines = render_brief(brief).splitlines()[:10]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="status_vault", lines=lines)


class SpeedBriefingProvider(_Provider):
    """Network speed (Fast.com core): one line when the baseline degrades.

    The journaled speed history is the baseline; the latest run is
    compared against it. Healthy or too-thin-to-say produces no
    section at all (the house rule: never pad). Never raises — a
    speed hiccup must not sink the morning briefing.
    """
    name = "network_speed"
    title = "Network speed"
    priority = 86  # beside Health drift (85): the connection's health

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — speed is optional
            _log.debug("network speed provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        from ..tools.speedtest import SpeedHistoryStore, is_degraded

        settings = getattr(ctx, "settings", None)
        home = getattr(settings, "home_path", None) if settings else None
        home = home or getattr(settings, "home", None) if settings else None
        if not home:
            return None
        store = SpeedHistoryStore(str(home))
        latest = store.latest()
        if latest is None or not latest.ok:
            return None
        baseline = store.baseline(latest.target)
        if not is_degraded(latest.down_mbps, baseline):
            return None
        assert baseline is not None
        ratio = 100.0 * latest.down_mbps / baseline
        lines = [
            f"Network speed is down: latest {latest.down_mbps:.1f} Mbps "
            f"to {latest.target}, baseline {baseline:.1f} Mbps "
            f"({ratio:.0f}% of usual).",
        ]
        if latest.latency_loaded_ms is not None:
            lines.append(
                f"Loaded latency {latest.latency_loaded_ms:.0f} ms vs "
                f"{latest.latency_idle_ms:.0f} ms idle.")
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="health", lines=lines)


class WatchtowerBriefingProvider(_Provider):
    """Outward outage watch (Downdetector core): one section when a
    watched service has an active incident.

    The tick pages the owner for a critical target going down; this
    provider is the digest for everything else — a non-critical
    ``down``, a ``possible``, and the recovery that follows. Absent
    when nothing is open (the house rule: never pad). Never raises —
    a watchtower hiccup must not sink the morning briefing.
    """

    name = "watchtower"
    title = "Services watched"
    priority = 84  # above Health drift (85): a service he depends on
    # being down outranks drift

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — watchtower is optional
            _log.debug("watchtower provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        from ..sources.watchtower import VANTAGE, WatchtowerStore

        settings = getattr(ctx, "settings", None)
        home = getattr(settings, "home_path", None) if settings else None
        home = home or getattr(settings, "home", None) if settings else None
        if not home:
            return None
        store = WatchtowerStore(str(home))
        incidents = store.list_incidents(active_only=True)
        if not incidents:
            return None
        lines = []
        for incident in incidents:
            failures = incident.evidence.get("probe_failures", "?")
            lines.append(
                f"{incident.target} is {incident.state.upper()} — "
                f"{failures} failures in the recent window. "
                f"[{VANTAGE}]")
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="health", lines=lines)


class TriageProvider(_Provider):
    """Smart notification triage (audit gap R1-3): what actually
    needed the owner — the durable triage log's digest since the
    last briefing.  Never raises — a triage hiccup must not sink
    the morning briefing.  Absent when the log holds nothing to
    brief on (the house rule: never pad)."""
    name = "triage"
    title = "🔔 Needs you"
    priority = 30  # beside People (25): what needs him, after cadence

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — triage is optional
            _log.debug("triage provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        from pathlib import Path

        from ..social.triage import TriageLogStore, render_digest

        home = getattr(getattr(ctx, "settings", None),
                       "home_path", "") or ""
        if not home:
            return None
        store = TriageLogStore(Path(home) / "data" / "triage.json")
        if not store.path.exists():
            return None
        now = time.time()
        window = (max(1.0, min(48.0, (now - since) / 3600.0))
                  if since and since > 0 else 24.0)
        digest = store.digest(since_hours=window)
        if not digest.get("total"):
            return None
        lines = render_digest(digest).splitlines()[:10]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="triage", lines=lines)


class FromYourPastProvider(_Provider):
    """Spaced-repetition resurfacing (build-map #40): memories due on the
    forgetting curve, Readwise-style. 2-3 cards max, lowest priority so
    urgent sections always win the word-cap fight. Never raises."""
    name = "from_past"
    title = "🕰️ From your past"
    priority = 90  # yields to everything; first dropped by the word cap
    source = "repetition"

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — past is optional
            _log.debug("from-your-past provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        from ..memory.repetition import RepetitionScheduler
        sched = RepetitionScheduler()
        cards = sched.due(limit=3)
        if not cards:
            return None
        items, lines = [], []
        for c in cards:
            text = (c.text or "").strip()
            if not text:
                continue
            first_seen = time.strftime("%Y-%m-%d",
                                       time.localtime(c.created_at))
            lines.append(f"• 🕰️ {text[:160]}")
            lines.append(f"  — first noted {first_seen}")
            items.append({"id": f"past-{c.memory_id}", "title": text[:120],
                          "body": text[:300], "memory_id": c.memory_id})
        if not lines:
            return None
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source=self.source, items=items, lines=lines)


class RealTalkProvider(_Provider):
    """One real talk per briefing (M2): a short teaching in Devon's
    voice — trending story, beyond-trending find, or Library passage —
    built by the ONE shared builder (``agents/realtalk.py``) every
    pulse slot uses, and marked served in the shared Teachings ledger
    so no other pulse (and no motivation) ever repeats it.  Mid
    priority: after News, before FromYourPast.  Never raises — no
    grounded material that day → no section."""
    name = "realtalk"
    title = "🗣️ Real talk"
    priority = 65  # after News (50) / Rooms (60), before Research (70)
    source = "teachings"

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx)
        except Exception as exc:  # noqa: BLE001 — talk is optional
            _log.debug("realtalk provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any) -> BriefingSection | None:
        from .realtalk import compose_realtalk

        item = compose_realtalk(ctx, "morning")
        if not item:
            return None
        body = str(item.get("body") or "").strip()
        if not body:
            return None
        # The prose rides as ONE line: the composer's adaptive budget
        # clips by line count, and a talk is composed prose sized by
        # its builder — never a list to be clipped mid-thought.
        lines = [body]
        footer = str(item.get("footer") or "").strip()
        if footer:
            lines.append(footer)
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source=self.source,
            items=[{"id": str(item.get("id") or ""),
                    "title": str(item.get("title") or ""),
                    "body": body[:600],
                    "talk_kind": str(item.get("talk_kind") or "")}],
            lines=lines)


class PaidTasksProvider(_Provider):
    """The week's vetted paid tasks (weekly OpportunityHunter layer):
    the Monday hunt (``agents/opportunity_hunt.py``) scans global paid
    tasks and verifies each against its source page — Nigerian signup
    eligibility AND a payout method that works from Nigeria,
    fail-closed — and this provider renders the stored shortlist.
    Nothing is hunted or vetted at compose time.  A week whose scan
    verified nothing still gets its honest line (the scan ran, the
    list is empty) rather than silence that looks like a dead job;
    no run inside the freshness window → no section at all.  Never
    raises."""
    name = "paid_tasks"
    title = "💰 Paid tasks this week"
    priority = 75  # after Research (70), before FromYourPast (90)
    source = "opportunities"

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx)
        except Exception as exc:  # noqa: BLE001 — a section never sinks it
            _log.debug("paid tasks provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any) -> BriefingSection | None:
        import datetime as _dt

        from .opportunity_hunt import FRESH_S, WeeklyOpportunityHunt

        hunt = WeeklyOpportunityHunt.from_context(ctx)
        state = hunt.load_state()
        latest = state.get("latest") or {}
        run_at = float(latest.get("run_at") or 0)
        if not run_at or time.time() - run_at > FRESH_S:
            return None
        when = _dt.datetime.fromtimestamp(run_at).strftime("%a %d %b")
        entries = latest.get("entries") or []
        lines: list[str] = []
        items: list[dict[str, Any]] = []
        error = str(latest.get("error") or "")
        if error:
            lines.append(
                f"• This week's paid-task scan failed ({error}) — "
                "nothing was vetted, so nothing is guessed here.")
        elif entries:
            for e in entries:
                pay = (f" — {e['payout_text']}" if e.get("payout_text")
                       else "")
                lines.append(
                    f"• {e.get('title', '')}{pay} · pays via "
                    f"{e.get('rail', '')}\n    ↳ {e.get('url', '')}")
                items.append({
                    "id": str(e.get("id") or ""),
                    "title": str(e.get("title") or ""),
                    "body": (f"pays via {e.get('rail', '')}; "
                             f"vetted {when}")[:300],
                })
            for host in latest.get("newly_accepting") or []:
                lines.append(
                    f"• 🆕 {host} passed the Nigeria signup + payout "
                    "checks this week after failing them before.")
        else:
            lines.append(
                f"• The weekly paid-task scan ran {when} and nothing "
                "passed the Nigeria signup + payout checks — the "
                "list is empty rather than padded.")
        # A month of empty/failed weeks is a dried-up well, not a
        # rhythm: hand it back with the offer to pause (the section
        # itself is the handover — delivery stays owner-only).
        runs = state.get("runs") or []
        trailing_empty = 0
        for r in reversed(runs):
            if r.get("error") or not r.get("verified"):
                trailing_empty += 1
            else:
                break
        if trailing_empty >= 4:
            lines.append(
                f"• That's {trailing_empty} weeks running with "
                "nothing eligible surfacing. Say the word and the "
                "weekly hunt pauses.")
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source=self.source, items=items, lines=lines)


def alert_digest_lines(rows: list[dict[str, Any]]) -> list[str]:
    """One line per DIGEST-tier row: the alert's title, its kind in
    parens — the whole line, nothing sliced mid-word.  Shared by the
    composer provider below and the evening pulse's fold, so the two
    briefing surfaces render the digest identically."""
    lines = []
    for row in rows or []:
        title = " ".join(str(row.get("title") or "").split())
        kind = str(row.get("kind") or "").strip()
        if not title:
            continue
        lines.append(f"• {title}" + (f" ({kind})" if kind else ""))
    return lines


class AlertDigestProvider(_Provider):
    """The alert-policy DIGEST tier, folded into the briefing (F7).

    Pass 7 batched non-actionable alerts into the DIGEST tier —
    stored, journaled, readable on ``/notify`` — but they never
    reached the owner's daily read.  This provider drains the
    unfolded digest queue (oldest first) into a section: the title
    and one line per item.  An empty queue is NO section.  The
    ``since`` window deliberately does not apply: the fold queue IS
    the backlog, and windowing it would strand older items forever.

    Collecting marks NOTHING.  Folding is a delivery-time act (see
    :func:`mark_briefing_digest_folded`): only a briefing confirmed
    delivered consumes its items, so a failed delivery leaves the
    digest intact for the next briefing — the same per-segment
    discipline F6 set for news.
    """
    name = "alert_digest"
    title = f"{SIGNPOSTS['alert_digest']} Alert digest"
    priority = 65  # after the day's substance, before Research (70)
    source = "notifier"

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            from .notifier import Notifier

            rows = Notifier(ctx).digest_unfolded(limit=20)
        except Exception as exc:  # noqa: BLE001 — a section never sinks it
            _log.debug("alert digest provider skipped: %s", exc)
            return None
        lines = alert_digest_lines(rows)
        if not lines:
            return None
        items = [{
            "id": str(row.get("id") or ""),
            "title": str(row.get("title") or ""),
            "kind": str(row.get("kind") or ""),
            "body": " ".join(str(row.get("body") or "").split())[:300],
            "created_at": row.get("created_at"),
        } for row in rows]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source=self.source, items=items, lines=lines)


def mark_briefing_digest_folded(ctx: Any, briefing: Any) -> int:
    """Fold a DELIVERED briefing's alert-digest items (F7).

    Called by the delivery paths once — and only once — the
    briefing is confirmed delivered: the digest section's item ids
    (the ones that survived the composer's budgets into the final
    briefing) are marked folded, so each digest item appears in
    exactly one briefing.  Returns the number marked.  Never raises.
    """
    try:
        ids = [str(i.get("id") or "")
               for s in getattr(briefing, "sections", []) or []
               if getattr(s, "name", "") == AlertDigestProvider.name
               for i in (getattr(s, "items", []) or [])
               if i.get("id")]
        if not ids:
            return 0
        from .notifier import Notifier

        return Notifier(ctx).mark_digest_folded(ids)
    except Exception:  # noqa: BLE001 — bookkeeping never blocks delivery
        _log.debug("alert digest fold marking failed", exc_info=True)
        return 0


def mark_briefing_news_delivered(ctx: Any, briefing: Any) -> int:
    """Mark a DELIVERED briefing's news highlights in the ledger (F7).

    The F6 leftover: ``run_briefing``'s news section draws from the
    same undelivered ledger as the pulses but never marked what it
    showed, so the morning pulse then delivered those stories a
    second time in full.  Now the briefing marks exactly the stories
    its (budget-clipped) news section carried — by URL, falling back
    to the row id the provider embedded — under the ``briefing``
    channel, through the ledger's own door (:meth:`NewsAgent.
    mark_delivered`).  Dedupe by construction: whichever surface
    delivers first, the other's undelivered set no longer holds the
    story.  Only ever called on a confirmed delivery.  Never raises.
    """
    try:
        keys: list[str] = []
        for s in getattr(briefing, "sections", []) or []:
            if getattr(s, "name", "") != "news":
                continue
            for item in getattr(s, "items", []) or []:
                url = str(item.get("url") or "").strip()
                if url:
                    keys.append(url)
                    continue
                raw = str(item.get("id") or "")
                if raw.startswith("news-"):
                    keys.append(raw[len("news-"):])
        if not keys:
            return 0
        from .news import NewsAgent

        return NewsAgent(ctx).mark_delivered(keys, channel="briefing")
    except Exception:  # noqa: BLE001 — bookkeeping never blocks delivery
        _log.debug("briefing news marking failed", exc_info=True)
        return 0


class GoalsProvider(_Provider):
    """Goal triage: overdue + due-soon goals, then the mission-control
    pick with its next action.  The "what needs attention today" content
    a briefing exists to carry.  Never raises."""
    name = "goals"
    title = "🎯 Goals"
    priority = 22

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx)
        except Exception as exc:  # noqa: BLE001 — goals never sink a briefing
            _log.debug("goals provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any) -> BriefingSection | None:
        from .goals import GoalSystem
        system = GoalSystem(ctx)
        lines, items = [], []
        for g in system.overdue(limit=3):
            label = system.deadline_text(g)
            lines.append(f"• 🔴 {g.title} — {label}")
            items.append({"id": f"goal-{g.id}", "title": g.title,
                          "body": f"{label}. next: {g.next_action[:200]}"})
        for g in system.due_soon(within_hours=48, limit=3):
            if any(i["id"] == f"goal-{g.id}" for i in items):
                continue
            label = system.deadline_text(g)
            lines.append(f"• 🟡 {g.title} — {label}")
            items.append({"id": f"goal-{g.id}", "title": g.title,
                          "body": f"{label}. next: {g.next_action[:200]}"})
        nxt = system.next_goal()
        if nxt is not None and not any(i["id"] == f"goal-{nxt.id}"
                                       for i in items):
            pct = int(round(nxt.progress * 100))
            nxt_line = (f"• ▶️ {nxt.title} — {pct}%"
                        + (f" (next: {nxt.next_action[:90]})"
                           if nxt.next_action else ""))
            lines.append(nxt_line)
            items.append({"id": f"goal-{nxt.id}", "title": nxt.title,
                          "body": (f"{pct}% done. "
                                   f"next: {nxt.next_action[:200]}")})
        if not lines:
            return None
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="goals", items=items, lines=lines)


class GoalClassesProvider(_Provider):
    """Goal classes (WS2): per-class one-liners from the user-goal
    tracker — counts, average progress, overdue per domain class.
    The GoalsProvider above triages the agent GoalSystem; this one
    rolls up the owner's GoalTracker goals by class.  It also
    carries the careers pipeline's next-action triage (WS2 P4):
    overdue and due-soon application actions surface here, through
    the existing briefing seam — no new scheduler.  No goals, no
    pipeline actions (or no database) → no section.  Never raises."""
    name = "goal_classes"
    title = "🧭 Goal classes"
    priority = 24

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx)
        except Exception as exc:  # noqa: BLE001 — classes never sink a briefing
            _log.debug("goal classes provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any) -> BriefingSection | None:
        db = getattr(ctx, "db", None)
        if db is None:
            return None
        from ..goals import GoalTracker
        from ..goals.surface import OWNER_USER_ID, class_briefing_lines

        tracker = GoalTracker(db)
        lines = class_briefing_lines(tracker, OWNER_USER_ID)
        lines += self._careers_action_lines()
        if not lines:
            return None
        items = [{"id": f"goal-class-{i}", "title": line[2:],
                  "body": line[2:]} for i, line in enumerate(lines)]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="goal-tracker", items=items, lines=lines)

    @staticmethod
    def _careers_action_lines() -> list[str]:
        """Careers next-action triage: overdue first, then due ≤48h.

        The pipeline store resolves via the process settings (the
        same resolution the /careers surface and the careers goal
        provider use).  Contained: any store problem reads as no
        lines — a briefing never breaks on the pipeline.
        """
        try:
            import time as _time
            from datetime import UTC, datetime

            from ..careers.store import CareerStore, careers_path
            from ..core.config import get_settings

            store = CareerStore(careers_path(get_settings()))
            now = _time.time()

            def _due(ts: float) -> str:
                return datetime.fromtimestamp(
                    ts, tz=UTC).strftime("%Y-%m-%d")

            lines: list[str] = []
            for app in store.overdue_actions(now=now)[:3]:
                assert app.next_action_due is not None
                lines.append(
                    f"• ⛔ Careers: {app.company} — {app.role}: "
                    f"“{app.next_action}” was due "
                    f"{_due(app.next_action_due)}")
            for app in store.due_soon_actions(now=now)[:3]:
                assert app.next_action_due is not None
                lines.append(
                    f"• 💼 Careers: {app.company} — {app.role}: "
                    f"“{app.next_action}” due "
                    f"{_due(app.next_action_due)}")
            return lines
        except Exception:  # noqa: BLE001 — triage never sinks a briefing
            _log.debug("careers briefing lines skipped", exc_info=True)
            return []


class DraftReviewProvider(_Provider):
    """Draft review (WS3 P2): the post drafts awaiting the owner's
    decision, rendered by the drafts organ's own batch digest — the
    same text (and the same numbering) as the /drafts board, so a
    draft's number names the same draft in both places.  Unposted
    drafts resurface here every morning instead of evaporating.
    Nothing waiting (or the queue unreadable) → no section.  Never
    raises."""
    name = "draft_review"
    title = "📝 Drafts to review"
    priority = 23

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx)
        except Exception as exc:  # noqa: BLE001 — drafts never sink a briefing
            _log.debug("draft review provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any) -> BriefingSection | None:
        from ..social.drafts import DraftQueue, render_review_batch, reviewable_drafts

        queue = DraftQueue()
        try:
            drafts = reviewable_drafts(queue)
        finally:
            queue.close()
        if not drafts:
            return None
        batch = render_review_batch(drafts)
        raw = [ln for ln in batch.splitlines() if ln.strip()]
        # raw[0] is the batch's own header (the section title says
        # it) and raw[-1] its tap/"post them all" instruction — on
        # this text surface the /drafts board is the way in.
        body = raw[1:-1] if len(raw) > 2 else []
        lines = [f"• {ln}" for ln in body]
        lines.append("• review: /drafts — open a card, post or "
                     "discard by number")
        items = [{"id": f"draft-review-{i}", "title": ln[2:],
                  "body": ln[2:]} for i, ln in enumerate(lines)]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="draft-queue", items=items, lines=lines)


class EngagementProvider(_Provider):
    """Post engagement (WS3 P8): replies/comments on his posts
    that are still waiting on HIM — new items, plus the escalated
    ones Devon cannot route. Renders ONLY when something needs
    him; a quiet thread is not news. The board's own ordering
    (/engage) names the numbers, so the briefing shows the same
    first items the board does. Never raises."""
    name = "engagement"
    title = "💬 Replies waiting on you"
    priority = 24  # after draft review (23), before the day bookend (25)

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx)
        except Exception as exc:  # noqa: BLE001 — never sinks a briefing
            _log.debug("engagement provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any) -> BriefingSection | None:
        from ..social.engagement import (
            STATE_NEEDS_OWNER,
            STATE_NEW,
            EngagementStore,
        )

        db = getattr(ctx, "db", None)
        if db is None:
            return None
        store = EngagementStore(db)
        fresh = store.items(states=(STATE_NEW,))
        escalated = store.items(states=(STATE_NEEDS_OWNER,))
        waiting = fresh + escalated
        if not waiting:
            return None
        lines: list[str] = []
        for item in waiting[:3]:
            author = str(item.get("author") or "someone")
            platform = str(item.get("platform") or "")
            text = " ".join(str(item.get("text") or "").split())[:80]
            mark = "⚠️ " if item["state"] == STATE_NEEDS_OWNER else ""
            lines.append(f"• {mark}{author} · {platform}: {text}")
        if len(waiting) > 3:
            lines.append(f"• …and {len(waiting) - 3} more waiting")
        lines.append("• answer: /engage — the board, oldest first")
        items = [{"id": f"engagement-{i}", "title": ln[2:],
                  "body": ln[2:]} for i, ln in enumerate(lines)]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="engagement-store", items=items, lines=lines)


def _explore_claim_line(claim: dict[str, Any]) -> str:
    """One briefing line for a trend claim: its text + its basis
    in plain words, built from the claim's STRUCTURED basis (P2's
    own render seam) — sweep counts and source classes, never the
    record ids the authored basis prose enumerates.  The fallback
    (no structured basis) strips id-shaped tokens defensively:
    internal ids never print in briefing text."""
    import re as _re

    legs = claim.get("basis") or {}
    bits: list[str] = []
    if legs:
        bits.append(f"{len(legs.get('sweeps') or [])} sweep(s)")
        classes = legs.get("source_classes") or []
        if classes:
            bits.append("classes: " + " + ".join(str(c) for c in classes))
        velocity = legs.get("velocity") or {}
        if isinstance(velocity, dict):
            if velocity.get("from_zero"):
                bits.append("velocity: burst from a zero baseline")
            elif velocity.get("ratio") is not None:
                bits.append(f"velocity {velocity['ratio']}x baseline")
        if legs.get("single_source"):
            bits.append("single-source (seed signal only)")
    basis = "; ".join(bits)
    if not basis:
        basis = _re.sub(r"\b(?:sweep|obs|claim)-\d+\b", "…",
                        str(claim.get("confidence_basis") or ""))
    text = str(claim.get("text") or "")
    return f"{text} — basis: {basis}" if basis else text


class ExploreTrendsProvider(_Provider):
    """Exploration trends (WS4 P3): what is moving in the video
    field Devon fetches from.  Renders ONLY when there is news:
    a FRESH trend claim the sweeps corroborated since the last
    briefing (claims carry P2's authored basis — a trend states
    its legs here or does not surface), or a sweep that FAILED
    (a dead watcher is news; a quiet field is not).  No sweeps,
    no fresh claims, no failure → no section — absence of
    exploration activity never renders filler.  Never raises."""
    name = "explore_trends"
    title = "🔭 Moving in your field"
    priority = 26  # after the day bookend (25): the field, after his day

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            return self._collect(ctx, since)
        except Exception as exc:  # noqa: BLE001 — trends never sink a briefing
            _log.debug("explore trends provider skipped: %s", exc)
            return None

    def _collect(self, ctx: Any, since: float) -> BriefingSection | None:
        import time as _time

        from ..media.explore import default_explore_store
        from ..media.explore.trends import CLAIM_TREND, current_claims

        # The bind step explore_for_context performs — board,
        # briefing and tool read one persisted state.
        store = default_explore_store()
        db = getattr(ctx, "db", None)
        if db is not None:
            from ..storage.kv import KVStore

            store.bind_store(KVStore(db))
        now = _time.time()
        window = since if since and since > 0 else now - 86400.0
        lines: list[str] = []
        fresh = [c for c in current_claims(store, now=now)
                 if c.get("kind") == CLAIM_TREND
                 and c.get("standing") == "fresh"
                 and float(c.get("observed_at") or 0) >= window]
        for claim in fresh[:3]:
            lines.append(f"• {_explore_claim_line(claim)}")
        latest = store.latest_sweep()
        if latest and latest.get("status") == "failed":
            failed_at = float(latest.get("finished_at")
                              or latest.get("started_at") or 0)
            if failed_at >= window:
                lines.append(
                    "• ⚠️ the last exploration sweep failed before "
                    "finishing — /explore has the record")
        if not lines:
            return None
        lines.append("• more: /explore — sweeps, claims, candidates")
        items = [{"title": ln[2:] if ln.startswith("• ") else ln,
                  "kind": "explore_trends"} for ln in lines]
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="explore-store", items=items, lines=lines)


class DisruptionProvider(_Provider):
    """World-graph disruptions: nodes marked disrupted (flight delayed,
    blocker appeared) and what they cascade into.  The briefing's early-
    warning line — "your 2pm depends on a Lagos flight that just
    delayed".  Never raises."""
    name = "disruptions"
    title = "⚠️ Disruptions"
    priority = 15

    def collect(self, ctx: Any, since: float) -> BriefingSection | None:
        try:
            from ..planning.graph import WorldGraph
            graph = WorldGraph()
            dis = graph.disrupted()
        except Exception as exc:  # noqa: BLE001
            _log.debug("disruption provider skipped: %s", exc)
            return None
        if not dis:
            return None
        lines, items = [], []
        for n in dis[:5]:
            note = n.attrs.get("disruption_note", "")
            line = f"• {n.label}"
            if note:
                line += f" — {note[:100]}"
            affected = [d.label for d in graph.dependents(n.node_id)[:3]]
            if affected:
                line += f" (affects: {', '.join(affected)})"
            lines.append(line)
            items.append({"id": f"dis-{n.node_id}", "title": n.label,
                          "body": (note or "disrupted")[:300]})
        return BriefingSection(
            name=self.name, title=self.title, priority=self.priority,
            source="world-graph", items=items, lines=lines)


# ── composer ───────────────────────────────────────────────────────────────

class BriefingComposer:
    """Runs section providers, drops empties, orders by priority
    (engagement-adjusted), sizes sections to the summary budget."""

    def __init__(self) -> None:
        self.providers: list[_Provider] = [
            OvernightAlertsProvider(),
            DisruptionProvider(),
            GoalsProvider(),
            GoalClassesProvider(),
            DraftReviewProvider(),
            EngagementProvider(),
            ExploreTrendsProvider(),
            CalendarProvider(),
            PeopleProvider(),
            MarketsProvider(),
            RepoProvider(),
            NewsProvider(),
            RoomsProvider(),
            DevonSelfProvider(),
        ]
        # Weather + USA situations (agents/weather.py): appended lazily so
        # there is no import cycle (weather.py imports _Provider from here).
        # A failed import/construct never sinks the briefing.
        try:
            from .weather import USASituationsProvider, WeatherProvider
            # weather slots between calendar and markets; USA after news.
            self.providers.insert(2, WeatherProvider())
            self.providers.append(USASituationsProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.weather_import", exc)
        # Day bookend (agents/dayrecord.py, WS3 P4): appended lazily
        # for the same cycle reason (dayrecord imports _Provider
        # from here).  Absent whenever there is no yesterday record.
        try:
            from .dayrecord import DayBookendProvider
            self.providers.append(DayBookendProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.dayrecord_import", exc)
        # Research (upgrade-queue) provider: local class, but constructed
        # defensively anyway — a broken research section never sinks the
        # briefing (collect() itself also swallows everything).
        try:
            self.providers.append(ResearchProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.research", exc)
        # Status radar (census §6 #3): local class, constructed
        # defensively like research; an empty vault → provider
        # returns None, so the section never pads a briefing.
        try:
            self.providers.append(StatusRadarProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.status_radar", exc)
        # Smart triage (audit gap R1-3): local class, constructed
        # defensively like radar; an empty log → provider returns
        # None, so the section never pads a briefing.
        try:
            self.providers.append(TriageProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.triage", exc)
        # From-your-past (spaced repetition, build-map #40): local class,
        # constructed defensively — no due cards → provider returns None.
        try:
            self.providers.append(FromYourPastProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.from_past", exc)
        # Real talk (M2): the shared talk builder over the Teachings
        # ledger — local class, constructed defensively like research;
        # no grounded material → provider returns None.
        try:
            self.providers.append(RealTalkProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.realtalk", exc)
        # Paid tasks (weekly OpportunityHunter layer): local class,
        # constructed defensively like real talk — no fresh weekly
        # shortlist in state → provider returns None.
        try:
            self.providers.append(PaidTasksProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.paid_tasks", exc)
        # Alert digest (Pass 7's DIGEST tier folded in, F7): local
        # class, constructed defensively like paid tasks — an empty
        # unfolded digest queue → provider returns None.
        try:
            self.providers.append(AlertDigestProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.alert_digest", exc)
        # Readiness (health coaching, build-map #53): lazy import to avoid
        # an import cycle (coach.py imports BriefingSection from here).
        # No health data or readiness not low → provider returns None.
        try:
            from ..health.coach import ReadinessBriefingProvider
            self.providers.append(ReadinessBriefingProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.readiness_import", exc)
        # Mood patterns (build-map #55): lazy import, same cycle story.
        # No strong patterns → provider returns None.
        try:
            from ..health.patterns import PatternsBriefingProvider
            self.providers.append(PatternsBriefingProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.patterns_import", exc)
        # Health drift (audit gap R2-28): lazy import, same cycle story.
        # No drift → provider returns None; a "watch" report is never
        # pinged, so the briefing is where the owner sees it.
        try:
            from ..health.drift import DriftBriefingProvider
            self.providers.append(DriftBriefingProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.drift_import", exc)
        # Network speed (Fast.com core): local class, no import to fail.
        # Healthy or too-thin-to-say → provider returns None.
        try:
            self.providers.append(SpeedBriefingProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.speed", exc)
        # Outward outage watch (Downdetector core): local class, no
        # import to fail. No open incident → provider returns None.
        try:
            self.providers.append(WatchtowerBriefingProvider())
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.BriefingComposer.__init__.watchtower", exc)

    def register(self, provider: _Provider) -> None:
        self.providers.append(provider)

    def compose(self, ctx: Any, date: str,
                since: float | None = None) -> Briefing:
        t0 = time.monotonic()
        since = since if since is not None else _last_briefing_at(ctx) or 0.0
        sections: list[BriefingSection] = []
        for p in self.providers:
            try:
                sec = p.collect(ctx, since)
            except Exception as exc:  # noqa: BLE001 — one bad provider ≠ no briefing
                _log.warning("briefing provider %s failed: %s", p.name, exc)
                continue
            if sec is not None:
                sections.append(sec)
        sections = self._apply_engagement(ctx, sections, date=date)
        # Phase 2: the per-briefing snapshot is the ranker's training
        # data — one row per (date, section) with the counters as they
        # stood when this briefing was composed. The label (a followup
        # followed) lands later, via record_followup.
        _snapshot_pulse_history(ctx, date, sections)
        sections.sort(key=lambda s: s.priority)
        self._apply_section_budgets(ctx, sections)
        briefing = Briefing(
            id=new_id("briefing"), date=date, sections=sections,
            generated_at=time.time(), generation_ms=0.0)
        note = self._enforce_cap(briefing)
        briefing.truncated_note = note
        briefing.generation_ms = (time.monotonic() - t0) * 1000.0
        return briefing

    # -- engagement: demote sustained-ignored sections, honor pins --------
    def _apply_engagement(self, ctx: Any,
                          sections: list[BriefingSection],
                          date: str = ""
                          ) -> list[BriefingSection]:
        store = _engagement_store(ctx)
        if store is None:
            return sections
        pinned = set(_prefs(ctx).get("pinned_sections", []) or [])
        ranker = _pulse_ranker(ctx)
        for s in sections:
            if s.name in pinned:
                continue
            st = store.get(s.name)
            views = st.get("views", 0)
            followups = st.get("followups", 0)
            if views >= 7 and followups / max(views, 1) < 0.2:
                s.priority += 50  # sustained low engagement → demoted
            # Phase 2: the learned ranker adjusts the same priority on
            # the same scale when it is trained — a section he actually
            # reads climbs, one he ignores sinks. The hand rule above
            # still runs first; the ranker never replaces it, only
            # refines it, and an absent ranker changes nothing.
            if ranker is not None:
                try:
                    from .pulse_rank import pulse_features, rank_adjustment

                    feats = pulse_features({
                        "views": views, "followups": followups,
                        "days_since": store.days_since(s.name, date),
                        "n_items": len(s.items),
                    })
                    s.priority += int(round(
                        rank_adjustment(ranker, feats) * 50))
                except Exception:  # noqa: BLE001 - the ranker never kills
                    pass           # a briefing; the hand rule carries.
        return sections

    # -- adaptive section budgets: the owner's word cap, split by priority --
    def _apply_section_budgets(self, ctx: Any,
                               sections: list[BriefingSection]) -> None:
        """Clip each section to its adaptive item budget (replaces the old
        fixed ``[:8]``/``[:9]`` clips in the providers).  Busy sections on
        quiet days can use the room empty sections leave behind."""
        budgets = adaptive_section_budget(
            ctx, [s.priority for s in sections])
        for s, budget in zip(sections, budgets):
            if len(s.lines) > budget:
                s.lines = s.lines[:budget]
            if len(s.items) > budget:
                s.items = s.items[:budget]

    # -- length cap: REMOVED (2026-10-19). The old cap dropped whole
    # lowest-priority sections to fit MAX_WORDS and pointed at a "full
    # digest" that was the same capped briefing — a false promise, and
    # the "briefings always get cut off" bug. A long briefing now
    # paginates at delivery (the gateway chunks losslessly); it never
    # shrinks to fit by cutting content. Engagement budgets still size
    # sections; nothing is dropped for length.
    def _enforce_cap(self, briefing: Briefing) -> str:
        return ""

# ── persistence ────────────────────────────────────────────────────────────

class _EngagementStore:
    def __init__(self, db: Any) -> None:
        self.db = db

    def get(self, section: str) -> dict[str, Any]:
        try:
            row = self.db.query_one(
                "SELECT views, followups, pinned FROM briefing_engagement "
                "WHERE section=?", (section,))
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing._EngagementStore.get.query", exc)
            row = None
        if row:
            return {"views": row["views"] or 0,
                    "followups": row["followups"] or 0,
                    "pinned": bool(row["pinned"])}
        return {"views": 0, "followups": 0, "pinned": False}

    def record_view(self, section: str) -> None:
        self._bump(section, "views")

    def record_followup(self, section: str) -> None:
        self._bump(section, "followups")
        # Phase 2: the followup labels the latest snapshot row for
        # this section — the ranker's training label. Labelling never
        # kills a bump, so a failure here is swallowed deliberately.
        with contextlib.suppress(Exception):
            self.db.execute(
                "UPDATE briefing_engagement_history SET followed_up=1 "
                "WHERE rowid = (SELECT rowid FROM "
                "briefing_engagement_history WHERE section=? "
                "ORDER BY date DESC LIMIT 1)", (section,))

    def set_pinned(self, section: str, pinned: bool) -> None:
        try:
            self.db.execute(
                "INSERT INTO briefing_engagement (section, views, followups, "
                "pinned) VALUES (?,?,?,?) ON CONFLICT(section) DO UPDATE "
                "SET pinned=excluded.pinned",
                (section, 0, 0, 1 if pinned else 0))
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing._EngagementStore.set_pinned.execute", exc)

    # -- Phase 2: per-briefing snapshot history (the ranker's data) --
    def snapshot_history(self, date: str,
                         sections: list[Any]) -> None:
        """One row per (date, section) with the engagement counters as
        they stood when this briefing was composed. Runtime-created
        table (migrations are frozen); first snapshot of a day wins,
        so a re-compose never wipes a label already recorded."""
        try:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS briefing_engagement_history "
                "(date TEXT NOT NULL, section TEXT NOT NULL, "
                "views INTEGER NOT NULL DEFAULT 0, "
                "followups INTEGER NOT NULL DEFAULT 0, "
                "n_items INTEGER NOT NULL DEFAULT 0, "
                "followed_up INTEGER NOT NULL DEFAULT 0, "
                "PRIMARY KEY (date, section))")
            for s in sections:
                st = self.get(s.name)
                self.db.execute(
                    "INSERT OR IGNORE INTO briefing_engagement_history "
                    "(date, section, views, followups, n_items) "
                    "VALUES (?,?,?,?,?)",
                    (date, s.name, int(st.get("views", 0)),
                     int(st.get("followups", 0)), len(s.items or [])))
        except Exception as exc:  # noqa: BLE001 - a briefing never dies
            record_failure(
                "morning_briefing._EngagementStore.snapshot_history", exc)

    def history_rows(self) -> list[dict[str, Any]]:
        """All snapshot rows, oldest first, each with ``label`` (a
        followup followed that briefing) and ``days_since`` (gap since
        the section's previous snapshot; 7 for a section's first row).
        Missing table = no history yet."""
        try:
            rows = self.db.query_rows(
                "SELECT date, section, views, followups, n_items, "
                "followed_up FROM briefing_engagement_history "
                "ORDER BY date ASC")
        except Exception:  # noqa: BLE001 - no table yet is an empty history
            return []
        out: list[dict[str, Any]] = []
        last_seen: dict[str, Any] = {}
        import datetime as _dt

        for raw in rows or []:
            r = dict(raw)  # sqlite3.Row has no .get()
            date_s = str(r.get("date", "") or "")
            section = str(r.get("section", "") or "")
            try:
                day = _dt.date.fromisoformat(date_s)
            except ValueError:
                day = None
            prev = last_seen.get(section)
            gap = ((day - prev).days
                   if day is not None and prev is not None else 7)
            if day is not None:
                last_seen[section] = day
            out.append({"date": date_s, "section": section,
                        "views": int(r.get("views", 0) or 0),
                        "followups": int(r.get("followups", 0) or 0),
                        "n_items": int(r.get("n_items", 0) or 0),
                        "days_since": max(0, min(7, gap)),
                        "label": 1 if r.get("followed_up") else 0})
        return out

    def days_since(self, section: str, date: str = "") -> float:
        """Days since this section's last snapshot (7 when none)."""
        rows = self.history_rows()
        import datetime as _dt

        try:
            today = _dt.date.fromisoformat(date) if date else \
                _dt.date.today()
        except ValueError:
            today = _dt.date.today()
        last = None
        for r in rows:
            if r.get("section") != section:
                continue
            try:
                day = _dt.date.fromisoformat(str(r.get("date", "")))
            except ValueError:
                continue
            if last is None or day > last:
                last = day
        if last is None:
            return 7.0
        return float(max(0, min(7, (today - last).days)))

    def _bump(self, section: str, col: str) -> None:
        # first touch inserts a 1 in the bumped column (no conflict yet,
        # so the DO UPDATE wouldn't fire); later touches increment.
        init = {"views": 0, "followups": 0}
        init[col] = 1
        try:
            self.db.execute(
                "INSERT INTO briefing_engagement "
                "(section, views, followups, pinned) VALUES (?,?,?,0) "
                "ON CONFLICT(section) DO UPDATE SET "
                f"{col}=briefing_engagement.{col}+1",
                (section, init["views"], init["followups"]))
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing._EngagementStore._bump.execute", exc)


def _engagement_store(ctx: Any) -> _EngagementStore | None:
    db = getattr(ctx, "db", None)
    return _EngagementStore(db) if db is not None else None


# ── Phase 2: the morning-pulse ranker (learned, lazy, honest) ──────────
_PULSE_RANKER: dict[str, Any] = {"model": None, "at": 0.0, "n_rows": 0}
_PULSE_RANKER_TTL_S = 600.0
_PULSE_REFIT_ROWS = 30


def _snapshot_pulse_history(ctx: Any, date: str,
                            sections: list[Any]) -> None:
    """Best-effort per-briefing snapshot; never kills a briefing."""
    store = _engagement_store(ctx)
    if store is None:
        return
    store.snapshot_history(date, sections)


def _pulse_ranker(ctx: Any) -> Any | None:
    """The fitted pulse ranker, or None (honest-unavailable: not
    enough section-days yet, or the fit held). Lazily refits when the
    history has grown by ``_PULSE_REFIT_ROWS`` rows since the model's
    training set — the ranker learns as briefings accumulate. A fit
    runs at most once per TTL; any failure returns None and the hand
    rule carries the briefing."""
    from .pulse_rank import PULSE_MIN_ROWS, fit_pulse_ranker, load_pulse_ranker

    now = time.time()
    cached = _PULSE_RANKER
    if cached["model"] is not None and \
            now - float(cached["at"]) < _PULSE_RANKER_TTL_S:
        return cached["model"]
    store = _engagement_store(ctx)
    if store is None:
        return None
    try:
        history = store.history_rows()
    except Exception:  # noqa: BLE001 - no history is an absent ranker
        return None
    if len(history) < PULSE_MIN_ROWS:
        return None
    if cached["model"] is not None and \
            len(history) - int(cached["n_rows"]) < _PULSE_REFIT_ROWS:
        cached["at"] = now
        return cached["model"]
    try:
        outcome = fit_pulse_ranker(history)
    except Exception:  # noqa: BLE001 - a failed fit is a hold, not a crash
        cached["at"] = now
        return cached["model"]
    if outcome.status == "trained" and outcome.model is not None:
        cached.update({"model": outcome.model, "at": now,
                       "n_rows": outcome.n_rows})
        return outcome.model
    # held / insufficient / unavailable: fall back to a stored model
    # if one exists, else None. The hand rule carries either way.
    cached["at"] = now
    if cached["model"] is not None:
        return cached["model"]
    try:
        stored = load_pulse_ranker()
    except Exception:  # noqa: BLE001 - a bad store never kills a briefing
        stored = None
    if stored is not None:
        cached.update({"model": stored, "at": now,
                       "n_rows": int(getattr(stored, "n_rows", 0))})
    return stored


def store_briefing(ctx: Any, briefing: Briefing) -> None:
    db = getattr(ctx, "db", None)
    if db is None:
        return
    db.execute(
        "INSERT OR REPLACE INTO briefings "
        "(id, date, sections_json, generated_at, generation_ms, late) "
        "VALUES (?,?,?,?,?,?)",
        (briefing.id, briefing.date,
         json.dumps([{"name": s.name, "title": s.title,
                      "priority": s.priority, "source": s.source,
                      "items": s.items, "lines": s.lines}
                     for s in briefing.sections], default=str),
         briefing.generated_at, briefing.generation_ms,
         1 if briefing.late else 0))


def latest_briefing(ctx: Any, date: str = "") -> dict[str, Any] | None:
    """Newest stored briefing (optionally for one date)."""
    db = getattr(ctx, "db", None)
    if db is None:
        return None
    try:
        if date:
            row = db.query_one(
                "SELECT * FROM briefings WHERE date=? "
                "ORDER BY generated_at DESC LIMIT 1", (date,))
        else:
            row = db.query_one(
                "SELECT * FROM briefings ORDER BY generated_at DESC LIMIT 1")
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing.latest_briefing.query", exc)
        return None
    if not row:
        return None
    return _briefing_row_to_dict(row)


def _briefing_row_to_dict(row: Any) -> dict[str, Any]:
    """One ``briefings`` row as the stored-briefing dict."""
    return {"id": row["id"], "date": row["date"],
            "sections": json.loads(row["sections_json"] or "[]"),
            "generated_at": row["generated_at"],
            "late": bool(row["late"])}


def get_briefing(ctx: Any, ref: str) -> dict[str, Any] | None:
    """One stored briefing by date (``YYYY-MM-DD``) or id.

    A date resolves to that day's newest briefing — one briefing
    is composed per day, so the date IS the briefing's address.
    Anything else is tried as the stored id verbatim.
    """
    ref = (ref or "").strip()
    if not ref:
        return None
    import re as _re

    if _re.fullmatch(r"\d{4}-\d{2}-\d{2}", ref):
        return latest_briefing(ctx, ref)
    db = getattr(ctx, "db", None)
    if db is None:
        return None
    try:
        row = db.query_one("SELECT * FROM briefings WHERE id=?", (ref,))
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing.get_briefing.query", exc)
        return None
    if not row:
        return None
    return _briefing_row_to_dict(row)


def _ensure_briefing_reads_table(db: Any) -> None:
    """Runtime-created read ledger (migrations are frozen): one row
    per briefing the owner marked read, so /briefing list can show
    read vs unread. A missing table reads as 'nothing read yet'."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS briefing_reads ("
        "briefing_id TEXT PRIMARY KEY, date TEXT NOT NULL, "
        "read_at REAL NOT NULL)")


def is_briefing_read(ctx: Any, briefing_id: str) -> bool:
    """True when this briefing id sits in the read ledger."""
    db = getattr(ctx, "db", None)
    if db is None or not briefing_id:
        return False
    try:
        row = db.query_one(
            "SELECT 1 FROM briefing_reads WHERE briefing_id=?",
            (briefing_id,))
    except Exception:  # noqa: BLE001 - no table yet is unread
        return False
    return row is not None


def mark_briefing_read(ctx: Any, ref: str) -> dict[str, Any] | None:
    """Mark one stored briefing read (by date or id).

    Returns the briefing, or None when no stored briefing matches
    the ref — marking nothing is an honest miss, never a silent
    success. Never raises: storage trouble reads as a miss.
    """
    briefing = get_briefing(ctx, ref)
    if briefing is None:
        return None
    db = getattr(ctx, "db", None)
    if db is None:
        return briefing
    try:
        _ensure_briefing_reads_table(db)
        db.execute(
            "INSERT OR REPLACE INTO briefing_reads "
            "(briefing_id, date, read_at) VALUES (?,?,?)",
            (briefing["id"], briefing["date"], time.time()))
    except Exception as exc:  # noqa: BLE001 - a missed mark is reported
        record_failure("morning_briefing.mark_briefing_read.execute", exc)
    return briefing


def list_briefings(ctx: Any, limit: int = 7) -> list[dict[str, Any]]:
    """Recent stored briefings, newest first, each with ``read``."""
    db = getattr(ctx, "db", None)
    if db is None:
        return []
    try:
        rows = db.query_rows(
            "SELECT * FROM briefings ORDER BY generated_at DESC LIMIT ?",
            (max(1, int(limit)),))
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing.list_briefings.query", exc)
        return []
    out = []
    for row in rows or []:
        b = _briefing_row_to_dict(row)
        b["read"] = is_briefing_read(ctx, b["id"])
        out.append(b)
    return out


def render_stored_briefing(briefing: dict[str, Any]) -> str:
    """A stored briefing dict as chat text — the same shape ``nm
    briefing today`` prints (sections with their lines)."""
    date = str(briefing.get("date") or "")
    lines = [f"☀️ Morning briefing — {date}"
             + (" (late)" if briefing.get("late") else "")]
    sections = briefing.get("sections") or []
    if not sections:
        lines.append("(quiet night — nothing was reported.)")
    for s in sections:
        lines.append(f"\n— {s.get('title') or s.get('name') or 'section'} —")
        body = list(s.get("lines") or [])
        if not body:
            body = [str(i.get("title", ""))
                    for i in (s.get("items") or [])
                    if str(i.get("title", "")).strip()]
        lines.extend(body)
    return "\n".join(lines)


def _last_briefing_at(ctx: Any) -> float:
    b = latest_briefing(ctx)
    return float(b["generated_at"]) if b else 0.0


def followup_item(ctx: Any, n: int) -> dict[str, Any] | None:
    """Resolve 'tell me more about item N' against the stored briefing.

    Items are numbered in render order across sections (1-based).
    Records engagement for the owning section."""
    b = latest_briefing(ctx)
    if not b:
        return None
    flat: list[tuple[str, dict]] = []
    for s in b["sections"]:
        for it in s.get("items", []):
            flat.append((s.get("name", ""), it))
    if n < 1 or n > len(flat):
        return None
    section, item = flat[n - 1]
    store = _engagement_store(ctx)
    if store is not None:
        store.record_followup(section)
    return {"n": n, "section": section, "item": item,
            "briefing_date": b["date"]}


def record_briefing_views(ctx: Any, briefing: Briefing) -> None:
    store = _engagement_store(ctx)
    if store is None:
        return
    for s in briefing.sections:
        store.record_view(s.name)


# ── scheduling ─────────────────────────────────────────────────────────────

def ensure_briefing_job(context: Any) -> dict[str, Any]:
    """Register the single durable ``briefing`` job (idempotent by name).

    Runs ``daily HH:MM`` at ``settings.briefing.time`` (default 07:00) in
    the owner's timezone.  Safe to call on every boot.  If the owner
    changed the time, the job is replaced (scheduler stores the daily
    detail as HH:MM in ``spec``).
    """
    from .scheduler import Scheduler

    sched = Scheduler(context)
    want = briefing_time(context)
    job = ensure_job(
        sched, BRIEFING_JOB_NAME, f"daily {want}", "tool",
        {"tool": "briefing", "args": {"action": "run"}},
        # The absorbed remove failure keeps its pre-upsert ledger
        # site name; a list failure records beside it.
        on_error=lambda site, exc: record_failure(
            "morning_briefing.ensure_briefing_job."
            + ("remove_stale" if site == "remove" else site), exc))
    _log.info("scheduled briefing job: %s (daily %s)", BRIEFING_JOB_NAME,
              want)
    return {"name": BRIEFING_JOB_NAME, "scheduled": job.get("status") in ("created", "updated"), "already_scheduled": job.get("status") != "created", "status": job.get("status"),
            "job_id": job.get("id")}


def _today_str(context: Any) -> str:
    from datetime import datetime

    from ..core.tz import safe_zoneinfo
    tz = safe_zoneinfo(_owner_tz(context))
    return datetime.now(tz).strftime("%Y-%m-%d")


def check_catchup(context: Any) -> dict[str, Any]:
    """Boot-time catch-up: if Devon was down at briefing time, deliver
    exactly ONE late briefing on next startup — never a backlog."""
    from datetime import datetime

    today = _today_str(context)
    if latest_briefing(context, today):
        return {"catchup": False, "reason": "already delivered"}
    # only catch up if briefing time has already passed today
    from ..core.tz import safe_zoneinfo
    tz = safe_zoneinfo(_owner_tz(context))
    now = datetime.now(tz)
    hh, mm = briefing_time(context).split(":")[:2]
    if (now.hour, now.minute) < (int(hh), int(mm)):
        return {"catchup": False, "reason": "briefing time not reached"}
    result = run_briefing(context, late=True)
    return {"catchup": True, **result}


# ── run ────────────────────────────────────────────────────────────────────

def run_briefing(context: Any, late: bool = False) -> dict[str, Any]:
    """Compose, store, and deliver the briefing.  Never raises: total
    provider failure → short fallback message, never silence."""
    date = _today_str(context)
    composer = BriefingComposer()
    try:
        briefing = composer.compose(context, date)
    except Exception as exc:  # noqa: BLE001 — total failure → fallback
        return _deliver_fallback(context, date, str(exc), late=late)
    briefing.late = late
    try:
        store_briefing(context, briefing)
        record_briefing_views(context, briefing)
    except Exception as exc:  # noqa: BLE001 — storage must not kill delivery
        _log.warning("briefing store failed: %s", exc)
    # Bookkeeping for the knowledge state (build-map #40): the last-N
    # briefings must not resurface the same memories. Recording what we
    # surfaced is delivery bookkeeping, not acting on owner data.
    try:
        from ..memory.delivery import KnowledgeState
        ks = KnowledgeState()
        surfaced = [i.get("memory_id") for s in briefing.sections
                    for i in s.items if i.get("memory_id")]
        if surfaced:
            ks.mark_briefing(briefing.id, surfaced)
    except Exception:  # noqa: BLE001 — bookkeeping never blocks delivery
        _log.debug("briefing knowledge-state record failed", exc_info=True)
    text = briefing.render_text()
    if not briefing.sections:
        text += ("\n\n(quiet night — nothing to report. "
                 "Your watchers, rooms and feeds are all nominal.)")
    return _deliver(context, briefing, text)


def _deliver(context: Any, briefing: Briefing,
             text: str) -> dict[str, Any]:
    from .notifier import Notifier
    title = (f"☀️ morning briefing — {briefing.date}"
             + (" (late)" if briefing.late else ""))
    try:
        # Notifier resolves the live gateway from the context itself
        # (context.extras["gateway"] in the runtime) — the briefing is
        # pushed to the owner's DMs, never just stored.
        notifier = Notifier(context)
        res = notifier.publish("briefing", title, text,
                               force=briefing.late,
                               output_meta={"briefing_id": briefing.id,
                                            "date": briefing.date})
        delivered = bool(res.get("delivered"))
        delivery_state = res.get("delivery_state") or (
            "sent" if delivered else "pending")
    except Exception as exc:  # noqa: BLE001 — notifier must not raise
        _log.warning("briefing delivery failed: %s", exc)
        delivered = False
        delivery_state = "failed"
    if delivered:
        # Delivery-confirmed bookkeeping (F7): the briefing's alert
        # digest folds (each item surfaces exactly once) and its
        # news highlights enter the delivery ledger, so the morning
        # pulse never re-delivers the same stories.  A failed
        # delivery reaches neither marker — the digest and the
        # stories stay queued for the next surface.
        mark_briefing_digest_folded(context, briefing)
        mark_briefing_news_delivered(context, briefing)
    return {"ok": True, "briefing_id": briefing.id, "date": briefing.date,
            "sections": len(briefing.sections),
            "word_count": briefing.word_count(),
            "delivered": delivered, "delivery_state": delivery_state,
            "late": briefing.late, "text": text}


def _deliver_fallback(context: Any, date: str, reason: str,
                      late: bool = False) -> dict[str, Any]:
    from .notifier import Notifier
    title = f"☀️ morning briefing — {date}" + (" (late)" if late else "")
    body = (f"Briefing failed: {reason[:160]}. "
            f"Run `nm briefing retry`.")
    try:
        notifier = Notifier(context)
        notifier.publish("briefing", title, body, force=True)
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing._deliver_fallback.publish", exc)
    _log.error("briefing total failure: %s", reason[:300])
    return {"ok": False, "date": date, "fallback": True, "reason": reason[:160],
            "delivered": True, "late": late}

def proactive_status(context: Any, limit: int = 10) -> dict[str, Any]:
    """Proactive delivery status: current switches + recent proactive
    sends (briefing + watcher alerts) with their delivery states.

    Powers ``nm briefing status`` and the chat ``/notify`` view.
    Delivery states: sent / failed / pending (no live channel yet) /
    held-quiet-hours / disabled (proactive switch off) / muted /
    deduped.

    ``counts`` aggregates every delivery state over the last 24h — the
    numbers, not vibes.  ``health`` names what is degraded instead of
    silently not sending: no database (nothing is recorded), no live
    gateway (sends can only persist), no live owner channels (sends
    fail), quiet hours currently in force.
    """
    from .notifier import Notifier, resolve_gateway
    partner = getattr(getattr(context, "settings", None), "partner", None)

    def _b(name: str, default: bool = True) -> bool:
        return bool(getattr(partner, name, default)) if partner else default

    settings = {
        "proactive_enabled": _b("proactive_enabled"),
        "proactive_briefing": _b("proactive_briefing"),
        "proactive_watchers": _b("proactive_watchers"),
        "quiet_hours": (f"{getattr(partner, 'quiet_start', 22):02d}:00-"
                        f"{getattr(partner, 'quiet_end', 8):02d}:00"
                        if partner else "22:00-08:00"),
        "timezone": _owner_tz(context),
        "briefing_time": briefing_time(context),
    }
    notifier = Notifier(context)
    try:
        recent = notifier.delivery_summary(
            limit, kinds=("briefing", "watcher"))
    except Exception as exc:  # noqa: BLE001 — status must not raise
        record_failure("morning_briefing.proactive_status.delivery_summary", exc)
        recent = []
    try:
        counts = notifier.delivery_counts(
            24.0, kinds=("briefing", "watcher"))
    except Exception as exc:  # noqa: BLE001 — status must not raise
        record_failure("morning_briefing.proactive_status.delivery_counts", exc)
        counts = {}

    # health: say what is degraded, out loud, instead of silently not
    # sending.
    health: dict[str, Any] = {"ok": True, "degraded": []}
    db = getattr(context, "db", None)
    if db is None:
        health["degraded"].append("no database: nothing is recorded")
    gateway = resolve_gateway(context)
    owner_chats = str(getattr(partner, "owner_chats", "") or "") if partner else ""
    live_channels: list[str] = []
    if gateway is None:
        health["degraded"].append(
            "no live gateway: sends can only persist, nothing leaves the machine")
    else:
        try:
            gstatus = gateway.status() or {}
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_briefing.proactive_status.gateway_status", exc)
            gstatus = {}
        for key in owner_chats.split(","):
            plat, _, cid = key.strip().partition(":")
            if plat and cid and gstatus.get(plat, {}).get("running_in_session"):
                live_channels.append(plat)
    if not owner_chats.strip():
        health["degraded"].append("no owner_chats configured: nothing can be delivered")
    elif gateway is not None and not live_channels:
        health["degraded"].append(
            "no live owner channel in this session: sends will persist as pending/failed")
    health["live_channels"] = sorted(set(live_channels))
    try:
        from .notifier import _in_quiet_hours_now
        health["in_quiet_hours"] = bool(_in_quiet_hours_now(context))
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_briefing.proactive_status.quiet_hours", exc)
        health["in_quiet_hours"] = False
    health["ok"] = not health["degraded"]
    return {"settings": settings, "recent": recent, "counts": counts,
            "health": health}


# ── tool registration ──────────────────────────────────────────────────────

def register(registry: Any) -> None:
    """Register the ``briefing`` tool (agent-callable morning briefing)."""
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "briefing",
        description=(
            "Morning briefing: the overnight digest. action=run (compose, "
            "store, deliver now) | today (print the last stored briefing, "
            "no regeneration) | retry (regenerate + deliver) | config "
            "(show time/timezone/topics/sections) | status (proactive "
            "delivery switches + recent sends with delivery states) | "
            "followup <n> (expand item n from the stored briefing)."
        ),
        capability=Capability.DB_READ,
        parameters={
            "action": "str — run|today|retry|config|status|followup",
            "n": "int (optional) — item number for followup",
        },
    )
    def briefing(*, action: str = "", n: str = "") -> dict[str, Any]:
        act = (action or "").strip().lower()
        if act == "run":
            return run_briefing(context)
        if act == "retry":
            return run_briefing(context)
        if act == "status":
            return proactive_status(context)
        if act == "today":
            b = latest_briefing(context)
            if not b:
                return {"briefing": None,
                        "hint": "no briefing stored yet — run `nm briefing now`"}
            return {"briefing": b}
        if act == "config":
            prefs = _prefs(context)
            return {"time": briefing_time(context),
                    "timezone": _owner_tz(context),
                    "topics": prefs.get("topics", []),
                    "symbols": prefs.get("symbols", []) or [],
                    "pinned_sections": prefs.get("pinned_sections", []) or [],
                    "max_words": MAX_WORDS}
        if act == "followup":
            try:
                num = int(str(n).strip())
            except (TypeError, ValueError):
                return {"error": "followup needs an item number"}
            item = followup_item(context, num)
            if item is None:
                return {"error": f"no item {num} in the latest briefing"}
            return item
        return {"error": f"unsupported briefing action {act!r}"}
