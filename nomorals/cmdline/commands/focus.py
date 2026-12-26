"""``nm focus`` — focus sessions from the console.

The top-level twin of chat /focus (``agents/partner/
runtime_reach.py: _control_focus``): same verbs, same rendering —
start/pause/resume/stop/status/today/week/month — over the same
FocusTimer at ``<home>/data/focus.json``. Wave 222: session verbs
delegate to ``focus_query`` (the one composed query brain/chat/
endpoint share), legacy JSON/exit shapes kept, extra words after a
verb that takes none refuse instead of being silently ignored.
Week/month render through the same review composer chat uses,
never a second copy. Only the command names
in usage strings differ (``nm focus`` for ``/focus``); the Telegram
button wrappers have no console equivalent, so the text lines print
bare. ``mix`` mirrors chat /focus mix (MusicForProgramming #31):
list/show/play/assemble/refresh over the same FocusMixStore; play
starts the session with the mix attached — audio itself goes
through the chat play spine, so on the console the mix is planned
and the session runs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_focus"]


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    return Path(home) if home else None


def _timer(context: Any) -> Any:
    from ...focus.sessions import FocusTimer

    home = _home_path(context)
    if home is None:
        raise ValueError("no home path on context")
    return FocusTimer(str(Path(home) / "data" / "focus.json"))


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _cmd_focus(args: argparse.Namespace, context: Any) -> int:
    """``nm focus [start [label]|pause|resume|stop [note]|status|today|week|month|sessions|session <id>|attach <mix_id>|actions|home]``."""
    from ...focus.query import focus_query
    from ...focus.sessions import format_duration

    action = (getattr(args, "focus_action", None) or "status").lower()
    rest = list(getattr(args, "focus_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    home = _home_path(context)
    if home is None:
        return _usage_error("focus unavailable: no home path on context")
    if action not in ("status", "home", "actions", "sessions",
                      "session", "today", "week", "month", "start",
                      "pause", "resume", "stop", "interrupt",
                      "attach", "mix"):
        return _usage_error(
            "usage: nm focus start [label] [--mix <id>] · pause · "
            "resume · stop [note] · interrupt [note]\n"
            "       nm focus status · today · week · month · "
            "sessions · session <id> · attach <mix_id>\n"
            "       nm focus mix [list|show|play|assemble|refresh]")
    if action != "mix":
        # Session verbs delegate to the composed query (wave 222).
        joined = " ".join(rest).strip()
        fields: dict[str, Any] = {"limit": 100000}
        if action == "start" and "--mix" not in joined:
            fields["label"] = joined
        elif action in ("stop", "interrupt"):
            fields["note"] = joined
        elif action == "session":
            fields["session_id"] = joined
        elif action == "attach":
            parts = joined.split(None, 1)
            fields["mix_id"] = parts[0] if parts else ""
            if len(parts) > 1:
                fields["mix_title"] = parts[1]
        elif action in ("sessions", "today", "actions"):
            fields["query"] = joined
        elif joined and action in ("pause", "resume", "status",
                                   "week", "month", "home"):
            return _usage_error(
                f"nm focus {action} takes no extra words")
        if action == "start" and "--mix" in joined:
            pass  # handled by the mix-attach path below
        else:
            out = focus_query(action, home=str(home), **fields)
            if not out.get("ok"):
                return _usage_error(str(out.get("error")
                                        or "focus failed"))
            if as_json:
                if action in ("start", "pause", "resume", "stop",
                              "interrupt", "attach", "session"):
                    payload = {"session": out["session"]}
                elif action == "today":
                    payload = out["today"]
                elif action in ("week", "month"):
                    payload = out["review_data"]
                elif action == "status":
                    payload = {"active": out["active"],
                               "today": out["today"]}
                else:
                    payload = {k: v for k, v in out.items()
                               if k not in ("source", "reply")}
                print(json.dumps(payload, indent=2))
                return 0
            if action == "status" and out.get("active") is None:
                print(out["reply"] + "\nnm focus start [label] "
                      "to begin.")
                return 0
            print(out["reply"])
            return 0
    try:
        timer = _timer(context)
    except Exception as exc:  # noqa: BLE001 - timer path is the whole command
        return _usage_error(f"focus unavailable: {exc}")

    if action == "start":
        # nm focus start <label> --mix <id|title|episode N>: start the
        # session with a mix attached (MusicForProgramming #31).
        joined = " ".join(rest).strip()
        label, _, mix_ref = joined.partition("--mix")
        label = label.strip()
        mix_ref = mix_ref.strip()
        if mix_ref:
            from ...music_sources.focus_mixes import (
                FocusMixStore,
                find_mix,
                format_mix_reply,
                start_focus_session_with_mix,
            )

            store = FocusMixStore(home)
            mix = find_mix(store, mix_ref)
            if mix is None:
                return _usage_error(
                    f"no focus mix matches {mix_ref!r} — nm focus mix "
                    "list to see them")
            result = start_focus_session_with_mix(
                timer, store, mix, label=label)
            if as_json:
                print(json.dumps({
                    "session": result["session"].to_dict(),
                    "mix": mix.to_dict(), "play": result["play"]},
                    indent=2))
                return 0
            print(format_mix_reply(mix, result["session"], result["play"]))
            return 0
        return _usage_error("usage: nm focus start [label] [--mix <id>]")

    if action == "mix":
        # MusicForProgramming (#31): the store half of chat /focus mix
        # — list/show/play/assemble/refresh over the same store. Play
        # starts the session with the mix attached; audio itself goes
        # through the chat play spine, so on the console the mix is
        # planned and the session runs.
        from ...music_sources.focus_mixes import (
            MOOD_TAGS,
            FocusMixStore,
            assemble_mix,
            find_mix,
            format_mix_reply,
            refresh_from_series,
            render_mix,
            start_focus_session_with_mix,
        )
        from ...tools.focus_mix import dj_planner, read_owner_taste

        home = _home_path(context)
        if home is None:
            return _usage_error("focus unavailable: no home path")
        store = FocusMixStore(home)
        subverb = (rest[0].lower() if rest else "list")
        subrest = " ".join(rest[1:]).strip()
        if subverb in ("list", ""):
            mixes = store.list()
            if as_json:
                print(json.dumps({"mixes": [m.to_dict() for m in mixes]},
                                 indent=2))
                return 0
            if not mixes:
                print("no focus mixes yet — nm focus mix assemble builds "
                      "one from your library, nm focus mix refresh pulls "
                      "the Music For Programming series.")
                return 0
            print("focus mixes:")
            for mix in mixes:
                print(f"  {mix.id} — {mix.title} "
                      f"({len(mix.tracks)} tracks, "
                      f"{format_duration(mix.duration_s)}, played in "
                      f"{mix.sessions_played} session(s))")
            return 0
        if subverb == "show":
            mix = find_mix(store, subrest)
            if mix is None:
                return _usage_error("no focus mix matches that id or title")
            if as_json:
                print(json.dumps({"mix": mix.to_dict()}, indent=2))
                return 0
            print(render_mix(mix))
            return 0
        if subverb == "play":
            mix = find_mix(store, subrest)
            if mix is None:
                return _usage_error("no focus mix matches that id or title")
            result = start_focus_session_with_mix(timer, store, mix)
            if as_json:
                print(json.dumps({
                    "session": result["session"].to_dict(),
                    "mix": mix.to_dict(), "play": result["play"]},
                    indent=2))
                return 0
            print(format_mix_reply(mix, result["session"], result["play"]))
            return 0
        if subverb == "assemble":
            mood = subrest.strip().lower()
            tags = dict(MOOD_TAGS[mood]) if mood in MOOD_TAGS else {}
            if mood and mood not in MOOD_TAGS:
                return _usage_error(
                    f"unknown mood {mood!r} — darker | lighter | deep | "
                    "driving | calm | ambient")
            library = None
            if getattr(context, "db", None) is not None:
                try:
                    from ...media.library import MusicLibrary

                    library = MusicLibrary(context)
                except Exception:  # noqa: BLE001 - no library, honest
                    library = None
            try:
                mix = assemble_mix(
                    store, library=library,
                    feedback_rows=read_owner_taste(), tags=tags,
                    planner=dj_planner)
            except ValueError as exc:
                return _usage_error(str(exc))
            if as_json:
                print(json.dumps({"mix": mix.to_dict()}, indent=2))
                return 0
            print(render_mix(mix))
            return 0
        if subverb == "refresh":
            result = refresh_from_series(store)
            if result.get("error"):
                return _usage_error(
                    f"series refresh failed: {result['error']}")
            if as_json:
                print(json.dumps(result, indent=2))
                return 0
            print(f"series refreshed: {result['added']} new episode(s) "
                  f"of {result['total']} in the feed.")
            return 0
        return _usage_error(
            "usage: nm focus mix [list] · show <id> · play <id> · "
            "assemble [mood] · refresh")

    return _usage_error(
        "usage: nm focus start [label] [--mix <id>] · pause · resume · stop [note] · interrupt [note]\n"
        "       nm focus status · today · week · month · sessions · session <id> · attach <mix_id>\n"
        "       nm focus mix [list|show|play|assemble|refresh]")
