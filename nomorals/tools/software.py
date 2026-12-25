"""Software tool: ``software_alternatives`` — the brain's alternatives.

Devon asks "what are the alternatives to X" and gets a ranked list
with the reason each one matches (license, platform, shared task,
crowd likes where the live site carried them). The tool is a thin
surface over :mod:`nomorals.sources.software`; the organ owns the
catalogue, the live fetch, and the ranking.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..sources.software import AlternativeToSource, SoftwareCatalog

__all__ = ["register"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home", None)
    if home:
        return str(home)
    home_path = getattr(settings, "home_path", None)
    if home_path:
        return str(Path(home_path))
    return None


def register(registry: Any) -> None:
    """Attach the ``software_alternatives`` tool to a registry."""
    context = registry.context

    @registry.register(
        "software_alternatives",
        description=(
            "Find software alternatives to a named app (AlternativeTo "
            "crowd-ranked catalogue, grown by live fetch, seeded so it "
            "answers offline too). Devon herself goes first where she "
            "does the same job. software=<app name>; platform=<linux|"
            "windows|mac|online|...> filters by platform; license_tier="
            "<free|freemium|paid|...> filters by license; open_source="
            "true|false filters to open-source only; limit caps results. "
            "Returns ranked alternatives with the reason each matches "
            "(license, platform, shared task, likes where the live site "
            "carried them)."
        ),
        capability=Capability.NET_OUT,
    )
    def software_alternatives_tool(
        software: str = "", platform: str = "", license_tier: str = "",
        open_source: bool | None = None, limit: int = 10,
    ) -> dict[str, Any]:
        if not software or not str(software).strip():
            raise ValueError("software_alternatives needs a software name")
        home = _home_from_context(context)
        catalog = SoftwareCatalog(home)
        source = AlternativeToSource(catalog=catalog)
        results = source.alternatives(
            str(software).strip(),
            platform=platform.strip() or None,
            license_tier=license_tier.strip() or None,
            open_source=open_source, limit=limit)
        return {
            "ok": True,
            "software": str(software).strip(),
            "source": "alternativeto",
            "results": [
                {
                    "name": r.name, "slug": r.slug, "url": r.url,
                    "license_tier": r.license_tier,
                    "open_source": r.open_source,
                    "license_id": r.license_id,
                    "categories": list(r.categories),
                    "platforms": list(r.platforms),
                    "likes": r.likes, "is_devon": r.is_devon,
                    "reason": r.reason,
                    "description": r.description,
                }
                for r in results
            ],
        }


# --- Wave 147: composed parity query ---
SOFTWARE_QUERY_ACTIONS = ("status", "home", "actions", "catalogue",
                          "record", "alternatives", "search",
                          "platforms", "categories", "licenses",
                          "health", "refresh")
_SQ_WRITES = ("refresh",)
_SQ_SOURCE = ("software organ exactly (nomorals.sources.software "
              "SoftwareCatalog + AlternativeToSource over "
              "AlternativeTo alternativeto.net); catalogue reads "
              "are seeds+merged records named per record, crowd "
              "likes only where a live record carried them, "
              "Devon herself first where she does the same job")
_SQ_CATALOGUE = (
    {"name": "catalogue", "action": "catalogue",
     "does": "every known app paged, filter platform/license/"
             "open-source/category"},
    {"name": "record", "action": "record",
     "does": "one app's full catalogue record by name or slug"},
    {"name": "alternatives", "action": "alternatives",
     "does": "ranked alternatives from the catalogue, reasons "
             "named, no network"},
    {"name": "search", "action": "search",
     "does": "catalogue substring search over name/description/"
             "categories, paged"},
    {"name": "platforms", "action": "platforms",
     "does": "platforms in the catalogue with app counts, paged"},
    {"name": "categories", "action": "categories",
     "does": "categories in the catalogue with app counts, paged"},
    {"name": "licenses", "action": "licenses",
     "does": "license tiers in the catalogue with counts, paged"},
    {"name": "health", "action": "health",
     "does": "catalogue census, edges, recovery, save state"},
    {"name": "refresh", "action": "refresh",
     "does": "live AlternativeTo fetch for one app, merged into "
             "the catalogue, ranked alternatives back (POST)"},
)


def _sq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _SQ_SOURCE, **extra}


def _sq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _sq_row(rec):
    row = rec.to_dict()
    row["reason"] = getattr(rec, "reason", "") or ""
    return row


def software_query(action="status", *, limit=20, offset=0, target="",
                   platform="", license_tier="", category="",
                   open_source=None, catalog=None, source=None,
                   context=None):
    """Composed surface over the software organ exactly; validation
    before any catalogue/network touch, no second store or parser.
    Catalogue reads never touch the network; refresh is the live
    fetch+merge, so the endpoint keeps it POST-only."""
    from ..sources.software import LICENSE_TIERS
    action = str(action or "status").strip().lower()
    if action not in SOFTWARE_QUERY_ACTIONS:
        return _sq_err(
            f"unknown software action {action!r} — one of "
            f"{', '.join(SOFTWARE_QUERY_ACTIONS)}", action=action)
    for name, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _sq_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _sq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for name, v in (("target", target), ("platform", platform),
                    ("license_tier", license_tier),
                    ("category", category)):
        if not isinstance(v, str):
            return _sq_err(f"{name} must be a string", action=action)
    if open_source is not None and not isinstance(open_source, bool):
        return _sq_err("open_source must be true, false, or unset",
                       action=action)
    tier = license_tier.strip()
    if tier and tier.lower() not in {t.lower()
                                     for t in LICENSE_TIERS}:
        return _sq_err(
            f"license_tier must be one of {', '.join(LICENSE_TIERS)}",
            action=action)
    tier = next((t for t in LICENSE_TIERS
                 if t.lower() == tier.lower()), "")
    if action in ("record", "alternatives", "search", "refresh") \
            and not target.strip():
        return _sq_err(f"{action} needs an app name (target)",
                       action=action)
    if catalog is not None and not hasattr(catalog, "records"):
        return _sq_err("catalog must be a SoftwareCatalog",
                       action=action)
    if source is not None and not hasattr(source, "alternatives"):
        return _sq_err("source must be an AlternativeToSource",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(SOFTWARE_QUERY_ACTIONS),
            "source": _SQ_SOURCE, "write": action in _SQ_WRITES}
    try:
        if action in ("home", "actions"):
            page, meta = _sq_page(
                [dict(s) for s in _SQ_CATALOGUE], limit, offset)
            return {**base, "catalogue": page, **meta,
                    "writes": list(_SQ_WRITES),
                    "license_tiers": list(LICENSE_TIERS)}
        cat = catalog
        if cat is None and source is not None:
            cat = getattr(source, "catalog", None)
        if cat is None:
            cat = SoftwareCatalog(_home_from_context(context))
        records = list(cat.records.values())
        if action == "health":
            return {**base, "health": cat.health()}
        if action in ("platforms", "categories", "licenses"):
            field = {"platforms": "platforms",
                     "categories": "categories"}.get(action)
            counts = {}
            for rec in records:
                values = (getattr(rec, field) if field
                          else [rec.license_tier] if rec.license_tier
                          else [])
                for value in values:
                    counts[value] = counts.get(value, 0) + 1
            rows = [{action[:-1]: k, "apps": v}
                    for k, v in sorted(counts.items(),
                                       key=lambda kv: (-kv[1],
                                                       kv[0].lower()))]
            page, meta = _sq_page(rows, limit, offset)
            return {**base, action: page, **meta}
        if action in ("status", "catalogue", "search"):
            rows = records
            if action == "search":
                needle = target.strip().lower()
                rows = [r for r in rows
                        if needle in r.name.lower()
                        or needle in (r.description or "").lower()
                        or any(needle in c.lower()
                               for c in r.categories)]
            if platform.strip():
                want = platform.strip().lower()
                rows = [r for r in rows if any(
                    want == p.lower() or want in p.lower()
                    for p in r.platforms)]
            if tier:
                rows = [r for r in rows
                        if r.license_tier.lower() == tier.lower()]
            if category.strip():
                want = category.strip().lower()
                rows = [r for r in rows if any(
                    want in c.lower() for c in r.categories)]
            if open_source is not None:
                rows = [r for r in rows
                        if r.open_source == open_source]
            rows = sorted(rows, key=lambda r: r.name.lower())
            page, meta = _sq_page([_sq_row(r) for r in rows],
                                  limit, offset)
            result = {**base, "apps": page, **meta}
            if action == "status":
                result["health"] = cat.health()
                result["catalogue"] = [dict(s)
                                       for s in _SQ_CATALOGUE]
            if action == "search":
                result["query"] = target.strip()
            return result
        if action == "refresh":
            src = source or AlternativeToSource(catalog=cat)
            found = src.alternatives(
                target.strip(),
                platform=platform.strip() or None,
                license_tier=tier or None,
                open_source=open_source,
                limit=10 ** 9)
            if not found:
                return _sq_err(
                    f"no alternatives to {target.strip()!r} found "
                    "live or in the catalogue — try the full name",
                    kind="not_found", action=action)
            page, meta = _sq_page([_sq_row(r) for r in found],
                                  limit, offset)
            return {**base, "alternatives": page, **meta,
                    "software": target.strip(),
                    "provenance": "alternativeto live fetch merged "
                                  "into the catalogue"}
        # record / alternatives: catalogue-only, seed aliases via
        # the organ resolver with a dead fetcher — never network.
        from ..sources.software import resolve_slug
        slug = resolve_slug(target.strip(), fetcher=lambda url: "")
        rec = cat.record(slug) if slug else None
        if rec is None:
            slug = slug or ""
            rec = next((r for r in records
                        if r.name.lower()
                        == target.strip().lower()), None)
            if rec is not None:
                slug = rec.slug
        if action == "record":
            if rec is None:
                return _sq_err(
                    f"no app named {target.strip()!r} in the "
                    "catalogue — refresh it live (POST) or search",
                    kind="not_found", action=action)
            return {**base, "record": _sq_row(rec)}
        if not records:
            return _sq_err("the software catalogue is empty",
                           kind="unavailable", action=action)
        if rec is None and not slug:
            return _sq_err(
                f"no app named {target.strip()!r} in the catalogue "
                "— refresh it live (POST) or search",
                kind="not_found", action=action)
        found = cat.alternatives_for(
            slug, platform=platform.strip() or None,
            license_tier=tier or None, open_source=open_source,
            limit=10 ** 9)
        page, meta = _sq_page([_sq_row(r) for r in found],
                              limit, offset)
        return {**base, "alternatives": page, **meta,
                "software": rec.name if rec else target.strip(),
                "slug": slug,
                "provenance": "catalogue (seeds + merged live "
                              "records), no network this read"}
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _sq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_software_query(out):
    if not out.get("ok"):
        return f"Software: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "actions"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["catalogue"])
    if a == "health":
        h = out["health"]
        return (f"Software catalogue: {h.get('records', 0)} apps, "
                f"{h.get('edges', 0)} alternative links, "
                f"{h.get('open_source', 0)} open source "
                f"({h.get('status', 'ok')}).")
    if a in ("platforms", "categories", "licenses"):
        key = a[:-1]
        return "\n".join(f"{r[key]}: {r['apps']} app(s)"
                         for r in out[a]) or f"No {a} catalogued."
    if a == "record":
        r = out["record"]
        bits = [b for b in (r.get("license_tier"),
                            ", ".join(r.get("platforms") or []),
                            ", ".join(r.get("categories") or []))
                if b]
        lines = [f"{r['name']} — {' · '.join(bits) or 'listed'}"]
        if r.get("description"):
            lines.append(r["description"])
        if r.get("url"):
            lines.append(r["url"])
        lines.append(f"Source: {r.get('source') or 'catalogue'}")
        return "\n".join(lines)
    if a in ("alternatives", "refresh"):
        if not out["alternatives"]:
            return (f"No alternatives to {out.get('software')} "
                    "match those filters in the catalogue.")
        lines = [f"Alternatives to {out.get('software')}:"]
        for i, r in enumerate(out["alternatives"], 1):
            lines.append(f"{i}. {r['name']}"
                         + (f" — {r['reason']}"
                            if r.get("reason") else ""))
            if r.get("url"):
                lines.append(f"   {r['url']}")
        lines.append(f"Source: {out.get('provenance')}; "
                     "rank by AlternativeTo crowd likes where "
                     "carried, Devon herself first.")
        return "\n".join(lines)
    lines = []
    if a == "status":
        h = out.get("health") or {}
        lines.append(f"{h.get('records', out.get('total', 0))} "
                     "app(s) in the software catalogue")
    for r in out.get("apps") or []:
        bits = [b for b in (r.get("license_tier"),
                            ", ".join((r.get("platforms")
                                       or [])[:3])) if b]
        lines.append(f"• {r['name']}"
                     + (f" — {' · '.join(bits)}" if bits else ""))
    return "\n".join(lines) or "No apps match."
