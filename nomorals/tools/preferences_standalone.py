"""Preferences brain tool: the ``preferences`` surface over the service.

Devon's learned cross-domain taste (music / media / search / books /
food / travel / games / news): teach it with like/dislike/record,
inspect it with status/list/show/signals, rank supplied candidates
with it, pull owner feedback from the representation ledger with
learn, erase one domain with clear.  The same weights are read back
by music version choice and federated search ranking
(``NM_PREFS_READER_MODE=boost|filter|off``), so what Devon learns
here visibly moves real rankings.

Wiring (shared files, integrator): register this module wherever the
other ``nomorals/tools/*.py`` ``register(registry)`` functions are
collected — see docs/HEALTH_LIFE_PEOPLE.md.
"""

from __future__ import annotations

import json
from typing import Any


def _parse_item(pairs: str, item_json: str) -> dict[str, Any] | None:
    if item_json.strip():
        try:
            parsed = json.loads(item_json)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    if pairs.strip():
        from ..preferences.service import parse_pairs

        fields = [f.strip() for f in pairs.replace("|", ",").split(",")
                  if f.strip()]
        return parse_pairs(fields)
    return None


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "preferences",
        description=(
            "Devon's learned cross-domain taste (music/media/search/"
            "books/food/travel/games/news). action='status'|'list' "
            "shows what is learned; 'show' one domain's weights; "
            "'like'/'dislike'/'record' teach it (domain + pairs like "
            "'genre:afrobeats,era:2010s' or item_json; record takes "
            "approve=true/false and a source); 'rank' orders supplied "
            "candidates_json by learned taste; 'signals' is the audit "
            "log; 'learn' pulls owner feedback from the representation "
            "ledger; 'clear' erases one domain. Learned weights are "
            "read back by music version choice and federated search "
            "ranking (NM_PREFS_READER_MODE=boost|filter|off)."
        ),
        capability=Capability.MEM_WRITE,
        result_protocol="dict_ok",
    )
    def preferences(action: str = "status", *, domain: str = "",
                    pairs: str = "", item_json: str = "",
                    candidates_json: str = "", approve: bool = True,
                    source: str = "brain", limit: int = 0) -> dict[str, Any]:
        from ..preferences.service import PreferencesService

        service = PreferencesService()
        verb = (action or "status").strip().lower()
        try:
            if verb == "status":
                return service.status()
            if verb == "list":
                return service.list_domains()
            if verb == "show":
                return service.show(domain)
            if verb in ("like", "dislike", "record"):
                item = _parse_item(pairs, item_json)
                if item is None:
                    return {"ok": False,
                            "error": "give pairs='axis:value,...' or "
                                     "item_json='{...}'"}
                verdict = verb == "like" or (verb == "record" and approve)
                return service.record(domain, item, verdict, source=source)
            if verb == "rank":
                try:
                    candidates = json.loads(candidates_json or "[]")
                except ValueError:
                    return {"ok": False,
                            "error": "candidates_json must be a JSON list"}
                if not isinstance(candidates, list):
                    return {"ok": False,
                            "error": "candidates_json must be a JSON list"}
                return service.rank(domain, candidates, limit=int(limit or 0))
            if verb == "signals":
                return service.signals(domain, limit=int(limit or 0))
            if verb == "learn":
                return service.learn()
            if verb == "clear":
                return service.clear(domain)
            return {"ok": False,
                    "error": f"unknown preferences action {action!r} — "
                             "status|list|show|like|dislike|record|rank|"
                             "signals|learn|clear"}
        finally:
            service.store.close()
