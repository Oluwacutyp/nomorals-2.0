"""One persistent, chat-visible trading-mode state (Golden Swing Focus 1).

The chat desk used to hardcode ``mode="paper"`` in two places
(``finance/commands.py:_trade_desk`` and ``finance/tools.py:finance_trade``),
so the mode was per-call and the user could not flip it from chat at all.
This module is the single source of truth both surfaces read instead:

* ``demo`` (default, safe) — the chat desk runs the paper simulator;
  no broker order is ever placed.
* ``live`` — the chat desk runs a live-mode desk; every order still
  passes the existing gates (desk mode ``live`` + ``live_unlocked`` or a
  verified demo account + per-order confirmation) and the
  ``settings.trading.live_enabled`` config gate for non-demo accounts.

Two designs for where the state lives, both supported, one default
(the user rule: when two valid designs exist, build both as
user-configurable options with a sensible default, never silently pick
one):

* ``file`` (default, ``NM_TRADING_MODE_SOURCE=file``) — a JSON file in
  the finance home (``trading_mode.json``), flipped from chat with
  ``/trade mode live|demo``. A fresh/missing/corrupt file reads as
  ``demo`` — a restart can never silently become live.
* ``config`` (``NM_TRADING_MODE_SOURCE=config``) — the mode is read from
  ``settings.trading.mode`` (``NM_TRADING_MODE``, ``paper`` → ``demo``,
  ``live`` → ``live``) and is ops-managed: chat flips are refused with
  the exact config step instead of writing anything. Live still needs
  the unlock phrase + ``live_enabled`` before any order moves.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .budgets import finance_dir

_log = get_logger("nomorals.finance")

#: The chat-visible trading modes. ``demo`` is the default/safe state.
CHAT_MODES = ("demo", "live")
DEFAULT_CHAT_MODE = "demo"

#: Where the mode state lives. ``file`` is the default (chat-flippable);
#: ``config`` reads settings.trading.mode and refuses chat flips.
MODE_SOURCES = ("file", "config")
DEFAULT_MODE_SOURCE = "file"

MODE_FILE = "trading_mode.json"

#: The exact confirmation phrase the live flip requires — the same
#: phrase ``TradingDesk.unlock_live`` accepts.
LIVE_PHRASE = "I understand the risks"


def chat_mode_to_desk_mode(chat_mode: str) -> str:
    """Map a chat mode (``demo``|``live``) to a desk mode (``paper``|``live``)."""
    if (chat_mode or "").strip().lower() == "live":
        return "live"
    return "paper"


def desk_mode_to_chat_mode(desk_mode: str) -> str:
    """Map a desk mode (``paper``|``live``) back to a chat mode."""
    if (desk_mode or "").strip().lower() == "live":
        return "live"
    return "demo"


def _mode_source(settings: Any) -> str:
    """Resolve where the mode state lives (``file`` default)."""
    trading = getattr(settings, "trading", None) if settings is not None else None
    src = getattr(trading, "mode_source", None) if trading is not None else None
    if not src:
        src = os.environ.get("NM_TRADING_MODE_SOURCE") or ""
    src = str(src or "").strip().lower()
    return src if src in MODE_SOURCES else DEFAULT_MODE_SOURCE


def _live_enabled(settings: Any) -> bool:
    trading = getattr(settings, "trading", None) if settings is not None else None
    return bool(getattr(trading, "live_enabled", False)) if trading is not None else False


def _config_mode(settings: Any) -> str:
    """The mode from settings/config (``settings.trading.mode``)."""
    trading = getattr(settings, "trading", None) if settings is not None else None
    mode = getattr(trading, "mode", "") if trading is not None else ""
    return desk_mode_to_chat_mode(str(mode or ""))


class TradingModeStore:
    """Durable trading-mode state for the chat desk.

    ``source="file"`` (default): ``trading_mode.json`` in the finance
    home, atomically written, ``demo`` on any missing/corrupt state.
    ``source="config"``: read from ``settings.trading.mode``; writes
    are refused — the mode is ops-managed, not chat-managed.
    """

    def __init__(self, settings: Any = None, *,
                 path: str | Path | None = None) -> None:
        self.settings = settings
        self.source = _mode_source(settings)
        self.path = (Path(path) if path is not None
                     else finance_dir(settings) / MODE_FILE)

    # ── read ─────────────────────────────────────────────────────

    def read(self) -> str:
        """The current chat mode. Never raises; unknown state is demo."""
        if self.source == "config":
            return _config_mode(self.settings)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return DEFAULT_CHAT_MODE
        mode = str((raw or {}).get("mode") or "").strip().lower()
        return mode if mode in CHAT_MODES else DEFAULT_CHAT_MODE

    def desk_mode(self) -> str:
        """The desk mode (``paper``|``live``) for the current chat mode."""
        return chat_mode_to_desk_mode(self.read())

    def describe(self) -> dict[str, Any]:
        """Mode + where it came from, for cards and confirmations."""
        mode = self.read()
        out: dict[str, Any] = {
            "mode": mode,
            "desk_mode": chat_mode_to_desk_mode(mode),
            "source": self.source,
            "live_enabled": _live_enabled(self.settings),
        }
        if self.source == "config":
            out["config_mode"] = _config_mode(self.settings)
        else:
            out["path"] = str(self.path)
        return out

    # ── write ────────────────────────────────────────────────────

    def write(self, mode: str, *, by: str = "") -> dict[str, Any]:
        """Persist a chat mode flip. Refuses in ``config`` source.

        Returns the stored record. Raises ``ValueError`` on an unknown
        mode and ``RuntimeError`` when the source is config-managed.
        """
        mode = str(mode or "").strip().lower()
        if mode not in CHAT_MODES:
            raise ValueError(f"mode must be demo|live, got {mode!r}")
        if self.source == "config":
            raise RuntimeError(
                "trading mode is config-managed "
                "(NM_TRADING_MODE_SOURCE=config) — change it in config "
                "(NM_TRADING_MODE=paper|live / settings.trading.mode); "
                "chat cannot flip it")
        previous = self.read()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {"mode": mode, "previous": previous,
                  "updated_at": time.time(), "updated_by": by or "chat",
                  "source": "file"}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        _log.info("trading mode %s -> %s (%s)", previous, mode,
                  by or "chat")
        return record


def load_mode(settings: Any = None) -> str:
    """The current chat mode for a settings object (``demo`` default)."""
    return TradingModeStore(settings).read()


def save_mode(mode: str, settings: Any = None, *,
              by: str = "") -> dict[str, Any]:
    """Persist a chat mode flip; see :meth:`TradingModeStore.write`."""
    return TradingModeStore(settings).write(mode, by=by)


__all__ = [
    "CHAT_MODES",
    "DEFAULT_CHAT_MODE",
    "MODE_SOURCES",
    "DEFAULT_MODE_SOURCE",
    "MODE_FILE",
    "LIVE_PHRASE",
    "TradingModeStore",
    "chat_mode_to_desk_mode",
    "desk_mode_to_chat_mode",
    "load_mode",
    "save_mode",
]
