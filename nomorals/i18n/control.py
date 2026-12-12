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

from typing import Any

__all__ = ["control_i18n", "USAGE"]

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
    "`/i18n mt <locale>` — translation-ladder code for a locale"
)


def _locales_line() -> str:
    from .catalog import load_catalogs

    catalogs = load_catalogs()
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
    from .catalog import load_catalogs
    from .format import supported_format_locales

    catalogs = load_catalogs()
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
        _locales_line(),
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


def control_i18n(tail: str, *, context: Any = None,
                 chat_key: str = "") -> str:
    """The ``/i18n`` control.  Never raises; ``context``/``chat_key``
    are accepted for the shared control shape and unused — the
    catalogs are pinned data, not per-chat state."""
    _ = (context, chat_key)
    import shlex

    try:
        words = shlex.split(tail or "")
    except ValueError:
        words = (tail or "").split()
    if not words:
        return _status()
    verb = words[0].lower()
    rest = words[1:]
    if verb in ("help", "?"):
        return USAGE
    if verb == "locales":
        return _locales_line()
    if verb == "translate":
        return _translate(rest)
    if verb == "plural":
        return _plural(rest)
    if verb == "check":
        return _check()
    if verb == "format":
        return _format(rest)
    if verb == "bridge":
        return _bridge(rest)
    if verb == "mt":
        return _mt(rest)
    if verb == "status":
        return _status()
    return f"unknown /i18n verb {verb!r}.\n\n{USAGE}"
