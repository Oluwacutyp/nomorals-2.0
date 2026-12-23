"""``nm pulse`` — owner-editable briefing slots from the CLI.

``nm pulse status`` is HEALTH (last/next runs, stale flags, job +
model state); ``nm pulse config`` is the EDITABLE settings with
the commands that change them — different renders, never the same
output (wave-14 root-cause fix).  Edit verbs ride the same
``handle_pulse_command`` truth as chat/buttons:

    nm pulse set morning time 07:00 tz Africa/Lagos
    nm pulse set owner timezone Africa/Lagos
    nm pulse add gym-brief 05:30 Africa/Lagos voice
    nm pulse voice morning off · nm pulse off evening
    nm pulse policy catchup · nm pulse run [slot] · nm pulse ensure

The parser carries every verb plus ``rest`` nargs="*" (wave-14M),
so the CLI, chat and buttons all ride this one truth.
"""

from __future__ import annotations

__all__ = [
    "_cmd_pulse",
]

import json
import sys
from typing import Any


def _cmd_pulse(args: Any, context: Any) -> int:
    """Route ``nm pulse <action> [rest...]``."""
    from ...agents import morning_pulse as mp

    action = str(getattr(args, "action", "") or "").strip().lower() \
        or "status"
    rest = [str(x) for x in (getattr(args, "rest", None) or [])]
    as_json = bool(getattr(args, "json", False))

    if action == "run" and not rest:
        try:
            res = mp.run_pulse(context)
        except Exception as exc:  # noqa: BLE001
            print(f"pulse run failed: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            return 1
        if as_json:
            print(json.dumps(res, indent=2, default=str))
            return 0
        stages = ",".join(res.get("stages", []))
        print(f"morning pulse done in {res.get('elapsed_s', '?')}s "
              f"(stages: {stages})")
        print(f"  text: {'delivered' if res.get('delivered_text') else 'NOT delivered'}")
        audio = res.get("audio_path")
        print(f"  audio: {'delivered' if res.get('delivered_audio') else ('not sent' if not audio else 'NOT delivered')}")
        return 0

    if action in ("status", "config") and as_json:
        rows = mp.slot_rows(context, with_jobs=(action == "status"))
        if action == "status":
            payload = {
                "health": {r["id"]: {k: v for k, v in r.items()
                                     if k != "job"} for r in rows},
                "model": mp.model_state(context),
                "owner_timezone": mp.owner_timezone(context),
            }
        else:
            payload = {
                "settings": {r["id"]: {
                    "time": r["time"], "timezone": r["timezone"],
                    "enabled": r["enabled"], "voice": r["voice"],
                    "title": r["title"], "catchup": r["catchup"],
                } for r in rows},
                "owner_timezone": mp.owner_timezone(context),
                "catchup_policy": str(
                    mp._store(context).get("catchup_policy") or "skip"),
                "hosts": [mp.HOST_1_NAME, mp.HOST_2_NAME],
            }
        print(json.dumps(payload, indent=2, default=str))
        return 0

    tail = " ".join([action, *rest])
    result = mp.handle_pulse_command(context, tail)
    if as_json:
        print(json.dumps({"action": action, "ok": result.get("ok"),
                          "text": result["text"]},
                         indent=2, default=str))
    else:
        print(result["text"])
    return 0 if result.get("ok", True) else 2
