"""Honest standalone status for the property package (census #14).

``status()`` says what actually exists and what does not: which
surfaces drive the package, where the numbers come from (seeded
norms vs live data — never blurred), which injectable seams nothing
in the tree currently wires, store locations, effective env knobs,
and the known gaps. It never raises and never creates a store file
just to report on it: stores are only opened when their file already
exists.

``render_status()`` is the designed chat/CLI rendering of that dict
(system-message surface: framed, commands individually copyable).
The per-feature designed renders already live with their engines —
``ScamReport.format()``, ``ValueEstimate.format()``,
``CostBreakdown.format()``, ``PassportStore.export_text()`` — and
the chat controls return them; this module does not duplicate them.
"""

from __future__ import annotations

import os
from typing import Any

from . import failures as _failures
from .limits import knob_values
from .passport import AGENCY_PCT, ATTESTATION_VALID_DAYS, LEGAL_PCT
from .scam import AREA_NORMS

__all__ = ["status", "render_status"]


def _store_paths() -> dict[str, str]:
    base = os.path.join(os.path.expanduser("~"), ".nomorals", "property")
    return {
        "scam_seen_listings": os.path.join(base, "scam.db"),
        "rental_passport": os.path.join(base, "passport.db"),
        "value_estimates": os.path.join(base, "values.db"),
        "property_passports": os.path.join(
            base, "cross_listing_passports.json"),
    }


def _stores() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, path in _store_paths().items():
        try:
            exists = os.path.isfile(path)
            out[name] = {
                "path": path,
                "exists": exists,
                "bytes": os.path.getsize(path) if exists else 0,
            }
        except OSError:
            out[name] = {"path": path, "exists": False, "bytes": 0}
    # Passport detail only when the file already exists — status
    # must not create a passport DB as a side effect of reporting.
    if out["rental_passport"]["exists"]:
        try:
            from .passport import PassportStore, referencing_readiness

            passport = PassportStore().default()
            if passport is None:
                out["rental_passport"]["passport"] = None
            else:
                readiness = referencing_readiness(passport)
                out["rental_passport"]["passport"] = {
                    "id": passport.passport_id,
                    "income_band": passport.income_band or None,
                    "fresh": passport.is_fresh(),
                    "attestation_valid_days": ATTESTATION_VALID_DAYS,
                    "readiness_score": readiness.get("score"),
                    "readiness_verdict": readiness.get("verdict"),
                }
        except Exception as exc:  # noqa: BLE001 — status never raises
            out["rental_passport"]["passport_error"] = (
                f"{type(exc).__name__}: {exc}")
    if out["property_passports"]["exists"]:
        try:
            from .cross_listing import PropertyPassportStore

            out["property_passports"]["count"] = len(
                PropertyPassportStore().list())
        except Exception as exc:  # noqa: BLE001
            out["property_passports"]["count_error"] = (
                f"{type(exc).__name__}: {exc}")
    return out


def status() -> dict[str, Any]:
    """What the property package can and cannot do right now."""
    try:
        failure_count = _failures.failure_count()
    except Exception:  # noqa: BLE001
        failure_count = None
    return {
        "ok": True,
        "package": "nomorals.property",
        "surfaces": {
            "chat": {
                "scamcheck": "anyone (owner + community)",
                "value": "anyone (owner + community)",
                "valuepick": "anyone (owner + community)",
                "passport": "owner-only (gated in chat runtime)",
                "truecost": "owner-only (gated in chat runtime)",
            },
            "brain_tool": (
                "property (nomorals.property.tools.register) — "
                "action-dispatched over the same chat controls, "
                "plus department actions via "
                "department.run_property_department (TOOL_SPEC)"),
            "cli": (
                "python -m nomorals.property doctor|capabilities|"
                "assess|batch|stats|self-test|demo|speed-proof "
                "(standalone department proof); nm property verbs "
                "ride the cmdline surface"),
            "department": (
                "nomorals.property.department — specialist "
                "registry, parallel priority lanes (per-key FIFO, "
                "reserved owner lane, aging, backpressure), "
                "learning/evolution with true labels, metrics/"
                "health/doctor, QA self-test, speed proof"),
        },
        "data_sources": {
            "area_norms": {
                "areas": sorted(AREA_NORMS),
                "origin": ("hardcoded seed table in scam.AREA_NORMS "
                           "(conservative Lagos midpoints); no live "
                           "feed, no as-of date recorded in code"),
                "live": False,
            },
            "valuation_comps": {
                "default": ("seeded comps spread around the area "
                            "norm, source_trust 0.6, labeled "
                            "'seeded Lagos norms (not live "
                            "listings)' in every render"),
                "live": ("only if context.comp_source is injected; "
                         "nothing in the tree sets it"),
            },
            "listing_fetch": {
                "wired": False,
                "note": ("control_scamcheck never passes a fetcher, "
                         "so a pasted listing URL is checked as URL "
                         "text only — the listing page itself is "
                         "not fetched. Paste the listing text for "
                         "a real check."),
            },
            "reverse_image": {
                "wired": False,
                "note": ("runs only if context.photo_analyzer is "
                         "injected and photo:<path> is given; "
                         "nothing in the tree sets the analyzer"),
            },
            "fee_norms": {
                "agency_pct": AGENCY_PCT,
                "legal_pct": LEGAL_PCT,
                "origin": "Lagos market norms, assumptions labeled "
                          "in the true-cost render",
            },
        },
        "stores": _stores(),
        "failures": {"total_recorded": failure_count},
        "knobs": knob_values(),
        "gaps": [
            "department tool actions (health/metrics/learning/"
            "batch_assess/qa/demo/speed_proof) are specified in "
            "department.TOOL_SPEC for the coordinator to wire "
            "into the property registry tool",
            "no live listing feed: area norms and valuation comps "
            "are seeded, honestly labeled, but can go stale",
            "listing URLs are not fetched in chat — URL-only "
            "scamcheck sees the URL text, not the listing",
            "reverse-image check has no analyzer wired",
            "seeded-comp confidence reflects the manufactured "
            "±18% seed spread, not market dispersion — the "
            "render labels comps [seeded], but the % itself is "
            "only as real as the seed",
            "NM_PROPERTY_FAILURE_LEDGER_MAX defaults to 0 = unlimited "
            "(slice 7; total count is uncapped; set a positive N to "
            "keep newest N)",
            "NM_PROPERTY_ADDRESS_WINDOW_CHARS defaults to 80 "
            "(extraction window, not a work cap; set 0 for "
            "line-bounded unlimited)",
        ],
    }


def render_status(report: dict[str, Any] | None = None) -> str:
    """Designed rendering of :func:`status` for chat/CLI surfaces."""
    report = report if report is not None else status()
    sources = report["data_sources"]
    lines = [
        "╭─ 🏠 Property intelligence — status ─╮",
        "│ Nigerian rental scam check · rental passport ·",
        "│ true cost · DIY valuation (range, never a point)",
        "╰──────────────────────────────────────╯",
        "",
        "Surfaces",
        "  chat: `/scamcheck` `/value` `/valuepick` (anyone) ·",
        "        `/passport` `/truecost` (owner-only)",
        "  brain tool: `property` — action + args, same controls",
        "  CLI: `python -m nomorals.property doctor|self-test|"
        "speed-proof` (standalone department)",
        "",
        "Data honesty",
        f"  area norms: seeded table, "
        f"{len(sources['area_norms']['areas'])} Lagos areas, "
        "not a live feed",
        "  valuation comps: seeded (trust 0.6, labeled) unless a "
        "live comp source is injected",
        "  listing URLs: not fetched — paste listing text for a "
        "real scam check",
        "  reverse image: no analyzer wired",
        "",
        "Stores",
    ]
    for name, info in report["stores"].items():
        mark = "✅" if info["exists"] else "⬜"
        extra = ""
        if name == "property_passports" and "count" in info:
            extra = f" · {info['count']} property passport(s)"
        passport = info.get("passport")
        if name == "rental_passport" and passport:
            extra = (f" · readiness {passport['readiness_score']}%"
                     f" · attestation "
                     f"{'fresh' if passport['fresh'] else 'stale'}")
        lines.append(f"  {mark} {name}: {info['path']}{extra}")
    total = report["failures"]["total_recorded"]
    lines += ["", f"Recorded failures: {total if total is not None else '?'}",
              "", "Gaps"]
    lines += [f"  • {gap}" for gap in report["gaps"]]
    return "\n".join(lines)
