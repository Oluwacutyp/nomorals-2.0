"""MT5 bridge adapter — the second execution rung (shape only).

Devon's trading system executes on TWO rungs (owner's have-it-all
ruling): the Exness REST connector (``nomorals/connectors/exness.py``,
the working rung) and an MT5 bridge to a MetaTrader 5 terminal —
GoldenSwing's home turf. No MT5 terminal exists on the machines
Devon runs on today (EC2 runs the REST path; the terminal lives
with GoldenSwing's own stack, a separate product whose code is NOT
merged in), so this adapter is the honest shape of the rung:

- :func:`probe` reports whether a terminal is reachable — an
  ``MT5_TERMINAL_PATH`` setting, or an importable ``MetaTrader5``
  package. Absent both, the rung is unavailable and says why.
- :class:`MT5BridgeConnector` exposes the desk's connector protocol
  (snapshot / account details / candles / instrument conditions /
  open / close). Every method raises :class:`MT5Unavailable` with
  the probe's reason. There are NO simulated fills here and no
  fallback to another rung hidden inside: unavailability is the
  answer, and the execution engine journals it as a refusal.

When a terminal genuinely appears (the owner installs one and
points the setting at it), this module is where the real bridge
lands — the protocol below is the contract it must satisfy.

Feed validation (wave 14J): GoldenSwing (its own repo,
``Oluwacutyp/goldenswing``) owns the root-cause fix for its MT5
worker "dataframe spread absurd" failure — quarantining that
error is not a fix, there or here.  Nomorals' side of the
integration is correct units (MT5 candle ``spread`` is points,
not price — see ``finance.feed_validation.normalize_mt5_quote``,
exposed as :meth:`normalize_worker_frame`) plus honest error
surfacing: the signal engine over MT5 worker dataframes must
never die at startup because ONE symbol's frame is garbage.
:meth:`MT5BridgeConnector.start_signal_engine` routes
every symbol's frame through
``nomorals.finance.feed_validation`` — absurd spread / stale /
inverted / NaN / price-jump frames quarantine that symbol only,
the engine starts degraded-honest listing quarantined symbols with
plain reasons + retry/self-provision hints, quarantined symbols
auto-recover with hysteresis, and the owner can force-include
(override recorded).  This works on supplied worker frames even
while the execution rung itself is unavailable, and says so.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = ["MT5Unavailable", "MT5BridgeConnector", "probe"]


class MT5Unavailable(Exception):
    """The MT5 rung is not available on this machine — stated, never
    papered over with a simulated fill."""


def probe() -> dict[str, Any]:
    """Is an MT5 terminal reachable from this runtime?

    Checks, in order: the ``MT5_TERMINAL_PATH`` environment setting
    (a path that must exist), then an importable ``MetaTrader5``
    package (the official terminal binding). Returns
    ``{"available": bool, "reason": str, ...}``.
    """
    path = os.environ.get("MT5_TERMINAL_PATH", "").strip()
    if path:
        if os.path.exists(path):
            return {"available": True, "via": "MT5_TERMINAL_PATH",
                    "terminal_path": path,
                    "reason": "terminal path configured and present"}
        return {"available": False, "via": "MT5_TERMINAL_PATH",
                "terminal_path": path,
                "reason": (f"MT5_TERMINAL_PATH is set to {path!r} but "
                           f"nothing exists there")}
    try:
        import MetaTrader5  # noqa: F401 - presence probe only
    except ImportError:
        return {"available": False, "via": None,
                "reason": ("no MT5 terminal on this machine: "
                           "MT5_TERMINAL_PATH is unset and the "
                           "MetaTrader5 package is not installed — "
                           "the Exness REST rung is the working "
                           "execution home")}
    return {"available": True, "via": "MetaTrader5 package",
            "reason": "MetaTrader5 package importable"}


class MT5BridgeConnector:
    """Desk-protocol connector for the MT5 rung.

    Construction never raises (the execution engine must be able to
    hold the rung and report it); every protocol method raises
    :class:`MT5Unavailable` until a real terminal bridge lands.
    """

    def __init__(self, feed_engine: Any = None) -> None:
        self._probe = probe()
        self._feed_engine = feed_engine

    def _engine(self) -> Any:
        if self._feed_engine is None:
            from ..finance.feed_validation import default_engine

            self._feed_engine = default_engine()
        return self._feed_engine

    def status(self) -> dict[str, Any]:
        """The rung's honest availability report (+ feed quarantine)."""
        out: dict[str, Any] = {"rung": "mt5_bridge", **self._probe}
        if self._feed_engine is not None:
            out["feed"] = self._feed_engine.status()
            out["feed_rendered"] = self._feed_engine.render_status()
        return out

    # ── signal-engine feed gate (per-symbol quarantine) ──────────

    def start_signal_engine(self, symbols: Any, *,
                            frames: Any = None,
                            provider: Any = None) -> dict[str, Any]:
        """Start the signal feed over worker frames, degraded-honest.

        Never raises for per-symbol data/provider problems: a bad
        symbol (absurd spread, stale, inverted, NaN, jump) is
        quarantined with a plain reason and the rest start.  The
        execution rung's own availability is reported alongside —
        validating frames does not pretend a terminal exists.
        """
        report = self._engine().start(
            list(symbols), frames=frames, provider=provider)
        return {**report, "rung": "mt5_bridge",
                "rung_available": self._probe.get("available"),
                "rung_reason": self._probe.get("reason")}

    def normalize_worker_frame(self, symbol: str, frame: Any, *,
                               spec: Any = None, now: Any = None) -> dict[str, Any]:
        """Worker dataframe -> correct-units quote (points->price).

        Sane XAUUSD spread=30 points becomes 0.30 price / ~1.1 bps
        and passes; only genuinely absurd-after-conversion data is
        labelled, with a plain reason.
        """
        from ..finance.feed_validation import normalize_mt5_quote

        return normalize_mt5_quote(symbol, frame, spec=spec, now=now)

    def feed_status(self) -> dict[str, Any]:
        engine = self._engine()
        return {**engine.status(),
                "rendered": engine.render_status()}

    def force_include_symbol(self, symbol: str, *,
                             by: str = "owner",
                             reason: str = "") -> dict[str, Any]:
        """Owner override: include a quarantined symbol (recorded)."""
        return self._engine().force_include(
            symbol, by=by, reason=reason)

    def retry_symbol(self, symbol: str, *, frame: Any = None,
                     provider: Any = None) -> dict[str, Any]:
        """Self-provisioning retry for one quarantined symbol."""
        return self._engine().retry(
            symbol, frame=frame, provider=provider)

    def _unavailable(self) -> MT5Unavailable:
        return MT5Unavailable(
            f"MT5 bridge unavailable: {self._probe.get('reason')}")

    # ── the desk's connector protocol (all unavailable for now) ──

    def get_snapshot(self) -> dict[str, Any]:
        raise self._unavailable()

    def get_account_details(self) -> dict[str, Any]:
        raise self._unavailable()

    def get_candles(self, instrument: str, timeframe: str = "H1",
                    count: int = 200) -> list[dict[str, Any]]:
        raise self._unavailable()

    def get_instrument_condition(self, instrument: str) -> dict[str, Any]:
        raise self._unavailable()

    def open_position(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise self._unavailable()

    def close_position(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise self._unavailable()
