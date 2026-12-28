"""Default provider chain: free, local, and the operator's own models first.

This is the additive wiring point for the new providers.  It does not replace
the settings-driven chain in ``agents/context.py`` — it is the opinionated
default any caller can use when no explicit config exists:

1. **Ollama** (native) — free, local, model management built in.
2. **llama.cpp server** (``llama_cpp``) — free, local GGUF serving; on the
   owner's machines this serves their own brain (marked as an owner card).
3. **codebeast** — the owner's own hosted fine-tune via HF serverless
   (``NM_CODEBEAST_MODEL``); the broker prefers it whenever it can serve.
4. **OpenRouter ``:free``** — $0 models, rotating roster.
5. **HF serverless** — existing fallback.
6. **DeepSeek** — cheapest paid chat (``DEEPSEEK_API_KEY``).
7. **Venice** — uncensored chat (``VENICE_API_KEY``); cheapest text
   rate ~$0.12/1M input, per-model pricing varies.
8. **Gemini** — long-context paid tier (``GEMINI_API_KEY``).
9. **Anthropic** — Claude, native Messages API (``ANTHROPIC_API_KEY``).
10. **Groq free tier** — last resort only.  The operator has found Groq
    unreliable, so it is never tried before the options above.

Keyed cloud providers register only when their key is set — a provider that
can only 401 at call time adds noise to the failover chain, not value.

``sync_broker_cards`` pushes the same providers into a
:class:`~nomorals.llm.broker.ModelBroker` as :class:`ModelCard`s with honest
``local`` / ``cost_per_1k`` / ``owner`` flags, so capability routing *sees*
the free, local, and owner options instead of treating everything as generic
cloud.  Combined with ``BrokerConstraints(prefer_local=True)`` (or
``local_only=True``), the broker then routes chat to the local machine
whenever a local model is up — and with the default
``prefer_owner=True`` it routes to the owner's own models first.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "CARD_HINTS",
    "ProviderSpec",
    "build_chain",
    "codebeast_model_id",
    "is_owner_model",
    "specs_from_env",
    "sync_broker_cards",
]


class ProviderSpec:
    """One chain entry: build_provider kind + constructor kwargs + card hints."""

    def __init__(
        self,
        name: str,
        kind: str,
        *,
        kwargs: dict[str, Any] | None = None,
        local: bool = False,
        cost_per_1k: float = 0.0,
        context_len: int = 0,
        env_key: str = "",
        env_keys: tuple[str, ...] = (),
        owner: bool = False,
        api_key_pool: list[str] | None = None,
    ) -> None:
        self.name = name
        self.kind = kind
        self.kwargs = dict(kwargs or {})
        self.local = local
        self.cost_per_1k = cost_per_1k
        self.context_len = context_len
        self.env_key = env_key
        #: Alternative env var NAMES for the same key (Gemini:
        #: GEMINI_API_KEY / GOOGLE_API_KEY) — any one present counts.
        self.env_keys = tuple(env_keys) or ((env_key,) if env_key else ())
        #: The operator's own model — the broker prefers owner cards whenever
        #: one can serve.
        self.owner = owner
        #: Extra API keys for the provider's key pool (Bifrost pattern: a
        #: 429 rotates to the next key before failing over).  When empty,
        #: :func:`specs_from_env` fills it from ``<PREFIX>_API_KEYS``.
        self.api_key_pool = list(api_key_pool or [])

    def available(self) -> bool:
        """Keyed providers are only usable when their key exists.

        Resolution is the single point in ``llm/provider_keys.py``
        (registry env names: bare vendor name + ``NM_`` twin +
        aliases), so the defaults ladder and the settings chain can
        never disagree about whether a key is present.
        """
        if not self.env_keys:
            return True
        from .provider_keys import resolve_provider_key

        resolved = resolve_provider_key(self.kind)
        if resolved.env_names:
            return resolved.present
        return any(os.environ.get(name) for name in self.env_keys)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "local": self.local,
            "cost_per_1k": self.cost_per_1k,
            "context_len": self.context_len,
            "available": self.available(),
        }


#: Broker-card hints for the providers this module knows.  Keys are the
#: router registration names produced by :func:`specs_from_env`.
CARD_HINTS: dict[str, dict[str, Any]] = {
    # The operator's local server serves their own brain (codebeast GGUF on
    # the phone / workstation) — mark it owner so the broker prefers it.
    "ollama": {"local": True, "cost_per_1k": 0.0},
    "llama_cpp": {"local": True, "cost_per_1k": 0.0, "owner": True},
    "codebeast": {"local": False, "cost_per_1k": 0.0, "owner": True},
    "groq": {"local": False, "cost_per_1k": 0.0, "context_len": 131072,
             "tags": ("fast", "planning", "long-context")},
    "openrouter": {"local": False, "cost_per_1k": 0.0},
    "hf_serverless": {"local": False, "cost_per_1k": 0.0},
    "deepseek": {"local": False, "cost_per_1k": 0.00014, "context_len": 65536},
    # Venice: cheapest text input rate on the account ($0.12/1M, Inkling
    # 2 Mini, per Venice's docs 2026-11-24) — per-model pricing varies,
    # and any free allowance lives on the owner's Venice account.
    "venice": {"local": False, "cost_per_1k": 0.00012},
    "gemini": {"local": False, "cost_per_1k": 0.0003, "context_len": 1048576,
               "tags": ("fast", "planning", "long-context")},
    "anthropic": {"local": False, "cost_per_1k": 0.003, "context_len": 200000},
}


#: The operator's own hosted model (their fine-tune), served through the HF
#: serverless router when a token is available.  Override with
#: ``NM_CODEBEAST_MODEL`` — e.g. the 7b-vl checkpoint once it lands.
def codebeast_model_id() -> str:
    return (os.environ.get("NM_CODEBEAST_MODEL", "") or "").strip() \
        or "Cutyp/codebeast-7b-vl"


def is_owner_model(model_id: str) -> bool:
    """True when ``model_id`` names one of the operator's own models.

    Drives :class:`~nomorals.llm.capabilities.ModelCard` owner marking for
    chains that are not built by :func:`specs_from_env` (e.g. the
    settings-driven chain in ``agents/context.py``): whenever the operator
    points any provider at their own fine-tune, the broker prefers it.
    Matching is by model-id fragment, not provider name — it works no
    matter which backend serves the checkpoint.
    """
    low = (model_id or "").strip().lower()
    if not low:
        return False
    if low == codebeast_model_id().lower():
        return True
    return "codebeast" in low


def specs_from_env() -> list[ProviderSpec]:
    """The recommended chain, filtered by what is actually usable here.

    Order (opinionated, free/local/owner first):

    1. **Ollama** (native) — free, local, model management built in.
    2. **llama.cpp server** (``llama_cpp``) — free, local GGUF serving; on
       the owner's machines this serves their own brain (owner card).
    3. **codebeast** — the owner's own hosted fine-tune via HF serverless
       (``NM_CODEBEAST_MODEL``, default ``Cutyp/codebeast-7b-vl``); the
       broker prefers it whenever it can serve.
    4. **OpenRouter ``:free``** — $0 models, rotating roster.
    5. **HF serverless** — generic fallback.
    6. **DeepSeek** — cheapest paid chat (``DEEPSEEK_API_KEY``).
    7. **Venice** — uncensored chat (``VENICE_API_KEY``).
    8. **Gemini** — long-context paid tier (``GEMINI_API_KEY``).
    9. **Anthropic** — Claude, native Messages API (``ANTHROPIC_API_KEY``).
    10. **Groq free tier** — last resort.  The operator has found Groq
        unreliable, so it sits at the end of the chain: still a fallback,
        never the first thing tried.
    """
    specs = [
        ProviderSpec(
            "ollama", "ollama", local=True,
            kwargs={"base_url": os.environ.get("OLLAMA_HOST", "http://localhost:11434")},
        ),
        ProviderSpec(
            "llama_cpp", "llama_cpp", local=True, owner=True,
            kwargs={"base_url": os.environ.get("LLAMA_CPP_URL", "http://localhost:8080")},
        ),
        ProviderSpec(
            "codebeast", "hf_serverless", owner=True,
            kwargs={"model": codebeast_model_id()},
            env_key="HF_TOKEN",
        ),
        ProviderSpec(
            "openrouter", "openrouter",
            kwargs={"model": os.environ.get("OPENROUTER_MODEL", "openrouter/free"),
                    **_models_kwarg("OPENROUTER_MODELS")},
            env_key="OPENROUTER_API_KEY",
        ),
        ProviderSpec(
            "hf_serverless", "hf_serverless",
            # Default verified live on the HF router catalog (Oct 2026);
            # microsoft/Phi-3.5-mini-instruct is not served there.
            kwargs={"model": os.environ.get("HF_MODEL", "meta-llama/Llama-3.1-8B-Instruct")},
            env_key="HF_TOKEN",
        ),
        ProviderSpec(
            "deepseek", "deepseek",
            kwargs={"model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")},
            context_len=65536, env_key="DEEPSEEK_API_KEY",
        ),
        ProviderSpec(
            "venice", "venice",
            kwargs={"model": os.environ.get("VENICE_MODEL", "venice-uncensored-1-2"),
                    **_models_kwarg("VENICE_MODELS")},
            env_key="VENICE_API_KEY",
        ),
        ProviderSpec(
            "gemini", "gemini",
            kwargs={"model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")},
            context_len=1048576, env_key="GEMINI_API_KEY",
            env_keys=("GEMINI_API_KEY", "GOOGLE_API_KEY",
                      "NM_GEMINI_API_KEY", "NM_GOOGLE_API_KEY"),
        ),
        ProviderSpec(
            "anthropic", "anthropic",
            kwargs={"model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")},
            context_len=200000, env_key="ANTHROPIC_API_KEY",
        ),
        ProviderSpec(
            "groq", "groq",
            kwargs={"model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
                    **_models_kwarg("GROQ_MODELS")},
            context_len=131072, env_key="GROQ_API_KEY",
            env_keys=("GROQ_API_KEY", "NM_GROQ_API_KEY"),
        ),
    ]
    return [s for s in specs if s.available()]


def _models_kwarg(env_name: str) -> dict[str, Any]:
    """``{"fallback_models": [...]}`` from a comma-separated env list.

    ``GROQ_MODELS`` / ``OPENROUTER_MODELS``: the operator's ordered
    in-provider fallback models. Empty dict when unset — the provider
    then uses its built-in known-good roster.
    """
    raw = os.environ.get(env_name, "") or ""
    models = [m.strip() for m in raw.split(",") if m.strip()]
    return {"fallback_models": models} if models else {}


def key_pool_from_env(env_key: str) -> list[str]:
    """Extra keys for a provider's key pool.

    ``<PREFIX>_API_KEYS`` (comma-separated) supplements the primary
    ``<PREFIX>_API_KEY`` — e.g. ``GROQ_API_KEYS="k1,k2,k3"``.  A 429
    rotates to the next key before the router fails over (Bifrost key
    pooling).  Never raises.
    """
    try:
        raw = os.environ.get(f"{env_key}S", "") or ""
        keys = [k.strip() for k in raw.split(",") if k.strip()]
        primary = (os.environ.get(env_key, "") or "").strip()
        if primary and primary in keys:
            keys.remove(primary)
        return keys
    except Exception:  # noqa: BLE001
        return []


def build_chain(specs: list[ProviderSpec] | None = None):
    """Build an :class:`LLMRouter` from specs (first spec is primary).

    Providers that fail to construct are skipped with a log line — one bad
    backend must not block the chain.
    """
    from ..core.logging_setup import get_logger
    from .providers import build_provider
    from .router import LLMRouter, daily_budget_from_env

    _log = get_logger(__name__)
    router = LLMRouter(daily_budget_usd=daily_budget_from_env())
    for index, spec in enumerate(specs if specs is not None else specs_from_env()):
        kwargs = dict(spec.kwargs)
        # Key pool (Bifrost): extra keys from the spec or <PREFIX>_API_KEYS.
        pool = list(spec.api_key_pool) or (
            key_pool_from_env(spec.env_key) if spec.env_key else [])
        if pool:
            kwargs["api_keys"] = pool
        try:
            provider = build_provider(spec.kind, **kwargs)
        except TypeError as exc:
            if pool and "api_keys" in str(exc):
                # Backend has no key-pool support — build without it.
                kwargs.pop("api_keys", None)
                try:
                    provider = build_provider(spec.kind, **kwargs)
                except Exception as exc2:  # noqa: BLE001
                    _log.warning("could not build provider %s (%s): %s",
                                 spec.name, spec.kind, exc2)
                    continue
            else:
                _log.warning("could not build provider %s (%s): %s",
                             spec.name, spec.kind, exc)
                continue
        except Exception as exc:  # noqa: BLE001 - one bad backend, not a dead chain
            _log.warning("could not build provider %s (%s): %s",
                         spec.name, spec.kind, exc)
            continue
        router.add(provider, primary=index == 0, name=spec.name)
    return router


def sync_broker_cards(broker: Any, router: Any,
                      hints: dict[str, dict[str, Any]] | None = None) -> list[Any]:
    """Register one :class:`ModelCard` per router provider on the broker.

    Starts from :meth:`ModelBroker.build_from_router` (capabilities derived
    from each provider's tokens) and then applies the local/cost/context hints
    so free-and-local routing actually has data to prefer.  Additive: cards
    already on the broker for other providers are kept.
    """
    hints = hints if hints is not None else CARD_HINTS
    cards = broker.build_from_router(router)
    for card in cards:
        hint = hints.get(card.provider) or {}
        if "local" in hint:
            card.local = bool(hint["local"])
        if "cost_per_1k" in hint:
            card.cost_per_1k = float(hint["cost_per_1k"])
        if hint.get("context_len") and not card.context_len:
            card.context_len = int(hint["context_len"])
        if hint.get("tags"):
            card.tags = frozenset(set(card.tags) | set(hint["tags"]))
        if "owner" in hint:
            card.owner = bool(hint["owner"])
        broker.register(card)
    return cards
