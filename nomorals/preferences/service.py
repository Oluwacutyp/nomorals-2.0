"""Preferences service — one surface over store + feedback + reader.

Chat (``/prefs`` in runtime_reach), the brain tool
(``nomorals/tools/preferences_standalone.py``) and the CLI
(``nm prefs``) all speak to this service so the three surfaces can
never drift apart.  Every verb returns a plain dict (``ok`` + data +
designed ``text`` + ``buttons`` for chat surfaces); rendering follows
the system-message rules: framed design, every command individually
copyable in backticks, buttons that correspond to exactly what is
shown.  Normal chat stays plain — this is a system surface.

Verbs: ``status`` | ``list`` | ``show`` | ``like`` | ``dislike`` |
``record`` | ``rank`` | ``signals`` | ``learn`` | ``clear``.

Honest status: a fresh store reports zero learned weights and says
how to teach it; ``learn`` reports recorded/skipped counts and never
invents feedback.  Reader mode/weight and signal weights are the
``NM_PREFS_*`` env knobs (see :mod:`nomorals.preferences.config`);
display limits default to unlimited.
"""

from __future__ import annotations

import datetime
from typing import Any

from . import config
from .adapters import list_adapters
from .domain_adapters import ensure_domain_adapters
from .feedback import learn_from_representation, record_signal, suggest
from .reader import rank_candidates
from .store import DEFAULT_PERSON_ID, DOMAIN_DESCRIPTORS, PreferenceStore

__all__ = ["PreferencesService", "parse_pairs", "default_service"]

VERBS = ("status", "list", "show", "like", "dislike", "record",
         "rank", "signals", "learn", "clear")


def parse_pairs(fields: list[str]) -> dict[str, Any] | None:
    """``axis:value`` fields -> item dict (repeat axis -> list)."""
    if isinstance(fields, str) or not isinstance(
            fields, (list, tuple)):
        return None
    item: dict[str, Any] = {}
    for field in fields:
        if not isinstance(field, str) or ":" not in field:
            return None
        axis, _, value = field.partition(":")
        axis, value = axis.strip().lower(), value.strip()
        if not axis or not value:
            return None
        if axis in item:
            current = item[axis]
            item[axis] = [*current, value] if isinstance(current, list) \
                else [current, value]
        else:
            item[axis] = value
    return item


def _frame(title: str, lines: list[str]) -> str:
    bar = "─" * max(12, min(44, len(title) + 6))
    return "\n".join([f"╭─ 🎚 {title}", *lines, f"╰{bar}"])


class PreferencesService:
    """Learned taste: teach it, inspect it, rank with it."""

    def __init__(self, store: PreferenceStore | None = None, *,
                 path: str | None = None,
                 person_id: str = DEFAULT_PERSON_ID) -> None:
        """Taste for one person (default the owner).

        ``person_id`` scopes every read and write: a member's
        signals and weights live under their own person id and
        never pollute the owner's (profile-runtime Track B).
        """
        ensure_domain_adapters()
        # Fail-closed scoping: an explicitly blank or non-string
        # person id is refused by name, never silently folded
        # into the owner (that would leak one person's taste
        # into another's).  Only None means the owner default.
        if person_id is None:
            person_id = DEFAULT_PERSON_ID
        if not isinstance(person_id, str) or not person_id.strip():
            raise ValueError(
                "person_id must be a non-blank string")
        self.person_id = person_id.strip()
        if store is not None:
            self.store = store
            self.path = getattr(store, "path", None)
        else:
            if path is not None and (not isinstance(path, str)
                                     or not path.strip()):
                raise ValueError(
                    "path must be a non-blank string")
            resolved = path or str(config.store_path())
            if resolved != ":memory:" and not resolved.endswith(".json"):
                from pathlib import Path
                Path(resolved).parent.mkdir(parents=True, exist_ok=True)
            self.store = PreferenceStore(resolved)
            self.path = resolved

    # ── helpers ──────────────────────────────────────────────────
    @staticmethod
    def _domain(domain: Any) -> str:
        """A domain ref as text; garbage types read as unknown,
        never crash on ``.strip`` and never echo back."""
        return domain.strip().lower() \
            if isinstance(domain, str) else ""

    def _unknown_domain(self, domain: str) -> dict[str, Any]:
        return {"ok": False,
                "error": "unknown domain — known: "
                         + ", ".join(sorted(DOMAIN_DESCRIPTORS)),
                "domains": sorted(DOMAIN_DESCRIPTORS)}

    def _domain_summary(self, domain: str,
                        signal_count: int | None = None
                        ) -> dict[str, Any]:
        weights = self.store.get_weights(domain, self.person_id)
        learned = {axis: {v: w for v, w in bucket.items() if w != 0.0}
                   for axis, bucket in weights.items()}
        learned = {a: b for a, b in learned.items() if b}
        return {
            "domain": domain,
            "axes": list(DOMAIN_DESCRIPTORS[domain]["axes"]),
            "description": DOMAIN_DESCRIPTORS[domain].get("description", ""),
            "learned_weights": sum(len(b) for b in learned.values()),
            # One grouped count for the whole status frame, not a
            # full signal-log load per domain.
            "signals": (signal_count if signal_count is not None
                        else self.store.signal_counts(
                            self.person_id).get(domain, 0)),
            "weights": learned,
        }

    # ── verbs ────────────────────────────────────────────────────
    def status(self) -> dict[str, Any]:
        counts = self.store.signal_counts(self.person_id)
        domains = [self._domain_summary(d, counts.get(d, 0))
                   for d in sorted(DOMAIN_DESCRIPTORS)]
        total_weights = sum(d["learned_weights"] for d in domains)
        total_signals = sum(d["signals"] for d in domains)
        lines = [
            f"│ store: {self.path or ':memory:'}",
            f"│ learned: {total_weights} weight(s) from "
            f"{total_signals} signal(s) across {len(domains)} domain(s)",
            f"│ reader: mode={config.reader_mode()} "
            f"weight={config.reader_weight():g} "
            f"(music + search ranking read this)",
            f"│ signals: approve +{config.approve_weight():g} · "
            f"disapprove -{config.disapprove_weight():g}",
            f"│ adapters: {', '.join(list_adapters())}",
        ]
        if not total_weights:
            lines.append("│ nothing learned yet — teach it:")
            lines.append("│   `/prefs like music | genre:afrobeats`")
        lines.append("│   `/prefs list` · `/prefs show music` · "
                     "`nm prefs status`")
        return {
            "ok": True, "store": self.path,
            "learned_weights": total_weights, "signals": total_signals,
            "reader_mode": config.reader_mode(),
            "reader_weight": config.reader_weight(),
            "approve_weight": config.approve_weight(),
            "disapprove_weight": config.disapprove_weight(),
            "adapters": list_adapters(),
            "domains": domains,
            "text": _frame("preferences · status", lines),
            "buttons": [
                {"label": "🎚 All domains", "command": "/prefs list"},
                {"label": "🎵 Music taste", "command": "/prefs show music"},
                {"label": "🔎 Search taste", "command": "/prefs show search"},
            ],
        }

    def list_domains(self) -> dict[str, Any]:
        counts = self.store.signal_counts(self.person_id)
        domains = [self._domain_summary(d, counts.get(d, 0))
                   for d in sorted(DOMAIN_DESCRIPTORS)]
        lines = []
        for entry in domains:
            lines.append(
                f"│ {entry['domain']:<8} {entry['learned_weights']} "
                f"learned · {entry['signals']} signal(s) · axes: "
                + ", ".join(entry["axes"]))
            lines.append(f"│   `/prefs show {entry['domain']}`")
        if not any(d["learned_weights"] for d in domains):
            lines.append("│ no learned weights yet — "
                         "`/prefs like <domain> | axis:value ...`")
        return {"ok": True, "domains": domains,
                "text": _frame("preferences · domains", lines),
                "buttons": [{"label": f"🎚 {d['domain']}",
                             "command": f"/prefs show {d['domain']}"}
                            for d in domains]}

    def show(self, domain: str) -> dict[str, Any]:
        domain = self._domain(domain)
        if domain not in DOMAIN_DESCRIPTORS:
            return self._unknown_domain(domain)
        summary = self._domain_summary(domain)
        lines = [f"│ axes: {', '.join(summary['axes'])}"]
        shown = False
        for axis in summary["axes"]:
            for value, weight in sorted(
                    summary["weights"].get(axis, {}).items(),
                    key=lambda kv: -kv[1]):
                mark = "♥" if weight > 0 else "✕"
                lines.append(f"│ {mark} {axis}:{value} {weight:+.2f}")
                shown = True
        if not shown:
            lines.append("│ no learned weights yet — teach it:")
            lines.append(f"│   `/prefs like {domain} | "
                         f"{summary['axes'][0]}:<value>`")
        lines.append(f"│   `/prefs signals {domain}` · "
                     f"`/prefs rank {domain} | a={summary['axes'][0]}:x "
                     f"| b={summary['axes'][0]}:y`")
        return {"ok": True, **summary,
                "text": _frame(f"preferences · {domain}", lines),
                "buttons": [
                    {"label": f"♥ Like {domain}",
                     "command": f"/prefs like {domain} | "
                                f"{summary['axes'][0]}:"},
                    {"label": f"🧾 {domain} signals",
                     "command": f"/prefs signals {domain}"},
                    {"label": "🎚 All domains", "command": "/prefs list"},
                ]}

    def record(self, domain: str, item: Any, approve: bool, *,
               source: str = "service") -> dict[str, Any]:
        domain = self._domain(domain)
        if domain not in DOMAIN_DESCRIPTORS:
            return self._unknown_domain(domain)
        if not isinstance(item, dict) or not item:
            return {"ok": False,
                    "error": "item must be a non-empty dict of "
                             "axis:value pairs or a consumer item shape"}
        if not isinstance(approve, bool):
            # "false" is truthy in Python — a string verdict must
            # never teach the store the opposite of what was said.
            return {"ok": False,
                    "error": "approve must be a boolean"}
        if not isinstance(source, str) or not source.strip():
            return {"ok": False,
                    "error": "source must be a non-blank string"}
        result = record_signal(self.store, domain, item, approve,
                               source=source, person_id=self.person_id)
        verb = "approve" if approve else "disapprove"
        lines = [f"│ {verb} ({result['delta']:+.2f}) · {domain} · "
                 f"source: {source}"]
        for axis, values in sorted(result.get("updates", {}).items()):
            for value, weight in sorted(values.items()):
                lines.append(f"│   {axis}:{value} now {weight:+.2f}")
        if not result.get("updates"):
            lines.append("│ no known axes on that item — signal logged, "
                         "nothing learned (honest no-op)")
            lines.append(f"│ axes for {domain}: "
                         + ", ".join(DOMAIN_DESCRIPTORS[domain]["axes"]))
        lines.append(f"│   `/prefs show {domain}`")
        return {"ok": bool(result.get("recorded")), **result,
                "text": _frame(f"preferences · {verb}", lines),
                "buttons": [{"label": f"🎚 {domain} taste",
                             "command": f"/prefs show {domain}"}]}

    def like(self, domain: str, item: Any, *,
             source: str = "service") -> dict[str, Any]:
        return self.record(domain, item, True, source=source)

    def dislike(self, domain: str, item: Any, *,
                source: str = "service") -> dict[str, Any]:
        return self.record(domain, item, False, source=source)

    def rank(self, domain: str, candidates: list[Any], *,
             limit: int = 0) -> dict[str, Any]:
        """Rank supplied candidates by learned taste (never invents)."""
        domain = self._domain(domain)
        if domain not in DOMAIN_DESCRIPTORS:
            return self._unknown_domain(domain)
        if isinstance(candidates, str) or not isinstance(
                candidates, (list, tuple)):
            return {"ok": False,
                    "error": "candidates must be a list, "
                             "not a bare string"}
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            return {"ok": False,
                    "error": "limit must be an integer >= 0 "
                             "(0 = configured/unlimited)"}
        rows = suggest(self.store, domain, list(candidates),
                       person_id=self.person_id)
        effective = limit or config.rank_limit()
        shown = rows[:effective] if effective > 0 else rows
        lines = []
        for position, row in enumerate(shown, 1):
            item = row["item"]
            label = ""
            if isinstance(item, dict):
                label = str(item.get("title") or item.get("label")
                            or item.get("name") or "")
            label = label or str(item)[:60]
            lines.append(f"│ {position}. {label} — {row['score']:+.2f}")
        if not rows:
            lines.append("│ no candidates supplied — nothing ranked, "
                         "nothing invented")
        lines.append(f"│   `/prefs show {domain}`")
        return {"ok": True, "domain": domain, "ranked": shown,
                "total": len(rows),
                "text": _frame(f"preferences · rank {domain}", lines),
                "buttons": [{"label": f"🎚 {domain} taste",
                             "command": f"/prefs show {domain}"}]}

    def signals(self, domain: str = "", *, limit: int = 0) -> dict[str, Any]:
        domain = self._domain(domain)
        if domain and domain not in DOMAIN_DESCRIPTORS:
            return self._unknown_domain(domain)
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            return {"ok": False,
                    "error": "limit must be an integer >= 0 "
                             "(0 = configured/unlimited)"}
        rows = self.store.signals(domain or None,
                                   person_id=self.person_id)
        effective = limit or config.signals_limit()
        shown = rows[-effective:] if effective > 0 else rows
        lines = [f"│ {len(rows)} signal(s)"
                 + (f" · {domain}" if domain else " · all domains")]
        for row in reversed(shown):
            when = datetime.datetime.fromtimestamp(
                float(row.get("created_at") or 0),
                tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            verdict = "♥ approve" if row.get("approve") else "✕ disapprove"
            lines.append(f"│ {when} · {row.get('domain', '')} · {verdict} "
                         f"{float(row.get('delta') or 0):+.2f} "
                         f"[{row.get('source', '')}] {row.get('item')}")
        if not rows:
            lines.append("│ no signals yet — `/prefs like music | "
                         "genre:afrobeats` teaches it")
        return {"ok": True, "domain": domain or None,
                "signals": shown, "total": len(rows),
                "text": _frame("preferences · signals", lines),
                "buttons": [{"label": "🎚 All domains",
                             "command": "/prefs list"}]}

    def learn(self, entries: list[Any] | Any | None = None) -> dict[str, Any]:
        """Learn from representation-ledger entries (or the live ledger)."""
        if entries is not None and (isinstance(entries, str)
                                    or not isinstance(
                                        entries, (list, tuple))):
            return {"ok": False,
                    "error": "entries must be a list of ledger "
                             "entries, not a bare string",
                    "recorded": 0, "skipped": 0}
        if entries is None:
            try:
                from ..cognition.representation import _ledger_for
                ledger = _ledger_for(None)
                entries = ledger.recent(limit=0) \
                    if _accepts_unlimited(ledger) else ledger.recent(limit=1000)
            except Exception:  # noqa: BLE001 - honest unavailable
                return {"ok": False,
                        "error": "representation ledger unavailable",
                        "recorded": 0, "skipped": 0}
        result = learn_from_representation(self.store, entries,
                                           person_id=self.person_id)
        lines = [f"│ recorded {result['recorded']} · "
                 f"skipped {result['skipped']}"]
        if not result["recorded"]:
            lines.append("│ nothing carried a preference domain + owner "
                         "feedback yet — the ledger only teaches once "
                         "actions carry metadata.domain and feedback")
        lines.append("│   `/prefs list`")
        return {"ok": True, **result,
                "text": _frame("preferences · learn", lines),
                "buttons": [{"label": "🎚 All domains",
                             "command": "/prefs list"}]}

    def clear(self, domain: str) -> dict[str, Any]:
        domain = self._domain(domain)
        if domain not in DOMAIN_DESCRIPTORS:
            return self._unknown_domain(domain)
        removed = self.store.clear_domain(domain, self.person_id)
        return {"ok": True, "domain": domain, "removed": removed,
                "text": _frame(f"preferences · clear {domain}", [
                    f"│ erased {removed['weights']} weight(s) and "
                    f"{removed['signals']} signal(s) — {domain} taste "
                    "starts from zero again",
                    f"│   `/prefs show {domain}`"]),
                "buttons": [{"label": f"🎚 {domain} taste",
                             "command": f"/prefs show {domain}"}]}

    def reader_rank(self, domain: str, candidates: list[Any],
                    **kwargs: Any) -> list[Any]:
        """The reader hook, exposed for consumers holding a service."""
        return rank_candidates(domain, candidates, store=self.store,
                               person_id=self.person_id, **kwargs)


def _accepts_unlimited(ledger: Any) -> bool:
    """True when ``ledger.recent(limit=0)`` means unlimited, not empty.

    Probed conservatively: only an explicit attribute opts in, so the
    historic bounded read stays the default on unknown ledgers.
    """
    return bool(getattr(ledger, "recent_limit_zero_is_unlimited", False))


def default_service() -> PreferencesService:
    """Service on the shared durable store (creates it on first use)."""
    return PreferencesService()
