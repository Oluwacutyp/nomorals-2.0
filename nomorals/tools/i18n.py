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

__all__ = ["register", "i18n_query", "format_i18n_query",
           "I18N_QUERY_ACTIONS"]


def _i18n_organ(action: str = "locales", **kw: Any) -> dict[str, Any]:
    """The catalog organ surface exactly; register + query share it."""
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
        return _i18n_organ(action, **kw)


# --- Wave 145: composed parity query ---
I18N_QUERY_ACTIONS = ("status", "home", "actions", "locales",
                      "translate", "plural", "check", "health",
                      "stats", "batch", "format", "bridge", "mt")
_IQ_KINDS = ("number", "date", "currency", "percent")
_IQ_SOURCE = ("i18n catalog organ exactly (nomorals.tools.i18n over "
              "nomorals.i18n catalogs/plurals/format/bridge); pinned "
              "catalog data offline, served locale + source named, "
              "a translation is never invented")
_IQ_CATALOGUE = (
    {"name": "locales", "action": "locales",
     "does": "catalog locales paged with coverage percent"},
    {"name": "translate", "action": "translate",
     "does": "render one catalog key, served locale named"},
    {"name": "plural", "action": "plural",
     "does": "CLDR plural form for a count"},
    {"name": "format", "action": "format",
     "does": "number/date/currency/percent in a locale's shape"},
    {"name": "check", "action": "check",
     "does": "catalog checker gate, issues paged"},
    {"name": "health", "action": "health",
     "does": "i18n department health"},
    {"name": "stats", "action": "stats",
     "does": "metrics + learning + translator stats"},
    {"name": "batch", "action": "batch",
     "does": "many keys on parallel lanes, results paged (POST)"},
    {"name": "bridge", "action": "bridge",
     "does": "region pack to locales + ladder codes"},
    {"name": "mt", "action": "mt",
     "does": "translation-ladder code for a locale, or none"},
)


def _iq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _IQ_SOURCE, **extra}


def _iq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _iq_num(v):
    import math
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(float(v)))


def i18n_query(action="status", *, limit=20, offset=0, key="",
               locale="", count=None, params=None, kind="number",
               value=None, currency="", style="", decimals=None,
               pack="", keys=None, jobs=None, workers=None,
               organ=None):
    """Composed surface over the i18n organ exactly; validation
    before any catalog touch, no second catalog/translator."""
    action = str(action or "status").strip().lower()
    if action not in I18N_QUERY_ACTIONS:
        return _iq_err(
            f"unknown i18n action {action!r} — one of "
            f"{', '.join(I18N_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _iq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _iq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for n, v in (("key", key), ("locale", locale), ("kind", kind),
                 ("currency", currency), ("style", style),
                 ("pack", pack)):
        if not isinstance(v, str):
            return _iq_err(f"{n} must be a string", action=action)
    kind = kind.strip().lower() or "number"
    if params is not None and not isinstance(params, dict):
        return _iq_err("params must be an object", action=action)
    if count is not None and not _iq_num(count):
        return _iq_err("count must be a finite number", action=action)
    if decimals is not None and (isinstance(decimals, bool)
                                 or not isinstance(decimals, int)
                                 or decimals < 0):
        return _iq_err("decimals must be an integer >= 0",
                       action=action)
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        return _iq_err("workers must be an integer", action=action)
    if action in ("translate", "plural") and not key.strip():
        return _iq_err(f"{action} needs a key", action=action)
    if action == "plural" and count is None:
        return _iq_err("plural needs a count", action=action)
    if action == "format":
        if kind not in _IQ_KINDS:
            return _iq_err(
                f"kind must be one of {', '.join(_IQ_KINDS)}",
                action=action)
        if value is None or value == "":
            return _iq_err("format needs a value", action=action)
        if kind != "date" and not _iq_num(value):
            return _iq_err("value must be a finite number",
                           action=action)
        if kind == "date" and not isinstance(value, str):
            return _iq_err("date value must be a string",
                           action=action)
    if action == "bridge" and not pack.strip():
        return _iq_err("bridge needs a pack (e.g. ng)", action=action)
    if action == "mt" and not locale.strip():
        return _iq_err("mt needs a locale", action=action)
    if action == "batch":
        if jobs is not None and not isinstance(jobs, list):
            return _iq_err("jobs must be a list", action=action)
        if keys is not None and (not isinstance(keys, list)
                                 or not all(isinstance(k, str)
                                            for k in keys)):
            return _iq_err("keys must be a list of strings",
                           action=action)
        if not jobs and not keys:
            return _iq_err("batch needs jobs or keys", action=action)
    if organ is not None and not callable(organ):
        return _iq_err("organ must be callable", action=action)

    run = organ or _i18n_organ
    base = {"ok": True, "action": action,
            "actions": list(I18N_QUERY_ACTIONS), "source": _IQ_SOURCE,
            "write": False}
    try:
        if action in ("home", "actions"):
            page, meta = _iq_page(
                [dict(s) for s in _IQ_CATALOGUE], limit, offset)
            return {**base, "catalogue": page, **meta,
                    "kinds": list(_IQ_KINDS)}
        if action in ("status", "locales"):
            out = run("locales")
            comp = out.get("completeness") or {}
            rows = [{"locale": loc, **(comp.get(loc) or {})}
                    for loc in (out.get("locales") or [])]
            page, meta = _iq_page(rows, limit, offset)
            result = {**base, "locales": page, **meta}
            if action == "status":
                health = run("health")
                result["health"] = health.get("health")
                result["healthy"] = bool(health.get("ok"))
            return result
        if action == "translate":
            out = run("translate", key=key, locale=locale or "en",
                      count=count, **dict(params or {}))
            return {**base, "result": out}
        if action == "plural":
            out = run("plural", key=key, locale=locale or "en",
                      count=count)
            return {**base, "result": out}
        if action == "check":
            out = run("check")
            issues = list(out.get("issues") or [])
            page, meta = _iq_page(issues, limit, offset)
            return {**base, "check_ok": bool(out.get("ok")),
                    "issues": page, **meta,
                    "completeness": out.get("completeness"),
                    "locales": out.get("locales"),
                    "elapsed_s": out.get("elapsed_s"),
                    "workers": out.get("workers")}
        if action == "health":
            out = run("health")
            return {**base, "healthy": bool(out.get("ok")),
                    "health": out.get("health")}
        if action == "stats":
            out = run("stats")
            return {**base,
                    **{k: v for k, v in out.items() if k != "ok"}}
        if action == "batch":
            kw = {"workers": workers} if workers is not None else {}
            if jobs:
                out = run("batch", jobs=jobs, **kw)
            else:
                out = run("batch", keys=keys,
                          locale=locale or "en", **kw)
            page, meta = _iq_page(
                list(out.get("results") or []), limit, offset)
            return {**base, "results": page, **meta,
                    "batch_count": out.get("count"),
                    "batch_ok": out.get("ok"),
                    "failed": out.get("failed"),
                    "workers": out.get("workers"),
                    "elapsed_s": out.get("elapsed_s")}
        if action == "format":
            kw = {"kind": kind, "value": value,
                  "locale": locale or "en"}
            if currency:
                kw["currency"] = currency
            if style:
                kw["style"] = style
            if decimals is not None:
                kw["decimals"] = decimals
            out = run("format", **kw)
            return {**base, "kind": kind,
                    "locale": locale or "en", "text": out.get("text")}
        if action == "bridge":
            out = run("bridge", pack=pack.strip())
            rows = [{"locale": loc,
                     "mt_code": (out.get("mt_codes") or {}).get(loc)}
                    for loc in (out.get("locales") or [])]
            page, meta = _iq_page(rows, limit, offset)
            return {**base, "pack": out.get("pack"),
                    "locales": page, **meta}
        out = run("mt", locale=locale.strip())  # mt
        return {**base, "locale": out.get("locale"),
                "mt_code": out.get("mt_code")}
    except ToolError as exc:
        return _iq_err(str(exc), action=action)
    except ValueError as exc:
        return _iq_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _iq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_i18n_query(out):
    if not out.get("ok"):
        return f"i18n: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "actions"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["catalogue"])
    if a in ("status", "locales"):
        lines = [
            f"{r['locale']}: {r.get('percent', '?')}% "
            f"({r.get('translated', '?')}/{r.get('total', '?')})"
            for r in out["locales"]]
        if a == "status":
            lines.insert(0, f"{out.get('total', 0)} catalog locales; "
                            f"healthy={out.get('healthy')}")
        return "\n".join(lines) or "No catalog locales."
    if a in ("translate", "plural"):
        r = out.get("result") or {}
        extra = (f" [{r['category']}]" if r.get("category") else "")
        return (f"{r.get('text', '')}{extra} "
                f"(served {r.get('served_locale')}, "
                f"{r.get('source')})")
    if a == "check":
        return (f"Catalog check {'ok' if out.get('check_ok') else 'FAILED'}"
                f": {out.get('total', 0)} issue(s)")
    if a == "health":
        return f"i18n health: {out.get('health')}"
    if a == "stats":
        return f"i18n stats: {out.get('metrics')}"
    if a == "batch":
        return "\n".join(
            str(r.get("text") or r.get("error") or r)
            for r in out["results"]) or "No batch results."
    if a == "format":
        return str(out.get("text") or "")
    if a == "bridge":
        return "\n".join(
            f"{r['locale']} → {r.get('mt_code') or 'no ladder code'}"
            for r in out["locales"]) or "No locales for that pack."
    return (f"{out.get('locale')} → "
            f"{out.get('mt_code') or 'no ladder code'}")
