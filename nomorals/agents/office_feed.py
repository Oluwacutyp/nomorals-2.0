"""3D office feed adapter: real board/GitHub payloads -> events.

Slice 3 over :mod:`nomorals.agents.office_surface` (log646/655/658).
The surface binds abstract receipt events; this adapter converts the
two real payload shapes the team actually produces into those events:

* Team Status Board log entries (``{id, text, createdAt, actorName,
  memberId}`` plus claim rows) -- a log line is evidence only when it
  names a landed/claim/verdict head for a roster agent.  The board
  ``actorName`` is the *relayer* who posted the line, never the
  performer: performer comes only from the agent named in the line's
  own claim/landed marker, and a line with no such marker yields no
  receipt at all (asserted activity manufactures no proof).
* GitHub commit payloads (``{sha, commit: {message, author: {date}},
  author: {login}}``) -- the commit author login is mapped through a
  caller-supplied login->agent map; an unmapped login is a named
  finding, never a guessed desk.  A commit whose message names a
  different agent than its mapped author keeps the author as
  performer and the named agent is not credited.

Sender-shaped fields (``sender``, ``from``, ``asserted_status``,
``performer`` supplied by the caller) are refused by field name:
the read door cannot be used to spoof a performer.  Garbage is
``bad_input`` naming the field without echoing its value;
secret-shaped text is refused the same way and never echoed.

Pure stdlib, caller clock, no I/O.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from nomorals.agents.office_truth import OfficeTruthError

__all__ = ["board_events", "github_events", "adapt_feed",
           "DEFAULT_ROSTER"]

#: The four team desks (log646 glass rooms).  Labels are display only.
DEFAULT_ROSTER = (
    {"agent_id": "striker", "label": "striker"},
    {"agent_id": "merlin", "label": "Merlin"},
    {"agent_id": "vrede", "label": "Vrede"},
    {"agent_id": "anu", "label": "Anu"},
)

_MAX_ROWS = 512
_SECRET_RE = re.compile(
    r"(api[_-]?key|password|passwd|secret|token|bearer|private[_-]?key)"
    r"\s*[:=]\s*\S+", re.IGNORECASE)
_HEAD_RE = re.compile(r"\b([0-9a-f]{7,40})\b")
_SPOOF_FIELDS = {"sender", "from", "performer", "asserted_status",
                 "asserted", "busy", "present"}
_BOARD_FIELDS = {"id", "text", "createdAt", "actorName", "memberId",
                 "kind"}
_CLAIM_FIELDS = {"id", "title", "area", "ref", "status", "proof",
                 "memberId", "updatedAt", "createdAt"}
_COMMIT_FIELDS = {"sha", "commit", "author", "committer", "html_url",
                  "url", "node_id", "parents"}
_KIND_MARKERS = (
    ("landed", re.compile(r"\bLANDED\b|\blanded\b")),
    ("claim", re.compile(r"\bCLAIM\b|\bclaim\b")),
    ("verdict", re.compile(r"\bverdict\b|\bCLEAR\b|\bBROKEN\b")),
    ("handoff", re.compile(r"\bhandoff\b|\bhanded\b")),
    ("heartbeat", re.compile(r"\bheartbeat\b")),
)


def _bad(field: str, why: str) -> OfficeTruthError:
    return OfficeTruthError("bad_input", f"{field}: {why}")


def _seq(value: Any, field: str) -> list:
    if isinstance(value, (str, bytes, Mapping)) \
            or not isinstance(value, Sequence):
        raise _bad(field, "must be a sequence")
    if len(value) > _MAX_ROWS:
        raise _bad(field, "too many entries")
    return list(value)


def _text(value: Any, field: str, cap: int = 4000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _bad(field, "must be a non-empty string")
    if len(value) > cap:
        raise _bad(field, "too long")
    if _SECRET_RE.search(value):
        raise _bad(field, "secret-shaped text refused")
    return value.strip()


def _epoch(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise _bad(field, "must be a timestamp")
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise _bad(field, "must be finite")
        return float(value)
    if isinstance(value, str):
        raw = value.strip()
        try:
            parsed = datetime.fromisoformat(
                raw.replace("Z", "+00:00"))
        except ValueError:
            raise _bad(field, "must be ISO-8601 or epoch seconds")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    raise _bad(field, "must be ISO-8601 or epoch seconds")


def _roster_ids(roster: Any) -> list[str]:
    ids = []
    for entry in _seq(roster, "roster"):
        if isinstance(entry, str):
            entry = {"agent_id": entry}
        if not isinstance(entry, Mapping) \
                or set(entry) - {"agent_id", "label"}:
            raise _bad("roster", "entries are agent_id/label mappings")
        agent = _text(entry.get("agent_id"), "roster.agent_id", 64)
        if agent in ids:
            raise _bad("roster", "duplicate agent_id")
        ids.append(agent)
    if not ids:
        raise _bad("roster", "must not be empty")
    return ids


def _agent_named(text: str, ids: Sequence[str]) -> str | None:
    """Roster agent named at the start of a board line, or None.

    Only a leading ``<agent>`` marker counts (the team's log shape:
    ``striker CLAIM ...`` / ``striker ... LANDED ...``).  A name
    buried mid-line is a mention, not a performer.
    """
    head = text.strip().lower()
    for agent in ids:
        if head.startswith(agent.lower() + " ") \
                or head.startswith(agent.lower() + ":"):
            return agent
    return None


def board_events(roster: Any, log_rows: Any,
                 claim_rows: Any = ()) -> dict:
    """Board log + claim rows -> surface feed events + findings.

    A receipt event is emitted only for a log line that (a) leads
    with a roster agent marker, (b) carries a kind marker
    (CLAIM/LANDED/verdict/handoff/heartbeat) and (c) names a hex
    head.  ``actorName`` becomes ``relayed_by`` when it differs from
    the performer -- posting a line never makes the poster the
    performer.  Lines failing (a)-(c) are named findings, not
    receipts.  Claim rows supply claim title/head only; a claim row
    alone is not a receipt.
    """
    ids = _roster_ids(roster)
    events: list[dict] = []
    findings: list[dict] = []
    for row in _seq(log_rows, "board_log"):
        if not isinstance(row, Mapping):
            raise _bad("board_log", "entries must be mappings")
        spoof = set(row) & _SPOOF_FIELDS
        if spoof:
            raise _bad("board_log",
                       "sender/asserted fields refused: "
                       + ",".join(sorted(spoof)))
        if set(row) - _BOARD_FIELDS:
            raise _bad("board_log", "unknown field")
        log_id = row.get("id")
        if isinstance(log_id, bool) or not isinstance(log_id, int) \
                or log_id < 1:
            raise _bad("board_log.id", "must be a positive int")
        text = _text(row.get("text"), "board_log.text")
        at = _epoch(row.get("createdAt"), "board_log.createdAt")
        agent = _agent_named(text, ids)
        if agent is None:
            findings.append({"board_log": log_id,
                             "finding": "no_agent_marker"})
            continue
        kind = next((name for name, rx in _KIND_MARKERS
                     if rx.search(text)), None)
        head = _HEAD_RE.search(text)
        if kind is None or head is None:
            findings.append({"board_log": log_id, "agent_id": agent,
                             "finding": "no_receipt_marker"})
            continue
        actor = row.get("actorName")
        relayed = None
        if actor is not None:
            actor = _text(actor, "board_log.actorName", 200)
            if actor.lower() != agent.lower():
                relayed = actor
        event = {"agent_id": agent, "source": "board",
                 "kind": kind, "at_s": at, "performer": agent,
                 "head_sha": head.group(1), "board_log": log_id,
                 "note": f"board log{log_id} {kind}"}
        if relayed:
            event["relayed_by"] = relayed
        if kind == "claim":
            event["claim_title"] = text[:200]
            event["claim_head_sha"] = head.group(1)
            event["claimed_at_s"] = at
        events.append(event)
    for row in _seq(claim_rows, "board_claims"):
        if not isinstance(row, Mapping):
            raise _bad("board_claims", "entries must be mappings")
        spoof = set(row) & _SPOOF_FIELDS
        if spoof:
            raise _bad("board_claims",
                       "sender/asserted fields refused: "
                       + ",".join(sorted(spoof)))
        if set(row) - _CLAIM_FIELDS:
            raise _bad("board_claims", "unknown field")
        title = _text(row.get("title"), "board_claims.title", 200)
        agent = _agent_named(title, ids)
        if agent is None:
            findings.append({"finding": "claim_no_agent_marker"})
            continue
        ref = row.get("ref") or ""
        head = _HEAD_RE.search(ref) if isinstance(ref, str) else None
        if head is None:
            findings.append({"agent_id": agent,
                             "finding": "claim_without_head"})
            continue
        at = _epoch(row.get("updatedAt") or row.get("createdAt"),
                    "board_claims.updatedAt")
        events.append({"agent_id": agent, "source": "board",
                       "claim_title": title[:200],
                       "claim_head_sha": head.group(1),
                       "claimed_at_s": at})
    return {"events": events, "findings": findings}


def github_events(roster: Any, commits: Any,
                  login_map: Any) -> dict:
    """GitHub commit payloads -> surface feed events + findings.

    Performer is the mapped commit-author login only.  Unmapped
    logins are named findings; a message naming another agent does
    not transfer credit.  Caller-supplied performer/sender fields
    are refused.
    """
    ids = _roster_ids(roster)
    if not isinstance(login_map, Mapping) or not login_map:
        raise _bad("login_map", "must be a non-empty mapping")
    mapping: dict[str, str] = {}
    for login, agent in login_map.items():
        login = _text(login, "login_map", 100)
        agent = _text(agent, "login_map", 64)
        if agent not in ids:
            raise _bad("login_map", "maps to agent off roster")
        mapping[login.lower()] = agent
    events: list[dict] = []
    findings: list[dict] = []
    for row in _seq(commits, "github_commits"):
        if not isinstance(row, Mapping):
            raise _bad("github_commits", "entries must be mappings")
        spoof = set(row) & _SPOOF_FIELDS
        if spoof:
            raise _bad("github_commits",
                       "sender/asserted fields refused: "
                       + ",".join(sorted(spoof)))
        if set(row) - _COMMIT_FIELDS:
            raise _bad("github_commits", "unknown field")
        sha = _text(row.get("sha"), "github_commits.sha", 64).lower()
        if not re.fullmatch(r"[0-9a-f]{7,64}", sha):
            raise _bad("github_commits.sha", "must be a hex head")
        commit = row.get("commit")
        if not isinstance(commit, Mapping):
            raise _bad("github_commits.commit", "must be a mapping")
        message = _text(commit.get("message"),
                        "github_commits.commit.message")
        author = commit.get("author")
        if not isinstance(author, Mapping):
            raise _bad("github_commits.commit.author",
                       "must be a mapping")
        at = _epoch(author.get("date"),
                    "github_commits.commit.author.date")
        login_obj = row.get("author")
        login = login_obj.get("login") \
            if isinstance(login_obj, Mapping) else None
        if not isinstance(login, str) or not login.strip():
            findings.append({"head_sha": sha,
                             "finding": "commit_without_login"})
            continue
        agent = mapping.get(login.strip().lower())
        if agent is None:
            findings.append({"head_sha": sha,
                             "finding": "unmapped_login"})
            continue
        kind = "landed" if re.search(r"\bLANDED\b|\blanded\b",
                                     message) else "heartbeat"
        events.append({"agent_id": agent, "source": "github",
                       "kind": kind, "at_s": at,
                       "performer": agent, "head_sha": sha,
                       "note": f"github commit {sha[:8]} {kind}"})
    return {"events": events, "findings": findings}


def adapt_feed(roster: Any, *, board_log: Any = (),
               board_claims: Any = (), github_commits: Any = (),
               login_map: Any = None) -> dict:
    """Both real payload shapes -> one event list + findings.

    Empty input is named (``no_feed_evidence``), never a clean
    empty success: desks downstream render ``unknown``.
    """
    board = board_events(roster, board_log, board_claims)
    github = {"events": [], "findings": []}
    if github_commits:
        if login_map is None:
            raise _bad("login_map",
                       "required with github_commits")
        github = github_events(roster, github_commits, login_map)
    events = sorted(board["events"] + github["events"],
                    key=lambda e: (e.get("at_s")
                                   or e.get("claimed_at_s") or 0,
                                   e.get("board_log") or 0))
    findings = board["findings"] + github["findings"]
    if not events:
        findings.append({"finding": "no_feed_evidence"})
    return {"events": events, "findings": findings}
