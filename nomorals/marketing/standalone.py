"""Honest standalone status for marketing (census #14).

``marketing_status()`` answers, without touching the network or
reading any secret value: what each module can do right now, which
backends are actually configured (env names only), what is waiting
(queue depth, active rules, tracked competitors), which limits are
in force, and what is missing. Nothing here claims a capability the
configuration cannot back:

* send — real only with a registered provider whose backend env is
  present (SMTP/SES/Twilio) or an injected sender; ``mock`` never
  counts as configured.
* aeo — engines are usable only with their API-key env present;
  readiness checks need no key. Weekly tick needs
  NM_MARKETING_AEO_BRAND.
* guardrails — evaluation runs over recorded metric snapshots;
  pause/scale/label/alert execution needs an ad-platform executor,
  which no production caller wires today, so actions report
  not-executed rather than fake-firing. Spend actions additionally
  need the finance ``adspend`` mandate.
* competitor — analysis is real over stored posts; fresh scraping
  needs an injected ``scrape_fn`` (none is wired in production), so
  reports cover only what is already stored.
* briefs/content — heuristic pipeline, no external backend needed;
  search/LLM enrichment only when callers inject those functions.
"""

from __future__ import annotations

import os
from typing import Any

from .failures import failure_count, ledger_cap, record_failure
from .limits import knob_status

__all__ = ["marketing_status", "format_status"]


def _env_present(name: str) -> bool:
    return bool((os.environ.get(name) or "").strip())


def marketing_status(*, engine: Any = None, aeo_tracker: Any = None,
                    guardrail_store: Any = None,
                    competitor_store: Any = None,
                    brief_store: Any = None) -> dict[str, Any]:
    """Full honest status dict. Never raises; stores are injectable
    for tests, defaults are the production stores."""
    out: dict[str, Any] = {"ok": True, "package": "marketing",
                           "modules": {}, "limits": knob_status(),
                           "failures_recorded": failure_count(),
                           "failure_ledger_cap": ledger_cap() or "unlimited"}
    try:
        # ── send ──
        try:
            if engine is None:
                from .send import get_engine
                engine = get_engine()
            providers = engine.provider_backend_status()
            ready = [p for p in providers
                     if p["configured"] and p["enabled"]]
            st = engine.status()
            out["modules"]["send"] = {
                "can_send": bool(ready),
                "providers": providers,
                "queued": st.get("queued", 0),
                "sent_24h": st.get("sent_24h", 0),
                "failed": st.get("failed", 0),
                "dead": st.get("dead", 0),
                "blocklisted": st.get("blocklisted", 0),
                "suppressed": st.get("suppressed", 0),
                "batch_size": engine.batch_size or "unlimited",
                "missing": ([] if ready else
                            ["a registered provider with its backend env "
                             "set (DEVON_SMTP_HOST / AWS_*+DEVON_SES_FROM "
                             "/ TWILIO_*)"]),
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("marketing.standalone.send", exc)
            out["modules"]["send"] = {"can_send": False,
                                      "error": f"{type(exc).__name__}: {exc}"}

        # ── aeo ──
        try:
            from .aeo import ENGINES
            engines = [{"name": e["name"], "provider": e["provider"],
                        "api_env": e["api_env"],
                        "configured": _env_present(e["api_env"])}
                       for e in ENGINES]
            brand = (os.environ.get("NM_MARKETING_AEO_BRAND") or "").strip()
            latest = None
            try:
                if aeo_tracker is None:
                    from .aeo import AEOTracker
                    aeo_tracker = AEOTracker()
                rep = aeo_tracker.latest(brand)
                if rep is not None:
                    latest = {"brand": rep.brand, "share": rep.share,
                              "pairs": rep.total_pairs}
            except Exception as exc:  # noqa: BLE001
                record_failure("marketing.standalone.aeo_latest", exc)
            out["modules"]["aeo"] = {
                "engines": engines,
                "engines_configured": sum(1 for e in engines
                                          if e["configured"]),
                "weekly_brand": brand,
                "weekly_tick_ready": bool(brand),
                "latest_report": latest,
                "missing": ([] if any(e["configured"] for e in engines)
                            else ["at least one engine API key env "
                                  "(OPENAI_API_KEY / ANTHROPIC_API_KEY / "
                                  "GEMINI_API_KEY / PERPLEXITY_API_KEY)"])
                           + ([] if brand else
                              ["NM_MARKETING_AEO_BRAND for the weekly tick"]),
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("marketing.standalone.aeo", exc)
            out["modules"]["aeo"] = {"error": f"{type(exc).__name__}: {exc}"}

        # ── guardrails ──
        try:
            if guardrail_store is None:
                from .guardrails import GuardrailStore
                guardrail_store = GuardrailStore()
            rules = guardrail_store.list_rules()
            out["modules"]["guardrails"] = {
                "rules": len(rules),
                "active_rules": sum(1 for r in rules if r.active),
                "metrics_source": "recorded snapshots "
                                  "(record_metrics / add_metric_snapshot)",
                "executor_configured": False,
                "missing": ["ad-platform executor (Meta/Google/TikTok) — "
                            "fired actions report not-executed until one "
                            "is wired",
                            "finance 'adspend' mandate for pause/scale"],
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("marketing.standalone.guardrails", exc)
            out["modules"]["guardrails"] = {
                "error": f"{type(exc).__name__}: {exc}"}

        # ── competitor ──
        try:
            if competitor_store is None:
                from .competitor import CompetitorStore
                competitor_store = CompetitorStore()
            tracked = competitor_store.list_tracked()
            out["modules"]["competitor"] = {
                "tracked": tracked,
                "scrape_fn_wired": False,
                "missing": ["production scrape_fn — reports cover "
                            "stored posts only until one is injected"],
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("marketing.standalone.competitor", exc)
            out["modules"]["competitor"] = {
                "error": f"{type(exc).__name__}: {exc}"}

        # ── briefs / content ──
        try:
            if brief_store is None:
                from .briefs import BriefStore
                brief_store = BriefStore()
            out["modules"]["briefs"] = {
                "backend_needed": "none (heuristic pipeline; search/LLM "
                                  "enrichment only via injected fns)",
                "scheduled_drafts": len(brief_store.calendar(limit=0)),
                "missing": [],
            }
        except Exception as exc:  # noqa: BLE001
            record_failure("marketing.standalone.briefs", exc)
            out["modules"]["briefs"] = {
                "error": f"{type(exc).__name__}: {exc}"}
    except Exception as exc:  # noqa: BLE001
        record_failure("marketing.standalone.marketing_status", exc)
        out["ok"] = False
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def format_status(status: dict[str, Any] | None = None) -> str:
    """Human-readable status block for chat/CLI. Never raises."""
    try:
        st = status or marketing_status()
        m = st.get("modules", {})
        lines = ["📣 marketing status"]
        send = m.get("send", {})
        lines.append(
            f"• send: {'ready' if send.get('can_send') else 'NOT configured'}"
            f" — queued {send.get('queued', 0)}, sent(24h) "
            f"{send.get('sent_24h', 0)}, batch {send.get('batch_size')}")
        for p in send.get("providers", []):
            lines.append(
                f"  - {p['name']} ({p['kind']}): "
                + ("backend ready" if p["configured"]
                   else f"not configured — {p['reason']}"))
        aeo = m.get("aeo", {})
        lines.append(
            f"• aeo: {aeo.get('engines_configured', 0)}/"
            f"{len(aeo.get('engines', []))} engines configured; weekly "
            f"brand: {aeo.get('weekly_brand') or '(unset — tick skips)'}")
        gr = m.get("guardrails", {})
        lines.append(
            f"• guardrails: {gr.get('active_rules', 0)} active rule(s); "
            "executor not wired (actions report not-executed)")
        comp = m.get("competitor", {})
        lines.append(
            f"• competitor: {len(comp.get('tracked', []))} tracked; "
            "no production scrape_fn (stored posts only)")
        briefs = m.get("briefs", {})
        lines.append(
            f"• briefs/content: heuristic pipeline ready; "
            f"{briefs.get('scheduled_drafts', 0)} scheduled draft(s)")
        missing: list[str] = []
        for mod in m.values():
            if isinstance(mod, dict):
                missing.extend(mod.get("missing", []) or [])
        if missing:
            lines.append("missing / not wired:")
            lines.extend(f"  - {x}" for x in missing)
        lines.append(f"failures recorded: {st.get('failures_recorded', 0)} "
                     f"(ledger cap {st.get('failure_ledger_cap')})")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        record_failure("marketing.standalone.format_status", exc)
        return "marketing status unavailable."
