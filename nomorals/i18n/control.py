"""``/i18n`` — the one control over the i18n organ, shared by chat,
the console (``nm i18n``) and the brain (``i18n`` tool).

Verbs (never raises — every failure is a sentence naming the fix):

* ``/i18n`` — status: locales, completeness, the formatting rung
* ``/i18n locales`` — every catalog locale + coverage
* ``/i18n translate <locale> <key> [name=value …] [count=N]``
  — one catalog lookup, with the serving locale named
* ``/i18n plural <locale> <key> <count>`` — the CLDR form for a count
* ``/i18n check`` — the checker gate: issues + per-locale completeness
* ``/i18n format number <locale> <value> [decimals=N]``
  ``/i18n format date <locale> <YYYY-MM-DD> [short|medium|long]``
  ``/i18n format currency <locale> <amount> [CODE]``
  ``/i18n format percent <locale> <0.125>``
* ``/i18n bridge <pack>`` — a family region pack's locales
  (``ng``, ``gh``, …) as i18n locales + the MT code for each
* ``/i18n mt <locale>`` — the translation ladder's code for a locale,
  or an honest "the ladder does not know this language"

Machine translation itself stays on the ``translate`` brain tool
and the ``llm`` ladder — catalogs are pinned data, never a runtime
service, and this control never invents a translation: a key no
catalog carries renders as its English source string and says so.
"""

from __future__ import annotations

import time
from typing import Any

__all__ = ["control_i18n", "USAGE", "VERBS"]

#: Every verb the one control serves (chat/console/tool share it).
VERBS = ("status", "locales", "translate", "plural", "check",
         "format", "bridge", "mt", "health", "stats", "batch",
         "pref", "override", "help")

USAGE = (
    "🌍 i18n — catalog translations, plurals, formatting:\n"
    "`/i18n` — status\n"
    "`/i18n locales` — catalog locales + coverage\n"
    "`/i18n translate <locale> <key> [name=value …] [count=N]`\n"
    "`/i18n plural <locale> <key> <count>`\n"
    "`/i18n check` — checker gate + completeness\n"
    "`/i18n format number <locale> <value> [decimals=N]`\n"
    "`/i18n format date <locale> <YYYY-MM-DD> [short|medium|long]`\n"
    "`/i18n format currency <locale> <amount> [CODE]`\n"
    "`/i18n format percent <locale> <0.125>`\n"
    "`/i18n bridge <pack>` — family pack locales + MT codes\n"
    "`/i18n mt <locale>` — translation-ladder code for a locale\n"
    "`/i18n health` — department health (catalogs, checker, metrics)\n"
    "`/i18n stats` — metrics + learning ledger\n"
    "`/i18n batch <locale> <key> [key...]` — parallel batch translate\n"
    "`/i18n pref [locale|clear]` — this chat's preferred locale (durable)\n"
    "`/i18n override <locale> <key> <text...>` — owner translation override\n"
    "`/i18n override list|clear <locale> <key>`"
)


def _locales_line(catalogs: Any = None) -> str:
    from .catalog import load_catalogs_cached

    catalogs = catalogs or load_catalogs_cached()
    comp = catalogs.completeness()
    lines = ["🌍 catalog locales:"]
    for locale in catalogs.locales():
        row = comp.get(locale, {})
        lines.append(
            f"  • {locale} — {row.get('translated', 0)}/"
            f"{row.get('total', 0)} keys "
            f"({row.get('percent', 0)}%)")
    return "\n".join(lines)


def _status() -> str:
    from .catalog import load_catalogs_cached
    from .format import supported_format_locales

    catalogs = load_catalogs_cached()
    comp = catalogs.completeness()
    total = sum(1 for row in comp.values() if row.get("percent") == 100.0)
    lines = [
        "🌍 i18n — catalog translations for "
        f"{len(catalogs.locales())} locales, "
        f"{total}/{len(comp)} at 100% coverage.",
        "Formatting rung: "
        + ", ".join(supported_format_locales()) + ".",
        "Machine translation rides the `translate` tool / llm ladder — "
        "catalogs never invent a translation.",
        "",
        _locales_line(catalogs),
        "",
        "Try: `/i18n translate yo \"Welcome to **{group}**!\" group=Lagos`",
    ]
    return "\n".join(lines)


def _parse_params(tokens: list[str]) -> tuple[dict[str, Any], float | None]:
    """``name=value`` pairs + ``count=N`` out of a token list."""
    params: dict[str, Any] = {}
    count: float | None = None
    for tok in tokens:
        if "=" in tok:
            key, value = tok.split("=", 1)
            key = key.strip()
            if key == "count":
                try:
                    count = float(value)
                    if count.is_integer():
                        count = int(count)
                except ValueError:
                    return params, count
                continue
            params[key] = value
    return params, count


def _translate(words: list[str]) -> str:
    from .runtime import I18nError, default_translator

    if len(words) < 2:
        return ("usage: `/i18n translate <locale> <key> "
                "[name=value …] [count=N]`")
    locale, key = words[0], words[1]
    params, count = _parse_params(words[2:])
    try:
        tr = default_translator().translate_detailed(
            key, locale, count=count, **params)
    except I18nError as exc:
        return f"couldn't render that: {exc}"
    except Exception as exc:  # noqa: BLE001 - control never raises
        return f"couldn't render that: {exc}"
    served = (f"served by {tr.served_locale}"
              if tr.fell_back else f"exact in {tr.served_locale}")
    source = ("catalog" if tr.source == "catalog"
              else "source string — no catalog carries this key")
    return (f"{tr.text}\n"
            f"({served} · {source}; requested {tr.requested_locale})")


def _plural(words: list[str]) -> str:
    from .plural import plural_category
    from .runtime import default_translator

    if len(words) < 3:
        return "usage: `/i18n plural <locale> <key> <count>`"
    locale, key = words[0], words[1]
    try:
        count = float(words[2])
    except ValueError:
        return f"count must be a number, got {words[2]!r}"
    tr = default_translator().translate_detailed(key, locale, count=count)
    cat = plural_category(locale, count)
    return (f"{tr.text}\n"
            f"(count {count:g} → {cat} form · served by "
            f"{tr.served_locale})")


def _check() -> str:
    from .check import check_catalogs, render_parity

    report = check_catalogs()
    lines = [render_parity(report)]
    if report.issues:
        lines.append("")
        lines.append(f"{len(report.issues)} issue(s):")
        for issue in report.issues[:10]:
            lines.append(
                f"  • [{issue.get('locale')}] {issue.get('key')}: "
                f"{issue.get('problem')}")
        if len(report.issues) > 10:
            lines.append(f"  … and {len(report.issues) - 10} more")
    return "\n".join(lines)


def _format(words: list[str]) -> str:
    from .format import (
        format_currency,
        format_date,
        format_number,
        format_percent,
    )

    if len(words) < 3:
        return ("usage: `/i18n format number <locale> <value> "
                "[decimals=N]` | `/i18n format date <locale> "
                "<YYYY-MM-DD> [short|medium|long]` | `/i18n format "
                "currency <locale> <amount> [CODE]` | `/i18n format "
                "percent <locale> <0.125>`")
    kind, locale = words[0].lower(), words[1]
    try:
        if kind == "number":
            decimals = None
            for tok in words[3:]:
                if tok.startswith("decimals="):
                    decimals = int(tok.split("=", 1)[1])
            return format_number(float(words[2]), locale,
                                 decimals=decimals)
        if kind == "date":
            style = words[3] if len(words) > 3 else "medium"
            return format_date(words[2], locale, style=style)
        if kind == "currency":
            code = words[3] if len(words) > 3 else "NGN"
            return format_currency(float(words[2]), code, locale)
        if kind == "percent":
            return format_percent(float(words[2]), locale)
    except (ValueError, TypeError) as exc:
        return f"couldn't format that: {exc}"
    return (f"unknown format kind {kind!r} — "
            "number | date | currency | percent")


def _bridge(words: list[str]) -> str:
    from .bridge import mt_language_code, pack_locales

    if not words:
        return "usage: `/i18n bridge <pack>` — e.g. `/i18n bridge ng`"
    pack = words[0]
    try:
        locales = pack_locales(pack)
    except Exception as exc:  # noqa: BLE001 - control never raises
        return f"couldn't read pack {pack!r}: {exc}"
    if not locales:
        return (f"pack {pack!r} names no languages — check the code "
                "(`/i18n bridge ng` for the Nigeria pack).")
    lines = [f"📦 pack {pack} → locales:"]
    for loc in locales:
        code = mt_language_code(loc)
        lines.append(f"  • {loc} — MT code: {code or '(ladder has none)'}")
    return "\n".join(lines)


def _mt(words: list[str]) -> str:
    from .bridge import mt_language_code

    if not words:
        return "usage: `/i18n mt <locale>`"
    code = mt_language_code(words[0])
    if not code:
        return (f"the translation ladder has no code for "
                f"{words[0]!r} — machine translation for that locale "
                "is not offered, and this control will not guess one.")
    return f"{words[0]} → ladder code `{code}`"


def _health() -> str:
    from .department import i18n_health

    health = i18n_health()
    checker = health.get("checker") or {}
    return (f"🌍 i18n health: {health['status']} — "
            f"{len(health.get('locales') or [])} locales, "
            f"checker {'ok' if checker.get('ok') else 'FAILED'} "
            f"({checker.get('issues', '?')} issues), "
            f"catalog cache {health.get('catalog_cache')}, "
            f"translator {health.get('translator')}")


def _stats() -> str:
    from .department import learning_stats, metrics

    local = metrics()
    shared = learning_stats().get("shared") or {}
    return (f"🌍 i18n stats: {local['calls']} recorded calls, "
            f"{local['failures']} failures; learning "
            f"{shared.get('graded', 0)} graded outcomes, "
            f"bound {shared.get('bound', 'unknown')}")


def _batch(words: list[str]) -> str:
    from .runtime import default_translator

    if len(words) < 2:
        return "usage: `/i18n batch <locale> <key> [key...]`"
    locale, keys = words[0], words[1:]
    result = default_translator().translate_batch(
        [{"key": key, "locale": locale} for key in keys])
    lines = [f"🌍 batch {locale}: {result['ok']}/{result['count']} "
             f"rendered on {result['workers']} lanes "
             f"in {result['elapsed_s']}s"]
    for row in result["results"]:
        if row.get("ok"):
            lines.append(f"  • {row['text']} "
                         f"(served by {row['served_locale']})")
        else:
            lines.append(f"  • ✗ {row.get('key')}: {row.get('error')}")
    return "\n".join(lines)


def _pref(words: list[str], chat_key: str) -> str:
    from .store import StoreError, default_store

    store = default_store()
    scope = chat_key or "owner"
    if not words:
        current = store.preference(scope)
        return (f"🌍 preferred locale for {scope}: "
                f"{current or '(none set — catalog default)'}")
    if words[0].lower() in ("clear", "off", "none"):
        existed = store.clear_preference(scope)
        return (f"🌍 preference cleared for {scope}."
                if existed else f"🌍 no preference was set for {scope}.")
    try:
        locale = store.set_preference(scope, words[0])
    except StoreError as exc:
        return f"couldn't set preference: {exc}"
    return f"🌍 preferred locale for {scope} is now {locale} (durable)."


def _override(words: list[str]) -> str:
    from .store import StoreError, default_store

    store = default_store()
    if not words or words[0].lower() == "list":
        rows = store.overrides()
        if not rows:
            return "🌍 no translation overrides set."
        lines = ["🌍 translation overrides:"]
        for locale in sorted(rows):
            for key in sorted(rows[locale]):
                lines.append(f"  • {locale} {key!r} → {rows[locale][key]!r}")
        return "\n".join(lines)
    if words[0].lower() == "clear":
        if len(words) < 3:
            return "usage: `/i18n override clear <locale> <key>`"
        existed = store.clear_override(words[1], words[2])
        return ("🌍 override cleared." if existed
                else "🌍 no such override.")
    if len(words) < 3:
        return "usage: `/i18n override <locale> <key> <text...>`"
    locale, key, text = words[0], words[1], " ".join(words[2:])
    try:
        store.set_override(locale, key, text)
    except StoreError as exc:
        return f"couldn't set override: {exc}"
    return f"🌍 override set: {locale} {key!r} → {text!r} (durable)."


def control_i18n(tail: str, *, context: Any = None,
                 chat_key: str = "") -> str:
    """The ``/i18n`` control.  Never raises.  ``chat_key`` scopes
    the durable locale preference; catalogs stay pinned data."""
    _ = context
    import shlex

    from .department import record_outcome, suppress_learning

    started = time.perf_counter()
    try:
        words = shlex.split(tail or "")
    except ValueError:
        words = (tail or "").split()
    verb = words[0].lower() if words else "status"
    rest = words[1:] if words else []
    handlers = {
        "help": lambda: USAGE, "?": lambda: USAGE,
        "locales": _locales_line,
        "translate": lambda: _translate(rest),
        "plural": lambda: _plural(rest),
        "check": _check,
        "format": lambda: _format(rest),
        "bridge": lambda: _bridge(rest),
        "mt": lambda: _mt(rest),
        "status": _status,
        "health": _health,
        "stats": _stats,
        "batch": lambda: _batch(rest),
        "pref": lambda: _pref(rest, chat_key),
        "override": lambda: _override(rest),
    }
    handler = handlers.get(verb)
    if handler is None:
        record_outcome("control", False,
                       detail=f"unknown verb {verb!r}")
        return f"unknown /i18n verb {verb!r}.\n\n{USAGE}"
    try:
        with suppress_learning():
            text = handler()
    except Exception as exc:  # noqa: BLE001 — control never raises
        record_outcome(f"control:{verb}", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000)
        return f"i18n {verb} failed: {exc}"
    failed = text.startswith(("couldn't", "usage:", "count must",
                              "unknown format"))
    record_outcome(f"control:{verb}", not failed,
                   detail=text[:160] if failed else "",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return text
