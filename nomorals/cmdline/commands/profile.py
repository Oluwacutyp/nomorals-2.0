"""``nm profile`` — the switchable per-person profile from the console.

The console twin of chat ``/profile`` and the brain ``profile`` tool:
same verbs over the one composed ``profiles_query`` (wave 230).
The active profile is per chat — ``switch`` needs a ``--chat`` (or a
positional chat key); with no chat the command reports the owner's
default instead of switching nowhere.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_profile"]

_USAGE = (
    "usage: nm profile [list] [kind=owner|member|devon|custom] [--json]\n"
    "       nm profile show [id] | search <words> | active [--chat <key>]\n"
    "       nm profile switch <id> --chat <chat_key>\n"
    "       nm profile create <name> [kind=custom|member] [person_id=<id>]\n"
    "           [locale=..] [timezone=..] [provider=..] [verbosity=..]\n"
    "           [fallback=a,b]\n"
    "       nm profile update <id> [name=..] [locale=..] [timezone=..]\n"
    "           [provider=..] [verbosity=..] [fallback=a,b]\n"
    "       nm profile set <id> <field> <value>  (field: name|locale|\n"
    "           timezone|provider|verbosity|fallback_chain; empty clears)\n"
    "       nm profile delete <id>\n"
    "       nm profile status|home|actions|export|capabilities|metrics|\n"
    "           learning|lanes|department|qa [--chat <chat_key>] [--json]\n"
    "       nm profile runtime [--json]   (environment tune beside "
    "the per-person profile)\n"
    "       nm profile meanings [--json]  (the five profile meanings "
    "+ switchable, truthfully)\n"
    "       nm profile gaps [--json]      (department gaps + closed "
    "census items)\n"
    "       nm profile doctor|health [--json]  (capability "
    "invariants + sizing QA)\n"
    "       nm profile capability [--json]     (invariant capability "
    "knobs)"
)


def _cmd_profile(args: argparse.Namespace, context: Any) -> int:
    """``nm profile [list|show|switch|create|delete|status]``."""
    # handle_profile import is deferred below the light verbs:
    # tools.profile_standalone drags the whole tools registry
    # (~300ms import) into `nm profile runtime/capability`, which
    # need only core.runtune.
    action = (getattr(args, "profile_action", None) or "list").lower()
    if action in ("meanings", "gaps", "doctor", "health",
                  "capability"):
        from ...core.runtune import (
            CAPABILITY_INVARIANTS, health as _health,
            profile_department_gap)
        as_json = bool(getattr(args, "json", False))
        if action == "meanings":
            data = profile_department_gap()["meanings"]
            if as_json:
                print(json.dumps(data, indent=2, default=str))
            else:
                for meaning in data:
                    print(f"{meaning['id']}: {meaning['meaning']}")
                    print(f"  handle: {meaning['handle']}")
                    print(f"  status: {meaning['status']}")
            return 0
        if action == "gaps":
            data = profile_department_gap()
            if as_json:
                print(json.dumps(data, indent=2, default=str))
            else:
                print(data["capability_rule"])
                print("gaps:")
                for gap in data["gaps"]:
                    print(f"  - {gap}")
                print("closed since census:")
                for closed in data.get("closed_since_census") or []:
                    print(f"  - {closed}")
            return 0
        if action == "capability":
            data = {"capability_invariants":
                    dict(CAPABILITY_INVARIANTS),
                    "rule": "invariant across profiles; only "
                            "scheduling adapts; owner override wins"}
            print(json.dumps(data, indent=2, default=str)
                  if as_json else
                  "\n".join(f"{k} = {v}" for k, v in
                            CAPABILITY_INVARIANTS.items()))
            return 0
        data = _health(getattr(context, "settings", None))
        if as_json:
            print(json.dumps(data, indent=2, default=str))
        else:
            print(f"profile-runtime health: "
                  f"{'ok' if data['ok'] else 'FAILED'} "
                  f"({data['profile_kind']}, "
                  f"pressure {data['pressure']})")
            for failed in data["checks_failed"]:
                print(f"  FAIL {failed}")
        return 0 if data["ok"] else 1
    if action in ("runtime", "env", "tune"):
        # The environment/runtime profile beside the per-person
        # one: effective tune + live signals + sizing envelope +
        # provenance (core.profile_visible).  Capability invariants
        # hold across profiles; only scheduling width adapts.
        from ...core.profile_visible import (
            profile_runtime_report, profile_summary)
        settings = getattr(context, "settings", None)
        if bool(getattr(args, "json", False)):
            print(json.dumps(profile_summary(settings=settings),
                             indent=2, default=str))
            return 0
        print(profile_runtime_report(settings=settings))
        try:
            from ...agents.partner.command_lanes import (
                sizing_from_settings)
            sizing = sizing_from_settings(settings)
            print(f"command lanes: fast {sizing.fast_workers} "
                  f"(owner reserve {sizing.fast_reserve}), brain "
                  f"{sizing.brain_workers} (reserve "
                  f"{sizing.brain_reserve}), aging "
                  f"{sizing.aging_s:g}s [{sizing.profile_kind}]")
        except Exception:  # noqa: BLE001 - report never breaks profile
            pass
        return 0
    rest = [str(token) for token in
            (getattr(args, "profile_rest", None) or [])]
    as_json = bool(getattr(args, "json", False))
    chat_key = str(getattr(args, "chat", None) or "")
    kwargs: dict[str, Any] = {"action": action}
    if chat_key:
        kwargs["chat_key"] = chat_key
    kv_fields = {"kind", "person_id", "locale", "timezone",
                 "provider", "verbosity", "fallback", "name"}

    def parse_kv(tokens: list[str], *, allow_bare: bool) -> bool:
        for field in tokens:
            if "=" in field:
                key, _, value = field.partition("=")
                key = key.strip().lower()
                if key not in kv_fields:
                    print(f"unknown field {key!r}\n{_USAGE}",
                          file=sys.stderr)
                    return False
                kwargs[key] = value.strip()
            elif not allow_bare:
                print(_USAGE, file=sys.stderr)
                return False
            # Legacy create: bare extra tokens after the name are
            # ignored (name is the first token).
        return True

    if action in ("show", "switch", "delete"):
        if len(rest) > 1:
            print(_USAGE, file=sys.stderr)
            return 2
        if rest:
            kwargs["profile_id"] = rest[0]
        elif action != "show":
            print(_USAGE, file=sys.stderr)
            return 2
    elif action == "create":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["name"] = rest[0]
        if not parse_kv(rest[1:], allow_bare=True):
            return 2
        if "name" in kwargs and kwargs["name"] != rest[0] \
                and any(t.startswith("name=") for t in rest[1:]):
            pass  # explicit name= wins, named in usage order
    elif action == "update":
        if len(rest) < 2:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["profile_id"] = rest[0]
        if not parse_kv(rest[1:], allow_bare=False):
            return 2
    elif action == "set":
        if len(rest) < 3:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["profile_id"] = rest[0]
        kwargs["field"] = rest[1]
        value = " ".join(rest[2:])
        kwargs["value"] = ([c.strip() for c in value.split(",")
                             if c.strip()]
                            if rest[1].lower() == "fallback_chain"
                            else value)
    elif action == "search":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["query"] = " ".join(rest)
    elif action == "list":
        if rest and not parse_kv(rest, allow_bare=False):
            return 2
        if set(kwargs) - {"action", "chat_key", "kind"}:
            print(_USAGE, file=sys.stderr)
            return 2
    elif action in ("status", "active", "home", "actions",
                    "export", "capabilities", "metrics",
                    "learning", "lanes", "department", "qa"):
        if rest:
            kwargs["query"] = " ".join(rest) \
                if action in ("actions", "capabilities",
                              "department") else None
            if kwargs["query"] is None:
                print(_USAGE, file=sys.stderr)
                return 2
    else:
        print(_USAGE, file=sys.stderr)
        return 2
    from ...tools.profile_standalone import handle_profile
    try:
        payload = handle_profile(context, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"profile unavailable: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return 0 if payload.get("ok", True) else 1
    if not payload.get("ok", True):
        print(payload.get("error") or payload.get("reply")
              or "profile failed", file=sys.stderr)
        return 1
    print(payload.get("reply") or "")
    return 0
