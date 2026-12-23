"""``nm fx`` — currency conversion from the console.

Thin shell over the one rate source (``nomorals.finance.fx_rates``):
``nm fx 100 USD to NGN``, ``nm fx USD NGN`` (rate only), ``nm fx list``.
"""

from __future__ import annotations

__all__ = [
    "_cmd_fx",
]

import argparse
from typing import Any

from ..emit import _emit
from ...core.logging_setup import get_logger
from ...finance.fx_rates import (FX_USAGE, FxRates, FxUnavailable,
                                 parse_fx_tail, render_conversion)

_log = get_logger(__name__)


def _cmd_fx(args: argparse.Namespace, context: Any) -> int:
    """Convert currencies: nm fx 100 USD to NGN | nm fx USD NGN | nm fx list."""
    tail = " ".join(getattr(args, "task", []) or [])
    parsed = parse_fx_tail(tail)
    if parsed is None:
        _emit(args, {"error": "usage",
                     "usage": "nm fx <amount> <FROM> [to] <TO> | "
                              "nm fx <FROM> <TO> | nm fx list"},
              FX_USAGE.replace("/fx", "nm fx"))
        return 1
    source = FxRates()
    if parsed.get("list"):
        codes = source.list_currencies()
        _emit(args, {"currencies": codes, "count": len(codes)},
              "supported currencies (" + str(len(codes)) + "):\n"
              + ", ".join(codes)
              + "\n\nfiat rates: ExchangeRate-API · "
                "crypto (BTC, ETH…): fawazahmed0 currency-api")
        return 0
    from_code, to_code = parsed["from"], parsed["to"]
    try:
        conv = (source.rate(from_code, to_code)
                if parsed["amount"] is None
                else source.convert(parsed["amount"], from_code, to_code))
    except FxUnavailable as exc:
        _emit(args, {"error": str(exc), "from": from_code, "to": to_code},
              f"couldn't convert {from_code} → {to_code}: {exc}\n"
              "try `nm fx list` for supported currencies.")
        return 1
    _emit(args, conv.to_dict(), render_conversion(conv))
    return 0
