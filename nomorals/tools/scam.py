"""Brain tool ``scam_assess`` — general scam assessment.

Thin surface over :mod:`nomorals.scam.signals` (the one scoring
core). Composition lives here because tools is L4: listing checks
delegate to ``property.scam.check_listing`` and, when link mode is
``feeds``, link evidence delegates to the group scam-link feed
ladder (``social.chat.group_scamlink.check_link``) — the same
feeds group defence uses, merged into the same report. Default
link mode is offline heuristic; no network unless asked/configured.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["SCAM_QUERY_ACTIONS", "composed_assess",
           "format_scam_query", "register", "scam_is_write",
           "scam_query"]


def _check_listing_fn():
    from ..property.scam import check_listing

    return check_listing


def _link_checker():
    from ..social.chat.group_scamlink import check_link

    return check_link


def composed_assess(action: str, text: str = "", *,
                    kind: str = "message",
                    evidence: list[str] | None = None,
                    threshold_mode: str = "",
                    link_mode: str = "",
                    check_listing_fn: Any = None,
                    link_checker: Any = None,
                    **assess_overrides: Any) -> dict[str, Any]:
    """One composed assessment for brain/chat/CLI parity.

    ``action``: assess | listing | status | caps.
    """
    from ..scam.signals import (
        assess,
        assess_listing,
        caps,
        extract_urls,
        merge_link_verdict,
        status,
    )

    if action is not None and not isinstance(action, str):
        raise TypeError("action must be a string")
    action = (action or "assess").strip().lower()
    if action == "status":
        return status()
    if action == "caps":
        return {"ok": True, "action": "caps", **caps()}
    if action not in ("assess", "listing"):
        raise ValueError(
            "scam_assess action must be assess|listing|status|caps")
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not text.strip():
        raise ValueError(f"scam_assess {action} needs text")
    if not isinstance(kind, str) or not kind.strip():
        raise TypeError("kind must be a non-empty string")
    if evidence is not None and (
            isinstance(evidence, (str, bytes))
            or not isinstance(evidence, (list, tuple))
            or not all(isinstance(e, str) for e in evidence)):
        raise TypeError(
            "evidence must be a list of descriptor ids")
    # Unknown modes are refused by name here (and in the organ),
    # never silently defaulted — a caller who asked for feeds
    # must not quietly get heuristic-only.
    from ..scam.signals import LINK_MODES, THRESHOLD_MODES

    options: dict[str, Any] = {}
    if threshold_mode:
        if not isinstance(threshold_mode, str) or \
                threshold_mode.strip().lower() not in \
                (*THRESHOLD_MODES, "custom"):
            raise ValueError(
                f"unknown threshold_mode {threshold_mode!r} "
                "(want corroboration|strict|lenient|custom)")
        options["threshold_mode"] = threshold_mode
    if link_mode:
        if not isinstance(link_mode, str) or \
                link_mode.strip().lower() not in LINK_MODES:
            raise ValueError(
                f"unknown link_mode {link_mode!r} "
                "(want heuristic|feeds|off)")
        options["link_mode"] = link_mode
    # Numeric overrides (review_at/overlap_at/caps…) ride into
    # the organ exactly; unknown names are refused, never dropped.
    _override_names = ("review_at", "suspicious_at", "overlap_at",
                       "max_text_chars", "max_urls", "max_reasons")
    for name_ in assess_overrides:
        if name_ not in _override_names:
            raise TypeError(f"unknown assess override {name_!r}")
    options.update(assess_overrides)
    if action == "listing":
        result = assess_listing(
            text,
            check_listing_fn=check_listing_fn or _check_listing_fn(),
            assess_kwargs=options)
    else:
        result = assess(text, kind=kind or "message",
                        evidence=evidence, **options)
    effective_link_mode = options.get("link_mode") or caps()["link_mode"]
    if effective_link_mode == "feeds":
        checker = link_checker or _link_checker()
        for url in extract_urls(text):
            try:
                verdict = checker(url)
            except Exception as exc:  # noqa: BLE001 — honest unknown
                verdict = {"url": url, "verdict": "unknown",
                           "detail": f"feed check failed: {exc}",
                           "sources": []}
            result = merge_link_verdict(result, verdict)
    result["ok"] = True
    result["action"] = action
    return result


def register(registry: Any) -> None:
    """Attach the ``scam_assess`` tool."""

    @registry.register(
        "scam_assess",
        description=(
            "Assess any message, text, URL or listing for scam "
            "signals: descriptor scoring (urgency, advance-fee, "
            "impersonation, credential/OTP requests, too-good "
            "pricing, off-platform pressure…) plus offline "
            "structural URL checks (lookalike brands, IP hosts, "
            "shorteners). action=assess scores text; action=listing "
            "also runs the property rental checks (delegated); "
            "link_mode=feeds additionally runs the live threat-feed "
            "ladder (urlhaus/ThreatFox/urlscan/DNS/RDAP) on links "
            "in the text; action=status|caps reports sources, "
            "heuristic-vs-verified limits and configurable caps "
            "(NM_SCAM_*, unlimited by default). Heuristic verdicts "
            "are patterns, not proof. action=<assess|listing|"
            "status|caps>; text=<message/url/listing>; "
            "kind=<message|listing|payment|…>; "
            "threshold_mode=<corroboration|strict|lenient>; "
            "link_mode=<heuristic|feeds|off>; "
            "evidence=<descriptor ids already established>."
        ),
        capability=Capability.NET_OUT,
    )
    def scam_assess_tool(action: str = "assess", text: str = "",
                         kind: str = "message",
                         evidence: list[str] | None = None,
                         threshold_mode: str = "",
                         link_mode: str = "") -> dict[str, Any]:
        return composed_assess(
            action, text, kind=kind, evidence=evidence,
            threshold_mode=threshold_mode, link_mode=link_mode)


# ── Wave 194 parity composition ──────────────────────────────────
# One validated query surface over the scam organ for endpoint /
# brain / plain-words parity. No second scorer or store:
# status/home/actions/descriptors/kinds/checks/brands/shorteners/
# thresholds/caps page the organ's own catalogues, assess/listing
# drive composed_assess exactly (property delegation + optional
# feed ladder included), url/urls run its structural URL checks.
# The assessed text/link is an input only, never echoed back;
# every content-bearing action is POST-only so a message or link
# never rides a query string. Heuristic verdicts are patterns,
# not proof — named in every reply.

SCAM_QUERY_ACTIONS = (
    "status", "home", "actions", "descriptors", "kinds",
    "checks", "brands", "shorteners", "thresholds", "caps",
    "assess", "listing", "url", "urls",
)
_SCAM_ALIASES = {"check": "assess", "scan": "assess",
                 "message": "assess", "link": "url",
                 "links": "urls", "signals": "descriptors",
                 "structural": "checks", "catalog": "actions",
                 "catalogue": "actions", "modes": "thresholds",
                 "tlds": "shorteners"}
_SCAM_POST_ONLY = frozenset(("assess", "listing", "url", "urls"))
_SCAM_SOURCE = (
    "Devon scam organ (nomorals.scam.signals — descriptor "
    "token-overlap scoring + offline structural URL checks, "
    "property.scam delegation for listings, group scam-link "
    "feed ladder only when link_mode=feeds; heuristic verdicts "
    "are patterns, not proof, and a clean score does not prove "
    "safety; assessed text/links are inputs only, never echoed)")
_SCAM_DESCRIPTIONS = {
    "status": "organ status + action catalogue",
    "home": "home paths + action catalogue (no store: scoring "
            "is stateless)",
    "actions": "action catalogue, paged",
    "descriptors": "signal descriptors, paged/filterable",
    "kinds": "descriptor kinds with counts, paged",
    "checks": "structural URL checks, paged",
    "brands": "known brands + official domains, paged",
    "shorteners": "link shorteners + suspicious TLDs, paged",
    "thresholds": "threshold modes + link modes, paged",
    "caps": "effective caps/thresholds + env catalogue, paged",
    "assess": "score a message/text for scam signals (POST-only)",
    "listing": "score a listing incl. property checks (POST-only)",
    "url": "structural check of one link (POST-only)",
    "urls": "extract + check every link in a text, paged "
            "(POST-only)",
}
_SCAM_READS = tuple(a for a in SCAM_QUERY_ACTIONS
                    if a not in _SCAM_POST_ONLY)


def scam_is_write(action: Any) -> bool:
    """True when the action is POST-only: it carries a message
    or link that must never ride a query string (and feeds mode
    touches the network)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SCAM_ALIASES.get(act, act) in _SCAM_POST_ONLY


def _scam_err(message: str, kind: str = "bad_input",
              action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message,
            "source": _SCAM_SOURCE}


def _scam_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scam_filter(rows: list[dict[str, Any]], query: str,
                 keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if not query:
        return rows
    needle = query.lower()
    return [row for row in rows
            if needle in " ".join(
                str(row.get(key) or "") for key in keys).lower()]


def scam_query(action: str = "status", *, text: Any = None,
               url: Any = None, kind: Any = None,
               evidence: Any = None, threshold_mode: Any = None,
               link_mode: Any = None, query: str = "",
               review_at: Any = None, suspicious_at: Any = None,
               overlap_at: Any = None, max_text_chars: Any = None,
               max_urls: Any = None, max_reasons: Any = None,
               limit: Any = 20, offset: Any = 0,
               home: Any = None, check_listing_fn: Any = None,
               link_checker: Any = None) -> dict[str, Any]:
    """Compose the scam organ exactly. All validation (unknown
    action/mode/evidence id, bool/non-int paging or caps,
    non-finite or inverted thresholds, overlap outside (0, 1],
    missing text/url, fields that do not belong to the action)
    runs before any scoring or network touch; a link with no
    host is not_found, an organ/feed failure is upstream — never
    a faked verdict. Caps 0 = unlimited. ``limit``/``offset``
    page every list (catalogues, reasons, links) with
    count/total/has_more and no repeat or skip."""
    from ..scam import signals as organ

    if action is not None and not isinstance(action, str):
        return _scam_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SCAM_ALIASES.get(raw, raw)
    if action not in SCAM_QUERY_ACTIONS:
        return _scam_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(SCAM_QUERY_ACTIONS)}; plain words: "
            "'is this a scam', 'check this link', 'what signals "
            "do you look for'",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _scam_err(f"{label} must be an integer",
                             action=action)
    if limit < 1 or offset < 0:
        return _scam_err("limit must be >= 1 and offset >= 0",
                         action=action)
    for label, value in (("text", text), ("url", url),
                         ("kind", kind),
                         ("threshold_mode", threshold_mode),
                         ("link_mode", link_mode),
                         ("query", query)):
        if value is not None and not isinstance(value, str):
            return _scam_err(f"{label} must be a string",
                             action=action)
    for label, value in (("review_at", review_at),
                         ("suspicious_at", suspicious_at),
                         ("overlap_at", overlap_at)):
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            return _scam_err(f"{label} must be a finite number",
                             action=action)
    for label, value in (("max_text_chars", max_text_chars),
                         ("max_urls", max_urls),
                         ("max_reasons", max_reasons)):
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)):
            return _scam_err(f"{label} must be an integer",
                             action=action)
        if value is not None and value < 0:
            return _scam_err(
                f"{label} must be >= 0 (0 = unlimited)",
                action=action)
    if evidence is not None:
        if isinstance(evidence, (str, bytes)) \
                or not isinstance(evidence, (list, tuple)):
            return _scam_err(
                "evidence must be a list of descriptor ids",
                action=action)
        known = {d["id"] for d in organ.SIGNAL_DESCRIPTORS}
        for item in evidence:
            if not isinstance(item, str):
                return _scam_err(
                    "evidence entries must be descriptor id "
                    "strings", action=action)
            if item not in known:
                return _scam_err(
                    f"unknown evidence {item!r} — one of "
                    f"{', '.join(sorted(known))}", action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _scam_err("home must be a string", action=action)
    for label, fn in (("check_listing_fn", check_listing_fn),
                      ("link_checker", link_checker)):
        if fn is not None and not callable(fn):
            return _scam_err(f"{label} must be callable",
                             action=action)
    text = text.strip() if isinstance(text, str) else None
    url = url.strip() if isinstance(url, str) else None
    kind = kind.strip() if isinstance(kind, str) else None
    query = (query or "").strip()
    threshold_mode = threshold_mode.strip().lower() \
        if isinstance(threshold_mode, str) \
        and threshold_mode.strip() else None
    link_mode = link_mode.strip().lower() \
        if isinstance(link_mode, str) \
        and link_mode.strip() else None

    relevance = (
        ("query", bool(query),
         ("status", "home", "actions", "descriptors", "kinds",
          "checks", "brands", "shorteners", "thresholds",
          "caps")),
        ("text", text is not None,
         ("assess", "listing", "urls")),
        ("url", url is not None, ("url",)),
        ("kind", kind is not None, ("assess",)),
        ("evidence", evidence is not None, ("assess",)),
        ("threshold_mode", threshold_mode is not None,
         ("assess", "listing")),
        ("link_mode", link_mode is not None,
         ("assess", "listing")),
        ("review_at", review_at is not None,
         ("assess", "listing")),
        ("suspicious_at", suspicious_at is not None,
         ("assess", "listing")),
        ("overlap_at", overlap_at is not None,
         ("assess", "listing")),
        ("max_text_chars", max_text_chars is not None,
         ("assess", "listing")),
        ("max_urls", max_urls is not None,
         ("assess", "listing", "urls")),
        ("max_reasons", max_reasons is not None,
         ("assess", "listing")),
    )
    for label, present, allowed in relevance:
        if present and action not in allowed:
            return _scam_err(
                f"{label} belongs to {'/'.join(allowed)}; "
                f"{action} does not take it", action=action)
    if threshold_mode is not None and threshold_mode not in (
            *organ.THRESHOLD_MODES, "custom"):
        return _scam_err(
            f"unknown threshold_mode {threshold_mode!r} (want "
            "corroboration|strict|lenient|custom)", action=action)
    if link_mode is not None and link_mode not in organ.LINK_MODES:
        return _scam_err(
            f"unknown link_mode {link_mode!r} (want "
            "heuristic|feeds|off)", action=action)
    if kind is not None and not kind:
        return _scam_err("kind must be a non-empty string",
                         action=action)
    if overlap_at is not None and not 0 < overlap_at <= 1:
        return _scam_err("overlap_at must be in (0, 1]",
                         action=action)
    # Effective scale, resolved exactly as the organ resolves it,
    # so an inverted pair is refused before scoring.
    cfg = organ.caps()
    eff_review, eff_suspicious = cfg["review_at"], \
        cfg["suspicious_at"]
    if threshold_mode in organ.THRESHOLD_MODES:
        eff_review, eff_suspicious = \
            organ.THRESHOLD_MODES[threshold_mode]
    if review_at is not None:
        eff_review = float(review_at)
    if suspicious_at is not None:
        eff_suspicious = float(suspicious_at)
    if action in ("assess", "listing") and (
            eff_review <= 0 or eff_suspicious <= 0
            or eff_review > eff_suspicious):
        return _scam_err(
            "thresholds must satisfy 0 < review_at <= "
            f"suspicious_at (got {eff_review}/{eff_suspicious})",
            action=action)
    if action in ("assess", "listing", "urls") and not text:
        return _scam_err(
            f"{action} needs text=<message or listing to check>",
            action=action)
    if action == "url" and not url:
        return _scam_err("url needs url=<link to check>",
                         action=action)

    def _catalogue() -> list[dict[str, Any]]:
        return [{"name": name,
                 "description": _SCAM_DESCRIPTIONS[name],
                 "write": name in _SCAM_POST_ONLY}
                for name in SCAM_QUERY_ACTIONS]

    def _base(extra: dict[str, Any]) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _SCAM_SOURCE,
               "provenance": _SCAM_SOURCE}
        out.update(extra)
        out["reply"] = format_scam_query(out)
        return out

    try:
        if action in ("status", "home", "actions"):
            rows = _scam_filter(_catalogue(), query,
                                ("name", "description"))
            page, paging = _scam_page(rows, limit, offset)
            info = organ.status()
            home_path = Path(str(home).strip()).expanduser() \
                if home is not None and str(home).strip() \
                else Path(os.environ.get("NM_HOME")
                          or "~/.nomorals").expanduser()
            return _base({
                "catalogue": page, **paging,
                "post_only": sorted(_SCAM_POST_ONLY),
                "descriptors": info["descriptors"],
                "descriptor_kinds": info["descriptor_kinds"],
                "structural_url_checks":
                    info["structural_url_checks"],
                "threshold_mode": info["threshold_mode"],
                "link_mode": info["link_mode"],
                "heuristic_vs_verified":
                    info["heuristic_vs_verified"],
                "surfaces": info["surfaces"],
                "home": str(home_path),
                "note": "Scoring is stateless — no store is "
                        "read or written; 'is this a scam' "
                        "checks a message, 'check this link' "
                        "checks one link. Heuristic verdicts "
                        "are patterns, not proof."})
        if action == "descriptors":
            rows = [{"id": d["id"], "kind": d["kind"],
                     "weight": d["weight"],
                     "description": d["description"],
                     "examples": list(d["examples"])}
                    for d in organ.SIGNAL_DESCRIPTORS]
            rows = _scam_filter(rows, query,
                                ("id", "kind", "description"))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"descriptors": page, **paging})
        if action == "kinds":
            by_kind: dict[str, dict[str, Any]] = {}
            for d in organ.SIGNAL_DESCRIPTORS:
                row = by_kind.setdefault(
                    d["kind"], {"kind": d["kind"], "count": 0,
                                "total_weight": 0,
                                "descriptors": []})
                row["count"] += 1
                row["total_weight"] += d["weight"]
                row["descriptors"].append(d["id"])
            rows = [by_kind[k] for k in sorted(by_kind)]
            rows = _scam_filter(rows, query, ("kind",))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"kinds": page, **paging})
        if action == "checks":
            rows = [{"id": cid, "weight": weight,
                     "description": desc}
                    for cid, (weight, desc) in
                    sorted(organ.STRUCTURAL_CHECKS.items())]
            rows = _scam_filter(rows, query, ("id", "description"))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"checks": page, **paging})
        if action == "brands":
            rows = [{"brand": brand,
                     "official_domains": list(domains)}
                    for brand, domains in
                    sorted(organ.BRAND_DOMAINS.items())]
            rows = _scam_filter(rows, query, ("brand",))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"brands": page, **paging})
        if action == "shorteners":
            rows = ([{"value": v, "type": "shortener"}
                     for v in sorted(organ.SHORTENERS)]
                    + [{"value": v, "type": "suspicious_tld"}
                       for v in sorted(organ.SUSPICIOUS_TLDS)])
            rows = _scam_filter(rows, query, ("value", "type"))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"shorteners": page, **paging})
        if action == "thresholds":
            rows = [{"mode": mode, "review_at": pair[0],
                     "suspicious_at": pair[1]}
                    for mode, pair in
                    organ.THRESHOLD_MODES.items()]
            rows += [{"mode": f"link:{mode}",
                      "review_at": None, "suspicious_at": None}
                     for mode in organ.LINK_MODES]
            rows = _scam_filter(rows, query, ("mode",))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"thresholds": page, **paging,
                          "effective": {
                              "threshold_mode":
                                  cfg["threshold_mode"],
                              "review_at": cfg["review_at"],
                              "suspicious_at":
                                  cfg["suspicious_at"],
                              "overlap_at": cfg["overlap_at"],
                              "link_mode": cfg["link_mode"]}})
        if action == "caps":
            rows = [{"env": name, "meaning": meaning}
                    for name, meaning in cfg["env"].items()]
            rows = _scam_filter(rows, query, ("env", "meaning"))
            page, paging = _scam_page(rows, limit, offset)
            return _base({"caps": {k: cfg[k] for k in (
                              "threshold_mode", "review_at",
                              "suspicious_at", "overlap_at",
                              "link_mode", "max_text_chars",
                              "max_urls", "max_reasons")},
                          "env_warnings": cfg["env_warnings"],
                          "env": page, **paging})
        if action == "url":
            checked = organ.assess_url(url or "")
            if not checked.get("valid"):
                return _scam_err(
                    "that link has no host to check — give a "
                    "full link like https://example.com/path",
                    kind="not_found", action=action)
            reasons = checked.pop("reasons")
            checked.pop("url", None)  # input only, never echoed
            page, paging = _scam_page(reasons, limit, offset)
            return _base({**checked, "reasons": page, **paging,
                          "heuristic": True,
                          "verdict": "suspicious"
                          if checked["weight"] >=
                          cfg["suspicious_at"]
                          else "review"
                          if checked["weight"] >= cfg["review_at"]
                          else "ok"})
        if action == "urls":
            found = organ.extract_urls(text or "")
            cap = max_urls if max_urls is not None \
                else cfg["max_urls"]
            assessed = found[:cap] if cap else found
            rows = []
            for link in assessed:
                checked = organ.assess_url(link)
                checked.pop("url", None)
                rows.append(checked)
            page, paging = _scam_page(rows, limit, offset)
            return _base({"urls": page, **paging,
                          "found": len(found),
                          "assessed": len(assessed),
                          "capped": bool(cap)
                          and len(found) > cap,
                          "heuristic": True})
        # assess / listing: the composed organ exactly, numeric
        # overrides included.
        overrides = {k: v for k, v in (
            ("review_at", review_at),
            ("suspicious_at", suspicious_at),
            ("overlap_at", overlap_at),
            ("max_text_chars", max_text_chars),
            ("max_urls", max_urls),
            ("max_reasons", max_reasons)) if v is not None}
        result = composed_assess(
            action, text or "", kind=kind or "message",
            evidence=list(evidence) if evidence else None,
            threshold_mode=threshold_mode or "",
            link_mode=link_mode or "",
            check_listing_fn=check_listing_fn,
            link_checker=link_checker, **overrides)
        result = dict(result)
        # The assessed text/link is an input only: organ url rows
        # carry the raw link (possibly with userinfo) — strip it,
        # keep the host/flags/reasons evidence.
        clean_urls = []
        for row in result.get("urls") or []:
            row = dict(row)
            row.pop("url", None)
            clean_urls.append(row)
        result["urls"] = clean_urls
        for feed in result.get("link_feeds") or []:
            feed.pop("url", None)
        if result.get("listing_url"):
            # Host only: the pasted listing link is an input.
            from urllib.parse import urlparse

            result["listing_url"] = urlparse(
                str(result["listing_url"])).hostname or ""
        reasons = []
        links = organ.extract_urls(text or "")
        for reason in result.pop("reasons", []):
            scrubbed = str(reason)
            for link in links:
                scrubbed = scrubbed.replace(
                    link, organ.assess_url(link)["host"] or "link")
            reasons.append(scrubbed)
        page, paging = _scam_page(list(reasons), limit, offset)
        return _base({**result, "reasons": page, **paging,
                      "note": "Heuristic patterns, not proof; a "
                              "clean score does not prove "
                              "safety."})
    except (TypeError, ValueError) as exc:
        return _scam_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _scam_err(f"scam organ failed: {exc}",
                         kind="upstream", action=action)


def format_scam_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Scam check: failed"
    if not out.get("ok"):
        return f"Scam check: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    rows = lambda key: [r for r in (out.get(key) or [])  # noqa: E731
                        if isinstance(r, dict)]
    if action in ("status", "home", "actions"):
        lines.append("Scam check actions (heuristic patterns, "
                     "not proof):")
        lines += [f"• {r.get('name')}"
                  + (" (POST-only)" if r.get("write") else "")
                  + f" — {r.get('description')}"
                  for r in rows("catalogue")]
        lines.append(
            f"{out.get('descriptors')} signal descriptors · "
            f"{len(out.get('structural_url_checks') or [])} "
            f"structural link checks · thresholds "
            f"{out.get('threshold_mode')} · links "
            f"{out.get('link_mode')}")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "descriptors":
        lines.append(f"Signal descriptors ({out.get('total')}):")
        lines += [f"• {r.get('id')} ({r.get('kind')}, weight "
                  f"{r.get('weight')}) — {r.get('description')}"
                  for r in rows("descriptors")]
    elif action == "kinds":
        lines.append(f"Descriptor kinds ({out.get('total')}):")
        lines += [f"• {r.get('kind')}: {r.get('count')} signals "
                  f"(total weight {r.get('total_weight')})"
                  for r in rows("kinds")]
    elif action == "checks":
        lines.append(f"Structural link checks "
                     f"({out.get('total')}):")
        lines += [f"• {r.get('id')} (weight {r.get('weight')}) "
                  f"— {r.get('description')}"
                  for r in rows("checks")]
    elif action == "brands":
        lines.append(f"Known brands ({out.get('total')}):")
        lines += [f"• {r.get('brand')}: "
                  f"{', '.join(r.get('official_domains') or [])}"
                  for r in rows("brands")]
    elif action == "shorteners":
        lines.append(f"Shorteners + suspicious TLDs "
                     f"({out.get('total')}):")
        lines += [f"• {r.get('value')} ({r.get('type')})"
                  for r in rows("shorteners")]
    elif action == "thresholds":
        lines.append(f"Threshold modes ({out.get('total')}):")
        lines += [f"• {r.get('mode')}"
                  + (f": review at {r.get('review_at')}, "
                     f"suspicious at {r.get('suspicious_at')}"
                     if r.get("review_at") is not None else "")
                  for r in rows("thresholds")]
    elif action == "caps":
        caps = out.get("caps") or {}
        lines.append(
            f"Caps: thresholds {caps.get('threshold_mode')} "
            f"(review {caps.get('review_at')}, suspicious "
            f"{caps.get('suspicious_at')}), overlap "
            f"{caps.get('overlap_at')}, links "
            f"{caps.get('link_mode')}; max text/urls/reasons "
            f"{caps.get('max_text_chars')}/"
            f"{caps.get('max_urls')}/{caps.get('max_reasons')} "
            "(0 = unlimited)")
        lines += [f"⚠ {w}" for w in out.get("env_warnings") or []]
        lines += [f"• {r.get('env')} — {r.get('meaning')}"
                  for r in rows("env")]
    elif action == "url":
        lines.append(
            f"Link host {out.get('host')}: {out.get('verdict')} "
            f"(structural weight {out.get('weight')}, heuristic "
            "only — no feed, no fetch)")
        lines += [f"• {r}" for r in out.get("reasons") or []]
        if not out.get("flags"):
            lines.append("No structural tells — that does not "
                         "prove the link is safe.")
    elif action == "urls":
        lines.append(
            f"Links found {out.get('found')}, assessed "
            f"{out.get('assessed')}"
            + (" (capped)" if out.get("capped") else "")
            + " (heuristic only):")
        lines += [f"• {r.get('host')}: weight "
                  f"{r.get('weight')} "
                  f"[{', '.join(r.get('flags') or []) or 'clean'}]"
                  for r in rows("urls")]
    elif action in ("assess", "listing"):
        lines.append(
            f"Verdict: {str(out.get('verdict') or '').upper()} "
            f"(score {out.get('score')}, matched weight "
            f"{out.get('matched_weight')}, "
            f"{'heuristic' if out.get('heuristic') else 'feed-verified evidence included'})")
        if out.get("flags"):
            lines.append(
                f"Signals: {', '.join(out['flags'])}")
        lines += [f"• {r}" for r in out.get("reasons") or []]
        if out.get("listing_verdict"):
            lines.append(
                f"Listing check: {out.get('listing_verdict')} "
                f"(property score {out.get('listing_score')})")
        if out.get("note"):
            lines.append(str(out["note"]))
    else:
        lines.append("Scam check: done")
    if out.get("has_more"):
        lines.append("More available — page with limit/offset.")
    return "\n".join(lines)
