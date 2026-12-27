"""Reachable door for the 3D office (log646/655/658 slice 3).

``agents/office_truth`` derives desk state from receipts and
``agents/office_surface`` binds a feed and renders the first-person
floor, but neither had a consumer: no registered tool, no HTTP
route, no adapter from the real board/GitHub payloads.  This module
is that door, read-only:

* ``status`` — organs, actions and honesty pins, named.
* ``floor`` — board-log / board-claim / GitHub-commit payloads
  (JSON) adapted by ``agents/office_feed`` into the live office
  packet (floor + scene + feed findings, no HTML).
* ``walk`` — walk-to + inspect card for one desk.
* ``inspect`` — inspect card for one desk.
* ``html`` — escaped standalone glass-floor HTML + hash.

Truth-first is structural: performer comes only from verified
actor fields in the payloads (board agent marker / mapped GitHub
login), ``relayed_by`` never becomes performer, sender/asserted
fields are refused by name, asserted busy without a receipt is
``fake_activity`` still, absent evidence is ``unknown``.  Nothing
here writes, posts, or animates a desk the truth layer left still.
Garbage is ``bad_input`` naming the field, never echoed;
secret-shaped payloads are refused without echo.
"""
from __future__ import annotations

import json
import time
from typing import Any

__all__ = ["office", "register", "OFFICE_ACTIONS", "office_query"]

OFFICE_ACTIONS = ("status", "floor", "walk", "inspect", "html")
_MAX_JSON_CHARS = 1_000_000
_STR_FIELDS = ("action", "roster", "board_log", "board_claims",
               "github_commits", "login_map", "agent_id")


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input",
            "field": field, "error": detail}


def _parse_json(raw: str, field: str, kind: type):
    if not raw.strip():
        return None, None
    if len(raw) > _MAX_JSON_CHARS:
        return None, _bad(field, f"{field} exceeds "
                          f"{_MAX_JSON_CHARS} chars; refused "
                          "before parse, not echoed")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None, _bad(field, f"{field} is not valid JSON")
    if not isinstance(value, kind):
        return None, _bad(field, f"{field} must be a JSON "
                          f"{kind.__name__}")
    return value, None


def office(action: str = "status", roster: str = "",
           board_log: str = "", board_claims: str = "",
           github_commits: str = "", login_map: str = "",
           agent_id: str = "", now_s: float = 0,
           stale_after_s: float = 900) -> dict[str, Any]:
    """Office door.  All payload params are JSON strings (flat
    schema); ``now_s`` 0 means the caller's wall clock."""
    for name, value in (("action", action), ("roster", roster),
                        ("board_log", board_log),
                        ("board_claims", board_claims),
                        ("github_commits", github_commits),
                        ("login_map", login_map),
                        ("agent_id", agent_id)):
        if not isinstance(value, str):
            return _bad(name, f"{name} must be a string")
    if action not in OFFICE_ACTIONS:
        return _bad("action", "unknown office action")
    if isinstance(now_s, bool) or not isinstance(now_s, (int, float)):
        return _bad("now_s", "now_s must be a number")
    if isinstance(stale_after_s, bool) \
            or not isinstance(stale_after_s, (int, float)) \
            or stale_after_s <= 0:
        return _bad("stale_after_s",
                    "stale_after_s must be positive")
    if action == "status":
        return {"ok": True, "action": "status",
                "organs": ["agents.office_truth",
                           "agents.office_surface",
                           "agents.office_feed"],
                "actions": list(OFFICE_ACTIONS),
                "honesty": "animated only claim + fresh receipt + "
                           "verified performer; fake/stale/idle/"
                           "unknown named still; relayed_by never "
                           "performer; absent evidence unknown"}
    from nomorals.agents.office_feed import (
        DEFAULT_ROSTER, adapt_feed)
    from nomorals.agents.office_surface import live_office, walk_to
    from nomorals.agents.office_truth import (
        OfficeTruthError, inspect_desk)

    roster_v, err = _parse_json(roster, "roster", list)
    if err:
        return err
    board_v, err = _parse_json(board_log, "board_log", list)
    if err:
        return err
    claims_v, err = _parse_json(board_claims, "board_claims", list)
    if err:
        return err
    commits_v, err = _parse_json(github_commits, "github_commits",
                                 list)
    if err:
        return err
    login_v, err = _parse_json(login_map, "login_map", dict)
    if err:
        return err
    if action in ("walk", "inspect") and not agent_id.strip():
        return _bad("agent_id", "agent_id is required")
    try:
        adapted = adapt_feed(
            roster_v if roster_v is not None
            else [dict(r) for r in DEFAULT_ROSTER],
            board_log=board_v or (), board_claims=claims_v or (),
            github_commits=commits_v or (), login_map=login_v)
        packet = live_office(
            roster_v if roster_v is not None
            else [dict(r) for r in DEFAULT_ROSTER],
            adapted["events"],
            now_s=float(now_s) if now_s else time.time(),
            stale_after_s=float(stale_after_s))
    except OfficeTruthError as exc:
        return {"ok": False, "error_kind": exc.code,
                "error": exc.message}
    base = {"ok": True, "action": action,
            "adapter_findings": adapted["findings"],
            "feed_findings": packet["feed_findings"]}
    if action == "floor":
        return {**base, "floor": packet["floor"],
                "scene": packet["scene"]}
    if action == "html":
        return {**base, "html": packet["html"],
                "html_hash": packet["html_hash"],
                "animated_desks":
                    packet["floor"]["animated_desks"]}
    if action == "walk":
        return {**base, "walk": walk_to(packet["floor"], agent_id)}
    return {**base,
            "inspect": inspect_desk(packet["floor"], agent_id)}


def office_query(params: dict[str, Any]) -> dict[str, Any]:
    """HTTP adapter: query/JSON params -> office(), unknown refused.

    Sender-shaped params are refused by name -- the read door
    cannot be used to spoof a performer.
    """
    if not isinstance(params, dict):
        return _bad("params", "params must be a mapping")
    spoof = sorted(set(params) & {"sender", "from", "performer",
                                  "asserted_status", "busy",
                                  "present"})
    if spoof:
        return _bad("params", "sender/asserted fields refused: "
                    + ",".join(spoof))
    allowed = set(_STR_FIELDS) | {"now_s", "stale_after_s"}
    unknown = sorted(set(params) - allowed)
    if unknown:
        return _bad("params", "unknown field: "
                    + ",".join(unknown))
    kwargs: dict[str, Any] = {}
    for name in _STR_FIELDS:
        value = params.get(name, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            value = json.dumps(value)
        kwargs[name] = value
    for name in ("now_s", "stale_after_s"):
        value = params.get(name)
        if value is None or value == "":
            continue
        try:
            kwargs[name] = float(value)
        except (TypeError, ValueError):
            return _bad(name, f"{name} must be a number")
    if not kwargs["action"]:
        kwargs["action"] = "status"
    return office(**kwargs)


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "office",
        description=(
            "3D office truth floor: glass-room desk per agent, "
            "desk working and animated only with claim + fresh "
            "receipt + verified performer from real board-log / "
            "GitHub-commit payloads; asserted busy without proof "
            "is fake_activity still, stale/idle/unknown named, "
            "relayed_by never performer, absent evidence never "
            "presence. Read-only walk/inspect/html. Plain words: "
            "'show the office', 'walk to striker desk', "
            "'inspect merlin desk', 'who is actually working'. "
            "Actions: " + ", ".join(OFFICE_ACTIONS)),
        capability=Capability.VERIFY_RUN,
        action_capabilities={
            name: Capability.VERIFY_RUN for name in OFFICE_ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "read_only": True,
                     "open_world": False},
        metadata={"graph": {
            "inputs": ["board.log", "github.commits",
                       "office.roster"],
            "outputs": ["office.floor", "office.scene",
                        "office.inspect"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(OFFICE_ACTIONS),
            "roster": "str — roster JSON list (default team)",
            "board_log": "str — board log rows JSON list",
            "board_claims": "str — board claim rows JSON list",
            "github_commits": "str — GitHub commits JSON list",
            "login_map": "str — login->agent JSON object",
            "agent_id": "str — desk for walk/inspect",
            "now_s": "number — caller clock epoch (0 = wall)",
            "stale_after_s": "number — receipt freshness window",
        },
        examples=["show the office", "walk to striker desk",
                  "inspect merlin desk",
                  "who is actually working"],
    )
    def office_tool(action: str = "status", roster: str = "",
                    board_log: str = "", board_claims: str = "",
                    github_commits: str = "", login_map: str = "",
                    agent_id: str = "", now_s: float = 0,
                    stale_after_s: float = 900) -> dict[str, Any]:
        return office(action=action, roster=roster,
                      board_log=board_log,
                      board_claims=board_claims,
                      github_commits=github_commits,
                      login_map=login_map, agent_id=agent_id,
                      now_s=now_s, stale_after_s=stale_after_s)
