"""Wave-59 chat words: family-safety + accounts owner configuration.

Wave 58 made both configurations genuinely the owner's (household
``safety.json`` via ``Household.set_safety_config``; accounts standing
options via ``AccountOwnerOptions`` / kv ``accounts.owner_options``)
but left them code-only.  This module is the chat surface, following
the wave-57 ``/fleet`` pattern: one handler taking an explicit
context, honest labelled refusals, no silent no-reply — and NO new
catalog primaries.  The words ride the existing owner-only kinds, so
registry/census counts do not move and surface parity is inherited
(personal scope on every surface: identity authorizes, the reply
routes private out of groups; CLI parity via ``nm family safety`` /
``nm account config`` delegating here).

Family safety (household owner / roster admin only, per-household
tenant isolation is structural — one household root, one config)::

    /family safety                     show config + source
    /family safety on|off              filtering entirely on/off
    /family safety child off|mask|refuse
    /family safety teen  off|mask|refuse
    /family safety add-term <term…>    owner extra term(s)
    /family safety remove-term <term…> owner removed term(s)
    /family safety extra a,b | removed a,b | clear-terms | reset

Accounts config (owner only; persisted to the tenant db kv, read by
creator / signup driver / provisioning / trial alike)::

    /account config                    show config + source
    /account config cap 3|unlimited    max_accounts_per_service
    /account config auto-confirm on|off   standing persona authorization
    /account config force-new on|off      additional-account default
    /account config name-shape realistic|disposable|default
    (several settings may ride one tail; key=value forms work too)

Per-call words on the action commands themselves:
``/trial assist <p> [force-new] [name-shape=disposable] [persona]
[name=First_Last] [--yes]`` and ``/provision <svc> [force-new]``.

Natural language: :func:`parse_owner_config_text` maps plain owner
phrasing ("turn off kid-safe filtering", "cap accounts at 2 per
service", "auto-confirm personas from now on", …) to the same
canonical tails — Stephanie never has to memorize commands.  The
runtime hook is owner-DM only; the slash forms work on every
surface with private reply routing.

Every show/change reply carries tappable buttons (callback = the
command it names, Telegram budget-checked by the button layer) AND
the same choices as numbered text picks, so buttonless surfaces
(WhatsApp text, SMS, CLI) lose nothing.  Refusals name the owner's
own configuration as the reason — never a standing moral policy.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

__all__ = [
    "OWNER_CONFIG_KINDS", "FAMILY_SAFETY_VERBS", "ACCOUNT_CONFIG_VERBS",
    "OwnerConfigContext", "OwnerConfigResult",
    "handle_owner_config_command", "parse_owner_config_text",
    "parse_trial_assist_tail", "parse_provision_tail",
    "is_family_safety_tail", "is_account_config_tail",
]

#: Existing primaries this module extends — deliberately no new kind.
OWNER_CONFIG_KINDS: tuple[str, ...] = ("family", "account")

FAMILY_SAFETY_VERBS: tuple[str, ...] = (
    "safety", "kid-safe", "kidsafe", "kid_safe", "filtering",
)
ACCOUNT_CONFIG_VERBS: tuple[str, ...] = (
    "config", "cap", "max-accounts", "auto-confirm", "standing-auth",
    "force-new", "name-shape", "persona-name-shape", "owner-contacts",
)

_MODES = ("off", "mask", "refuse")
_ON = {"on", "yes", "true", "1", "enable", "enabled"}
_OFF = {"off", "no", "false", "0", "disable", "disabled"}


@dataclass(frozen=True)
class OwnerConfigContext:
    """Who is asking + the tenant stores.  Built by the dispatcher;
    the handler never guesses authority or tenancy."""

    is_owner: bool = False
    household: Any = None          # family Household (tenant root)
    actor_id: str = ""             # roster owner person_id
    db: Any = None                 # tenant Database (accounts kv)
    environ: Mapping[str, str] | None = None


@dataclass(frozen=True)
class OwnerConfigResult:
    ok: bool
    action: str
    reply: str
    data: dict[str, Any] = field(default_factory=dict)
    #: (label, callback-without-slash) — the numbered picks in the
    #: reply text name the same commands for buttonless surfaces.
    buttons: tuple[tuple[str, str], ...] = ()


def _picks(buttons: tuple[tuple[str, str], ...]) -> str:
    if not buttons:
        return ""
    lines = ["tap a button, or send one of these:"]
    lines += [f"  {i}. /{cb} — {label}"
              for i, (label, cb) in enumerate(buttons, 1)]
    return "\n".join(lines)


def _with_picks(text: str,
                buttons: tuple[tuple[str, str], ...]) -> str:
    picks = _picks(buttons)
    return f"{text}\n{picks}" if picks else text


_DENIED = ("that one's just for the owner. (Family safety and "
           "account configuration are the household/tenant owner's "
           "own settings.)")


# ------------------------------------------------------------ family

_FAMILY_USAGE = (
    "usage: /family safety [show] · /family safety on|off · "
    "/family safety child|teen off|mask|refuse · "
    "/family safety add-term <term> · "
    "/family safety remove-term <term> · "
    "/family safety extra a,b · /family safety removed a,b · "
    "/family safety clear-terms · /family safety reset\n"
    "plain words work too: \"turn off kid-safe filtering\", "
    "\"mask teens\", \"add vaping to the safety terms\".")


def is_family_safety_tail(tail: str) -> bool:
    parts = (tail or "").strip().split(None, 1)
    return bool(parts) and parts[0].lower() in FAMILY_SAFETY_VERBS


def _family_buttons(cfg: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    toggle = ("Turn filtering OFF", "family safety off") \
        if cfg.get("enabled") else ("Turn filtering ON",
                                    "family safety on")
    return (toggle,
            ("Child: mask", "family safety child mask"),
            ("Child: refuse", "family safety child refuse"),
            ("Child: off", "family safety child off"),
            ("Teen: mask", "family safety teen mask"),
            ("Teen: refuse", "family safety teen refuse"),
            ("Teen: off", "family safety teen off"))


def _render_family(cfg: Mapping[str, Any], head: str) -> OwnerConfigResult:
    extra = list(cfg.get("extra_terms") or [])
    removed = list(cfg.get("removed_terms") or [])
    source = str(cfg.get("source") or "")
    source_note = ("your saved household config"
                   if source == "owner-configured" else
                   "shipped default for the child/teen roles you "
                   "assigned — change any of it and it becomes yours")
    lines = [
        head,
        f"  filtering: {'ON' if cfg.get('enabled') else 'OFF'}"
        + ("" if cfg.get("enabled") else
           " — child/teen text passes unchanged, nothing imposed"),
        f"  child: {cfg.get('child_mode')} · teen: "
        f"{cfg.get('teen_mode')} · adult/owner: always unchanged",
        f"  your extra terms: {', '.join(extra) or '(none)'}",
        f"  your removed terms: {', '.join(removed) or '(none)'}",
        f"  source: {source} ({source_note})",
    ]
    if cfg.get("configured_by"):
        lines.append(f"  configured by: {cfg['configured_by']}")
    buttons = _family_buttons(cfg)
    return OwnerConfigResult(
        True, "family_safety_show",
        _with_picks("\n".join(lines), buttons),
        {"config": dict(cfg), "source": source}, buttons)


def _split_terms(raw: str) -> list[str]:
    return [t.strip() for t in re.split(r"[,;]", raw or "")
            if t.strip()]


def _parse_family_safety(rest: str) -> tuple[dict[str, Any], str]:
    """(set_safety_config kwargs, error).  Empty kwargs = show."""
    text = (rest or "").strip()
    low = text.lower()
    if low in ("", "show", "status", "config", "help"):
        return {}, ""
    # key=value forms, possibly several: child=mask teen=off enabled=off
    if "=" in text and all("=" in tok for tok in text.split()):
        kwargs: dict[str, Any] = {}
        for tok in text.split():
            key, _, value = tok.partition("=")
            key, value = key.strip().lower(), value.strip().lower()
            if key in ("enabled", "on", "filtering"):
                if value in _ON:
                    kwargs["enabled"] = True
                elif value in _OFF:
                    kwargs["enabled"] = False
                else:
                    return {}, f"enabled must be on|off, got {value!r}"
            elif key in ("child", "child_mode", "teen", "teen_mode"):
                if value not in _MODES:
                    return {}, (f"{key} mode must be off|mask|refuse, "
                                f"got {value!r}")
                kwargs[f"{key.split('_')[0]}_mode"] = value
            elif key in ("extra", "extra_terms"):
                kwargs["extra_terms"] = _split_terms(value)
            elif key in ("removed", "removed_terms"):
                kwargs["removed_terms"] = _split_terms(value)
            else:
                return {}, f"unknown safety setting {key!r}"
        return kwargs, ""
    words = low.split()
    head = words[0]
    tail = text.split(None, 1)[1] if len(words) > 1 else ""
    if head in _ON or low in ("turn on", "enable filtering"):
        return {"enabled": True}, ""
    if head in _OFF or low in ("turn off", "disable filtering"):
        return {"enabled": False}, ""
    if head in ("child", "teen", "children", "teens", "kids"):
        role = "child" if head in ("child", "children", "kids") \
            else "teen"
        mode = tail.strip().lower().split()[0] if tail.strip() else ""
        mode = {"masked": "mask", "refused": "refuse",
                "block": "refuse", "blocked": "refuse",
                "none": "off"}.get(mode, mode)
        if mode not in _MODES:
            return {}, (f"/family safety {role} needs a mode: "
                        f"off|mask|refuse")
        return {f"{role}_mode": mode}, ""
    if head in ("add-term", "add_term", "add", "extra-term"):
        terms = _split_terms(tail)
        if not terms:
            return {}, "usage: /family safety add-term <term>"
        return {"add_terms": terms}, ""
    if head in ("remove-term", "remove_term", "remove", "drop-term",
                "unblock"):
        terms = _split_terms(tail)
        if not terms:
            return {}, "usage: /family safety remove-term <term>"
        return {"remove_terms": terms}, ""
    if head in ("extra", "extra-terms", "extra_terms"):
        return {"extra_terms": _split_terms(tail)}, ""
    if head in ("removed", "removed-terms", "removed_terms"):
        return {"removed_terms": _split_terms(tail)}, ""
    if head in ("clear-terms", "clear_terms"):
        return {"extra_terms": [], "removed_terms": []}, ""
    if head == "reset":
        return {"enabled": True, "child_mode": "refuse",
                "teen_mode": "mask", "extra_terms": [],
                "removed_terms": []}, ""
    # natural fragments inside the safety verb
    m = re.search(r"\b(child|children|kid|kids|teen|teens)\b.*?"
                  r"\b(off|mask|masked|refuse|refused|block)\b", low)
    if m:
        role = "teen" if m.group(1).startswith("teen") else "child"
        mode = {"masked": "mask", "refused": "refuse",
                "block": "refuse"}.get(m.group(2), m.group(2))
        return {f"{role}_mode": mode}, ""
    m = re.search(r"\b(mask|refuse|block)\b.*?"
                  r"\b(child|children|kid|kids|teen|teens)\b", low)
    if m:
        role = "teen" if m.group(2).startswith("teen") else "child"
        mode = "mask" if m.group(1) == "mask" else "refuse"
        return {f"{role}_mode": mode}, ""
    if re.search(r"\b(off|disable|stop|no)\b.*\b(filter|filtering|"
                 r"safety)\b", low) or "turn it off" in low:
        return {"enabled": False}, ""
    if re.search(r"\b(on|enable)\b.*\b(filter|filtering|safety)\b",
                 low) or "turn it on" in low:
        return {"enabled": True}, ""
    return {}, f"don't understand {text!r} for family safety."


def _handle_family(tail: str, ctx: OwnerConfigContext
                   ) -> OwnerConfigResult | None:
    if not is_family_safety_tail(tail):
        return None
    if not ctx.is_owner:
        return OwnerConfigResult(False, "denied", _DENIED)
    if ctx.household is None:
        return OwnerConfigResult(
            False, "family_safety",
            "no household here yet — /family add owner <your name> "
            "sets you up as the first owner, then /family safety "
            "is yours to configure.")
    rest = (tail or "").strip().split(None, 1)
    kwargs, error = _parse_family_safety(rest[1] if len(rest) > 1
                                         else "")
    if error:
        return OwnerConfigResult(
            False, "family_safety",
            f"⛔ {error} Nothing changed.\n{_FAMILY_USAGE}")
    actor = ctx.actor_id or "owner"
    try:
        if not kwargs:
            cfg = ctx.household.get_safety_config(
                actor_id=actor, actor_role="owner")
            return _render_family(
                cfg, "🛡 family safety — this household's config:")
        cfg = ctx.household.set_safety_config(
            actor_id=actor, actor_role="owner", **kwargs)
    except PermissionError as exc:
        return OwnerConfigResult(
            False, "family_safety",
            f"⛔ refused (owner-config): {exc} Only this "
            "household's roster owner changes its safety config; "
            "nothing changed.")
    except (ValueError, KeyError, LookupError) as exc:
        return OwnerConfigResult(
            False, "family_safety",
            f"⛔ refused (owner-config): {exc} Nothing changed.\n"
            f"{_FAMILY_USAGE}")
    changed = ", ".join(sorted(kwargs))
    return _render_family(
        cfg, f"✅ family safety updated ({changed}) — your "
             "household config now:")


# ------------------------------------------------------------ accounts

_ACCOUNT_USAGE = (
    "usage: /account config [show] · /account config cap "
    "<n|unlimited> · /account config auto-confirm on|off · "
    "/account config force-new on|off · /account config "
    "name-shape realistic|disposable|default\n"
    "plain words work too: \"cap accounts at 2 per service\", "
    "\"unlimited accounts\", \"auto-confirm personas\", "
    "\"use disposable persona names\". Per signup: "
    "/trial assist <service> force-new name-shape=disposable · "
    "/provision <service> force-new.")


def is_account_config_tail(tail: str) -> bool:
    parts = (tail or "").strip().split(None, 1)
    if not parts:
        return False
    head = parts[0].lower()
    return head in ACCOUNT_CONFIG_VERBS or head.startswith(
        ("cap=", "auto-confirm=", "auto_confirm=", "force-new=",
         "force_new=", "name-shape=", "name_shape=",
         "max_accounts_per_service="))


def _account_buttons(opts: Any) -> tuple[tuple[str, str], ...]:
    return (
        ("Cap: unlimited", "account config cap unlimited"),
        ("Cap: 1 per service", "account config cap 1"),
        ("Auto-confirm personas: "
         + ("OFF" if opts.auto_confirm_personas else "ON"),
         "account config auto-confirm "
         + ("off" if opts.auto_confirm_personas else "on")),
        ("Force new account: "
         + ("OFF" if opts.force_new_account else "ON"),
         "account config force-new "
         + ("off" if opts.force_new_account else "on")),
        ("Persona names: realistic",
         "account config name-shape realistic"),
        ("Persona names: disposable",
         "account config name-shape disposable"),
    )


def _render_account(opts: Any, source: str,
                    head: str) -> OwnerConfigResult:
    cap = opts.max_accounts_per_service
    lines = [
        head,
        "  max accounts per service: "
        + ("unlimited (no cap)" if cap is None else
           f"{cap} (your owner-configured cap — reaching it "
           "refuses as your config, never a standing policy)"),
        f"  auto-confirm personas: "
        f"{'ON — standing authorization, no per-persona confirm' if opts.auto_confirm_personas else 'off — each drafted persona asks you once'}",
        f"  force new account: "
        f"{'ON — additional-account route by default' if opts.force_new_account else 'off — reuse/exactly-once by default'}",
        f"  persona name shape: "
        f"{opts.persona_name_shape or 'realistic (default)'}",
        f"  owner contacts in persona signups: "
        f"{'allowed' if opts.allow_owner_contacts else 'protected'}",
        f"  source: {source}",
    ]
    buttons = _account_buttons(opts)
    return OwnerConfigResult(
        True, "account_config_show",
        _with_picks("\n".join(lines), buttons),
        {"options": opts.to_dict(), "source": source}, buttons)


def _parse_bool_word(word: str) -> bool | None:
    w = (word or "").strip().lower()
    if w in _ON:
        return True
    if w in _OFF:
        return False
    return None


def _parse_account_config(rest: str) -> tuple[dict[str, Any], str]:
    """(owner-option overrides, error).  Empty = show.  Several
    settings may ride one tail, space or key=value form."""
    text = (rest or "").strip()
    if text.lower() in ("", "show", "status", "help"):
        return {}, ""
    tokens = text.replace(",", " ").split()
    out: dict[str, Any] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i].lower()
        key, eq, value = tok.partition("=")
        key = key.replace("_", "-")
        if not eq:
            value = tokens[i + 1].lower() if i + 1 < len(tokens) \
                else ""
        consumed = 1 if eq else 2
        if key in ("cap", "max-accounts", "max-accounts-per-service",
                   "limit"):
            if not value:
                return {}, "cap needs a number or 'unlimited'"
            if value in ("unlimited", "none", "0", "off", "no-cap"):
                out["max_accounts_per_service"] = None
            elif value.isdigit() and int(value) > 0:
                out["max_accounts_per_service"] = int(value)
            else:
                return {}, (f"cap must be a positive number or "
                            f"'unlimited', got {value!r}")
        elif key in ("auto-confirm", "auto-confirm-personas",
                     "standing-auth", "standing-authorization"):
            parsed = _parse_bool_word(value)
            if parsed is None:
                return {}, "auto-confirm needs on|off"
            out["auto_confirm_personas"] = parsed
        elif key in ("force-new", "force-new-account", "new-account",
                     "additional-account"):
            parsed = _parse_bool_word(value)
            if parsed is None:
                return {}, "force-new needs on|off"
            out["force_new_account"] = parsed
        elif key in ("name-shape", "persona-name-shape", "names",
                     "persona-names"):
            if value in ("realistic", "disposable"):
                out["persona_name_shape"] = value
            elif value in ("default", "none"):
                out["persona_name_shape"] = None
            else:
                return {}, ("name-shape must be realistic|disposable"
                            f"|default, got {value!r}")
        elif key in ("owner-contacts", "allow-owner-contacts"):
            parsed = _parse_bool_word(value)
            if parsed is None:
                return {}, "owner-contacts needs on|off"
            out["allow_owner_contacts"] = parsed
        else:
            return {}, f"don't understand {tokens[i]!r} for account config."
        i += consumed
    return out, ""


def _account_source(ctx: OwnerConfigContext) -> str:
    from ...accounts.creator import (
        ENV_ALLOW_OWNER_CONTACTS,
        ENV_AUTO_CONFIRM_PERSONAS,
        ENV_FORCE_NEW_ACCOUNT,
        ENV_MAX_PER_SERVICE,
        ENV_PERSONA_NAME_SHAPE,
        OWNER_OPTIONS_KV_KEY,
    )
    if ctx.db is not None:
        try:
            from ...storage.kv import KVStore
            stored = KVStore(ctx.db).get(OWNER_OPTIONS_KV_KEY)
            if isinstance(stored, Mapping) and stored:
                return "owner-configured (saved account config)"
        except Exception:  # noqa: BLE001 - source label only
            pass
    env = os.environ if ctx.environ is None else ctx.environ
    if any(env.get(k) for k in (ENV_MAX_PER_SERVICE,
                                ENV_AUTO_CONFIRM_PERSONAS,
                                ENV_ALLOW_OWNER_CONTACTS,
                                ENV_FORCE_NEW_ACCOUNT,
                                ENV_PERSONA_NAME_SHAPE)):
        return "environment (NM_ACCOUNTS_* owner env config)"
    return "default (unlimited; nothing owner-configured yet)"


def _handle_account(tail: str, ctx: OwnerConfigContext
                    ) -> OwnerConfigResult | None:
    if not is_account_config_tail(tail):
        return None
    if not ctx.is_owner:
        return OwnerConfigResult(False, "denied", _DENIED)
    from ...accounts.creator import OWNER_OPTIONS_KV_KEY, resolve_account_owner_options
    parts = (tail or "").strip().split(None, 1)
    head = parts[0].lower()
    # "/account cap 3" == "/account config cap 3"
    rest = (parts[1] if len(parts) > 1 else "") \
        if head == "config" else (tail or "").strip()
    overrides, error = _parse_account_config(rest)
    if error:
        return OwnerConfigResult(
            False, "account_config",
            f"⛔ {error} Nothing changed.\n{_ACCOUNT_USAGE}")
    try:
        current = resolve_account_owner_options(
            ctx.db, environ=ctx.environ)
    except ValueError as exc:
        return OwnerConfigResult(
            False, "account_config",
            f"⛔ refused (owner-config): saved/env account config "
            f"is invalid — {exc} Fix it with /account config cap "
            "unlimited (or the NM_ACCOUNTS_* env) and retry.")
    if not overrides:
        return _render_account(
            current, _account_source(ctx),
            "👤 account config — your standing choices:")
    if ctx.db is None:
        return OwnerConfigResult(
            False, "account_config",
            "⛔ can't save account config here: no tenant database "
            "on this surface, so nothing was changed. Set it from "
            "chat/CLI on the owner's home, or via NM_ACCOUNTS_* env.")
    try:
        updated = resolve_account_owner_options(
            owner_options=current, environ=ctx.environ, **overrides)
        from ...storage.kv import KVStore
        KVStore(ctx.db).set(OWNER_OPTIONS_KV_KEY, updated.to_dict())
    except ValueError as exc:
        return OwnerConfigResult(
            False, "account_config",
            f"⛔ refused (owner-config): {exc} Nothing changed.")
    except Exception as exc:  # noqa: BLE001 - honest, never silent
        return OwnerConfigResult(
            False, "account_config",
            f"⛔ couldn't persist account config "
            f"({type(exc).__name__}: {exc}) — nothing changed.")
    changed = ", ".join(sorted(overrides))
    return _render_account(
        updated, "owner-configured (saved account config)",
        f"✅ account config updated ({changed}) — applies to "
        "creator, trial, provisioning and signup flows:")


# ------------------------------------------------------------ entry

def handle_owner_config_command(kind: str, tail: str,
                                ctx: OwnerConfigContext
                                ) -> OwnerConfigResult | None:
    """Dispatch /family safety… and /account config…; None when the
    tail belongs to the kind's other verbs (caller keeps routing).
    Every claimed invocation answers non-empty (parity no-silence)."""
    kind = str(kind or "").strip().lower()
    try:
        if kind == "family":
            return _handle_family(tail, ctx)
        if kind == "account":
            return _handle_account(tail, ctx)
    except Exception as exc:  # noqa: BLE001 - never silent
        return OwnerConfigResult(
            False, "owner_config",
            f"⛔ owner-config error ({type(exc).__name__}): "
            f"{str(exc)[:200]} — nothing was changed.")
    return None


# ------------------------------------------------- natural language

def parse_owner_config_text(text: str) -> tuple[str, str] | None:
    """Plain owner phrasing -> (kind, canonical tail), or None.

    Deliberately anchored: a config verb plus its domain noun, so
    ordinary chat ("the kids are at school", "my account is
    locked") never gets eaten.  The runtime hook additionally
    requires the owner in a DM."""
    raw = (text or "").strip()
    if not raw or raw.startswith("/"):
        return None
    low = re.sub(r"\s+", " ", raw.lower()).strip(" .!?")
    # strip polite lead-ins
    low = re.sub(r"^(devon[,:]?|please|hey|hi)\s+", "", low)
    low = re.sub(r"^(can|could|would) you\s+", "", low)
    low = re.sub(r"^please\s+", "", low)

    # ---- family safety
    m = re.search(r"\b(?:add|block|include)\s+(.+?)\s+(?:to|in)\s+"
                  r"(?:the\s+)?(?:family\s+|household\s+|kid[- ]?safe\s+|"
                  r"safety\s+|blocked\s+|filter\s+)+terms?\b", low)
    if m:
        return "family", f"safety add-term {m.group(1)}"
    m = re.search(r"\b(?:remove|unblock|drop|allow)\s+(.+?)\s+from\s+"
                  r"(?:the\s+)?(?:family\s+|household\s+|kid[- ]?safe\s+|"
                  r"safety\s+|blocked\s+|filter\s+)+terms?\b", low)
    if m:
        return "family", f"safety remove-term {m.group(1)}"
    if re.search(r"\b(show|what(?:'s| is)|check)\b.*\b(family|"
                 r"household|kid[- ]?safe|safety)\b.*\b(config|"
                 r"settings?|filtering|mode)\b", low) or \
            low in ("family safety", "kid-safe config",
                    "safety config"):
        return "family", "safety show"
    m = re.search(r"\b(child|children|kids?|teens?)\b[^.]*?"
                  r"\b(off|mask|masked|refuse|refused|block(?:ed)?)\b",
                  low)
    if m and (re.search(r"\b(safety|filter|kid|family|household|"
                        r"mode|set|make)\b", low)
              or m.group(2) in ("masked", "refused", "blocked")):
        role = "teen" if m.group(1).startswith("teen") else "child"
        mode = {"masked": "mask", "refused": "refuse",
                "block": "refuse", "blocked": "refuse"}.get(
                    m.group(2), m.group(2))
        return "family", f"safety {role} {mode}"
    m = re.search(r"\b(mask|refuse|block)\b[^.]*?"
                  r"\b(child|children|kids?|teens?)\b", low)
    if m:
        role = "teen" if m.group(2).startswith("teen") else "child"
        mode = "mask" if m.group(1) == "mask" else "refuse"
        return "family", f"safety {role} {mode}"
    if re.search(r"\b(turn|switch|set)\s+(off|on)\b.*\b(kid[- ]?safe|"
                 r"family safety|household safety|safety filtering|"
                 r"content filtering|the filter)\b", low) or \
            re.search(r"\b(kid[- ]?safe|family safety|safety "
                      r"filtering|content filtering)\b.*\b(off|on)\b",
                      low) or \
            re.search(r"\b(disable|enable|stop|start)\b.*\b(kid[- ]?"
                      r"safe|family safety|safety filtering|content "
                      r"filtering|filtering for (?:the )?(?:kids|"
                      r"children|teens))\b", low):
        off = bool(re.search(r"\b(off|disable|stop)\b", low))
        return "family", f"safety {'off' if off else 'on'}"

    # ---- accounts config
    m = re.search(r"\b(?:cap|limit|max(?:imum)?)\b[^.]*?\b(\d+)\b"
                  r"[^.]*\baccounts?\b", low) or \
        re.search(r"\b(?:cap|limit)\s+accounts?\b[^.]*?\b(\d+)\b",
                  low) or \
        re.search(r"\baccounts?\b[^.]*?\b(?:cap|limit|max(?:imum)?)\b"
                  r"[^.]*?\b(\d+)\b", low) or \
        re.search(r"\b(?:allow|at most|up to|only)\s+(\d+)\s+"
                  r"accounts?\s+per\s+service\b", low)
    if m:
        return "account", f"config cap {m.group(1)}"
    if re.search(r"\b(unlimited|no cap|remove the cap|clear the cap|"
                 r"as many accounts as)\b[^.]*\baccounts?\b", low) or \
            re.search(r"\baccounts?\b[^.]*\b(unlimited|no cap)\b",
                      low):
        return "account", "config cap unlimited"
    if re.search(r"\b(auto[- ]?confirm\w*|standing authori[sz]ation)\b"
                 r"[^.]*\bpersonas?\b", low) or \
            re.search(r"\bpersonas?\b[^.]*\b(auto[- ]?confirm|"
                      r"confirm automatically|without asking)\b", low):
        off = bool(re.search(r"\b(stop|off|disable|don'?t|no longer|"
                             r"ask me)\b", low))
        return "account", f"config auto-confirm {'off' if off else 'on'}"
    if re.search(r"\b(always|by default)\b[^.]*\b(new|another|"
                 r"additional|fresh)\s+account\b", low) or \
            re.search(r"\bforce[- ]new\b[^.]*\baccounts?\b", low):
        off = bool(re.search(r"\b(stop|off|disable|don'?t|no longer)\b",
                             low))
        return "account", f"config force-new {'off' if off else 'on'}"
    m = re.search(r"\b(disposable|realistic)\b[^.]*\b(persona|names?)\b",
                  low) or re.search(
                      r"\b(persona|names?)\b[^.]*\b(disposable|"
                      r"realistic)\b", low)
    if m:
        shape = m.group(1) if m.group(1) in ("disposable",
                                              "realistic") \
            else m.group(2)
        return "account", f"config name-shape {shape}"
    if re.search(r"\b(show|what(?:'s| is)|check)\b.*\baccount\b.*"
                 r"\b(config|settings?|cap|limit)\b", low) or \
            low in ("account config", "accounts config"):
        return "account", "config show"
    return None


# ------------------------------------------- per-call option words

def parse_trial_assist_tail(parts: list[str]) -> dict[str, Any]:
    """``/trial assist`` tail words -> options dict.

    Recognised anywhere in the tail: ``--yes``, ``force-new`` /
    ``new-account`` / ``another-account`` / ``fresh``,
    ``name-shape=<shape>`` / ``name-shape <shape>`` /
    ``disposable-names`` / ``realistic-names``, ``persona`` /
    ``use-persona``, ``name=First_Last``.  The rest is the platform.
    Unknown ``--flags`` are an honest error, never silently folded
    into the platform name."""
    out: dict[str, Any] = {"platform": "", "auto_yes": False,
                           "force_new_account": None,
                           "name_shape": None, "use_persona": False,
                           "name": None, "error": ""}
    platform: list[str] = []
    i = 0
    while i < len(parts):
        tok = parts[i]
        low = tok.lower()
        if low == "--yes":
            out["auto_yes"] = True
        elif low in ("force-new", "--force-new", "force_new_account",
                     "new-account", "another-account", "fresh",
                     "fresh-account"):
            out["force_new_account"] = True
        elif low in ("no-force-new", "--no-force-new", "reuse"):
            out["force_new_account"] = False
        elif low in ("persona", "use-persona", "--persona"):
            out["use_persona"] = True
        elif low in ("disposable-names", "realistic-names"):
            out["name_shape"] = low.split("-")[0]
            out["use_persona"] = True
        elif low.startswith(("name-shape=", "name_shape=")):
            out["name_shape"] = low.split("=", 1)[1]
            out["use_persona"] = True
        elif low in ("name-shape", "name_shape"):
            if i + 1 >= len(parts):
                out["error"] = "name-shape needs realistic|disposable"
                return out
            out["name_shape"] = parts[i + 1].lower()
            out["use_persona"] = True
            i += 1
        elif low.startswith("name="):
            out["name"] = tok.split("=", 1)[1].replace("_", " ")
        elif low.startswith("--"):
            out["error"] = (f"don't understand {tok!r} — options: "
                            "--yes · force-new · persona · "
                            "name-shape=realistic|disposable · "
                            "name=First_Last")
            return out
        else:
            platform.append(tok)
        i += 1
    if out["name_shape"] is not None and \
            out["name_shape"] not in ("realistic", "disposable"):
        out["error"] = ("name-shape must be realistic|disposable, "
                        f"got {out['name_shape']!r}")
        return out
    out["platform"] = " ".join(platform).strip()
    return out


def parse_provision_tail(parts: list[str]) -> dict[str, Any]:
    """``/provision`` tail words -> {rest, force_new_account, error}.
    ``force-new`` / ``new-account`` / ``another-account`` anywhere;
    ``no-force-new`` / ``reuse`` pins the exactly-once default."""
    rest: list[str] = []
    force: bool | None = None
    for tok in parts:
        low = tok.lower()
        if low in ("force-new", "--force-new", "new-account",
                   "another-account", "fresh-account"):
            force = True
        elif low in ("no-force-new", "--no-force-new", "reuse"):
            force = False
        elif low.startswith("--"):
            return {"rest": rest, "force_new_account": force,
                    "error": f"don't understand {tok!r} — options: "
                             "force-new · no-force-new"}
        else:
            rest.append(tok)
    return {"rest": rest, "force_new_account": force, "error": ""}
