"""Assets full surface: tool registration + API-shaped dispatch (wave 13).

The assets department was surface-thin: a chat verb (``/assets`` in
partner runtime) and a standalone proof CLI, but no tool-registry
tool and no API-shaped dispatch other departments expose. This module
is that surface, following the existing patterns exactly:

* :func:`register` — the ``nomorals/tools/*_department.py`` pattern
  (``registry.register(name, description=, capability=, parameters=)``
  decorator). It lives here, inside the department, so wiring it is a
  one-line registry/census change owned by the integrator — reported,
  not silently made: add ``assets.surface`` (tool name ``assets``)
  wherever department tools are enumerated.
* :func:`dispatch` — one action-in/dict-out entry covering the whole
  domain (list/show/add/update/retire/remove/service/history/due/
  forecast/costs/summary/integrity/repair/export/import) plus the
  corporation surface (health/metrics/learning/qa). The HTTP API
  layer can mount it verbatim; :data:`API_ROUTES` declares the route
  table for that mount.
* Every dispatch records its outcome into department learning under
  its true label (success / errored / denied for an unknown action —
  a blocked route is an access-path slice, never incompetence and
  never success), fail-open so learning never breaks domain work.

State: the durable ledger at ``$NM_ASSETS_PATH`` or
``$NM_HOME/data/assets.json`` (the same file ``/assets`` chat uses —
one system, no parallel truth); ``path=`` overrides per call (tests,
standalone proof). Owner sovereignty: no action is gated or filtered;
kinds are owner-registerable without limit.
"""

from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path
from typing import Any

__all__ = ["ACTIONS", "API_ROUTES", "TOOL_SPEC", "default_path",
           "dispatch", "register"]

ACTIONS = (
    "list", "show", "add", "update", "retire", "remove", "service",
    "history", "due", "forecast", "costs", "summary", "integrity",
    "repair", "export", "import", "register_kind",
    "valuation", "replacement", "warranties",
    "export_csv", "import_csv",
    "health", "metrics", "learning", "qa",
)

#: Route table for the HTTP API mount (method, path, dispatch action).
API_ROUTES = (
    ("GET", "/assets", "list"),
    ("GET", "/assets/{id}", "show"),
    ("POST", "/assets", "add"),
    ("PATCH", "/assets/{id}", "update"),
    ("POST", "/assets/{id}/retire", "retire"),
    ("DELETE", "/assets/{id}", "remove"),
    ("POST", "/assets/{id}/service", "service"),
    ("GET", "/assets/{id}/history", "history"),
    ("GET", "/assets/due", "due"),
    ("GET", "/assets/{id}/forecast", "forecast"),
    ("GET", "/assets/costs", "costs"),
    ("GET", "/assets/summary", "summary"),
    ("GET", "/assets/integrity", "integrity"),
    ("POST", "/assets/repair", "repair"),
    ("GET", "/assets/export", "export"),
    ("GET", "/assets/valuation", "valuation"),
    ("GET", "/assets/warranties", "warranties"),
    ("GET", "/assets/export.csv", "export_csv"),
    ("POST", "/assets/import.csv", "import_csv"),
    ("POST", "/assets/import", "import"),
    ("GET", "/assets/health", "health"),
    ("GET", "/assets/metrics", "metrics"),
    ("GET", "/assets/learning", "learning"),
    ("GET", "/assets/qa", "qa"),
)

TOOL_SPEC = {
    "name": "assets",
    "description": (
        "Asset maintenance department: register vehicles/devices/"
        "appliances, log services and auditable costs, due reminders, "
        "forecasts, fleet summary, integrity/repair, health/metrics/"
        "learning/QA. Complete corporation, standalone-proven, learns "
        "success and failure."),
    "capability": "db.read",
    "parameters": {
        "action": "str — " + "|".join(ACTIONS),
        "path": "str — ledger path override (default $NM_HOME/data/assets.json)",
        "asset_id": "str — asset id or unique prefix/name (show/update/…)",
        "name": "str — asset name (add)",
        "kind": "str — asset kind (add/list/register_kind)",
        "description": "str — service description (service)",
        "cost_minor": "int — service cost in minor units (service)",
        "fields": "object — asset fields (add/update)",
    },
}


def default_path() -> str:
    """The durable ledger path shared with the ``/assets`` chat surface."""
    override = (os.environ.get("NM_ASSETS_PATH") or "").strip()
    if override:
        return override
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return str(Path(home).expanduser() / "data" / "assets.json")


def _ledger(path: str | None) -> Any:
    from .maintenance import AssetLedger

    return AssetLedger(path or default_path())


def _resolve(ledger: Any, ref: str) -> Any:
    asset = ledger.resolve_asset(ref or "")
    if asset is None:
        raise ValueError(f"no asset matching {ref!r}")
    return asset


def _date_or_none(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def dispatch(action: str, *, path: str | None = None,
             **kwargs: Any) -> dict[str, Any]:
    """Run one assets action; always returns a JSON-shaped dict.

    Unknown actions return ``ok=False`` and teach as ``denied``
    (access path); domain errors return ``ok=False`` and teach as
    ``errored``; successes teach as success with latency. Nothing
    raises out of the surface.
    """
    from . import department as _dept

    started = time.perf_counter()
    action = str(action or "").strip().lower()
    if action not in ACTIONS:
        _dept.record_outcome(f"dispatch:{action or '?'}", False,
                             detail="unknown action (access path)",
                             status="denied")
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(ACTIONS)}
    try:
        result = _run(action, path=path, **kwargs)
    except Exception as exc:  # noqa: BLE001 — surface reports, never hides
        _dept.record_outcome(
            f"dispatch:{action}", False,
            detail=f"{type(exc).__name__}: {exc}", status="errored",
            latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": action,
                "error": f"{type(exc).__name__}: {exc}"}
    _dept.record_outcome(
        f"dispatch:{action}", True,
        latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": True, "action": action, **result}


def _run(action: str, *, path: str | None, **kw: Any) -> dict[str, Any]:
    from . import department as _dept
    from .maintenance import Asset, ServiceRecord, register_kind

    if action == "health":
        return {"health": _dept.health()}
    if action == "metrics":
        return {"metrics": _dept.metrics()}
    if action == "learning":
        return {"learning": _dept.learning_stats()}
    if action == "qa":
        qa = _dept.qa_self_check()
        return {"qa": qa, "qa_ok": qa["ok"]}
    if action == "register_kind":
        return {"kind": register_kind(str(kw.get("kind") or ""))}

    ledger = _ledger(path)
    if action == "list":
        assets = ledger.list_assets(
            kind=kw.get("kind"), status=kw.get("status"),
            search=str(kw.get("search") or ""))
        return {"assets": [a.to_dict() for a in assets],
                "count": len(assets)}
    if action == "show":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        return {"asset": asset.to_dict(),
                "total_cost_minor": ledger.total_cost(asset.id),
                "history": [r.to_dict()
                            for r in ledger.history(asset.id)]}
    if action == "add":
        fields = dict(kw.get("fields") or {})
        for key in ("name", "kind", "currency", "pack", "interval_km",
                    "interval_days", "odometer_km", "notes"):
            if kw.get(key) is not None:
                fields.setdefault(key, kw[key])
        for key in ("purchase_date", "last_service_date"):
            if key in fields:
                fields[key] = _date_or_none(fields[key])
        asset = ledger.add_asset(Asset(**fields))
        return {"asset": asset.to_dict()}
    if action == "update":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        fields = dict(kw.get("fields") or {})
        for key in ("purchase_date", "last_service_date"):
            if key in fields:
                fields[key] = _date_or_none(fields[key])
        return {"asset": ledger.update_asset(asset.id, **fields).to_dict()}
    if action == "retire":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        return {"asset": ledger.retire_asset(
            asset.id, retired=bool(kw.get("retired", True))).to_dict()}
    if action == "remove":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        removed = ledger.remove_asset(asset.id)
        return {"removed": removed.to_dict(),
                "orphaned_records": len(ledger.orphaned_records)}
    if action == "service":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        record = ledger.log_service(ServiceRecord(
            asset_id=asset.id,
            service_date=_date_or_none(kw.get("service_date"))
            or date.today(),
            description=str(kw.get("description") or ""),
            cost_minor=int(kw.get("cost_minor") or 0),
            odometer_km=kw.get("odometer_km"),
            vendor=str(kw.get("vendor") or ""),
            receipt_ref=str(kw.get("receipt_ref") or ""),
            adjustment=bool(kw.get("adjustment", False))))
        return {"record": record.to_dict(),
                "total_cost_minor": ledger.total_cost(asset.id)}
    if action == "history":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        rows = ledger.history(
            asset.id, since=_date_or_none(kw.get("since")),
            until=_date_or_none(kw.get("until")),
            vendor=str(kw.get("vendor") or ""))
        return {"history": [r.to_dict() for r in rows],
                "count": len(rows)}
    if action == "due":
        reminders = ledger.due_reminders(
            _date_or_none(kw.get("as_of")) or date.today(),
            upcoming_days=int(kw.get("upcoming_days", 14)),
            include_retired=bool(kw.get("include_retired", False)))
        return {"reminders": [r.to_dict() for r in reminders],
                "count": len(reminders)}
    if action == "forecast":
        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        return {"forecast": ledger.forecast(
            asset.id, as_of=_date_or_none(kw.get("as_of")),
            current_km=kw.get("current_km"),
            km_per_day=kw.get("km_per_day"))}
    if action == "costs":
        if kw.get("asset_id"):
            asset = _resolve(ledger, str(kw["asset_id"]))
            total = ledger.total_cost(asset.id)
            return {"asset_id": asset.id, "total_cost_minor": total,
                    "formatted": ledger.format_cost(total, asset.currency)}
        return {"totals": ledger.total_cost_all(),
                "export": ledger.export_ledger()}
    if action == "summary":
        return {"summary": ledger.summary()}
    if action == "integrity":
        return {"integrity": ledger.integrity()}
    if action == "repair":
        return {"repair": ledger.repair(),
                "integrity": ledger.integrity()}
    if action == "valuation":
        from .valuation import value_asset, value_portfolio

        if kw.get("asset_id"):
            asset = _resolve(ledger, str(kw["asset_id"]))
            return {"valuation": value_asset(
                asset, as_of=_date_or_none(kw.get("as_of")),
                method=str(kw.get("method") or "straight_line"))}
        return {"portfolio": value_portfolio(
            ledger.list_assets(),
            as_of=_date_or_none(kw.get("as_of")),
            method=str(kw.get("method") or "straight_line"),
            workers=kw.get("workers"))}
    if action == "replacement":
        from .valuation import replacement_horizon

        asset = _resolve(ledger, str(kw.get("asset_id") or ""))
        return {"replacement": replacement_horizon(
            asset, as_of=_date_or_none(kw.get("as_of")),
            annual_service_cost_minor=kw.get(
                "annual_service_cost_minor"))}
    if action == "warranties":
        from .warranty import expiring_warranties

        return {"warranties": expiring_warranties(
            ledger.list_assets(),
            as_of=_date_or_none(kw.get("as_of")),
            horizon_days=int(kw.get("horizon_days", 90)),
            include_expired=bool(kw.get("include_expired", False)),
            workers=kw.get("workers"))}
    if action == "export_csv":
        from .interchange import export_assets_csv, export_service_csv

        return {"assets_csv": export_assets_csv(ledger),
                "service_csv": export_service_csv(ledger)}
    if action == "import_csv":
        from .interchange import import_assets_csv, import_service_csv

        out: dict[str, Any] = {}
        if kw.get("assets_csv"):
            out["assets"] = import_assets_csv(
                ledger, str(kw["assets_csv"]),
                replace_existing=bool(kw.get("replace_existing", False)))
        if kw.get("service_csv"):
            out["service"] = import_service_csv(
                ledger, str(kw["service_csv"]))
        if not out:
            raise ValueError(
                "import_csv needs assets_csv and/or service_csv")
        return out
    if action == "export":
        return {"snapshot": ledger.export_dict()}
    if action == "import":
        return {"import": ledger.import_dict(
            dict(kw.get("snapshot") or {}),
            replace_existing=bool(kw.get("replace_existing", False)))}
    raise ValueError(f"unhandled action {action!r}")  # pragma: no cover


def register(registry: Any) -> Any:
    """Register the ``assets`` tool (tools/*_department.py pattern)."""
    @registry.register(
        TOOL_SPEC["name"], description=TOOL_SPEC["description"],
        capability=TOOL_SPEC["capability"],
        parameters=TOOL_SPEC["parameters"])
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        return dispatch(action, **kwargs)

    return _tool
