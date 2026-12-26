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
never save. ``status`` / ``board`` sweep expired claims, emit handover
and expansion lanes and append receipts, so they are writes
(``Capability.DB_WRITE``) and POST-only at the HTTP surface.

Actor rule: every lane mutation (heartbeat / block / unblock / land /
release / handover) requires a registered acting ``member``; only the
lane owner may act unless ``override=true`` (strict JSON boolean,
never a truthy string) is passed, and the override is recorded in the
receipt under the true actor. Train and debate mutations likewise
require a registered member.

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
import hashlib
import json
import math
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
    if isinstance(now, bool) or not _is_num(now):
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
    # Finite only: NaN/inf timestamps (e.g. expires_at) would make a
    # lane un-expirable and silently falsify sweep/quorum arithmetic.
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool) and math.isfinite(value)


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
        # Crafted-store integrity (Breaker 6'): id format, counter
        # monotonicity and member references are validated, so a
        # schema-valid store cannot crash role assignment, reuse an
        # id over an existing lane, or forge quorum (below).
        match = re.fullmatch(r"lane-([1-9][0-9]*)-.+", lane_id)
        if match is None or int(match.group(1)) > counters["lane"]:
            raise _corrupt(f"lanes.{lane_id}.id")
        for field in ("owner", "suggested_owner"):
            if lane.get(field) is not None \
                    and lane[field] not in state["members"]:
                raise _corrupt(f"lanes.{lane_id}.{field}")
        for role_value in lane["roles"].values():
            if role_value is not None \
                    and role_value not in state["members"]:
                raise _corrupt(f"lanes.{lane_id}.roles")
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
        match = re.fullmatch(r"decision-([1-9][0-9]*)", decision_id)
        if match is None \
                or int(match.group(1)) > counters["decision"] \
                or decision["proposer"] not in state["members"]:
            raise _corrupt(f"decisions.{decision_id}.id")
        seen_members = set()
        for position in decision["positions"]:
            if not isinstance(position, dict) \
                    or not isinstance(position.get("member"), str) \
                    or position.get("stance") not in STANCES \
                    or not isinstance(position.get("argument"), str) \
                    or not _is_num(position.get("at")) \
                    or position["member"] not in state["members"] \
                    or position["member"] in seen_members:
                raise _corrupt(f"decisions.{decision_id}.positions")
            seen_members.add(position["member"])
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
    queued_refs = set()
    for entry in state["train"]:
        if entry["ref"] in entry["depends_on"] \
                or len(set(entry["depends_on"])) \
                != len(entry["depends_on"]):
            raise _corrupt("train.depends_on")
        if entry["state"] != "landed":
            if entry["ref"] in queued_refs:
                raise _corrupt("train.ref")
            queued_refs.add(entry["ref"])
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
    receipt_floor = max(
        [r["seq"] for r in state["receipts"]]
        + [(state["receipt_anchor"] or {}).get("seq", 0)], default=0)
    if counters["receipt"] < receipt_floor:
        raise _corrupt("counters.receipt")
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
    while True:
        state["counters"]["lane"] += 1
        lane_id = f"lane-{state['counters']['lane']}-{_slug(title)}"
        if lane_id not in state["lanes"]:
            break
    lane = {"id": lane_id, "title": title, "department": department,
            "files": files, "state": "unclaimed", "owner": None,
            "suggested_owner": suggested_owner, "parent": parent,
            "kind": kind, "roles": {}, "blocker": None,
            "successors": [], "created_at": now,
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
        # Breaker 3': an update names its true actor (registered
        # member, may be the member themself); the receipt actor is
        # never silently the target.
        actor = _text(params.get("actor"), "actor", limit=80)
        _member(state, actor)
        previous = existing["departments"]
        existing["departments"] = departments
        _receipt(state, "register_update", actor,
                 {"member": name, "departments": departments,
                  "previous": previous, "override": True}, now)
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
        ignored = [field for field in ("title", "department")
                   if params.get(field)]
        if params.get("files"):
            ignored.append("files")
        if ignored:
            raise TeamOSError(
                f"claiming existing lane {lane_id} takes no "
                f"{'/'.join(ignored)}; those belong to a new lane "
                "claim (omit lane) and are never silently dropped")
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
    while True:
        state["counters"]["decision"] += 1
        decision_id = f"decision-{state['counters']['decision']}"
        if decision_id not in state["decisions"]:
            break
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
    if ref in depends:
        raise TeamOSError(
            f"{ref} cannot depend on itself; a self-dependency is "
            "never ready and is refused, not queued")
    lane_ref = _text(params.get("lane") or "", "lane",
                     required=False) or None
    if lane_ref is not None and lane_ref not in state["lanes"]:
        raise TeamOSError(f"unknown lane {lane_ref!r}", "not_found")
    entry = {"ref": ref,
             "title": _text(params.get("title") or ref, "title"),
             "lane": lane_ref,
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


#: Plain words: command words are case-insensitive, captures keep
#: their case (member names, titles, departments are never lowered).
#: Lane mutations name their actor: "... by <member>".
_PLAIN = (
    (re.compile(r"^(?:status board|board|who is idle|team status)$",
                re.IGNORECASE), "board"),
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
        "idle', 'claim <title> for <member>', 'heartbeat <lane> by "
        "<member>', 'block <lane> on ci by <member>: <detail>', "
        "'land <lane> by <member>: <evidence>', 'handover <lane> "
        "to <member> by <member>', 'register <member> departments "
        "<a,b>' (member names keep their case)")


_ACTIONS = {
    "register": _register, "claim": _claim, "heartbeat": _heartbeat,
    "block": _block, "unblock": _unblock, "land": _land,
    "release": _release, "handover": _handover,
    "propose": _propose, "position": _position, "decide": _decide,
    "train_add": _train_add, "train_land": _train_land,
}

#: Pure reads: never mutate, never save, safe on HTTP GET.
READ_ACTIONS = ("snapshot", "train", "verify", "members", "lanes",
                "decisions")
#: Writes: status/board sweep and generate work, so they sit with
#: the mutations and are POST-only at the HTTP surface.
WRITE_ACTIONS = tuple(_ACTIONS) + ("status", "board", "plain")


def team_os_is_write(action: Any) -> bool:
    """True unless ``action`` is a declared pure read (unknown and
    plain-word actions count as writes, so GET refuses them)."""
    return action not in READ_ACTIONS


def team_os(action: str = "snapshot", query: str = "",
            member: str = "", actor: str = "", lane: str = "", title: str = "",
            department: str = "", departments: Any = None,
            files: Any = None, blocker_kind: str = "",
            detail: str = "", evidence: str = "", reason: str = "",
            to: str = "", decision: str = "", proposal: str = "",
            stance: str = "", argument: str = "", outcome: str = "",
            ref: str = "", depends_on: Any = None,
            ttl_seconds: int = DEFAULT_TTL_SECONDS,
            override: Any = False, path: str | None = None,
            now: float | None = None) -> dict[str, Any]:
    """Run one Team OS action; returns a JSON-shaped dict.

    ``action="plain"`` with ``query`` parses plain words. Mutations
    are receipted under the true actor; pure reads (``snapshot`` and
    friends) never mutate or save. ``status``/``board`` are writes:
    they sweep expiries and generate successor/expansion lanes."""
    try:
        if not isinstance(action, str) or not action.strip():
            raise TeamOSError("action must be text")
        if not isinstance(query, str):
            raise TeamOSError("query must be text")
        if not _is_int(ttl_seconds):
            raise TeamOSError("ttl_seconds must be an integer")
        action = action.strip().lower().replace("-", "_")
        moment = _now(now)
        params = {"member": member, "actor": actor, "lane": lane, "title": title,
                  "department": department, "departments": departments,
                  "files": files, "blocker_kind": blocker_kind,
                  "detail": detail, "evidence": evidence,
                  "reason": reason, "to": to, "decision": decision,
                  "proposal": proposal, "stance": stance,
                  "argument": argument, "outcome": outcome,
                  "ref": ref, "depends_on": depends_on,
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
                    else:
                        result = _ACTIONS[action](state, params,
                                                  moment)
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
            "pure-read snapshot, and a writing status board that "
            "sweeps expiries and assigns every idle member a lane. "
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
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["team.member", "team.lane-claim",
                       "team.decision"],
            "outputs": ["team.status-board", "team.successor-lane",
                        "team.decision-receipt", "team.merge-train"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — register|claim|heartbeat|block|unblock|"
                      "land|release|handover|propose|position|decide|"
                      "train_add|train_land|status|board (writes) | "
                      "snapshot|train|verify|members|lanes|"
                      "decisions (pure reads) | plain",
            "query": "str — plain words for action=plain",
            "actor": "str — registered actor for register update "
                      "(override=true); receipted as true actor",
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
        },
        examples=["status board", "who is idle",
                  "claim ci queue audit for Striker",
                  "block lane-3-ci-audit on ci by Striker: 59 runs",
                  "land lane-3-ci-audit by Striker: PR merged abc"],
    )
    def team_os_tool(action: str = "snapshot", query: str = "",
                     member: str = "", actor: str = "", lane: str = "",
                     title: str = "", department: str = "",
                     departments: Any = None, files: Any = None,
                     blocker_kind: str = "", detail: str = "",
                     evidence: str = "", reason: str = "",
                     to: str = "", decision: str = "",
                     proposal: str = "", stance: str = "",
                     argument: str = "", outcome: str = "",
                     ref: str = "", depends_on: Any = None,
                     ttl_seconds: int = DEFAULT_TTL_SECONDS,
                     override: Any = False) -> dict[str, Any]:
        return team_os(
            action=action, query=query, member=member, actor=actor,
            lane=lane,
            title=title, department=department,
            departments=departments, files=files,
            blocker_kind=blocker_kind, detail=detail,
            evidence=evidence, reason=reason, to=to,
            decision=decision, proposal=proposal, stance=stance,
            argument=argument, outcome=outcome, ref=ref,
            depends_on=depends_on, ttl_seconds=ttl_seconds,
            override=override)
