"""Currency query composition (wave 96).

One organ over the FX rate chain in ``finance.fx_rates`` —
composed the way waves 83-95 composed the other parity
departments: convert/rate plus a paged ``table`` (every rate
for one base, pages never repeat/skip), paged ``currencies``,
a no-network ``status``/``home`` naming the source chain and
common codes, honest ``bad_input`` before any fetch,
``not_found`` for a pair the sources don't list vs
``upstream`` when every endpoint is down with no cache,
provenance preserved (source + rate date + approximate/
cached named, never dressed up as live), plain-words
rendering for TG/WA parity.
"""
from __future__ import annotations

import math
import re

CURRENCY_QUERY_ACTIONS = ("convert", "rate", "table",
                          "currencies", "status", "home")
_SOURCES = ("open.er-api.com → api.exchangerate-api.com → "
            "fawazahmed0 currency-api → exchangerate.fun "
            "(free, keyless; cached table served approximate "
            "when every endpoint is down)")
_CODE = re.compile(r"[A-Z]{2,6}")


def _err(kind, message, **extra):
    return {"ok": False, "error": message, "error_kind": kind,
            **extra}


def _int(name, value):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def _code(name, value):
    code = str(value or "").strip().upper()
    if not _CODE.fullmatch(code):
        raise ValueError(
            f"{name} must be a currency code, got {value!r}")
    from nomorals.finance.fx_rates import _valid_code
    if not _valid_code(code):
        raise ValueError(
            f"{name} {code!r} is not a known currency code shape")
    return code


def _page(rows, limit, offset):
    return rows[offset:offset + limit]


def currency_query(action="convert", *, amount=1, from_code="USD",
                   to_code="NGN", base="", limit=20, offset=0,
                   source=None):
    """Currency composition; see module docstring.

    ``table`` pages the full rate table for ``base`` (default
    ``from_code``); ``currencies`` pages every known code.
    Bad action, code, amount or paging is ``bad_input``
    before any fetch. ``source`` injects an FxRates-shaped
    organ for fixtures.
    """
    act = (action or "convert").strip().lower()
    act = {"fx": "convert", "list": "currencies",
           "rates": "table"}.get(act, act)
    if act not in CURRENCY_QUERY_ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; actions are "
                    + ", ".join(CURRENCY_QUERY_ACTIONS))
    try:
        limit, offset = _int("limit", limit), _int("offset", offset)
    except ValueError as exc:
        return _err("bad_input", str(exc))
    if limit < 1 or offset < 0:
        return _err("bad_input", "limit >= 1, offset >= 0")
    limit = min(limit, 100)
    if isinstance(amount, bool):
        return _err("bad_input", "amount must be a number")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return _err("bad_input", "amount must be a number")
    if not math.isfinite(amount) or amount < 0:
        return _err("bad_input",
                    "amount must be finite and non-negative")
    try:
        frm = _code("from", from_code)
        to = _code("to", to_code)
        bas = _code("base", base) if base else frm
    except ValueError as exc:
        return _err("bad_input", str(exc))

    from nomorals.finance import fx_rates

    if act in ("status", "home"):
        return {"ok": True, "action": act,
                "actions": list(CURRENCY_QUERY_ACTIONS),
                "common": list(fx_rates.COMMON_CURRENCIES),
                "source": _SOURCES,
                "text": ("💱 Currency convert/rate/table/"
                         "currencies — free keyless chain: "
                         + _SOURCES + ". Common: "
                         + ", ".join(fx_rates.COMMON_CURRENCIES))}
    src = source or fx_rates.default_source()
    try:
        if act in ("convert", "rate"):
            conv = (src.convert(amount, frm, to) if act == "convert"
                    else src.rate(frm, to))
            out = conv.to_dict()
            out.update({"ok": True, "action": act})
            return out
        if act == "table":
            table, from_cache = src.rates_for(bas)
            rows = [{"code": code, "rate": table.rates[code]}
                    for code in sorted(table.rates)]
            return {"ok": True, "action": act, "base": bas,
                    "rates": _page(rows, limit, offset),
                    "count": len(_page(rows, limit, offset)),
                    "total": len(rows),
                    "has_more": offset + limit < len(rows),
                    "source": table.source,
                    "rate_date": table.rate_date,
                    "approximate": from_cache,
                    "cached": from_cache,
                    "text": format_currency_query(
                        {"action": act, "base": bas,
                         "rates": _page(rows, limit, offset),
                         "total": len(rows),
                         "has_more": offset + limit < len(rows),
                         "source": table.source,
                         "rate_date": table.rate_date})}
        codes = src.list_currencies()
        rows = _page(codes, limit, offset)
        return {"ok": True, "action": act, "currencies": rows,
                "count": len(rows), "total": len(codes),
                "has_more": offset + limit < len(codes),
                "source": _SOURCES,
                "text": format_currency_query(
                    {"action": act, "currencies": rows,
                     "total": len(codes),
                     "has_more": offset + limit < len(codes)})}
    except fx_rates.FxUnavailable as exc:
        msg = str(exc)
        kind = ("not_found" if "not listed" in msg
                or "no rate for" in msg else "upstream")
        return _err(kind, msg)


def format_currency_query(out):
    """Plain-words rendering (TG/WA parity, no markup)."""
    if not out.get("ok", True):
        return out.get("error", "")
    act = out.get("action")
    if act in ("convert", "rate"):
        return out.get("text", "")
    if act == "table":
        lines = [f"💱 1 {out['base']} ="]
        lines += [f"{r['code']} {r['rate']:g}"
                  for r in out["rates"]]
        tag = f"· {out.get('source', '')}"
        if out.get("rate_date"):
            tag += f", {out['rate_date']}"
        lines.append(tag)
        if out.get("has_more"):
            lines.append(f"({out['total']} rates — ask with a "
                         "higher offset for more)")
        return "\n".join(lines)
    if act == "currencies":
        text = "💱 Currencies: " + ", ".join(out["currencies"])
        if out.get("has_more"):
            text += (f" ({out['total']} total — ask with a "
                     "higher offset for more)")
        return text
    return out.get("text", "")
