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

OFFICE_ACTIONS = ("status", "floor", "walk", "inspect", "html",
                  "live")
_ACQUIRE = object()  # sentinel: build connector from context
_MAX_JSON_CHARS = 1_000_000
_STR_FIELDS = ("action", "roster", "board_log", "board_claims",
               "github_commits", "login_map", "agent_id", "repo",
               "fetch_mode")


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
           stale_after_s: float = 900, repo: str = "",
           fetch_mode: str = "connected", limit: int = 30,
           connector: Any = _ACQUIRE,
           context: Any = None) -> dict[str, Any]:
    """Office door.  All payload params are JSON strings (flat
    schema); ``now_s`` 0 means the caller's wall clock."""
    for name, value in (("action", action), ("roster", roster),
                        ("board_log", board_log),
                        ("board_claims", board_claims),
                        ("github_commits", github_commits),
                        ("login_map", login_map),
                        ("agent_id", agent_id), ("repo", repo),
                        ("fetch_mode", fetch_mode)):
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
                           "agents.office_feed",
                           "agents.office_source"],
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
    if action == "live":
        return _office_live(
            roster_v, login_v, repo=repo, fetch_mode=fetch_mode,
            limit=limit, now_s=now_s,
            stale_after_s=stale_after_s, connector=connector,
            context=context)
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


def _office_live(roster_v, login_v, *, repo, fetch_mode, limit,
                 now_s, stale_after_s, connector, context):
    """Server-side source binding: fetch commits + board snapshot.

    Board snapshot path is server configuration only
    (NM_OFFICE_BOARD_SNAPSHOT), never a request field.  Shared
    GitHub login credits no desk without an explicit login map;
    commits verify board receipt heads.  Fetch/snapshot failures
    are named findings and the floor still renders unknown/still
    desks -- never fake presence, never a clean empty success.
    """
    from nomorals.agents.office_feed import DEFAULT_ROSTER
    from nomorals.agents.office_source import (
        bind_live_sources, fetch_github_source,
        load_board_snapshot)
    from nomorals.agents.office_surface import live_office
    from nomorals.agents.office_truth import OfficeTruthError
    roster_rows = roster_v if roster_v is not None else \
        [dict(r) for r in DEFAULT_ROSTER]
    keyless = fetch_mode == "keyless_public"
    if connector is None and not keyless:
        conn = None
    elif connector is None or connector is _ACQUIRE:
        try:
            if keyless:
                from ..connectors.github import GitHubConnector
                conn = GitHubConnector(None)  # vault-free
            else:
                from .services import _get_connector_instance
                conn = _get_connector_instance("github", context)
                status = conn.status()
                if not bool(getattr(status, "connected", False)):
                    res = conn.connect()
                    if not bool(getattr(res, "ok", False)):
                        conn = None
        except Exception:  # noqa: BLE001 - named downstream
            conn = None
    else:
        conn = connector
    try:
        fetched = fetch_github_source(
            conn, repo or "Oluwacutyp/nomorals-2.0",
            mode=fetch_mode, limit=limit)
        snapshot = load_board_snapshot(
            now_s=float(now_s) if now_s else time.time(),
            stale_after_s=float(stale_after_s))
        bound = bind_live_sources(
            roster_rows, board_log=snapshot["board_log"],
            board_claims=snapshot["board_claims"],
            github_commits=fetched["commits"],
            login_map=login_v)
        packet = live_office(
            roster_rows, bound["events"],
            now_s=float(now_s) if now_s else time.time(),
            stale_after_s=float(stale_after_s))
    except OfficeTruthError as exc:
        return {"ok": False, "error_kind": exc.code,
                "error": exc.message}
    findings = list(snapshot["findings"]) + bound["findings"]
    if not fetched["ok"]:
        findings.append({"finding": fetched["error_kind"]})
    return {"ok": True, "action": "live",
            "floor": packet["floor"], "scene": packet["scene"],
            "adapter_findings": findings,
            "feed_findings": packet["feed_findings"],
            "verified_heads": bound["verified_heads"],
            "provenance": {
                "github": fetched["provenance"],
                "board": snapshot["provenance"],
                "commits_seen": bound["commits_seen"]}}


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
    allowed = set(_STR_FIELDS) | {"now_s", "stale_after_s", "limit"}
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
    if params.get("limit") not in (None, ""):
        try:
            kwargs["limit"] = int(params["limit"])
        except (TypeError, ValueError):
            return _bad("limit", "limit must be an integer")
    if not kwargs["action"]:
        kwargs["action"] = "status"
    if not kwargs["fetch_mode"]:
        kwargs["fetch_mode"] = "connected"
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
        capability=Capability.NET_OUT,
        action_capabilities={
            name: (Capability.NET_OUT if name == "live"
                   else Capability.VERIFY_RUN)
            for name in OFFICE_ACTIONS},
        needs_brain=False,
        annotations={"idempotent": True, "read_only": True,
                     "open_world": True},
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
            "repo": "str — owner/name for live fetch",
            "fetch_mode": "str — connected|keyless_public",
            "limit": "number — live commit limit 1..100",
        },
        examples=["show the office", "walk to striker desk",
                  "inspect merlin desk",
                  "who is actually working"],
    )
    def office_tool(action: str = "status", roster: str = "",
                    board_log: str = "", board_claims: str = "",
                    github_commits: str = "", login_map: str = "",
                    agent_id: str = "", now_s: float = 0,
                    stale_after_s: float = 900, repo: str = "",
                    fetch_mode: str = "connected",
                    limit: int = 30) -> dict[str, Any]:
        return office(action=action, roster=roster,
                      board_log=board_log,
                      board_claims=board_claims,
                      github_commits=github_commits,
                      login_map=login_map, agent_id=agent_id,
                      now_s=now_s, stale_after_s=stale_after_s,
                      repo=repo, fetch_mode=fetch_mode,
                      limit=limit,
                      context=getattr(registry, "context", None))
