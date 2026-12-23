"""The commerce department: a complete corporation, one system.

Commerce is the money department — catalog/storefront, payments and
subscriptions, dunning, cart recovery, counted stock, tax, logistics,
marketplaces, price history, loyalty, support, reconciliation,
analytics.  The specialists were broad; the department around them
was not: no learning loop (the systemic ``learning_evolution = 0``),
dunning charged serially and rewrote the whole commerce file twice
per subscription, price-history checks and cart-recovery sends queued
serially behind the slowest network call, organ stores opened bare
raw SQLite connections that crashed cross-thread, the durable store
dropped unknown keys and malformed rows silently and saved without
fsync, tax overrides accepted negative rates for new jurisdictions,
and there was no unified health/metrics/QA surface or standalone
proof.

Wave 9 completes the corporation, composed into the one system:
specialist registry covering EVERY module, priority-lane pipeline
(parallel across keys, FIFO within, reserved owner lane), parallel
dunning/price-check/cart-step paths with one durable batched write,
thread-local hardened organ connections, honest load accounting,
true-label department learning (charged=success, failed=failure,
no-key=denied access path), profile-aware sizing with capability
invariants and unlimited owner pins (``NM_COMMERCE_WORKERS``), and a
standalone proof on temp files with fake HTTP/fetchers labelled
machinery-only: ``python -m nomorals.commerce.department
health|metrics|learning|qa|self-test|demo|speed-proof``.

Truly free posture: nothing here filters what the owner sells,
charges, or recovers; payment honesty rules (never fake a charge)
are reliability, not moral gatekeeping.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "commerce_sizing",
    "capability_matrix", "metrics", "record_commerce_outcome",
    "learning_stats", "CommercePipeline", "department_status",
    "health", "doctor", "qa_self_check", "self_test", "speed_proof",
    "demo", "run_commerce_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "commerce"
SCHEMA = "commerce-department/1"

MODULES = (
    "__init__", "analytics", "cart_recovery", "catalog", "commands",
    "dunning", "inquiry", "limits", "logistics", "loyalty",
    "marketplaces", "medusa", "ops", "payments", "price_history",
    "reconciliation", "sales", "shop_faq", "shop_profile",
    "standalone", "stock", "store", "storefront", "support", "tax",
    "department",
)

CAPABILITIES = (
    "catalog", "storefront", "payments", "subscriptions_dunning",
    "cart_recovery", "counted_stock", "tax", "logistics",
    "marketplaces", "price_history", "loyalty", "support",
    "reconciliation", "analytics", "durable_store", "commands",
    "limits_caps", "parallel_pipeline", "learning", "metrics",
    "doctor",
)

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    name: str
    unit: str
    capabilities: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps, entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec("catalog", "catalog", ("catalog",), "nomorals.commerce.catalog.Catalog", "Product catalog + diffing."),
    _spec("storefront", "storefront", ("storefront",), "nomorals.commerce.storefront.product_page_data", "Product pages and cover briefs."),
    _spec("shop-profile", "shop_profile", ("storefront",), "nomorals.commerce.shop_profile", "Shop profile/identity surface."),
    _spec("shop-faq", "shop_faq", ("support",), "nomorals.commerce.shop_faq", "Shop FAQ answering."),
    _spec("inquiry", "inquiry", ("support",), "nomorals.commerce.inquiry", "Customer inquiry handling."),
    _spec("payments", "payments", ("payments", "subscriptions_dunning"), "nomorals.commerce.payments.PaymentGateway", "Provider charges/refunds/subscriptions/disputes; never fakes a charge."),
    _spec("dunning", "dunning", ("subscriptions_dunning",), "nomorals.commerce.dunning.run_dunning_tick_once", "Parallel retry tick, one batched durable write, journalled outcomes."),
    _spec("cart-recovery", "cart_recovery", ("cart_recovery",), "nomorals.commerce.cart_recovery.CartRecovery", "Abandoned-cart sequences, parallel due-step sends keyed by cart."),
    _spec("stock", "stock", ("counted_stock",), "nomorals.commerce.stock.CountedStock", "Counted quantities, low-stock, restock flags."),
    _spec("sales", "sales", ("analytics",), "nomorals.commerce.sales.new_sale", "Sale records feeding analytics."),
    _spec("analytics", "analytics", ("analytics",), "nomorals.commerce.analytics.period_summary", "Revenue/bestseller/sell-through reports."),
    _spec("ops", "ops", ("analytics",), "nomorals.commerce.ops.business_digest", "Business digest, order status, posting times."),
    _spec("tax", "tax", ("tax",), "nomorals.commerce.tax.compute_tax", "Integer-bps VAT/tax, validated owner overrides."),
    _spec("logistics", "logistics", ("logistics",), "nomorals.commerce.logistics.rate_quote", "Carriers, addresses, ETA, tracking."),
    _spec("marketplaces", "marketplaces", ("marketplaces",), "nomorals.commerce.marketplaces.publish_product", "Listing packs + publish to Jumia/Shopify."),
    _spec("medusa", "medusa", ("catalog", "storefront"), "nomorals.commerce.medusa.StoreManager", "Medusa/WooCommerce store provisioning registry."),
    _spec("price-history", "price_history", ("price_history",), "nomorals.commerce.price_history.PriceHistoryStore", "Parallel price checks, drop/stock alerts, trend stats."),
    _spec("loyalty", "loyalty", ("loyalty",), "nomorals.commerce.loyalty.LoyaltyCare", "Repeat/lapsed buyers, care drafts, restock notes."),
    _spec("support", "support", ("support",), "nomorals.commerce.support.SupportInbox", "Ticket inbox with SLA targets."),
    _spec("reconciliation", "reconciliation", ("reconciliation",), "nomorals.commerce.reconciliation.Reconciler", "Journal reconciliation, duplicate-reference fencing."),
    _spec("durable-store", "store", ("durable_store",), "nomorals.commerce.store.CommerceStore", "Atomic fsynced JSON store, batch writes, unknown-key preservation, load report."),
    _spec("commands", "commands", ("commands",), "nomorals.commerce.commands.handle_store_commerce", "/store verb surface over the organs."),
    _spec("limits", "limits", ("limits_caps",), "nomorals.commerce.limits.effective_caps", "Owner-configurable caps; 0/unlimited honoured."),
    _spec("standalone", "standalone", ("doctor",), "nomorals.commerce.standalone.status", "Honest configured/working status, env names only."),
    _spec("package-surface", "__init__", ("doctor",), "nomorals.commerce", "Package exports."),
    _spec("department", "department", ("parallel_pipeline", "learning", "metrics", "doctor"), "nomorals.commerce.department.run_commerce_department", "This corporation: registry, lanes, learning, QA, proofs."),
)

TOOL_SPEC = {
    "name": "commerce_department",
    "description": ("Commerce department: health, metrics, learning, "
                    "QA, speed proof. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "doctor", "demo",
                           "speed_proof", "self_test"),
    "handler": "nomorals.commerce.department.run_commerce_department",
    "parameters": {"action": "str — one of department_actions"},
}


def specialist_registry() -> dict[str, Any]:
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for cap in spec.capabilities:
            owners.setdefault(cap, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


def commerce_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins unlimited."""
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    raw = os.environ.get("NM_COMMERCE_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw))
            source = "env NM_COMMERCE_WORKERS"
        except ValueError:
            pass
    reserve = 1
    raw_r = os.environ.get("NM_COMMERCE_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            pass
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    per_profile = {k: commerce_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES)
                    for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(
                        row["latency_ms_max"], float(latency_ms))
                row["last_label"] = label or (
                    "success" if success else "failure")
                row["last_at"] = time.time()
                self._audit.append({"action": action,
                                    "success": bool(success),
                                    "label": row["last_label"],
                                    "at": row["last_at"]})
        except Exception:  # noqa: BLE001
            _log.debug("commerce metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_COMMERCE_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_commerce_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None) -> dict[str, Any]:
    """Record one storage outcome, success AND failure, true label."""
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome
        if status:
            return record_outcome(DEPARTMENT, action, False,
                                  detail=detail, latency_ms=latency_ms,
                                  status=status)
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- parallel pipeline --------------------------------------------------------

class CommercePipeline:
    """Priority lanes for storage work: parallel across keys, FIFO
    within one key, reserved owner lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = commerce_sizing()
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-commerce", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               key: str = "", owner: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if key else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=key or None)

    def stats(self) -> dict[str, Any]:
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


# -- status / health / doctor -------------------------------------------------

def department_status() -> dict[str, Any]:
    registry = specialist_registry()
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": len(SPECIALISTS),
        "capabilities": list(CAPABILITIES),
        "unowned_capabilities": registry["unowned_capabilities"],
        "uncovered_modules": registry["uncovered_modules"],
        "sizing": commerce_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "learning_enabled": _learning_enabled(),
        "metrics_actions": sorted(metrics()["actions"]),
    }


def health() -> dict[str, Any]:
    status = department_status()
    ok = (not status["unowned_capabilities"]
          and not status["uncovered_modules"]
          and status["capability_invariant_holds"])
    return {"ok": ok, **status}


def doctor() -> dict[str, Any]:
    """Import every module in the package; report, never hide."""
    import importlib
    errors: dict[str, str] = {}
    for module in MODULES:
        if module == "__init__":
            continue
        try:
            importlib.import_module(f"nomorals.commerce.{module}")
        except Exception as exc:  # noqa: BLE001
            errors[module] = f"{type(exc).__name__}: {exc}"
    return {"ok": not errors, "modules_checked": len(MODULES) - 1,
            "import_errors": errors, **department_status()}


# -- standalone proof -----------------------------------------------------------

def demo() -> dict[str, Any]:
    """Machinery-only proof on temp files (fake HTTP/fetcher)."""
    import tempfile
    from pathlib import Path
    checks: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-commerce-demo-") as tmp:
        home = Path(tmp)
        # Durable store: batch write + unknown-key preservation.
        from .store import CommerceStore, default_commerce_path
        path = default_commerce_path(home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"future_section": [{"x": 1}],
             "sales": [{"id": "s1", "product_id": "p1"}, {"bad": True}]}),
            encoding="utf-8")
        store = CommerceStore(path)
        report = store.load_report()
        checks["load_report"] = (
            report["dropped_rows"].get("sales") == 1
            and report["unknown_keys_preserved"] == ["future_section"])
        with store.batch():
            store.record_many("sales", [
                {"id": f"s{i}", "product_id": "p1", "ts": i}
                for i in range(2, 12)])
        reopened = CommerceStore(path)
        checks["batch_and_preserve"] = (
            len(reopened.list_sales()) == 11
            and reopened.load_report()["unknown_keys_preserved"]
            == ["future_section"])
        # Tax: negative override refused, NG VAT exact.
        from .tax import compute_tax
        checks["tax"] = compute_tax(1_000_000, "NG")["tax_minor"] == 75_000
        try:
            compute_tax(1000, "XX", overrides={"XX": -500})
            checks["tax_negative_refused"] = False
        except ValueError:
            checks["tax_negative_refused"] = True
        # Dunning: parallel charges, one journal entry each.
        from .dunning import run_dunning_tick_once
        from .payments import PaymentGateway
        gw = PaymentGateway(keys={"paystack": "test-key"})
        now = time.time()
        for i in range(6):
            sub = gw.create_subscription(
                "paystack", f"c{i}@example.com", 5000)
            sub.failed_attempts = 1
            sub.next_retry_at = now - 60
        store2 = CommerceStore(default_commerce_path(home / "dun"))
        store2.save_gateway(gw)

        import types
        ctx = types.SimpleNamespace(settings=types.SimpleNamespace(
            home=str(home / "dun")))

        def fake_http(method, url, headers, body):
            time.sleep(0.02)
            return 200, {"status": True, "reference": body["reference"]}

        # Fake provider key via env (machinery only; never a real key).
        _prev_key = os.environ.get("PAYSTACK_SECRET_KEY")
        os.environ["PAYSTACK_SECRET_KEY"] = "test-key"
        try:
            tick = run_dunning_tick_once(ctx, http=fake_http,
                                         now=lambda: now)
        finally:
            if _prev_key is None:
                os.environ.pop("PAYSTACK_SECRET_KEY", None)
            else:
                os.environ["PAYSTACK_SECRET_KEY"] = _prev_key
        checks["dunning"] = tick["charged"] == 6 and tick["attempted"] == 6
        journal = CommerceStore(
            default_commerce_path(home / "dun")).list_dunning_attempts(
                limit=0)
        checks["dunning_journal"] = len(journal) == 6
        # Price history: parallel checks with a fake fetcher.
        from .price_history import PriceHistoryStore
        ph = PriceHistoryStore(str(home / "ph.db"))
        for i in range(6):
            ph.watch(f"prod-{i}", "amazon", target_minor=100)
        results = ph.check_all(
            lambda ref, mkt: [{"series": "amazon", "price_minor": 90,
                               "currency": "USD", "in_stock": True}])
        checks["price_history"] = len(results) == 6 and all(
            r["ok"] for r in results)
    ok = all(checks.values())
    record_commerce_outcome("demo", ok,
                            detail="machinery-only temp-file proof")
    return {"ok": ok, "checks": checks, "machinery_only": True}

def speed_proof(watches: int = 24, *, workers: int = 8,
                fetch_sleep_s: float = 0.02) -> dict[str, Any]:
    """Parallel price checks vs the serial shape."""
    import tempfile
    from pathlib import Path
    from .price_history import PriceHistoryStore
    with tempfile.TemporaryDirectory(prefix="nm-commerce-speed-") as tmp:
        ph = PriceHistoryStore(str(Path(tmp) / "ph.db"))
        for i in range(watches):
            ph.watch(f"prod-{i}", "amazon")

        def fetcher(ref: str, mkt: str):
            time.sleep(fetch_sleep_s)
            return [{"series": "amazon", "price_minor": 100,
                     "currency": "USD", "in_stock": True}]

        started = time.monotonic()
        results = ph.check_all(fetcher, workers=workers)
        elapsed = time.monotonic() - started
        serial = watches * fetch_sleep_s
        ok = len(results) == watches and elapsed < serial / 2
        record_commerce_outcome("speed_proof", ok,
                                latency_ms=elapsed * 1000)
        return {"ok": ok, "watches": watches, "workers": workers,
                "parallel_elapsed_s": round(elapsed, 4),
                "serial_estimate_s": round(serial, 4),
                "speedup_vs_serial": round(serial / max(elapsed, 1e-9), 2)}

def qa_self_check() -> dict[str, Any]:
    registry = specialist_registry()
    checks = {
        "all_capabilities_owned": not registry["unowned_capabilities"],
        "all_modules_covered": not registry["uncovered_modules"],
        "capability_invariant":
            capability_matrix()["capability_invariant_holds"],
        "tool_spec_handler": TOOL_SPEC["handler"].endswith(
            "run_commerce_department"),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "registry": registry}


def self_test() -> dict[str, Any]:
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof()
    ok = qa["ok"] and demo_result["ok"] and speed["ok"]
    return {"ok": ok, "qa": qa["checks"], "demo": demo_result,
            "speed": speed}


def run_commerce_department(action: str, args: str = "",
                           **kwargs: Any) -> dict[str, Any]:
    action = (action or "health").strip().lower().replace("-", "_")
    if action == "health":
        return health()
    if action == "status":
        return department_status()
    if action == "metrics":
        return metrics()
    if action == "learning":
        return learning_stats()
    if action == "capabilities":
        return capability_matrix()
    if action == "qa":
        return qa_self_check()
    if action == "doctor":
        return doctor()
    if action == "demo":
        return demo()
    if action == "speed_proof":
        return speed_proof()
    if action == "self_test":
        return self_test()
    return {"ok": False, "error": f"unknown action {action!r}",
            "actions": list(TOOL_SPEC["department_actions"])}


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "health"
    result = run_commerce_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
