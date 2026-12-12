"""Brain-tool parity for the LLM layer.

Chat surfaces had /models /cost /llmguard; Devon herself had no tool to
inspect or steer her own brain. These tools expose the live router:
status/providers, cost, budget, a probe call, and active-provider
switching — same truth the chat commands show, no second copy.
"""

from __future__ import annotations

from typing import Any

__all__ = ["register"]


def _router(context: Any) -> Any:
    from ..core.errors import ToolError

    router = getattr(context, "router", None) if context is not None else None
    if router is None:
        raise ToolError(
            "no LLM router on this context (context.router missing); "
            "the brain is not wired in this process")
    return router


def _status(context: Any) -> dict[str, Any]:
    router = _router(context)
    providers = []
    for name in router.providers():
        provider = router.get(name)
        providers.append({
            "name": name,
            "model": getattr(provider, "model_id", "") or "",
            "capabilities": sorted(getattr(provider, "capabilities", [])),
            "zero_cost": bool(getattr(provider, "zero_cost", False)),
            "cooling_down": router.is_cooling_down(name),
            "cooldown_remaining_s": round(router.cooldown_remaining(name), 1),
        })
    return {
        "active": router.active,
        "active_model": router.active_model,
        "providers": providers,
        "budget_mode": getattr(router, "budget_mode", ""),
        "daily_budget_usd": getattr(router, "daily_budget_usd", 0.0),
        "stats": router.stats_snapshot(),
    }


def register(registry: Any) -> None:
    """Attach the LLM-control tools to a registry."""
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "llm_status",
        description="Devon's own brain status: active provider/model, "
                    "the full provider chain with capabilities, "
                    "zero-cost flags, cooldowns, budget mode and "
                    "router stats. Use before claiming a provider is "
                    "down or switching models.",
        capability=Capability.FS_READ,
    )
    def llm_status() -> dict[str, Any]:
        return _status(context)

    @registry.register(
        "llm_providers",
        description="Every provider the system knows (registry specs): "
                    "capabilities, default model/base URL, auth env "
                    "keys, verification status — including providers "
                    "not in the live chain. Honest matrix, no lies.",
        capability=Capability.FS_READ,
    )
    def llm_providers() -> dict[str, Any]:
        from ..llm.providers.registry import list_provider_specs

        router = getattr(context, "router", None)
        live = set(router.providers()) if router is not None else set()
        return {"providers": [{
            "id": spec.id,
            "capabilities": sorted(spec.capabilities),
            "default_model": spec.default_model,
            "default_base_url": spec.default_base_url,
            "auth_env_keys": list(spec.auth.env_keys),
            "local": spec.local,
            "in_live_chain": spec.id in live,
            "verification": (spec.verification.status
                             if spec.verification else "unverified"),
            "notes": spec.notes,
        } for spec in list_provider_specs()]}

    @registry.register(
        "llm_cost",
        description="Metered LLM spend: totals plus per-provider and "
                    "per-operation breakdown from the cost log, and "
                    "the budget report against the daily budget.",
        capability=Capability.FS_READ,
    )
    def llm_cost(days: float = 1.0) -> dict[str, Any]:
        import time

        router = _router(context)
        log = router._cost_log()
        since = time.time() - max(0.0, float(days)) * 86400.0
        return {
            "days": days,
            "breakdown": log.breakdown(since),
            "budget": log.budget_report(
                getattr(router, "daily_budget_usd", 0.0)),
            "budget_mode": getattr(router, "budget_mode", ""),
        }

    @registry.register(
        "llm_budget",
        description="Read or set the daily LLM budget. Pass "
                    "daily_budget_usd > 0 to set it; 0/unset just "
                    "reports. Free/local providers are zero-cost and "
                    "never blocked by a missing budget.",
        capability=Capability.MODEL_CALL,
    )
    def llm_budget(daily_budget_usd: float = 0.0) -> dict[str, Any]:
        router = _router(context)
        if daily_budget_usd and float(daily_budget_usd) > 0:
            router.set_daily_budget(float(daily_budget_usd))
        return {
            "budget_mode": getattr(router, "budget_mode", ""),
            "daily_budget_usd": getattr(router, "daily_budget_usd", 0.0),
        }

    @registry.register(
        "llm_test",
        description="Probe the brain with a tiny chat call through "
                    "the real router (fallback, budget gate and all) "
                    "and report which provider/model answered, "
                    "latency, degradation and any error verbatim.",
        capability=Capability.MODEL_CALL,
    )
    def llm_test(prompt: str = "Reply with exactly: ok") -> dict[str, Any]:
        import time

        from ..llm.base import Message, SamplingParams

        router = _router(context)
        started = time.perf_counter()
        response = router.chat(
            [Message(role="user", content=prompt or "Reply with exactly: ok")],
            SamplingParams(max_tokens=16))
        return {
            "ok": response.ok,
            "text": response.text,
            "error": response.error,
            "model": response.model,
            "degraded": bool(getattr(response, "degraded", False)),
            "fallback_note": getattr(response, "fallback_note", ""),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            "usage": {
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
            },
        }

    @registry.register(
        "llm_switch",
        description="Switch the active provider in the live chain "
                    "(by provider name from llm_status). Fallback "
                    "order is preserved; this only changes who "
                    "answers first.",
        capability=Capability.MODEL_CALL,
    )
    def llm_switch(provider: str) -> dict[str, Any]:
        from ..core.errors import ToolError

        router = _router(context)
        name = (provider or "").strip()
        if name not in router.providers():
            raise ToolError(
                f"provider {name!r} is not in the live chain "
                f"({', '.join(router.providers()) or 'empty'}); "
                f"configure its key/model first, then switch")
        return {"active": router.set_active(name),
                "active_model": router.active_model}
