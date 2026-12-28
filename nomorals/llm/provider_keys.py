"""Single resolution point for keyed-provider credentials + inclusion.

Before this module every surface resolved provider keys its own way:
the settings chain gated Groq on the settings field only (a bare
``GROQ_API_KEY`` — the name every other tool uses — was skipped),
gated Gemini on the env only (a settings-held key was skipped), the
defaults ladder filtered Groq on ``GROQ_API_KEY`` alone (the
``NM_`` twin never entered), and a keyed provider absent from
``llm.provider`` / ``llm.fallback_chain`` never registered at all —
setting a key changed nothing until the operator also edited the
chain by hand.

Now one place answers, for every keyed provider in the registry:

* **Resolution** — settings value first (live ``/keys`` writes land
  there), then the registry spec's env names in order (bare vendor
  name, ``NM_`` twin, aliases like ``GOOGLE_API_KEY``).  The result
  carries the *source name* and a present boolean for surfacing;
  the value itself never appears in ``repr``/``to_dict``/logs.
* **Inclusion** — keyed providers with a resolved key auto-join the
  live chain after the explicit provider/fallback chain, in
  defaults-ladder order (Gemini's long context before Groq's
  last-resort free tier).  The operator mode is one setting,
  ``llm.auto_include_keyed`` (``NM_LLM_AUTO_INCLUDE_KEYED``):
  ``off`` = explicit chain only, ``default`` = every keyed provider
  with a key, or a comma list (``groq,gemini``) = exactly those.
  Commands stay: ``/model`` and the explicit chain always win —
  auto-inclusion only appends fallbacks, never replaces a choice.
* **Catalog** — one row per keyed provider for settings/doctor/
  registry surfacing: state ``value`` (explicitly chained),
  ``default`` (auto-included), ``off`` (key present, mode excludes
  it) or ``unavailable`` (no key — the honest reason names the env
  vars), plus offline model ids and their classes
  (chat/planning/fast/long-context).  Offline by construction:
  live discovery stays on each provider's ``catalog()``.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ResolvedKey",
    "auto_include_kinds",
    "keyed_provider_kinds",
    "parse_inclusion_mode",
    "provider_catalog_rows",
    "resolve_provider_key",
    "settings_keys_from_llm",
]

#: Defaults-ladder rank for auto-inclusion order (llm/defaults.py):
#: free/cheap first, long-context Gemini before paid Anthropic,
#: Groq's free tier last.  Keyed kinds not listed rank after these
#: in registry order — a newly registered provider joins the ladder
#: without editing this table.
_LADDER_RANK: dict[str, int] = {
    "openrouter": 40,
    "hf_serverless": 50,
    "deepseek": 60,
    "venice": 70,
    "gemini": 80,
    "anthropic": 90,
    "groq": 100,
}

#: Settings-field names that do not follow ``<kind>_api_key``.
_SETTINGS_FIELD: dict[str, str] = {
    "hf_serverless": "hf_token",
    "openai_compat": "openai_api_key",
}


@dataclass(frozen=True)
class ResolvedKey:
    """One provider's credential resolution — value never surfaces."""

    kind: str
    env_names: tuple[str, ...] = ()
    #: "settings", the env var NAME that supplied the key, or "".
    source: str = ""
    value: str = field(default="", repr=False)

    @property
    def present(self) -> bool:
        return bool(self.value)

    def unavailable_reason(self) -> str:
        """Plain no-key sentence naming env vars, or "" when present."""
        if self.present:
            return ""
        names = " or ".join(self.env_names) or "an API key"
        return (f"{self.kind}: unauthorized — no API key configured — "
                f"set {names}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.kind,
            "present": self.present,
            "source": self.source,
            "env_names": list(self.env_names),
        }


def _spec(kind: str):
    from .providers.registry import get_provider_spec

    return get_provider_spec(kind)


def keyed_provider_kinds() -> list[str]:
    """Registry kinds that authenticate with a resolvable key.

    Dynamic: derived from the provider registry's auth shapes, so a
    newly registered keyed provider is included without code edits.
    Chat capability is required — a keyed embedding/OCR-only backend
    must never join the chat failover chain.
    """
    from .providers.registry import list_provider_specs

    kinds = []
    for spec in list_provider_specs():
        if not spec.auth.env_keys:
            continue
        if "chat" not in spec.capabilities:
            continue
        if spec.requires_explicit_opt_in:
            continue
        kinds.append(spec.id)
    return kinds


def resolve_provider_key(
    kind: str,
    *,
    settings_key: str = "",
    environ: Mapping[str, str] | None = None,
) -> ResolvedKey:
    """Resolve one provider's key: settings, then env names in order."""
    from .providers.registry import canonical_kind

    canonical = canonical_kind(kind) or str(kind or "").strip().lower()
    spec = _spec(canonical)
    env_names = tuple(spec.auth.env_keys) if spec is not None else ()
    held = str(settings_key or "").strip()
    if held:
        return ResolvedKey(canonical, env_names, "settings", held)
    env = os.environ if environ is None else environ
    for name in env_names:
        value = str(env.get(name) or "").strip()
        if value:
            return ResolvedKey(canonical, env_names, name, value)
    return ResolvedKey(canonical, env_names)


def settings_keys_from_llm(llm: Any) -> dict[str, str]:
    """Settings-held keys by canonical kind (the ``/keys`` surface)."""
    out: dict[str, str] = {}
    for kind in keyed_provider_kinds():
        field_name = _SETTINGS_FIELD.get(kind, f"{kind}_api_key")
        value = str(getattr(llm, field_name, "") or "").strip()
        if value:
            out[kind] = value
    return out


def parse_inclusion_mode(raw: Any) -> tuple[str, list[str]]:
    """``off`` | ``default`` | ``value`` (+ the named kinds).

    ``off``/``false``/``no``/``0`` disables auto-inclusion;
    ``default``/``auto``/``on``/empty includes every keyed provider
    with a key; anything else is a comma list of provider kinds —
    exactly those, in the operator's order.
    """
    from .providers.registry import canonical_kind

    text = str(raw if raw is not None else "").strip().lower()
    if text in ("off", "false", "no", "0", "none"):
        return "off", []
    if text in ("", "default", "auto", "on", "true", "yes", "1"):
        return "default", []
    kinds: list[str] = []
    for part in text.replace(";", ",").split(","):
        canonical = canonical_kind(part.strip())
        if canonical and canonical not in kinds:
            kinds.append(canonical)
    return ("value", kinds) if kinds else ("default", [])


def _ladder_order(kinds: list[str]) -> list[str]:
    registry_order = {kind: i for i, kind in
                      enumerate(keyed_provider_kinds())}
    return sorted(
        kinds,
        key=lambda k: (_LADDER_RANK.get(k, 1000),
                       registry_order.get(k, 1000)),
    )


def auto_include_kinds(
    *,
    explicit: Any = (),
    mode: Any = "default",
    settings_keys: Mapping[str, str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """Keyed kinds to append after the explicit chain, in order.

    Only kinds with a resolved key join — a provider that can only
    401 at call time adds noise to failover, not value.  Explicit
    chain members are never duplicated.
    """
    from .providers.registry import canonical_kind

    state, named = parse_inclusion_mode(mode)
    if state == "off":
        return []
    already = {
        canonical_kind(str(k)) or str(k).strip().lower()
        for k in (explicit or ()) if str(k).strip()
    }
    held = dict(settings_keys or {})
    candidates = named if state == "value" else keyed_provider_kinds()
    included = []
    for kind in candidates:
        if kind in already or kind not in keyed_provider_kinds():
            continue
        resolved = resolve_provider_key(
            kind, settings_key=held.get(kind, ""), environ=environ)
        if resolved.present:
            included.append(kind)
    return included if state == "value" else _ladder_order(included)


def _offline_models(kind: str) -> tuple[list[str], list[str]]:
    """Offline roster ids + class union from the registry hook table."""
    spec = _spec(kind)
    if spec is None:
        return [], []
    ids: list[str] = []
    classes: list[str] = []
    if spec.models_hook.startswith("module:"):
        try:
            module = importlib.import_module(spec.module)
            table = getattr(
                module, spec.models_hook.split(":", 1)[1], ()) or ()
        except Exception:  # noqa: BLE001 — catalog never breaks surfacing
            table = ()
        for entry in table:
            if isinstance(entry, dict) and entry.get("id"):
                ids.append(str(entry["id"]))
                for cls in entry.get("classes") or ():
                    if cls not in classes:
                        classes.append(str(cls))
            elif isinstance(entry, str) and entry:
                ids.append(entry)
    if not ids and spec.default_model:
        ids = [spec.default_model]
    if not classes and "chat" in spec.capabilities:
        classes = ["chat"]
    return ids, classes


def provider_catalog_rows(
    *,
    explicit: Any = (),
    mode: Any = "default",
    settings_keys: Mapping[str, str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """One surfacing row per keyed provider (no key values, offline)."""
    from .providers.registry import canonical_kind

    state, named = parse_inclusion_mode(mode)
    already = {
        canonical_kind(str(k)) or str(k).strip().lower()
        for k in (explicit or ()) if str(k).strip()
    }
    held = dict(settings_keys or {})
    rows: list[dict[str, Any]] = []
    for kind in _ladder_order(keyed_provider_kinds()):
        spec = _spec(kind)
        resolved = resolve_provider_key(
            kind, settings_key=held.get(kind, ""), environ=environ)
        if kind in already:
            row_state = "value"
        elif not resolved.present:
            row_state = "unavailable"
        elif state == "off" or (state == "value" and kind not in named):
            row_state = "off"
        else:
            row_state = "default"
        models, classes = _offline_models(kind)
        rows.append({
            "provider": kind,
            "state": row_state,
            "available": resolved.present,
            "source": resolved.source,
            "env_names": list(resolved.env_names),
            "unavailable_reason": resolved.unavailable_reason(),
            "default_model": spec.default_model if spec else "",
            "capabilities": sorted(spec.capabilities) if spec else [],
            "models": models,
            "classes": classes,
        })
    return rows
