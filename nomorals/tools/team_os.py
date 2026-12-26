"""Team OS — agent society operating system for continuous team work.

Devon organ for a team of agents (and their humans) building one system
together. The design rule is structural: idle waiting must be
impossible, not discouraged. Every lane that blocks or lands emits
claimable successor lanes in the same mutation, every member with no
active lane is named on the status board with a concrete assignment,
and a board with no successors left generates department-expansion
lanes rather than reporting "nothing to do".

State (one atomic JSON store, caller path or ``NOMORALS_TEAM_OS_PATH``,
default ``~/.nomorals/team_os.json``):

- members: name + departments they own. Re-registering an existing
  member is refused; updating departments needs a recorded override.
- lanes: claims with file ownership, heartbeat + expiry, role rotation
  (Author / Reviewer / Breaker), blocker records, successor links.
  File paths are normalized before conflict checks (``./`` and leading
  ``/`` stripped, ``//`` and interior ``..`` collapsed, paths escaping
  the repo root refused; comparison is case-sensitive, matching the
  filesystem this coordinates).
- decisions: debate proposals with positions and hash-chained decision
  receipts (support / oppose / amend, quorum = strict majority
  ``n // 2 + 1`` heard and support > oppose, dissent preserved; a
  recorded boolean override is the only way past either gate).
- merge train: ordered PR entries with dependencies; readiness is
  computed, never asserted.
- receipts: every mutation appends a hash-chained receipt naming the
  true acting member, so the board's history is tamper-evident.

Reads vs writes, truthfully declared: ``snapshot`` / ``train`` /
``verify`` / ``members`` / ``lanes`` / ``decisions`` never mutate and
never save. ``status`` / ``board`` / ``export_board`` sweep expired claims,
emit handover and expansion lanes and append receipts, so they
are writes (``Capability.DB_WRITE``) and POST-only at the HTTP
surface. ``import_board`` / ``migrate_claims`` are writes too;
their ``dry_run`` plans mutate nothing and are never saved.

Actor rule: every lane mutation (heartbeat / block / unblock / land /
release / handover) requires a registered acting ``member``; only the
lane owner may act unless ``override=true`` (strict JSON boolean,
never a truthy string) is passed, and the override is recorded in the
receipt under the true actor. Train and debate mutations likewise
require a registered member. Board import and claim migration
(non-dry-run) require a named ``member`` known to the existing
board or to the incoming snapshot/claims, receipted as actor;
anonymous import/migration is refused.

Bounds (the organ cannot brick itself): caps count *live* work —
512 non-terminal lanes, 256 open decisions, 128 queued train entries.
Terminal history is archived with oldest-first pruning (512 lanes /
256 decided decisions / 128 landed train entries retained), receipts
rotate at 2048 behind a hash anchor that ``verify`` chains from, and
successor emission during a block / land / release / expiry transition
is never refused by the live cap (deduplicated per parent + kind, so
block/unblock cycles cannot grow the store either). Landing therefore
always remains possible at cap.

Concurrency: mutations hold an advisory ``flock`` on
``<store>.lock`` across load-modify-save, so cooperating processes
(CLI + endpoint service) serialize instead of losing updates; the
store is written via an ``O_EXCL`` 0600 temp file and ``os.replace``.
A writer that ignores the lock can still race — that is the stated
bound. Member identity is the caller's word behind the service's
token/loopback gate; actor checks give provenance and ownership
discipline, not cryptographic authentication.

Honesty bounds: this organ coordinates claims and emits successor
work; it does not execute lanes, merge PRs, or message teammates.
Successor lanes are real claimable records with owners suggested by
load, not proof the work happened. Expiry is computed from heartbeat
timestamps supplied by the store clock; a lane whose owner stops
heartbeating expires on sweep and its work is re-emitted as a
handover successor instead of silently dying.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import posixpath
import re
import tempfile
import threading
import time
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # non-POSIX: in-process lock only (stated bound)
    fcntl = None  # type: ignore[assignment]

SCHEMA = "team-os/1"
BOARD_SCHEMA = "team-os-board/1"
MAX_IMPORT_CLAIMS = 256
MAX_MEMBERS = 32
#: Live-work caps. Terminal history is archived/pruned separately, so
#: reaching a cap never makes landing or expiring impossible.
MAX_LANES = 512            # non-terminal (unclaimed/active/blocked)
MAX_ARCHIVED_LANES = 512   # terminal lanes retained
MAX_DECISIONS = 256        # open decisions
MAX_ARCHIVED_DECISIONS = 256
MAX_TRAIN = 128            # queued train entries
MAX_ARCHIVED_TRAIN = 128   # landed train entries retained
MAX_RECEIPTS = 2048        # rotated behind a hash anchor
MAX_FILES_PER_LANE = 64
MAX_DEPENDS = 32
MAX_HISTORY_PER_LANE = 64
MAX_TEXT = 2000
MAX_STORE_BYTES = 16 * 1024 * 1024
DEFAULT_TTL_SECONDS = 3600
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 7 * 24 * 3600

ROLES = ("author", "reviewer", "breaker")
BLOCKER_KINDS = ("ci", "review", "decision", "dependency", "access",
                 "unknown")
LANE_STATES = ("unclaimed", "active", "blocked", "landed", "released",
               "expired")
TERMINAL_LANE_STATES = ("landed", "released", "expired")
STANCES = ("support", "oppose", "amend")

#: Successor templates per blocker kind. A blocked lane always emits
#: at least two parallel lanes: one attacking the blocker itself and
#: one disjoint lane that keeps the owner (or a teammate) building.
#: ``{title}``/``{department}`` are filled from the blocked lane.
BLOCKER_SUCCESSORS: dict[str, tuple[tuple[str, str], ...]] = {
    "ci": (
        ("queue-audit",
         "Audit the CI queue blocking '{title}': exact queued runs, "
         "stale superseded runs, projected drain; prepare the "
         "cancellation list for approval"),
        ("parallel-disjoint",
         "Open a disjoint {department} lane that shares no files "
         "with '{title}' while its CI run waits"),
        ("packet-prep",
         "Prepare the exact-head review packet for '{title}' so "
         "review starts the moment CI lands"),
    ),
    "review": (
        ("packet-prep",
         "Assemble the byte-exact packet for '{title}' (head, diff, "
         "tests by name, measurement run) for the reviewer"),
        ("breaker-precheck",
         "Breaker-precheck '{title}' yourself: adversarial probes "
         "with regression tests before the reviewer sees it"),
        ("parallel-disjoint",
         "Open a disjoint {department} lane while '{title}' waits "
         "on review"),
    ),
    "decision": (
        ("options-prep",
         "Prepare checked options for the decision blocking "
         "'{title}': evidence, trade-offs, recommended default"),
        ("reversible-slice",
         "Build the reversible slice of '{title}' that every "
         "option needs, so the decision never gates all progress"),
    ),
    "dependency": (
        ("contract-first",
         "Pin the contract '{title}' depends on with tests against "
         "the interface, so integration is mechanical when it lands"),
        ("adjacent-lane",
         "Advance the adjacent {department} surface that does not "
         "depend on the blocker of '{title}'"),
    ),
    "access": (
        ("access-proof",
         "Prove exactly which access '{title}' lacks (exact error, "
         "exact scope) and prepare the one-step request"),
        ("offline-slice",
         "Build the offline/local slice of '{title}' that needs no "
         "external access"),
    ),
    "unknown": (
        ("diagnose",
         "Diagnose the unnamed blocker on '{title}' to a named "
         "kind with evidence"),
        ("parallel-disjoint",
         "Open a disjoint {department} lane while '{title}' is "
         "diagnosed"),
    ),
}

LANDED_SUCCESSORS: tuple[tuple[str, str], ...] = (
    ("post-merge-measure",
     "Post-merge measurement for '{title}': exact merged head, "
     "census recount, failing set versus base"),
    ("successor-department",
     "Originate the next {department} department slice beyond "
     "'{title}' — existing code is the floor, not the boundary"),
    ("train-advance",
     "Rebase the next merge-train entry behind '{title}' onto the "
     "new main and recount shared files"),
)

_LOCK = threading.RLock()


class TeamOSError(ValueError):
    """Named refusal; ``kind`` maps to HTTP status at the endpoint."""

    def __init__(self, message: str, kind: str = "bad_input") -> None:
        super().__init__(message)
        self.kind = kind


def _now(now: float | None) -> float:
    if now is None:
        return time.time()
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        raise TeamOSError("now must be a number")
    return float(now)


def _text(value: Any, field: str, *, required: bool = True,
          limit: int = MAX_TEXT) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TeamOSError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise TeamOSError(f"{field} is required")
    if len(value) > limit:
        raise TeamOSError(f"{field} exceeds {limit} chars; refused, "
                          "not truncated")
    return value


def _override(params: dict[str, Any]) -> bool:
    """Strict boolean: the string "false" is refused, never truthy."""
    value = params.get("override")
    if value is None:
        return False
    if not isinstance(value, bool):
        raise TeamOSError("override must be a boolean (true/false), "
                          f"not {type(value).__name__}")
    return value


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:64] or "lane"


def _hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True,
                     separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _normalize_path(value: Any) -> str:
    """Canonical repo-relative spelling for file claims.

    ``./x``, ``/x``, ``a//b`` and ``a/c/../b`` all name the same file
    as ``x`` / ``a/b`` and must conflict with it. Paths escaping the
    repo root are refused. Case is preserved (case-sensitive policy,
    matching the filesystem being coordinated)."""
    raw = _text(value, "file", limit=300).replace("\\", "/")
    normalized = posixpath.normpath(raw).lstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized in ("", "."):
        raise TeamOSError(f"file path {raw!r} names no file")
    if normalized == ".." or normalized.startswith("../"):
        raise TeamOSError(f"file path {raw!r} escapes the repo root")
    return normalized


def _normalize_files(values: list[Any]) -> list[str]:
    seen: list[str] = []
    for value in values:
        path = _normalize_path(value)
        if path not in seen:
            seen.append(path)
    return seen


def _store_path(path: str | None) -> str:
    if path is not None and not isinstance(path, str):
        raise TeamOSError("path must be text")
    return (path or os.environ.get("NOMORALS_TEAM_OS_PATH")
            or os.path.expanduser("~/.nomorals/team_os.json"))


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "members": {}, "lanes": {},
            "decisions": {}, "train": [], "receipts": [],
            "receipt_anchor": None,
            "counters": {"lane": 0, "decision": 0, "receipt": 0}}


def _corrupt(field: str) -> TeamOSError:
    return TeamOSError(
        f"team store malformed at {field}, refusing to overwrite",
        "store_corrupt")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool)


def _validate_state(state: Any) -> dict[str, Any]:
    """Deep shape validation: a schema-valid but malformed store is a
    named ``store_corrupt`` refusal, never an uncaught KeyError."""
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        raise TeamOSError("team store schema unknown, refusing to "
                          "overwrite", "store_corrupt")
    for key, kind in (("members", dict), ("lanes", dict),
                      ("decisions", dict), ("train", list),
                      ("receipts", list), ("counters", dict)):
        if not isinstance(state.get(key), kind):
            raise _corrupt(key)
    counters = state["counters"]
    for key in ("lane", "decision"):
        if not _is_int(counters.get(key)) or counters[key] < 0:
            raise _corrupt(f"counters.{key}")
    if "receipt" in counters and (
            not _is_int(counters["receipt"])
            or counters["receipt"] < 0):
        raise _corrupt("counters.receipt")
    anchor = state.get("receipt_anchor")
    if anchor is not None:
        if not isinstance(anchor, dict) \
                or not _is_int(anchor.get("seq")) \
                or not isinstance(anchor.get("hash"), str) \
                or len(anchor["hash"]) != 64 \
                or not _is_int(anchor.get("dropped", 0)):
            raise _corrupt("receipt_anchor")
    for name, member in state["members"].items():
        if not isinstance(name, str) or not isinstance(member, dict) \
                or member.get("name") != name \
                or not isinstance(member.get("departments"), list) \
                or len(member["departments"]) > 16 \
                or not all(isinstance(d, str)
                           for d in member["departments"]) \
                or not _is_num(member.get("joined_at")):
            raise _corrupt(f"members.{name}")
    for lane_id, lane in state["lanes"].items():
        if not isinstance(lane_id, str) \
                or not isinstance(lane, dict) \
                or lane.get("id") != lane_id \
                or not isinstance(lane.get("title"), str) \
                or not isinstance(lane.get("department"), str) \
                or not isinstance(lane.get("files"), list) \
                or not all(isinstance(f, str) for f in lane["files"]) \
                or lane.get("state") not in LANE_STATES \
                or not (lane.get("owner") is None
                        or isinstance(lane.get("owner"), str)) \
                or not (lane.get("suggested_owner") is None
                        or isinstance(lane.get("suggested_owner"),
                                      str)) \
                or not (lane.get("parent") is None
                        or isinstance(lane.get("parent"), str)) \
                or not isinstance(lane.get("kind"), str) \
                or not isinstance(lane.get("roles"), dict) \
                or not (lane.get("blocker") is None
                        or isinstance(lane.get("blocker"), dict)) \
                or not isinstance(lane.get("successors"), list) \
                or not all(isinstance(s, str)
                           for s in lane["successors"]) \
                or not _is_num(lane.get("created_at")) \
                or not (lane.get("heartbeat_at") is None
                        or _is_num(lane.get("heartbeat_at"))) \
                or not (lane.get("expires_at") is None
                        or _is_num(lane.get("expires_at"))) \
                or not _is_int(lane.get("ttl_seconds")) \
                or not isinstance(lane.get("history"), list):
            raise _corrupt(f"lanes.{lane_id}")
        try:
            lane["files"] = _normalize_files(lane["files"])
        except TeamOSError:
            raise _corrupt(f"lanes.{lane_id}.files") from None
    for decision_id, decision in state["decisions"].items():
        if not isinstance(decision_id, str) \
                or not isinstance(decision, dict) \
                or decision.get("id") != decision_id \
                or not isinstance(decision.get("title"), str) \
                or not isinstance(decision.get("proposal"), str) \
                or not isinstance(decision.get("proposer"), str) \
                or decision.get("state") not in ("open", "decided") \
                or not isinstance(decision.get("positions"), list) \
                or not (decision.get("outcome") is None
                        or isinstance(decision.get("outcome"), dict)) \
                or not _is_num(decision.get("created_at")):
            raise _corrupt(f"decisions.{decision_id}")
        for position in decision["positions"]:
            if not isinstance(position, dict) \
                    or not isinstance(position.get("member"), str) \
                    or position.get("stance") not in STANCES \
                    or not isinstance(position.get("argument"), str) \
                    or not _is_num(position.get("at")):
                raise _corrupt(f"decisions.{decision_id}.positions")
    for entry in state["train"]:
        if not isinstance(entry, dict) \
                or not isinstance(entry.get("ref"), str) \
                or not isinstance(entry.get("title"), str) \
                or not (entry.get("lane") is None
                        or isinstance(entry.get("lane"), str)) \
                or not isinstance(entry.get("depends_on"), list) \
                or len(entry["depends_on"]) > MAX_DEPENDS \
                or not all(isinstance(d, str)
                           for d in entry["depends_on"]) \
                or entry.get("state") not in ("queued", "landed") \
                or not _is_num(entry.get("added_at")):
            raise _corrupt("train")
    for receipt in state["receipts"]:
        if not isinstance(receipt, dict) \
                or not _is_int(receipt.get("seq")) \
                or not isinstance(receipt.get("kind"), str) \
                or not isinstance(receipt.get("actor"), str) \
                or not _is_num(receipt.get("at")) \
                or not isinstance(receipt.get("detail"), dict) \
                or not isinstance(receipt.get("prev"), str) \
                or len(receipt["prev"]) != 64 \
                or not isinstance(receipt.get("hash"), str) \
                or len(receipt["hash"]) != 64:
            raise _corrupt("receipts")
    # Migration for pre-rotation stores: seed the receipt counter and
    # anchor fields without changing schema or discarding history.
    counters.setdefault(
        "receipt",
        max((r["seq"] for r in state["receipts"]), default=0))
    state.setdefault("receipt_anchor", None)
    return state


def _load(path: str) -> dict[str, Any]:
    if not os.path.exists(path):
        return _empty()
    try:
        if os.path.getsize(path) > MAX_STORE_BYTES:
            raise TeamOSError("team store exceeds size bound, "
                              "refusing to overwrite", "store_corrupt")
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    except TeamOSError:
        raise
    except (OSError, json.JSONDecodeError) as exc:
        raise TeamOSError(f"team store unreadable, refusing to "
                          f"overwrite: {exc}", "store_corrupt") from exc
    return _validate_state(state)


def _save(path: str, state: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".team_os-",
                               suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _store_lock(path: str) -> Iterator[None]:
    """Advisory cross-process lock across load-modify-save.

    Pure reads skip this (``os.replace`` makes each store version
    atomic to readers, and a read must not create files)."""
    if fcntl is None:
        yield
        return
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True, mode=0o700)
    fd = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _receipt(state: dict[str, Any], kind: str, actor: str,
             detail: dict[str, Any], now: float) -> dict[str, Any]:
    prev = state["receipts"][-1]["hash"] if state["receipts"] else (
        state["receipt_anchor"]["hash"]
        if state.get("receipt_anchor") else "0" * 64)
    state["counters"]["receipt"] += 1
    body = {"seq": state["counters"]["receipt"], "kind": kind,
            "actor": actor, "at": now, "detail": detail, "prev": prev}
    body["hash"] = _hash(body)
    state["receipts"].append(body)
    if len(state["receipts"]) > MAX_RECEIPTS:
        dropped = state["receipts"][:len(state["receipts"])
                                     - MAX_RECEIPTS]
        del state["receipts"][:len(dropped)]
        previous = state.get("receipt_anchor") or {}
        state["receipt_anchor"] = {
            "seq": dropped[-1]["seq"], "hash": dropped[-1]["hash"],
            "dropped": int(previous.get("dropped", 0)) + len(dropped)}
    return body


def _archive(state: dict[str, Any]) -> None:
    """Prune oldest terminal history to its retained bound. Live work
    is never pruned; this is what keeps lifetime caps from bricking."""
    terminal = [lane_id for lane_id, lane in state["lanes"].items()
                if lane["state"] in TERMINAL_LANE_STATES]
    for lane_id in terminal[:max(0, len(terminal)
                                  - MAX_ARCHIVED_LANES)]:
        del state["lanes"][lane_id]
    decided = [decision_id for decision_id, decision
               in state["decisions"].items()
               if decision["state"] == "decided"]
    for decision_id in decided[:max(0, len(decided)
                                     - MAX_ARCHIVED_DECISIONS)]:
        del state["decisions"][decision_id]
    landed = [entry for entry in state["train"]
              if entry["state"] == "landed"]
    excess = len(landed) - MAX_ARCHIVED_TRAIN
    if excess > 0:
        drop = {id(entry) for entry in landed[:excess]}
        state["train"] = [entry for entry in state["train"]
                          if id(entry) not in drop]


def _member(state: dict[str, Any], name: str) -> dict[str, Any]:
    member = state["members"].get(name)
    if member is None:
        raise TeamOSError(f"unknown member {name!r}; register first",
                          "not_found")
    return member


def _lane(state: dict[str, Any], lane_id: str) -> dict[str, Any]:
    lane = state["lanes"].get(lane_id)
    if lane is None:
        raise TeamOSError(f"unknown lane {lane_id!r}", "not_found")
    return lane


def _actor(state: dict[str, Any], params: dict[str, Any],
           lane: dict[str, Any] | None = None) -> tuple[str, bool]:
    """Registered acting member; lane mutations are owner-only unless
    a recorded strict-boolean override names the true actor."""
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    override = _override(params)
    if lane is not None and lane.get("owner") \
            and member != lane["owner"] and not override:
        raise TeamOSError(
            f"lane {lane['id']} is owned by {lane['owner']}, not "
            f"{member}; the owner acts, or pass override=true so the "
            "receipt records who really acted", "forbidden")
    return member, override


def _history(lane: dict[str, Any], event: dict[str, Any]) -> None:
    lane["history"].append(event)
    del lane["history"][:-MAX_HISTORY_PER_LANE]


def _active_lanes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [lane for lane in state["lanes"].values()
            if lane["state"] in ("active", "blocked")]


def _live_lanes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [lane for lane in state["lanes"].values()
            if lane["state"] not in TERMINAL_LANE_STATES]


def _load_by_member(state: dict[str, Any]) -> dict[str, int]:
    load = {name: 0 for name in state["members"]}
    for lane in _active_lanes(state):
        if lane.get("owner") in load:
            load[lane["owner"]] += 1
    return load


def _suggest_owner(state: dict[str, Any], department: str,
                   exclude: str | None) -> str | None:
    """Least-loaded member, preferring department owners; never the
    blocked lane's owner when a teammate exists (continuity comes
    from the team, so successors spread before they stack)."""
    if not state["members"]:
        return None
    load = _load_by_member(state)
    names = sorted(state["members"],
                   key=lambda n: (load[n], n))
    pool = [n for n in names if n != exclude] or names
    dept = [n for n in pool
            if department in state["members"][n]["departments"]]
    return (dept or pool)[0]


def _new_lane(state: dict[str, Any], *, title: str, department: str,
              files: list[str], parent: str | None, kind: str,
              suggested_owner: str | None, now: float,
              enforce_cap: bool = True) -> dict[str, Any]:
    _archive(state)
    if enforce_cap and len(_live_lanes(state)) >= MAX_LANES:
        raise TeamOSError(
            f"live lane cap {MAX_LANES} reached; claim an unclaimed "
            "successor or land/release an active lane first", "cap")
    state["counters"]["lane"] += 1
    lane_id = f"lane-{state['counters']['lane']}-{_slug(title)}"
    lane = {"id": lane_id, "title": title, "department": department,
            "files": files, "state": "unclaimed", "owner": None,
            "suggested_owner": suggested_owner, "parent": parent,
            "kind": kind, "roles": {}, "blocker": None,
            "successors": [], "source_id": None,
            "created_at": now,
            "heartbeat_at": None, "expires_at": None,
            "ttl_seconds": DEFAULT_TTL_SECONDS, "history": []}
    state["lanes"][lane_id] = lane
    return lane


def _emit_successors(state: dict[str, Any], lane: dict[str, Any],
                     templates: tuple[tuple[str, str], ...],
                     now: float) -> list[dict[str, Any]]:
    """Successor emission is never cap-refused (a transition must
    always complete) and is deduplicated per parent + kind among
    live successors, so block/unblock cycles cannot grow the store."""
    existing = {child["kind"] for child in state["lanes"].values()
                if child.get("parent") == lane["id"]
                and child["state"] not in TERMINAL_LANE_STATES}
    emitted = []
    for kind, template in templates:
        if kind in existing:
            continue
        title = template.format(title=lane["title"],
                                department=lane["department"])
        child = _new_lane(
            state, title=title, department=lane["department"],
            files=[], parent=lane["id"], kind=kind,
            suggested_owner=_suggest_owner(
                state, lane["department"], lane.get("owner")),
            now=now, enforce_cap=False)
        lane["successors"].append(child["id"])
        emitted.append(child)
    del lane["successors"][:-128]
    return emitted


def _assign_roles(state: dict[str, Any],
                  lane: dict[str, Any]) -> dict[str, str | None]:
    """Author is the owner; Reviewer and Breaker rotate through the
    other members deterministically by lane sequence, so review load
    and adversarial duty circulate instead of settling on one Muse."""
    author = lane.get("owner")
    others = sorted(n for n in state["members"] if n != author)
    roles: dict[str, str | None] = {"author": author,
                                    "reviewer": None, "breaker": None}
    if others:
        seq = int(lane["id"].split("-")[1])
        roles["reviewer"] = others[seq % len(others)]
        roles["breaker"] = others[(seq + 1) % len(others)] \
            if len(others) > 1 else others[0]
    lane["roles"] = roles
    return roles


def _files_overlap(a: list[str], b: list[str]) -> list[str]:
    hits = []
    for left in _normalize_files(a):
        for right in _normalize_files(b):
            if left == right or left.startswith(right + "/") \
                    or right.startswith(left + "/"):
                hits.append(f"{left} ~ {right}")
    return hits


def _public_lane(lane: dict[str, Any]) -> dict[str, Any]:
    return dict(lane)


def _string_list(value: Any, field: str, limit: int,
                 *, item_limit: int = 200) -> list[str]:
    if value is None:
        value = []
    if isinstance(value, str):
        value = [item.strip() for item in value.split(",")
                 if item.strip()]
    if not isinstance(value, list) or len(value) > limit:
        raise TeamOSError(f"{field} must be a list of at most "
                          f"{limit} entries")
    return [_text(item, field, limit=item_limit) for item in value]


# ---------------------------------------------------------------- actions

def _register(state, params, now):
    name = _text(params.get("member"), "member", limit=80)
    departments = _string_list(params.get("departments"),
                               "departments", 16, item_limit=80)
    override = _override(params)
    existing = state["members"].get(name)
    if existing is not None:
        if not override:
            raise TeamOSError(
                f"member {name!r} is already registered with "
                f"departments {existing['departments']}; refusing to "
                "silently overwrite — pass override=true to record "
                "a department update", "conflict")
        previous = existing["departments"]
        existing["departments"] = departments
        _receipt(state, "register_update", name,
                 {"departments": departments, "previous": previous,
                  "override": True}, now)
        return {"member": existing, "updated": True}
    if len(state["members"]) >= MAX_MEMBERS:
        raise TeamOSError(f"member cap {MAX_MEMBERS} reached", "cap")
    state["members"][name] = {"name": name, "departments": departments,
                              "joined_at": now}
    _receipt(state, "register", name, {"departments": departments}, now)
    return {"member": state["members"][name]}


def _claim(state, params, now):
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    _override(params)
    lane_id = _text(params.get("lane"), "lane", required=False)
    ttl = params.get("ttl_seconds", DEFAULT_TTL_SECONDS)
    if not _is_int(ttl) \
            or not MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS:
        raise TeamOSError(f"ttl_seconds must be an integer in "
                          f"[{MIN_TTL_SECONDS}, {MAX_TTL_SECONDS}]")
    created = None
    if lane_id:
        lane = _lane(state, lane_id)
        if lane["state"] not in ("unclaimed", "expired", "released"):
            raise TeamOSError(
                f"lane {lane_id} is {lane['state']} under "
                f"{lane.get('owner')}; claim a successor or ask for "
                "handover", "conflict")
    else:
        title = _text(params.get("title"), "title")
        department = _text(params.get("department") or "general",
                           "department", limit=80)
        files = _normalize_files(_string_list(
            params.get("files"), "files", MAX_FILES_PER_LANE,
            item_limit=300))
        lane = _new_lane(state, title=title, department=department,
                         files=files, parent=None, kind="claimed",
                         suggested_owner=member, now=now)
        created = lane["id"]
    conflicts = []
    for other in _active_lanes(state):
        if other["id"] == lane["id"]:
            continue
        hits = _files_overlap(lane["files"], other["files"])
        if hits:
            conflicts.append({"lane": other["id"],
                              "owner": other.get("owner"),
                              "overlap": hits})
    if conflicts:
        if created:
            del state["lanes"][created]
        raise TeamOSError(
            "file claim conflicts with active lanes: "
            + json.dumps(conflicts), "conflict")
    lane.update({"state": "active", "owner": member,
                 "heartbeat_at": now, "expires_at": now + ttl,
                 "ttl_seconds": ttl, "blocker": None})
    _history(lane, {"event": "claimed", "by": member, "at": now})
    roles = _assign_roles(state, lane)
    _receipt(state, "claim", member,
             {"lane": lane["id"], "roles": roles}, now)
    return {"lane": _public_lane(lane), "roles": roles}


def _heartbeat(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}; "
                          "only active/blocked lanes heartbeat",
                          "conflict")
    lane["heartbeat_at"] = now
    lane["expires_at"] = now + lane["ttl_seconds"]
    _receipt(state, "heartbeat", member,
             {"lane": lane["id"], "override": override}, now)
    return {"lane": lane["id"], "expires_at": lane["expires_at"]}


def _sweep(state, now):
    """Expire stale claims; each expiry re-emits the work as a
    handover successor so a silent owner never kills a lane."""
    expired = []
    for lane in list(state["lanes"].values()):
        if lane["state"] in ("active", "blocked") \
                and lane["expires_at"] is not None \
                and lane["expires_at"] < now:
            previous = lane.get("owner")
            lane["state"] = "expired"
            _history(lane, {"event": "expired", "by": previous,
                            "at": now})
            child = _new_lane(
                state,
                title=(f"Handover: take over '{lane['title']}' "
                       f"(claim expired under {previous})"),
                department=lane["department"],
                files=list(lane["files"]),
                parent=lane["id"], kind="handover",
                suggested_owner=_suggest_owner(
                    state, lane["department"], previous),
                now=now, enforce_cap=False)
            lane["successors"].append(child["id"])
            _receipt(state, "expire", "team_os",
                     {"lane": lane["id"], "previous_owner": previous,
                      "successor": child["id"]}, now)
            expired.append({"lane": lane["id"],
                            "previous_owner": previous,
                            "successor": child["id"],
                            "suggested_owner":
                                child["suggested_owner"]})
    return expired


def _block(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] != "active":
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}; "
                          "only active lanes block", "conflict")
    kind = _text(params.get("blocker_kind") or "unknown",
                 "blocker_kind", limit=40).lower()
    if kind not in BLOCKER_KINDS:
        raise TeamOSError(f"blocker_kind must be one of "
                          f"{BLOCKER_KINDS}")
    detail = _text(params.get("detail") or "", "detail",
                   required=False)
    lane["state"] = "blocked"
    lane["blocker"] = {"kind": kind, "detail": detail, "since": now}
    _history(lane, {"event": "blocked", "kind": kind, "by": member,
                    "at": now})
    successors = _emit_successors(state, lane,
                                  BLOCKER_SUCCESSORS[kind], now)
    _receipt(state, "block", member,
             {"lane": lane["id"], "kind": kind, "override": override,
              "successors": [s["id"] for s in successors]}, now)
    return {"lane": _public_lane(lane),
            "successors": [_public_lane(s) for s in successors],
            "rule": "a blocked lane always emits parallel successor "
                    "lanes; waiting idle is not a state this system "
                    "can represent"}


def _unblock(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] != "blocked":
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}, "
                          "not blocked", "conflict")
    lane["state"] = "active"
    lane["blocker"] = None
    lane["heartbeat_at"] = now
    lane["expires_at"] = now + lane["ttl_seconds"]
    _history(lane, {"event": "unblocked", "by": member, "at": now})
    _receipt(state, "unblock", member,
             {"lane": lane["id"], "override": override}, now)
    return {"lane": _public_lane(lane)}


def _land(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}; "
                          "only active/blocked lanes land", "conflict")
    evidence = _text(params.get("evidence"), "evidence")
    lane["state"] = "landed"
    lane["blocker"] = None
    _history(lane, {"event": "landed", "by": member,
                    "evidence": evidence, "at": now})
    successors = _emit_successors(state, lane, LANDED_SUCCESSORS, now)
    train_advanced = []
    for entry in state["train"]:
        if entry.get("lane") == lane["id"] \
                and entry["state"] != "landed":
            entry["state"] = "landed"
            train_advanced.append(entry["ref"])
    _receipt(state, "land", member,
             {"lane": lane["id"], "evidence": evidence,
              "override": override,
              "successors": [s["id"] for s in successors],
              "train_advanced": train_advanced}, now)
    return {"lane": _public_lane(lane),
            "successors": [_public_lane(s) for s in successors],
            "train_advanced": train_advanced,
            "rule": "landing starts the successor lanes before the "
                    "report; a landing is a lane switch, not a stop"}


def _release(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}",
                          "conflict")
    reason = _text(params.get("reason") or "", "reason",
                   required=False)
    previous = lane.get("owner")
    lane["state"] = "released"
    _history(lane, {"event": "released", "by": member,
                    "reason": reason, "at": now})
    child = _new_lane(
        state, title=f"Reclaim released lane '{lane['title']}'",
        department=lane["department"], files=list(lane["files"]),
        parent=lane["id"], kind="handover",
        suggested_owner=_suggest_owner(state, lane["department"],
                                       previous),
        now=now, enforce_cap=False)
    lane["successors"].append(child["id"])
    _receipt(state, "release", member,
             {"lane": lane["id"], "successor": child["id"],
              "override": override}, now)
    return {"lane": _public_lane(lane),
            "successor": _public_lane(child)}


def _handover(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    to = _text(params.get("to"), "to", limit=80)
    _member(state, to)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}",
                          "conflict")
    previous = lane.get("owner")
    if to == previous:
        raise TeamOSError(f"lane {lane['id']} is already owned by "
                          f"{to}", "conflict")
    lane["owner"] = to
    lane["heartbeat_at"] = now
    lane["expires_at"] = now + lane["ttl_seconds"]
    _history(lane, {"event": "handover", "by": member,
                    "from": previous, "to": to, "at": now})
    roles = _assign_roles(state, lane)
    _receipt(state, "handover", member,
             {"lane": lane["id"], "from": previous, "to": to,
              "override": override}, now)
    return {"lane": _public_lane(lane), "roles": roles}


def _propose(state, params, now):
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    _override(params)
    _archive(state)
    open_count = sum(1 for d in state["decisions"].values()
                     if d["state"] == "open")
    if open_count >= MAX_DECISIONS:
        raise TeamOSError(f"open decision cap {MAX_DECISIONS} "
                          "reached; decide open proposals first",
                          "cap")
    state["counters"]["decision"] += 1
    decision_id = f"decision-{state['counters']['decision']}"
    decision = {"id": decision_id,
                "title": _text(params.get("title"), "title"),
                "proposal": _text(params.get("proposal"), "proposal"),
                "proposer": member, "positions": [],
                "state": "open", "outcome": None, "created_at": now}
    state["decisions"][decision_id] = decision
    _receipt(state, "propose", member, {"decision": decision_id}, now)
    return {"decision": decision}


def _position(state, params, now):
    decision = state["decisions"].get(
        _text(params.get("decision"), "decision"))
    if decision is None:
        raise TeamOSError("unknown decision", "not_found")
    if decision["state"] != "open":
        raise TeamOSError(f"decision is {decision['state']}",
                          "conflict")
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    _override(params)
    stance = _text(params.get("stance"), "stance", limit=20).lower()
    if stance not in STANCES:
        raise TeamOSError(f"stance must be one of {STANCES}")
    argument = _text(params.get("argument"), "argument")
    decision["positions"] = [p for p in decision["positions"]
                             if p["member"] != member]
    decision["positions"].append({"member": member, "stance": stance,
                                  "argument": argument, "at": now})
    _receipt(state, "position", member,
             {"decision": decision["id"], "stance": stance}, now)
    return {"decision": decision}


def _decide(state, params, now):
    decision = state["decisions"].get(
        _text(params.get("decision"), "decision"))
    if decision is None:
        raise TeamOSError("unknown decision", "not_found")
    if decision["state"] != "open":
        raise TeamOSError(f"decision is {decision['state']}",
                          "conflict")
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    override = _override(params)
    outcome = _text(params.get("outcome"), "outcome")
    tally = {stance: sum(1 for p in decision["positions"]
                         if p["stance"] == stance)
             for stance in STANCES}
    quorum = len(state["members"]) // 2 + 1
    heard = len(decision["positions"])
    if not override and heard < quorum:
        raise TeamOSError(
            f"quorum not heard: {heard} position(s), need strict "
            f"majority {quorum} of {len(state['members'])} members; "
            "pass override=true only with the dissent named",
            "conflict")
    if not override and tally["support"] <= tally["oppose"]:
        raise TeamOSError(
            f"support {tally['support']} does not exceed oppose "
            f"{tally['oppose']}; an opposed outcome needs "
            "override=true recorded with the dissent", "conflict")
    decision["state"] = "decided"
    decision["outcome"] = {"text": outcome, "by": member, "at": now,
                           "tally": tally, "quorum": quorum,
                           "override": override,
                           "dissent": [p for p in decision["positions"]
                                       if p["stance"] != "support"]}
    receipt = _receipt(state, "decide", member,
                       {"decision": decision["id"], "tally": tally,
                        "override": override}, now)
    decision["outcome"]["receipt_hash"] = receipt["hash"]
    return {"decision": decision}


def _train_add(state, params, now):
    member, _ = _actor(state, params)
    _archive(state)
    queued = sum(1 for e in state["train"] if e["state"] != "landed")
    if queued >= MAX_TRAIN:
        raise TeamOSError(f"queued merge-train cap {MAX_TRAIN} "
                          "reached; land queued entries first", "cap")
    ref = _text(params.get("ref"), "ref", limit=200)
    if any(e["ref"] == ref and e["state"] != "landed"
           for e in state["train"]):
        raise TeamOSError(f"{ref} already on the train", "conflict")
    depends = _string_list(params.get("depends_on"), "depends_on",
                           MAX_DEPENDS, item_limit=200)
    entry = {"ref": ref,
             "title": _text(params.get("title") or ref, "title"),
             "lane": _text(params.get("lane") or "", "lane",
                           required=False) or None,
             "depends_on": list(dict.fromkeys(depends)),
             "state": "queued", "added_at": now}
    state["train"].append(entry)
    _receipt(state, "train_add", member, {"ref": ref}, now)
    return {"entry": entry, "train": _train_view(state)}


def _train_view(state):
    landed = {e["ref"] for e in state["train"]
              if e["state"] == "landed"}
    view = []
    for entry in state["train"]:
        waiting = [d for d in entry["depends_on"] if d not in landed]
        view.append({**entry,
                     "ready": entry["state"] != "landed"
                     and not waiting,
                     "waiting_on": waiting})
    return view


def _train_land(state, params, now):
    member, override = _actor(state, params)
    ref = _text(params.get("ref"), "ref", limit=200)
    for entry in state["train"]:
        if entry["ref"] == ref and entry["state"] != "landed":
            waiting = [d for d in entry["depends_on"]
                       if d not in {e["ref"] for e in state["train"]
                                    if e["state"] == "landed"}]
            if waiting and not override:
                raise TeamOSError(
                    f"{ref} waits on {waiting}; land in order or "
                    "override=true with the reason recorded",
                    "conflict")
            entry["state"] = "landed"
            _receipt(state, "train_land", member,
                     {"ref": ref, "override": override,
                      "waiting_on": waiting}, now)
            return {"entry": entry, "train": _train_view(state)}
    raise TeamOSError(f"{ref} not queued on the train", "not_found")



def _board_view(state, now, expired, assignments, read_only):
    load = _load_by_member(state)
    unclaimed = [lane for lane in state["lanes"].values()
                 if lane["state"] == "unclaimed"]
    idle = [name for name in sorted(state["members"])
            if load[name] == 0]
    return {
        "members": [{"name": name,
                     "departments":
                         state["members"][name]["departments"],
                     "active_lanes": load[name],
                     "idle": load[name] == 0}
                    for name in sorted(state["members"])],
        "lanes": [_public_lane(lane) for lane in
                  sorted(state["lanes"].values(),
                         key=lambda item: item["created_at"])],
        "blocked": [lane["id"] for lane in _active_lanes(state)
                    if lane["state"] == "blocked"],
        "unclaimed_successors": [lane["id"] for lane in unclaimed],
        "idle_members": idle,
        "idle_assignments": assignments,
        "expired_on_sweep": expired,
        "sweep_pending": [lane["id"] for lane in _active_lanes(state)
                          if lane["expires_at"] is not None
                          and lane["expires_at"] < now],
        "open_decisions": [d["id"] for d in
                           state["decisions"].values()
                           if d["state"] == "open"],
        "merge_train": _train_view(state),
        "receipts": len(state["receipts"]),
        "receipt_anchor": state.get("receipt_anchor"),
        "read_only": read_only,
        "rule": "every idle member leaves this board with a named "
                "lane; every blocked or landed lane has already "
                "emitted successors",
    }


def _snapshot(state, now):
    """Pure read: no sweep, no expansion lanes, no receipts, no save.
    Idle members are matched only against already-unclaimed lanes;
    generating work is the (writing) board's job."""
    load = _load_by_member(state)
    pool = [lane for lane in state["lanes"].values()
            if lane["state"] == "unclaimed"]
    assignments = []
    for name in sorted(state["members"]):
        if load[name] != 0:
            continue
        pick = next((lane for lane in pool
                     if lane["suggested_owner"] == name), None) \
            or (pool[0] if pool else None)
        if pick is None:
            assignments.append(
                {"member": name, "lane": None, "title": None,
                 "note": "no unclaimed successor queued; POST "
                         "action=board generates an expansion lane"})
        else:
            pool.remove(pick)
            assignments.append({"member": name, "lane": pick["id"],
                                "title": pick["title"]})
    return _board_view(state, now, [], assignments, read_only=True)


def _board(state, now):
    """Writing board: sweeps expiries (emitting handovers), assigns
    every idle member, generates expansion lanes when the successor
    pool is empty, and receipts what it generated. Declared
    DB_WRITE and POST-only at the HTTP surface."""
    expired = _sweep(state, now)
    load = _load_by_member(state)
    pool = [lane for lane in state["lanes"].values()
            if lane["state"] == "unclaimed"]
    assignments = []
    for name in sorted(state["members"]):
        if load[name] != 0:
            continue
        pick = next((lane for lane in pool
                     if lane["suggested_owner"] == name), None) \
            or (pool[0] if pool else None)
        if pick is None:
            departments = state["members"][name]["departments"] \
                or ["general"]
            pick = _new_lane(
                state,
                title=(f"Originate the next {departments[0]} "
                       "department slice — no successor was queued, "
                       "so the board generates expansion work "
                       "instead of idling"),
                department=departments[0], files=[], parent=None,
                kind="expansion", suggested_owner=name, now=now,
                enforce_cap=False)
            _receipt(state, "expansion_lane", "team_os",
                     {"lane": pick["id"], "for": name}, now)
        else:
            pool.remove(pick)
        assignments.append({"member": name, "lane": pick["id"],
                            "title": pick["title"]})
    return _board_view(state, now, expired, assignments,
                       read_only=False)


def _verify(state):
    anchor = state.get("receipt_anchor")
    prev = anchor["hash"] if anchor else "0" * 64
    expected_seq = (anchor["seq"] + 1) if anchor else 1
    for receipt in state["receipts"]:
        body = {k: v for k, v in receipt.items() if k != "hash"}
        if receipt["seq"] != expected_seq \
                or receipt["prev"] != prev \
                or _hash(body) != receipt["hash"]:
            return {"ok": False, "broken_at_seq": receipt["seq"]}
        prev = receipt["hash"]
        expected_seq += 1
    return {"ok": True, "receipts": len(state["receipts"]),
            "head_hash": prev, "anchor": anchor}


def _board_snapshot(state, now):
    board = _board(state, now)
    core = {
        "schema": BOARD_SCHEMA,
        "exported_at": now,
        "members": [state["members"][name]
                    for name in sorted(state["members"])],
        "lanes": [state["lanes"][lane_id]
                  for lane_id in sorted(state["lanes"])],
        "decisions": [state["decisions"][decision_id]
                      for decision_id in sorted(state["decisions"])],
        "train": copy.deepcopy(state["train"]),
        "receipts": {
            "count": len(state["receipts"]),
            "head_hash": (state["receipts"][-1]["hash"]
                          if state["receipts"] else "0" * 64),
        },
        "board": {
            "idle_members": board["idle_members"],
            "idle_assignments": board["idle_assignments"],
            "blocked": board["blocked"],
            "unclaimed_successors": board["unclaimed_successors"],
            "open_decisions": board["open_decisions"],
            "merge_train": board["merge_train"],
        },
    }
    return {**core, "snapshot_hash": _hash(core)}


def _export_board(state, params, now):
    snapshot = _board_snapshot(state, now)
    return {"snapshot": snapshot,
            "snapshot_hash": snapshot["snapshot_hash"],
            "members": len(snapshot["members"]),
            "lanes": len(snapshot["lanes"]),
            "decisions": len(snapshot["decisions"]),
            "train": len(snapshot["train"])}


def _object_param(value, field):
    if isinstance(value, str):
        if len(value) > 1_048_576:
            raise TeamOSError(f"{field} exceeds 1048576 chars")
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise TeamOSError(
                f"{field} is not valid JSON: {exc.msg}") from None
    return value


def _bool_param(params, field, default):
    value = params.get(field, default)
    if not isinstance(value, bool):
        raise TeamOSError(f"{field} must be boolean")
    return value


def _conflict_policy(params):
    policy = _text(params.get("conflict_policy") or "refuse",
                   "conflict_policy", limit=20).lower()
    if policy not in ("refuse", "skip"):
        raise TeamOSError("conflict_policy must be refuse|skip")
    return policy


def _board_actor(state, params, incoming_names=()):
    """Named actor for board import/migration/sync: registered
    on the existing board, or named on the incoming board being
    bootstrapped into an empty store. Anonymous is refused and
    the receipt names this true actor, never "team_os"."""
    member = _text(params.get("member"), "member", limit=80)
    if member not in state["members"] \
            and member not in set(incoming_names):
        raise TeamOSError(
            f"member {member} is not registered on this board "
            "or the incoming board; register first or name a "
            "member the incoming board carries", "forbidden")
    return member


def _validated_snapshot(value):
    snapshot = _object_param(value, "board")
    if not isinstance(snapshot, dict) \
            or snapshot.get("schema") != BOARD_SCHEMA:
        raise TeamOSError(f"board schema must be {BOARD_SCHEMA}")
    core = {key: item for key, item in snapshot.items()
            if key != "snapshot_hash"}
    if snapshot.get("snapshot_hash") != _hash(core):
        raise TeamOSError("board snapshot_hash mismatch; refusing "
                          "tampered or stale snapshot", "conflict")
    for field, cap in (("members", MAX_MEMBERS),
                       ("lanes", MAX_LANES + MAX_ARCHIVED_LANES),
                       ("decisions",
                        MAX_DECISIONS + MAX_ARCHIVED_DECISIONS),
                       ("train", MAX_TRAIN + MAX_ARCHIVED_TRAIN)):
        items = snapshot.get(field)
        if not isinstance(items, list) or len(items) > cap \
                or any(not isinstance(item, dict) for item in items):
            raise TeamOSError(
                f"board.{field} must be a list of <= {cap} objects")
    return snapshot


def _counter_floor(state, kind, item_id):
    match = re.match(rf"^{kind}-(\d+)(?:-|$)", str(item_id))
    if match:
        state["counters"][kind] = max(
            state["counters"].get(kind, 0), int(match.group(1)))


def _import_board(state, params, now):
    snapshot = _validated_snapshot(params.get("board"))
    dry_run = _bool_param(params, "dry_run", False)
    actor = None if dry_run else _board_actor(
        state, params,
        [item.get("name") for item in snapshot["members"]])
    policy = _conflict_policy(params)
    planned = copy.deepcopy(state)
    imported = {"members": 0, "lanes": 0, "decisions": 0,
                "train": 0}
    skipped = {"members": 0, "lanes": 0, "decisions": 0,
               "train": 0}
    conflicts = []

    def conflict(kind, item_id, detail):
        entry = {"kind": kind, "id": item_id, "detail": detail}
        if policy == "refuse":
            raise TeamOSError(
                f"board import conflict {kind} {item_id}: {detail}",
                "conflict")
        conflicts.append(entry)
        skipped[kind] += 1

    for raw in snapshot["members"]:
        name = _text(raw.get("name"), "member", limit=80)
        departments = raw.get("departments") or []
        if not isinstance(departments, list) \
                or len(departments) > 16:
            raise TeamOSError("snapshot member departments invalid")
        departments = [_text(item, "department", limit=80)
                       for item in departments]
        existing = planned["members"].get(name)
        if existing is None:
            if len(planned["members"]) >= MAX_MEMBERS:
                conflict("members", name, "member cap reached")
                continue
            planned["members"][name] = {
                "name": name, "departments": departments,
                "joined_at": raw.get("joined_at", now)}
            imported["members"] += 1
        else:
            merged = list(existing["departments"])
            for department in departments:
                if department not in merged:
                    merged.append(department)
            if len(merged) > 16:
                conflict("members", name,
                         "department union exceeds 16")
                continue
            if merged == existing["departments"]:
                skipped["members"] += 1
            else:
                existing["departments"] = merged
                imported["members"] += 1
    for raw in snapshot["lanes"]:
        lane_id = _text(raw.get("id"), "lane", limit=240)
        lane = copy.deepcopy(raw)
        lane.setdefault("files", [])
        lane.setdefault("history", [])
        lane.setdefault("successors", [])
        lane.setdefault("roles", {})
        lane.setdefault("blocker", None)
        lane.setdefault("source_id", None)
        if isinstance(lane.get("files"), list):
            lane["files"] = _normalize_files(
                [_text(item, "file", limit=300)
                 for item in lane["files"]])
        if lane.get("state") not in LANE_STATES \
                or not isinstance(lane["files"], list) \
                or len(lane["files"]) > MAX_FILES_PER_LANE:
            raise TeamOSError(f"snapshot lane {lane_id} invalid")
        existing = planned["lanes"].get(lane_id)
        if existing is not None:
            if existing == lane:
                skipped["lanes"] += 1
            else:
                conflict("lanes", lane_id,
                         "same lane id with different content")
            continue
        live = lane["state"] not in TERMINAL_LANE_STATES
        held = sum(1 for item in planned["lanes"].values()
                   if (item["state"]
                       not in TERMINAL_LANE_STATES) == live)
        if held >= (MAX_LANES if live
                    else MAX_ARCHIVED_LANES):
            conflict("lanes", lane_id, "lane cap reached")
            continue
        if lane["state"] in ("active", "blocked"):
            overlaps = []
            for other in _active_lanes(planned):
                hits = _files_overlap(lane["files"], other["files"])
                if hits:
                    overlaps.append({"lane": other["id"],
                                     "overlap": hits})
            if overlaps:
                conflict("lanes", lane_id,
                         f"file claim overlaps {overlaps}")
                continue
        planned["lanes"][lane_id] = lane
        _counter_floor(planned, "lane", lane_id)
        imported["lanes"] += 1
    for raw in snapshot["decisions"]:
        decision_id = _text(raw.get("id"), "decision", limit=240)
        existing = planned["decisions"].get(decision_id)
        if existing is not None:
            if existing == raw:
                skipped["decisions"] += 1
            else:
                conflict("decisions", decision_id,
                         "same decision id with different content")
            continue
        open_decision = raw.get("state") == "open"
        held = sum(1 for item in planned["decisions"].values()
                   if (item.get("state") == "open")
                   == open_decision)
        if held >= (MAX_DECISIONS if open_decision
                    else MAX_ARCHIVED_DECISIONS):
            conflict("decisions", decision_id, "decision cap reached")
            continue
        planned["decisions"][decision_id] = copy.deepcopy(raw)
        _counter_floor(planned, "decision", decision_id)
        imported["decisions"] += 1
    for raw in snapshot["train"]:
        ref = _text(raw.get("ref"), "ref", limit=200)
        existing = next((entry for entry in planned["train"]
                         if entry.get("ref") == ref), None)
        if existing is not None:
            if existing == raw:
                skipped["train"] += 1
            else:
                conflict("train", ref,
                         "same train ref with different content")
            continue
        queued = raw.get("state") == "queued"
        held = sum(1 for item in planned["train"]
                   if (item.get("state") == "queued") == queued)
        if held >= (MAX_TRAIN if queued
                    else MAX_ARCHIVED_TRAIN):
            conflict("train", ref, "merge train cap reached")
            continue
        planned["train"].append(copy.deepcopy(raw))
        imported["train"] += 1
    result = {"dry_run": dry_run, "conflict_policy": policy,
              "source_snapshot_hash": snapshot["snapshot_hash"],
              "imported": imported, "skipped": skipped,
              "conflicts": conflicts,
              "board_counts": {
                  "members": len(planned["members"]),
                  "lanes": len(planned["lanes"]),
                  "decisions": len(planned["decisions"]),
                  "train": len(planned["train"])}}
    try:
        _validate_state(copy.deepcopy(planned))
    except TeamOSError as exc:
        raise TeamOSError(
            f"board import would corrupt the store: {exc}",
            "bad_input") from None
    if not dry_run:
        state.clear()
        state.update(planned)
        receipt = _receipt(
            state, "import_board", actor,
            {"source_snapshot_hash": snapshot["snapshot_hash"],
             "imported": imported, "skipped": skipped,
             "conflicts": conflicts}, now)
        result["receipt_hash"] = receipt["hash"]
    return result


_LEGACY_STATES = {
    "open": "active", "in_progress": "active", "active": "active",
    "claimed": "active", "waiting": "blocked", "blocked": "blocked",
    "done": "landed", "merged": "landed", "landed": "landed",
    "abandoned": "released", "released": "released",
    "stale": "expired", "expired": "expired",
    "queued": "unclaimed", "todo": "unclaimed",
    "unclaimed": "unclaimed",
}


def _first(raw, names):
    for name in names:
        if raw.get(name) not in (None, ""):
            return raw[name]
    return None


def _legacy_claims(value):
    raw = _object_param(value, "claims")
    if isinstance(raw, dict):
        raw = _first(raw, ("claims", "items", "lanes", "records"))
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_IMPORT_CLAIMS:
        raise TeamOSError(
            f"claims must be a list of 1..{MAX_IMPORT_CLAIMS}")
    if any(not isinstance(item, dict) for item in raw):
        raise TeamOSError("every legacy claim must be an object")
    return raw


def _migrate_claims(state, params, now):
    claims = _legacy_claims(params.get("claims"))
    dry_run = _bool_param(params, "dry_run", False)
    create_members = _bool_param(params, "create_members", True)
    emit_successors = _bool_param(params, "emit_successors", True)
    policy = _conflict_policy(params)
    source = _text(params.get("source") or "legacy-board",
                   "source", limit=120)
    claims_peek = claims
    actor = None
    if not dry_run:
        incoming = {_first(raw, ("owner", "assignee", "member",
                                 "agent"))
                    for raw in claims_peek}
        actor = _board_actor(state, params, incoming)
    planned = copy.deepcopy(state)
    migrated, skipped, conflicts, successor_ids = [], [], [], []

    def conflict(source_id, detail):
        if policy == "refuse":
            raise TeamOSError(
                f"claim migration conflict {source_id}: {detail}",
                "conflict")
        conflicts.append({"source_id": source_id, "detail": detail})

    known_sources = {lane.get("source_id")
                     for lane in planned["lanes"].values()
                     if lane.get("source_id")}
    for index, raw in enumerate(claims):
        source_id = str(_first(
            raw, ("source_id", "external_id", "id", "ref", "pr"))
            or f"{source}:{index + 1}")[:240]
        if source_id in known_sources:
            skipped.append({"source_id": source_id,
                            "reason": "already migrated"})
            continue
        title = _text(_first(raw, ("title", "name", "task",
                                   "summary")), "title")
        department = _text(
            _first(raw, ("department", "team", "area")) or "general",
            "department", limit=80)
        owner_raw = _first(raw, ("owner", "assignee", "member",
                                 "agent"))
        owner = (_text(owner_raw, "member", limit=80)
                 if owner_raw else None)
        state_name = _LEGACY_STATES.get(
            str(_first(raw, ("state", "status")) or "unclaimed")
            .strip().lower().replace("-", "_").replace(" ", "_"))
        if state_name is None:
            conflict(source_id, "unknown legacy state")
            continue
        if state_name in ("active", "blocked") and not owner:
            conflict(source_id, "active/blocked claim has no owner")
            continue
        if owner and owner not in planned["members"]:
            if not create_members:
                conflict(source_id, f"unknown member {owner}")
                continue
            if len(planned["members"]) >= MAX_MEMBERS:
                conflict(source_id, "member cap reached")
                continue
            planned["members"][owner] = {
                "name": owner, "departments": [department],
                "joined_at": now}
        files = _first(raw, ("files", "paths", "claimed_files")) or []
        if isinstance(files, str):
            files = [item.strip() for item in files.split(",")
                     if item.strip()]
        if not isinstance(files, list) \
                or len(files) > MAX_FILES_PER_LANE:
            raise TeamOSError(
                f"claim {source_id} files must be <= "
                f"{MAX_FILES_PER_LANE} paths")
        files = _normalize_files(
            [_text(item, "file", limit=300) for item in files])
        if state_name in ("active", "blocked"):
            overlaps = []
            for other in _active_lanes(planned):
                hits = _files_overlap(files, other["files"])
                if hits:
                    overlaps.append({"lane": other["id"],
                                     "overlap": hits})
            if overlaps:
                conflict(source_id, f"file claim overlaps {overlaps}")
                continue
        ttl = raw.get("ttl_seconds", DEFAULT_TTL_SECONDS)
        if not isinstance(ttl, int) or isinstance(ttl, bool) \
                or not MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS:
            raise TeamOSError(
                f"claim {source_id} ttl_seconds out of bounds")
        lane = _new_lane(
            planned, title=title, department=department, files=files,
            parent=None, kind="migrated-claim",
            suggested_owner=owner, now=now)
        heartbeat = raw.get("heartbeat_at", raw.get("updated_at"))
        heartbeat = (float(heartbeat)
                     if isinstance(heartbeat, (int, float))
                     and not isinstance(heartbeat, bool)
                     and heartbeat <= now else now)
        expires = raw.get("expires_at")
        expires = (float(expires)
                   if isinstance(expires, (int, float))
                   and not isinstance(expires, bool)
                   else heartbeat + ttl)
        lane.update({
            "state": state_name,
            "owner": owner if state_name != "unclaimed" else None,
            "suggested_owner": owner,
            "source_id": source_id,
            "heartbeat_at": heartbeat if state_name in
            ("active", "blocked") else None,
            "expires_at": expires if state_name in
            ("active", "blocked") else None,
            "ttl_seconds": ttl,
        })
        lane["history"].append(
            {"event": "migrated", "source": source,
             "source_id": source_id, "at": now})
        if lane["owner"]:
            _assign_roles(planned, lane)
        if state_name == "blocked":
            kind = str(_first(raw, ("blocker_kind", "blocker_type"))
                       or "unknown").lower()
            if kind not in BLOCKER_KINDS:
                kind = "unknown"
            lane["blocker"] = {
                "kind": kind,
                "detail": _text(
                    _first(raw, ("detail", "blocker_detail")) or "",
                    "detail", required=False),
                "since": heartbeat}
            if emit_successors:
                successor_ids.extend(
                    child["id"] for child in _emit_successors(
                        planned, lane, BLOCKER_SUCCESSORS[kind], now))
        elif state_name == "landed" and emit_successors:
            successor_ids.extend(
                child["id"] for child in _emit_successors(
                    planned, lane, LANDED_SUCCESSORS, now))
        elif state_name in ("active", "blocked") and expires < now:
            lane["state"] = "expired"
            lane["history"].append(
                {"event": "expired", "by": owner, "at": now})
            child = _new_lane(
                planned,
                title=(f"Handover: take over '{title}' "
                       f"(migrated claim expired under {owner})"),
                department=department, files=list(files),
                parent=lane["id"], kind="handover",
                suggested_owner=_suggest_owner(
                    planned, department, owner),
                now=now)
            lane["successors"].append(child["id"])
            successor_ids.append(child["id"])
        known_sources.add(source_id)
        migrated.append({"source_id": source_id, "lane": lane["id"],
                         "state": lane["state"], "owner": owner})
    result = {"dry_run": dry_run, "conflict_policy": policy,
              "source": source, "migrated": migrated,
              "skipped": skipped, "conflicts": conflicts,
              "successors": successor_ids,
              "board_counts": {
                  "members": len(planned["members"]),
                  "lanes": len(planned["lanes"]),
                  "decisions": len(planned["decisions"]),
                  "train": len(planned["train"])}}
    try:
        _validate_state(copy.deepcopy(planned))
    except TeamOSError as exc:
        raise TeamOSError(
            f"claim migration would corrupt the store: {exc}",
            "bad_input") from None
    if not dry_run:
        state.clear()
        state.update(planned)
        receipt = _receipt(
            state, "migrate_claims", actor,
            {"source": source, "migrated": len(migrated),
             "skipped": len(skipped), "conflicts": conflicts,
             "successors": successor_ids}, now)
        result["receipt_hash"] = receipt["hash"]
    return result




#: Plain words: command words are case-insensitive, captures keep
#: their case (member names, titles, departments are never lowered).
#: Lane mutations name their actor: "... by <member>".
_PLAIN = (
    (re.compile(r"^(?:status board|board|who is idle|team status)$",
                re.IGNORECASE), "board"),
    (re.compile(r"^(?:export board|board snapshot)$",
                re.IGNORECASE), "export_board"),
    (re.compile(r"^claim (?P<title>.+) for (?P<member>\S+)$",
                re.IGNORECASE), "claim"),
    (re.compile(r"^heartbeat (?P<lane>\S+)"
                r"(?: by (?P<member>\S+))?$", re.IGNORECASE),
     "heartbeat"),
    (re.compile(r"^block (?P<lane>\S+) on (?P<blocker_kind>\w+)"
                r"(?: by (?P<member>\S+))?"
                r"(?:\s*:\s*(?P<detail>.+))?$", re.IGNORECASE),
     "block"),
    (re.compile(r"^unblock (?P<lane>\S+)"
                r"(?: by (?P<member>\S+))?$", re.IGNORECASE),
     "unblock"),
    (re.compile(r"^land (?P<lane>\S+)(?: by (?P<member>\S+))?"
                r"(?:\s*:\s*(?P<evidence>.+))?$", re.IGNORECASE),
     "land"),
    (re.compile(r"^release (?P<lane>\S+)(?: by (?P<member>\S+))?"
                r"(?:\s*:\s*(?P<reason>.+))?$", re.IGNORECASE),
     "release"),
    (re.compile(r"^hand ?over (?P<lane>\S+) to (?P<to>\S+)"
                r"(?: by (?P<member>\S+))?$", re.IGNORECASE),
     "handover"),
    (re.compile(r"^register (?P<member>\S+)"
                r"(?: departments? (?P<departments>.+))?$",
                re.IGNORECASE), "register"),
)


def _plain(query: str) -> tuple[str, dict[str, Any]]:
    text = " ".join(query.strip().split())
    for pattern, action in _PLAIN:
        match = pattern.match(text)
        if match:
            params = {k: v for k, v in match.groupdict().items()
                      if v is not None}
            if "blocker_kind" in params:
                params["blocker_kind"] = params["blocker_kind"].lower()
            return action, params
    raise TeamOSError(
        "plain words not understood; try 'status board', 'who is "
        "idle', 'export board', 'claim <title> for <member>', "
        "'heartbeat <lane> by <member>', "
        "'block <lane> on ci by <member>: <detail>', "
        "'land <lane> by <member>: <evidence>', 'handover <lane> "
        "to <member> by <member>', 'register <member> departments "
        "<a,b>' (member names keep their case)")


_ACTIONS = {
    "register": _register, "claim": _claim, "heartbeat": _heartbeat,
    "block": _block, "unblock": _unblock, "land": _land,
    "release": _release, "handover": _handover,
    "propose": _propose, "position": _position, "decide": _decide,
    "train_add": _train_add, "train_land": _train_land,
    "import_board": _import_board,
    "migrate_claims": _migrate_claims,
}

#: Pure reads: never mutate, never save, safe on HTTP GET.
READ_ACTIONS = ("snapshot", "train", "verify", "members", "lanes",
                "decisions")
#: Writes: status/board/export_board sweep and generate work, so
#: they sit with the mutations and are POST-only at the HTTP
#: surface. import_board/migrate_claims are in _ACTIONS; their
#: dry_run plans mutate nothing and are never saved.
WRITE_ACTIONS = tuple(_ACTIONS) + ("status", "board",
                                   "export_board", "plain")


def team_os_is_write(action: Any) -> bool:
    """True unless ``action`` is a declared pure read (unknown and
    plain-word actions count as writes, so GET refuses them)."""
    return action not in READ_ACTIONS


def team_os(action: str = "snapshot", query: str = "",
            member: str = "", lane: str = "", title: str = "",
            department: str = "", departments: Any = None,
            files: Any = None, blocker_kind: str = "",
            detail: str = "", evidence: str = "", reason: str = "",
            to: str = "", decision: str = "", proposal: str = "",
            stance: str = "", argument: str = "", outcome: str = "",
            ref: str = "", depends_on: Any = None,
            board: Any = None, claims: Any = None,
            dry_run: bool = False, conflict_policy: str = "refuse",
            source: str = "", create_members: bool = True,
            emit_successors: bool = True,
            ttl_seconds: int = DEFAULT_TTL_SECONDS,
            override: Any = False, path: str | None = None,
            now: float | None = None) -> dict[str, Any]:
    """Run one Team OS action; returns a JSON-shaped dict.

    ``action="plain"`` with ``query`` parses plain words. Mutations
    are receipted under the true actor; pure reads (``snapshot`` and
    friends) never mutate or save. ``status``/``board`` are writes:
    they sweep expiries and generate successor/expansion lanes;
    ``export_board`` likewise (it snapshots the writing board).
    ``import_board``/``migrate_claims`` require a named member
    known to the existing or incoming board unless ``dry_run``."""
    try:
        if not isinstance(action, str) or not action.strip():
            raise TeamOSError("action must be text")
        if not isinstance(query, str):
            raise TeamOSError("query must be text")
        if not _is_int(ttl_seconds):
            raise TeamOSError("ttl_seconds must be an integer")
        action = action.strip().lower().replace("-", "_")
        action = {"board_snapshot": "export_board",
                  "claim_migration": "migrate_claims"}.get(
                      action, action)
        moment = _now(now)
        params = {"member": member, "lane": lane, "title": title,
                  "department": department, "departments": departments,
                  "files": files, "blocker_kind": blocker_kind,
                  "detail": detail, "evidence": evidence,
                  "reason": reason, "to": to, "decision": decision,
                  "proposal": proposal, "stance": stance,
                  "argument": argument, "outcome": outcome,
                  "ref": ref, "depends_on": depends_on,
                  "board": board, "claims": claims,
                  "dry_run": dry_run,
                  "conflict_policy": conflict_policy,
                  "source": source,
                  "create_members": create_members,
                  "emit_successors": emit_successors,
                  "ttl_seconds": ttl_seconds, "override": override}
        if action == "plain":
            action, plain_params = _plain(query)
            params.update({k: v for k, v in plain_params.items()
                           if v})
        store = _store_path(path)
        with _LOCK:
            if action in READ_ACTIONS:
                state = _load(store)
                if action == "snapshot":
                    result = _snapshot(state, moment)
                elif action == "train":
                    result = {"train": _train_view(state)}
                elif action == "verify":
                    result = _verify(state)
                elif action == "members":
                    result = {"members":
                              list(state["members"].values())}
                elif action == "lanes":
                    result = {"lanes": [_public_lane(item) for item
                                        in state["lanes"].values()]}
                else:
                    result = {"decisions":
                              list(state["decisions"].values())}
            elif action in WRITE_ACTIONS:
                with _store_lock(store):
                    state = _load(store)
                    if action in ("status", "board"):
                        result = _board(state, moment)
                    elif action == "export_board":
                        result = _export_board(state, params,
                                               moment)
                    else:
                        result = _ACTIONS[action](state, params,
                                                  moment)
                    if not (action in ("import_board",
                                       "migrate_claims")
                            and params.get("dry_run") is True):
                        _archive(state)
                        _save(store, state)
            else:
                raise TeamOSError(
                    f"unknown action {action!r}; use one of "
                    f"{sorted(WRITE_ACTIONS) + list(READ_ACTIONS)}")
        return {"ok": True, "action": action,
                "organ": "team_os", **result}
    except TeamOSError as exc:
        return {"ok": False, "action": action, "organ": "team_os",
                "error_kind": exc.kind, "error": str(exc)}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "team_os",
        description=(
            "Agent society / Team OS for continuous team operation: "
            "department lane claims with normalized file ownership, "
            "heartbeat and expiry, owner-or-recorded-override lane "
            "mutations receipted under the true actor, handover, "
            "Author/Reviewer/Breaker role rotation, debate proposals "
            "with strict-majority quorum and hash-chained decision "
            "receipts, merge-train state with computed readiness, a "
            "pure-read snapshot, a writing status board that "
            "sweeps expiries and assigns every idle member a lane, "
            "hash-verified board export/import, and legacy claim "
            "migration (import/migration require a named member "
            "known to the board unless dry_run). "
            "Blocked and landed lanes emit parallel successor lanes "
            "in the same mutation, so idle waiting is structurally "
            "impossible. Plain words: 'status board', 'who is idle', "
            "'claim <title> for <member>', 'block <lane> on ci by "
            "<member>', 'land <lane> by <member>: <evidence>', "
            "'handover <lane> to <member> by <member>'. It "
            "coordinates claims and emits work; it does not execute "
            "lanes or merge PRs."
        ),
        capability=Capability.DB_WRITE,
        action_capabilities={
            "snapshot": Capability.DB_READ,
            "train": Capability.DB_READ,
            "verify": Capability.DB_READ,
            "members": Capability.DB_READ,
            "lanes": Capability.DB_READ,
            "decisions": Capability.DB_READ,
            "status": Capability.DB_WRITE,
            "board": Capability.DB_WRITE,
            "export_board": Capability.DB_WRITE,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["team.member", "team.lane-claim",
                       "team.decision", "team.board-snapshot",
                       "team.legacy-claims"],
            "outputs": ["team.status-board", "team.successor-lane",
                        "team.decision-receipt", "team.merge-train",
                        "team.board-snapshot",
                        "team.claim-migration"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — register|claim|heartbeat|block|unblock|"
                      "land|release|handover|propose|position|decide|"
                      "train_add|train_land|status|board|"
                      "export_board|import_board|migrate_claims "
                      "(writes) | snapshot|train|verify|members|"
                      "lanes|decisions (pure reads) | plain",
            "query": "str — plain words for action=plain",
            "member": "str — acting member name (required for "
                      "mutations; lane owner unless override)",
            "lane": "str — lane id",
            "title": "str — lane/decision/train title",
            "department": "str — lane department",
            "departments": "list — member departments (register)",
            "files": "list — claimed file paths (claim; normalized)",
            "blocker_kind": "str — ci|review|decision|dependency|"
                            "access|unknown (block)",
            "detail": "str — blocker detail",
            "evidence": "str — landing evidence (land, required)",
            "to": "str — handover target member",
            "decision": "str — decision id",
            "proposal": "str — proposal text",
            "stance": "str — support|oppose|amend",
            "argument": "str — position argument",
            "outcome": "str — decision outcome",
            "ref": "str — merge-train ref (e.g. PR number)",
            "depends_on": "list — at most 32 train refs this entry "
                          "waits on",
            "ttl_seconds": "int — claim heartbeat TTL",
            "override": "bool — strict boolean override (non-owner "
                        "lane action, register update, decide, "
                        "train_land), recorded in the receipt",
            "board": "object|JSON — hash-verified board snapshot "
                     "(import_board)",
            "claims": "list|JSON — legacy claim records "
                      "(migrate_claims)",
            "dry_run": "bool — plan import/migration without "
                       "mutating the store",
            "conflict_policy": "str — refuse|skip",
            "source": "str — legacy board/source name",
            "create_members": "bool — create owners named by "
                              "migrated claims",
            "emit_successors": "bool — emit successors for "
                               "migrated blocked/landed claims",
        },
        examples=["status board", "who is idle", "export board",
                  "claim ci queue audit for Striker",
                  "block lane-3-ci-audit on ci by Striker: 59 runs",
                  "land lane-3-ci-audit by Striker: PR merged abc"],
    )
    def team_os_tool(action: str = "snapshot", query: str = "",
                     member: str = "", lane: str = "",
                     title: str = "", department: str = "",
                     departments: Any = None, files: Any = None,
                     blocker_kind: str = "", detail: str = "",
                     evidence: str = "", reason: str = "",
                     to: str = "", decision: str = "",
                     proposal: str = "", stance: str = "",
                     argument: str = "", outcome: str = "",
                     ref: str = "", depends_on: Any = None,
                     board: Any = None, claims: Any = None,
                     dry_run: bool = False,
                     conflict_policy: str = "refuse",
                     source: str = "", create_members: bool = True,
                     emit_successors: bool = True,
                     ttl_seconds: int = DEFAULT_TTL_SECONDS,
                     override: Any = False) -> dict[str, Any]:
        return team_os(
            action=action, query=query, member=member, lane=lane,
            title=title, department=department,
            departments=departments, files=files,
            blocker_kind=blocker_kind, detail=detail,
            evidence=evidence, reason=reason, to=to,
            decision=decision, proposal=proposal, stance=stance,
            argument=argument, outcome=outcome, ref=ref,
            depends_on=depends_on, board=board, claims=claims,
            dry_run=dry_run, conflict_policy=conflict_policy,
            source=source, create_members=create_members,
            emit_successors=emit_successors,
            ttl_seconds=ttl_seconds, override=override)
