"""i18n — the catalog organ as an agent tool.

Devon looks up, switches and checks locales through her own tool
loop instead of only benefiting passively where group surfaces
render catalogs.  One tool, action-dispatched, over
:mod:`nomorals.i18n`: the organ owns catalogs, plurals, fallback
and the formatting rung; this module is only the surface.

``action=translate`` renders one catalog key in a locale and names
the locale that actually served it (a key no catalog carries
renders as its English source string and says so — a translation
is never invented).  ``action=locales`` lists the catalog locales
with coverage; ``action=check`` runs the checker gate;
``action=format`` renders a number/date/currency/percent in a
locale's shape; ``action=plural`` picks the CLDR form for a count;
``action=bridge`` maps a family region pack to i18n locales + the
translation-ladder code for each; ``action=mt`` reports the
ladder's code for a locale, or that the ladder has none.

Machine translation itself stays on the ``translate`` tool and
the ``llm`` ladder — catalogs are pinned data, never a runtime
service.
"""

from __future__ import annotations

from typing import Any

from ..core.errors import ToolError
from ..core.policy import Capability

__all__ = ["register"]


def register(registry: Any) -> None:
    @registry.register(
        "i18n",
        description=(
            "Catalog translations, plurals and locale formatting. "
            "action: translate (key, locale, count, params) | locales "
            "| check (checker gate + completeness) | batch (jobs/keys, "
            "parallel lanes) | health | stats (metrics + learning) "
            "| format (kind="
            "number|date|currency|percent, value, locale) | plural "
            "(key, locale, count) | bridge (pack=ng|gh|…) | mt "
            "(locale -> translation-ladder code). A key no catalog "
            "carries renders as its English source string and says "
            "so — translations are never invented."
        ),
        capability=Capability.MODEL_CALL,
        annotations={"destructive": False, "idempotent": True,
                     "read_only": True, "open_world": False},
        examples=[
            "i18n(action=\"translate\", key=\"Welcome to **{group}**!\", "
            "locale=\"yo\", group=\"Lagos\")",
            "i18n(action=\"locales\")",
            "i18n(action=\"format\", kind=\"number\", value=1234567.89, "
            "locale=\"de\")",
            "i18n(action=\"check\")",
        ],
    )
    def i18n(action: str = "locales", **kw: Any) -> dict[str, Any]:
        from ..i18n import (
            check_catalogs,
            default_translator,
            i18n_health,
            learning_stats,
            load_catalogs_cached,
            metrics,
        )
        from ..i18n.format import (
            format_currency,
            format_date,
            format_number,
            format_percent,
        )

        verb = (action or "locales").lower()
        if verb == "locales":
            catalogs = load_catalogs_cached()
            return {"locales": catalogs.locales(),
                    "completeness": catalogs.completeness()}
        if verb == "translate":
            key = str(kw.get("key", ""))
            if not key:
                raise ToolError("i18n translate needs key=")
            locale = str(kw.get("locale", "") or "en")
            count = kw.get("count")
            params = {k: v for k, v in kw.items()
                      if k not in ("key", "locale", "count", "action")}
            tr = default_translator().translate_detailed(
                key, locale, count=count, **params)
            return tr.to_dict()
        if verb == "plural":
            from ..i18n.plural import plural_category

            key = str(kw.get("key", ""))
            locale = str(kw.get("locale", "") or "en")
            count = kw.get("count")
            if not key or count is None:
                raise ToolError(
                    "i18n plural needs key= and count=")
            tr = default_translator().translate_detailed(
                key, locale, count=count)
            return {**tr.to_dict(),
                    "category": plural_category(locale, float(count))}
        if verb == "check":
            report = check_catalogs()
            return {"ok": report.ok, "issues": report.issues,
                    "completeness": report.completeness,
                    "locales": report.locales,
                    "elapsed_s": report.elapsed_s,
                    "workers": report.workers}
        if verb == "health":
            health = i18n_health()
            return {"ok": health["status"] != "degraded",
                    "health": health}
        if verb == "stats":
            return {"ok": True, "metrics": metrics(),
                    "learning": learning_stats(),
                    "translator": default_translator().stats()}
        if verb == "batch":
            jobs = kw.get("jobs")
            if not jobs:
                keys = kw.get("keys") or []
                locale = str(kw.get("locale", "") or "en")
                jobs = [{"key": key, "locale": locale}
                        for key in keys]
            if not jobs:
                raise ToolError(
                    "i18n batch needs jobs=[{key, locale, ...}] "
                    "or keys=[...] with locale=")
            workers = kw.get("workers")
            return default_translator().translate_batch(
                jobs, workers=(int(workers)
                               if workers is not None else None))
        if verb == "format":
            kind = str(kw.get("kind", "number")).lower()
            locale = str(kw.get("locale", "") or "en")
            value = kw.get("value")
            if value is None:
                raise ToolError("i18n format needs value=")
            if kind == "number":
                decimals = kw.get("decimals")
                return {"text": format_number(
                    float(value), locale,
                    decimals=(int(decimals) if decimals is not None
                              else None))}
            if kind == "date":
                return {"text": format_date(
                    str(value), locale,
                    style=str(kw.get("style", "medium")))}
            if kind == "currency":
                return {"text": format_currency(
                    float(value), str(kw.get("currency", "NGN")),
                    locale)}
            if kind == "percent":
                return {"text": format_percent(float(value), locale)}
            raise ToolError(
                "i18n format kind must be number | date | currency "
                "| percent, got " + repr(kind))
        if verb == "bridge":
            from ..i18n.bridge import mt_language_code, pack_locales

            pack = str(kw.get("pack", ""))
            if not pack:
                raise ToolError("i18n bridge needs pack= (e.g. ng)")
            locales = pack_locales(pack)
            return {"pack": pack, "locales": locales,
                    "mt_codes": {loc: mt_language_code(loc)
                                 for loc in locales}}
        if verb == "mt":
            from ..i18n.bridge import mt_language_code

            locale = str(kw.get("locale", ""))
            if not locale:
                raise ToolError("i18n mt needs locale=")
            return {"locale": locale,
                    "mt_code": mt_language_code(locale)}
        raise ToolError(
            "unknown i18n action " + repr(action) + " — translate | "
            "locales | check | batch | health | stats | format | "
            "plural | bridge | mt")
