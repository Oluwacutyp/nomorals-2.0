"""The formatting rung: locale-aware numbers, dates and currency.

The catalog runtime renders *messages*; this module renders the
*values inside them*.  The package docstring's honest limit was
that number/date formatting was plain interpolation (``{count}``
rendered the integer as given, no locale grouping) until a
formatting rung earned its place — this is that rung, stdlib only
(Python ships no ICU):

* :func:`format_number` — decimal + grouping separators per
  locale (``1,234.56`` en, ``1.234,56`` de, ``1 234,56`` fr,
  ``1٬234٫56`` ar), western grouping everywhere except ``hi``
  (Indian grouping: ``1,00,000``), Arabic-Indic digits on request.
* :func:`format_date` / :func:`format_datetime` / :func:`format_time`
  — month names per locale (including Yoruba ``Oṣù`` names, Hausa,
  Igbo, Swahili, Hindi, Japanese ``3月``), per-locale order and
  separators, 12-hour clock where the locale uses one.
* :func:`format_currency` — symbol placement per locale
  (``$1,234.56`` en, ``1.234,56 €`` de), ``₦`` for NGN.
* :func:`format_percent` — fraction → locale percent.

Locales without a table fall back to ``en`` for the *shape* and
say so in :func:`format_info` — a fallback is a recorded fact,
never dressed up as the requested locale, the same rule the
catalog runtime follows.  ``pcm`` (Naija Pidgin) uses English
month names: Pidgin writes months in English, and inventing
Pidgin month names would be worse than borrowing them.
"""

from __future__ import annotations

import calendar as _calendar
import re
from datetime import date, datetime, time
from typing import Any

__all__ = [
    "FORMAT_LOCALES",
    "format_currency",
    "format_date",
    "format_datetime",
    "format_info",
    "format_number",
    "format_percent",
    "format_time",
    "supported_format_locales",
]

#: Locales with a real formatting table in this module.  The
#: catalog set carries 16 locales; every one of them is here.
FORMAT_LOCALES = (
    "ar", "de", "en", "es", "fr", "ha", "hi", "ig", "it", "ja",
    "nl", "pcm", "pt", "ru", "sw", "yo",
)

_EN_MONTHS = tuple(_calendar.month_name[1:])
_EN_MONTHS_ABBR = tuple(_calendar.month_abbr[1:])


def _months(full: tuple[str, ...],
            abbr: tuple[str, ...] | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return full, abbr if abbr is not None else full


#: locale -> (full month names, abbreviated month names).
_MONTHS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "en": _months(_EN_MONTHS, _EN_MONTHS_ABBR),
    "pcm": _months(_EN_MONTHS, _EN_MONTHS_ABBR),
    "de": _months(
        ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
         "August", "September", "Oktober", "November", "Dezember"),
        ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug",
         "Sep", "Okt", "Nov", "Dez")),
    "fr": _months(
        ("janvier", "février", "mars", "avril", "mai", "juin",
         "juillet", "août", "septembre", "octobre", "novembre",
         "décembre"),
        ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.",
         "août", "sept.", "oct.", "nov.", "déc.")),
    "es": _months(
        ("enero", "febrero", "marzo", "abril", "mayo", "junio",
         "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre"),
        ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago",
         "sept", "oct", "nov", "dic")),
    "it": _months(
        ("gennaio", "febbraio", "marzo", "aprile", "maggio",
         "giugno", "luglio", "agosto", "settembre", "ottobre",
         "novembre", "dicembre"),
        ("gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago",
         "set", "ott", "nov", "dic")),
    "pt": _months(
        ("janeiro", "fevereiro", "março", "abril", "maio", "junho",
         "julho", "agosto", "setembro", "outubro", "novembro",
         "dezembro"),
        ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago",
         "set", "out", "nov", "dez")),
    "nl": _months(
        ("januari", "februari", "maart", "april", "mei", "juni",
         "juli", "augustus", "september", "oktober", "november",
         "december"),
        ("jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug",
         "sep", "okt", "nov", "dec")),
    "ru": _months(
        ("январь", "февраль", "март", "апрель", "май", "июнь",
         "июль", "август", "сентябрь", "октябрь", "ноябрь",
         "декабрь"),
        ("янв", "фев", "мар", "апр", "май", "июн", "июл", "авг",
         "сен", "окт", "ноя", "дек")),
    "ar": _months(
        ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
         "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")),
    "ja": _months(tuple(f"{m}月" for m in range(1, 13))),
    "hi": _months(
        ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
         "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")),
    "sw": _months(
        ("Januari", "Februari", "Machi", "Aprili", "Mei", "Juni",
         "Julai", "Agosti", "Septemba", "Oktoba", "Novemba",
         "Desemba")),
    "ha": _months(
        ("Janairu", "Fabrairu", "Maris", "Afrilu", "Mayu", "Yuni",
         "Yuli", "Agusta", "Satumba", "Oktoba", "Nuwamba",
         "Disamba")),
    "ig": _months(
        ("Jenụwarị", "Febrụwarị", "Maachị", "Eprel", "Mee",
         "Juun", "Julaị", "Ọgọst", "Septemba", "Ọktoba",
         "Novemba", "Disemba")),
    "yo": _months(
        ("Oṣù Kínní", "Oṣù Kejì", "Oṣù Kẹta", "Oṣù Kẹrin",
         "Oṣù Karùn-ún", "Oṣù Kẹfà", "Oṣù Keje", "Oṣù Kẹjọ",
         "Oṣù Kẹsàn-án", "Oṣù Kẹwàá", "Oṣù Kọkànlá",
         "Oṣù Kejìlá"),
        ("Kínní", "Kejì", "Kẹta", "Kẹrin", "Karùn-ún", "Kẹfà",
         "Keje", "Kẹjọ", "Kẹsàn-án", "Kẹwàá", "Kọkànlá",
         "Kejìlá")),
}

#: Russian dates use the genitive case for the month
#: ("5 марта", not "5 март").
_MONTHS_GENITIVE: dict[str, tuple[str, ...]] = {
    "ru": ("января", "февраля", "марта", "апреля", "мая", "июня",
           "июля", "августа", "сентября", "октября", "ноября",
           "декабря"),
}

#: locale -> (decimal separator, grouping separator, grouping style).
#: grouping style: "western" (3,3,3…) or "indian" (3,2,2…).
_NUMBER: dict[str, tuple[str, str, str]] = {
    "en": (".", ",", "western"),
    "pcm": (".", ",", "western"),
    "de": (",", ".", "western"),
    "nl": (",", ".", "western"),
    "it": (",", ".", "western"),
    "es": (",", ".", "western"),
    "pt": (",", ".", "western"),
    "fr": (",", " ", "western"),
    "ru": (",", " ", "western"),
    "ar": ("٫", "٬", "western"),
    "ja": (".", ",", "western"),
    "hi": (".", ",", "indian"),
    "sw": (".", ",", "western"),
    "ha": (".", ",", "western"),
    "ig": (".", ",", "western"),
    "yo": (".", ",", "western"),
}

#: Short numeric date: (field order, separator).
_DATE_SHORT: dict[str, tuple[str, str]] = {
    "en": ("mdy", "/"),
    "ja": ("ymd", "/"),
    "hi": ("dmy", "-"),
    "de": ("dmy", "."),
    "fr": ("dmy", "/"),
    "es": ("dmy", "/"),
    "it": ("dmy", "/"),
    "pt": ("dmy", "/"),
    "nl": ("dmy", "-"),
    "ru": ("dmy", "."),
    "ar": ("dmy", "/"),
    "sw": ("dmy", "/"),
    "ha": ("dmy", "/"),
    "ig": ("dmy", "/"),
    "yo": ("dmy", "/"),
    "pcm": ("dmy", "/"),
}

#: Locales whose medium date puts the month name first.
_MONTH_FIRST = frozenset({"en", "pcm", "ja"})

#: Locales whose medium date is "day de month de year".
_DE_MONTH_YEAR = frozenset({"es", "pt"})

#: Locales on a 12-hour clock (with the AM/PM marker shown).
_CLOCK_12H: dict[str, tuple[str, str]] = {
    "en": ("AM", "PM"),
    "pcm": ("AM", "PM"),
    "ar": ("ص", "م"),
}

#: Currency symbols.  Unknown codes render as the code itself.
_CURRENCY_SYMBOLS: dict[str, str] = {
    "NGN": "₦", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥",
    "INR": "₹", "GHS": "₵", "KES": "KSh", "ZAR": "R", "XOF": "CFA",
    "XAF": "FCFA", "CAD": "CA$", "AUD": "A$",
}

#: Locales that put the currency symbol AFTER the number.
_CURRENCY_AFTER = frozenset(
    {"de", "fr", "it", "es", "pt", "nl", "ru", "ar"})

#: Default decimal places per currency (JPY-style zero-decimal).
_ZERO_DECIMAL = frozenset({"JPY"})

_ARAB_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_LATN_DIGITS = "0123456789"
_ARAB_DIGIT_MAP = str.maketrans(_LATN_DIGITS, _ARAB_DIGITS)


def _norm_locale(locale: str | None) -> str:
    """The formatting locale: known table, else ``en`` (recorded)."""
    from .locale import normalize_locale

    norm = normalize_locale(locale or "")
    return norm if norm in FORMAT_LOCALES else "en"


def supported_format_locales() -> list[str]:
    """Locales with a real formatting table."""
    return list(FORMAT_LOCALES)


def format_info(locale: str | None) -> dict[str, Any]:
    """What locale the formatting actually serves, and whether it fell back."""
    from .locale import normalize_locale

    requested = normalize_locale(locale or "") or "en"
    served = _norm_locale(locale)
    return {
        "requested_locale": requested,
        "served_locale": served,
        "exact": served == requested,
        "table": served in FORMAT_LOCALES,
    }


def _group_int(int_part: str, sep: str, style: str) -> str:
    if len(int_part) <= 3 or not sep:
        return int_part
    if style == "indian":
        head, tail = int_part[:-3], int_part[-3:]
        groups = [tail]
        while head:
            groups.append(head[-2:])
            head = head[:-2]
        groups.reverse()
        return sep.join(groups)
    groups = []
    rest = int_part
    while rest:
        groups.append(rest[-3:])
        rest = rest[:-3]
    groups.reverse()
    return sep.join(groups)


def _apply_digits(text: str, digits: str) -> str:
    if digits == "arab":
        return text.translate(_ARAB_DIGIT_MAP)
    if digits not in ("latn",):
        raise ValueError(f"unknown digits {digits!r} — 'latn' or 'arab'")
    return text


def format_number(value: float | int, locale: str | None = "en", *,
                  decimals: int | None = None,
                  grouping: bool = True,
                  digits: str = "latn") -> str:
    """``1234.5`` → ``1,234.5`` (en), ``1.234,5`` (de), ``1 234,5`` (fr).

    ``decimals`` fixes the fraction digits (default: keep what the
    value carries — integers render with none, floats with theirs).
    ``digits="arab"`` renders Arabic-Indic digits.
    """
    loc = _norm_locale(locale)
    dec_sep, grp_sep, style = _NUMBER[loc]
    if decimals is None:
        text = repr(float(value)) if isinstance(value, float) \
            else str(int(value))
        if isinstance(value, float) and text.endswith(".0"):
            text = text[:-2]
    else:
        if decimals < 0:
            raise ValueError("decimals must be >= 0")
        text = f"{float(value):.{decimals}f}"
    if "." in text:
        int_part, frac_part = text.split(".", 1)
    else:
        int_part, frac_part = text, ""
    neg = int_part.startswith("-")
    if neg:
        int_part = int_part[1:]
    if grouping:
        int_part = _group_int(int_part, grp_sep, style)
    out = ("-" if neg else "") + int_part
    if frac_part:
        out += dec_sep + frac_part
    return _apply_digits(out, digits)


def format_percent(value: float, locale: str | None = "en", *,
                   decimals: int = 1) -> str:
    """A fraction → a locale percent: ``0.125`` → ``12.5%`` (en),
    ``12,5 %`` (fr), ``12٫5٪`` (ar)."""
    loc = _norm_locale(locale)
    num = format_number(float(value) * 100, loc, decimals=decimals)
    if loc == "ar":
        return f"{num}٪"
    if loc in ("fr", "de", "ru"):
        return f"{num} %"
    return f"{num}%"


def format_currency(amount: float | int, currency: str = "NGN",
                    locale: str | None = "en", *,
                    decimals: int | None = None) -> str:
    """``1234.5, NGN, en`` → ``₦1,234.50``; ``de`` → ``1.234,50 €``.

    ``decimals`` defaults to 0 for zero-decimal currencies (JPY),
    else 2.
    """
    loc = _norm_locale(locale)
    code = (currency or "NGN").upper()
    symbol = _CURRENCY_SYMBOLS.get(code, code)
    if decimals is None:
        decimals = 0 if code in _ZERO_DECIMAL else 2
    num = format_number(amount, loc, decimals=decimals)
    if loc in _CURRENCY_AFTER:
        return f"{num} {symbol}"
    return f"{symbol}{num}"


def _coerce_date(value: date | datetime | str | float | int) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value).date()
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"cannot parse date {value!r} — use YYYY-MM-DD")


def _coerce_datetime(value: date | datetime | str | float | int) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value)
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(
        f"cannot parse datetime {value!r} — use YYYY-MM-DD[THH:MM]")


def _month_name(loc: str, month: int, *, abbr: bool = False,
                genitive: bool = False) -> str:
    if genitive and loc in _MONTHS_GENITIVE:
        return _MONTHS_GENITIVE[loc][month - 1]
    full, short = _MONTHS[loc]
    return (short if abbr else full)[month - 1]


def format_date(value: date | datetime | str | float | int,
                locale: str | None = "en", *,
                style: str = "medium") -> str:
    """A date in the locale's shape.

    ``medium`` (default): ``March 5, 2026`` (en), ``5. März 2026``
    (de), ``5 mars 2026`` (fr), ``2026年3月5日`` (ja),
    ``5 марта 2026 г.`` (ru).  ``short`` is numeric
    (``03/05/2026`` en, ``05.03.2026`` de, ``2026/03/05`` ja).
    ``long`` adds the weekday name in English — weekday names
    are not yet tabled per locale, so long stays honest about it.
    """
    loc = _norm_locale(locale)
    d = _coerce_date(value)
    if style not in ("short", "medium", "long"):
        raise ValueError(f"unknown style {style!r} — short|medium|long")
    if style == "short":
        order, sep = _DATE_SHORT[loc]
        dd, mm, yyyy = f"{d.day:02d}", f"{d.month:02d}", f"{d.year:04d}"
        if order == "mdy":
            out = sep.join((mm, dd, yyyy))
        elif order == "ymd":
            out = sep.join((yyyy, mm, dd))
        else:
            out = sep.join((dd, mm, yyyy))
        return out
    month = _month_name(loc, d.month, genitive=(loc in _MONTHS_GENITIVE))
    if loc == "ja":
        out = f"{d.year}年{d.month}月{d.day}日"
    elif loc in _MONTH_FIRST:
        out = f"{month} {d.day}, {d.year}"
    elif loc in _DE_MONTH_YEAR:
        out = f"{d.day} de {month} de {d.year}"
    elif loc == "de":
        out = f"{d.day}. {month} {d.year}"
    elif loc == "ru":
        out = f"{d.day} {month} {d.year} г."
    else:
        out = f"{d.day} {month} {d.year}"
    if style == "long":
        weekday = _calendar.day_name[d.weekday()]
        out = f"{weekday}, {out}"
    return out


def format_time(value: time | datetime | str | float | int,
                locale: str | None = "en") -> str:
    """A time in the locale's clock: ``3:04 PM`` (en), ``15:04`` (de)."""
    loc = _norm_locale(locale)
    if isinstance(value, datetime):
        hh, mm = value.hour, value.minute
    elif isinstance(value, time):
        hh, mm = value.hour, value.minute
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value)
        hh, mm = dt.hour, dt.minute
    else:
        text = str(value).strip()
        match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", text)
        if not match:
            raise ValueError(f"cannot parse time {value!r} — use HH:MM")
        hh, mm = int(match.group(1)), int(match.group(2))
    if loc in _CLOCK_12H:
        am, pm = _CLOCK_12H[loc]
        marker = am if hh < 12 else pm
        hour12 = hh % 12 or 12
        return f"{hour12}:{mm:02d} {marker}"
    return f"{hh:02d}:{mm:02d}"


def format_datetime(value: date | datetime | str | float | int,
                    locale: str | None = "en", *,
                    style: str = "medium") -> str:
    """Date + time in the locale's shape."""
    loc = _norm_locale(locale)
    dt = _coerce_datetime(value)
    return f"{format_date(dt, loc, style=style)} {format_time(dt, loc)}"
