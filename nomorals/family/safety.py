"""Household-owner-configured content filtering for family mode.

This is NOT a moral gate on Devon and NOT an imposed default on a
household. It is one household owner's own configuration for the
members *that owner* assigned the ``child`` / ``teen`` roles:

* Role assignment is an owner act. ``Household.add_person`` requires
  the roster owner for every member after bootstrap (the first
  member must be the owner), and ``Household.set_role`` is likewise
  owner-only. Nobody is ever silently made a ``child``: the chat/CLI
  surfaces default a new member to ``adult`` (or ``owner`` at
  bootstrap), so ``child``/``teen`` exist in a household only because
  its owner explicitly chose them. The shipped default
  (child=``refuse``, teen=``mask``) therefore only ever applies
  inside a household whose owner made that role choice — see
  ``docs/WAVE58_FAMILY_SAFETY.md`` for the audit reasoning.
* The owner can turn filtering **entirely off** for their household,
  set each of child/teen independently to ``off`` | ``mask`` |
  ``refuse``, and add/remove terms overriding the locale pack
  (``Household.set_safety_config``; persisted per household root in
  ``safety.json`` by ``store.PerPersonStore``, so one household's
  config can never affect another's). When the owner disables it,
  no filtering is imposed: child/teen text passes unchanged.
* ADULT / OWNER always pass unchanged, whatever the config says.
  Flags are still reported so callers can log / warn; reporting is
  information, not filtering.

No silent behaviour: every result dict reports the effective
``mode`` applied, whether filtering is ``enabled``, and the
``config_source`` — ``"owner-configured"`` when the household owner
saved a config, ``"default:owner-assigned-role"`` when the shipped
default is in force for owner-assigned child/teen roles.

Matching is word-boundary, case-insensitive, over the locale pack
terms plus the owner's ``extra_terms`` minus the owner's
``removed_terms``. The locale packs (``locales.py``) are a starting
list the owner overrides, never a fixed moral vocabulary.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from . import locales as locales_mod
from . import roles as roles_mod

__all__ = [
    "MODES",
    "DEFAULT_SAFETY_CONFIG",
    "SOURCE_DEFAULT",
    "SOURCE_OWNER",
    "default_safety_config",
    "normalize_safety_config",
    "effective_mode",
    "effective_terms",
    "scan_text",
    "is_kid_safe",
    "filter_for_role",
    "mask_text",
]

#: The modes an owner may set per child/teen role.
MODES: tuple[str, ...] = ("off", "mask", "refuse")

#: Config provenance labels reported in every result dict.
SOURCE_DEFAULT = "default:owner-assigned-role"
SOURCE_OWNER = "owner-configured"

_CONFIG_KEYS = frozenset({
    "enabled", "child_mode", "teen_mode",
    "extra_terms", "removed_terms",
    "source", "configured_by", "updated_ts",
})

#: Shipped default, in force only for owner-assigned child/teen
#: roles until the household owner saves their own config.
DEFAULT_SAFETY_CONFIG: dict[str, Any] = {
    "enabled": True,
    "child_mode": "refuse",
    "teen_mode": "mask",
    "extra_terms": [],
    "removed_terms": [],
    "source": SOURCE_DEFAULT,
}


def _normalize_terms(value: Any, key: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise ValueError(f"safety config {key!r} must be a list of terms")
    out: list[str] = []
    for term in value:
        if not isinstance(term, str):
            raise ValueError(
                f"safety config {key!r} terms must be strings, "
                f"got {type(term).__name__}")
        cleaned = " ".join(term.strip().lower().split())
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def _normalize_mode(value: Any, key: str) -> str:
    mode = str(value or "").strip().lower()
    if mode not in MODES:
        raise ValueError(
            f"safety config {key!r} must be one of {MODES}, got {value!r}")
    return mode


def default_safety_config() -> dict[str, Any]:
    """A fresh copy of the shipped default config."""
    cfg = dict(DEFAULT_SAFETY_CONFIG)
    cfg["extra_terms"] = []
    cfg["removed_terms"] = []
    return cfg


def normalize_safety_config(
        raw: Mapping[str, Any] | None,
        *, source: str | None = None) -> dict[str, Any]:
    """Validate + normalise a safety config dict; raises ValueError.

    ``None`` yields the shipped default. Unknown keys are refused
    rather than stored (a typo'd key must not silently do nothing —
    the same rule ``store.put_profile`` applies). A term listed in
    both ``extra_terms`` and ``removed_terms`` is refused as
    contradictory instead of silently picking a winner.
    """
    if raw is None:
        cfg = default_safety_config()
        if source is not None:
            cfg["source"] = source
        return cfg
    if not isinstance(raw, Mapping):
        raise ValueError("safety config must be an object")
    unknown = sorted(set(raw) - _CONFIG_KEYS)
    if unknown:
        raise ValueError(f"unknown safety config key(s) {unknown}")
    cfg = default_safety_config()
    if "enabled" in raw:
        if not isinstance(raw["enabled"], bool):
            raise ValueError("safety config 'enabled' must be a bool")
        cfg["enabled"] = raw["enabled"]
    if "child_mode" in raw:
        cfg["child_mode"] = _normalize_mode(raw["child_mode"], "child_mode")
    if "teen_mode" in raw:
        cfg["teen_mode"] = _normalize_mode(raw["teen_mode"], "teen_mode")
    if "extra_terms" in raw:
        cfg["extra_terms"] = _normalize_terms(
            raw["extra_terms"], "extra_terms")
    if "removed_terms" in raw:
        cfg["removed_terms"] = _normalize_terms(
            raw["removed_terms"], "removed_terms")
    overlap = sorted(set(cfg["extra_terms"]) & set(cfg["removed_terms"]))
    if overlap:
        raise ValueError(
            f"safety config terms both added and removed: {overlap}")
    cfg["source"] = source or str(raw.get("source") or SOURCE_OWNER)
    if raw.get("configured_by"):
        cfg["configured_by"] = str(raw["configured_by"])
    if raw.get("updated_ts"):
        cfg["updated_ts"] = float(raw["updated_ts"])
    return cfg


def effective_mode(role: str,
                   config: Mapping[str, Any] | None = None) -> str:
    """The mode that applies to ``role`` under ``config``.

    Adult/owner are always ``"off"`` (unchanged); a disabled config
    is ``"off"`` for everyone; otherwise the owner's per-role mode.
    """
    role = roles_mod.validate_role(role)
    cfg = normalize_safety_config(config) if config is not None \
        else default_safety_config()
    if not cfg["enabled"] or role in (roles_mod.ADULT, roles_mod.OWNER):
        return "off"
    return str(cfg["child_mode"] if role == roles_mod.CHILD
               else cfg["teen_mode"])


def effective_terms(locale: str | None = None,
                    config: Mapping[str, Any] | None = None,
                    ) -> tuple[str, ...]:
    """Locale pack terms + owner extras - owner removals, order kept."""
    cfg = normalize_safety_config(config) if config is not None \
        else default_safety_config()
    removed = set(cfg["removed_terms"])
    out: list[str] = []
    for term in (*locales_mod.blocked_terms_for(locale),
                 *cfg["extra_terms"]):
        term = term.lower()
        if term not in removed and term not in out:
            out.append(term)
    return tuple(out)


def _pattern_for(locale: str | None,
                 config: Mapping[str, Any] | None = None,
                 ) -> re.Pattern[str] | None:
    terms = effective_terms(locale, config)
    if not terms:
        return None
    escaped = [re.escape(t) for t in terms]
    # Lookarounds rather than \b so owner terms that start/end with
    # a non-word character still match as whole terms.
    return re.compile(r"(?<!\w)(?:" + "|".join(escaped) + r")(?!\w)",
                      re.IGNORECASE)


def scan_text(text: str, locale: str | None = None,
              config: Mapping[str, Any] | None = None) -> list[str]:
    """Effective terms found in ``text`` (lowercased, unique)."""
    if not text:
        return []
    pattern = _pattern_for(locale, config)
    if pattern is None:
        return []
    found: list[str] = []
    for m in pattern.finditer(text):
        term = m.group(0).lower()
        if term not in found:
            found.append(term)
    return found


def is_kid_safe(text: str, locale: str | None = None,
                config: Mapping[str, Any] | None = None) -> bool:
    """True iff ``text`` contains no effective terms for ``locale``.

    Descriptive, not a gate: it reports against the owner's term
    list whether or not filtering is enabled.
    """
    return not scan_text(text, locale, config)


def mask_text(text: str, locale: str | None = None,
              config: Mapping[str, Any] | None = None) -> str:
    """Replace each effective term with ``***``, preserving the rest."""
    if not text:
        return text
    pattern = _pattern_for(locale, config)
    if pattern is None:
        return text
    return pattern.sub("***", text)


def filter_for_role(text: str, role: str, locale: str | None = None,
                    config: Mapping[str, Any] | None = None,
                    ) -> dict[str, object]:
    """Apply the household config's rule for ``role``. Always a dict.

    ``{"allowed", "text", "flags", "role", "mode", "enabled",
    "config_source"}`` — ``mode`` is the effective mode applied
    (``off`` | ``mask`` | ``refuse``; adult/owner and a disabled
    config are always ``off`` and pass unchanged), ``config_source``
    says whose configuration produced it. Nothing is silent.
    """
    role = roles_mod.validate_role(role)
    cfg = normalize_safety_config(config) if config is not None \
        else default_safety_config()
    mode = effective_mode(role, cfg)
    flags = scan_text(text, locale, cfg)
    base: dict[str, object] = {
        "flags": flags,
        "role": role,
        "mode": mode,
        "enabled": bool(cfg["enabled"]),
        "config_source": cfg["source"],
    }
    if mode == "refuse" and flags:
        return {"allowed": False, "text": "", **base}
    if mode == "mask" and flags:
        return {"allowed": True, "text": mask_text(text, locale, cfg),
                **base}
    return {"allowed": True, "text": text, **base}
