"""Brain-driven tool-calling loop — the spine of the rebuild.

The problem: the brain generated text but could never *use* the system's
capabilities. Hundreds of tools (282 then; 910 at 95452d6) sat
behind a registry the LLM couldn't reach.
Everything was command-triggered, not capability-driven.

The fix: a genuine ReAct-style loop. The LLM sees the full tool registry
(names, descriptions, schemas), selects tools from plain language,
executes them, reflects on results, and iterates until done.

Design notes (mined gold):
- ReAct (Thought/Action/Observation): text-based, works on EVERY provider.
  No provider-specific function-calling API — Groq, HF, local GGUF all
  speak text. This is deliberate, not a limitation.
- OpenAI function calling: structured JSON tool calls, iterate until done.
- Anthropic tool use: the model decides when it's finished; results feed
  back as conversation turns.
- The trash-build gold: even the simplest agent loops get one thing right
  — a tight parse/execute/feedback cycle with no magic. We keep it tight.

NO regex/keyword intent routing anywhere in this module. The LLM reads
plain language and picks tools. "It either stays dynamic or should not
exist."

Gating is enforced at the EXECUTION layer (registry.call's capability
enforcement), not by prompt instructions. A restricted actor sees a
filtered tool list AND gets denied at call time if they reach for more.
"""

from __future__ import annotations

import difflib
import hashlib
import hmac as _hmac
import secrets as _secrets_mod
import json
import logging
import re
import fcntl
import os
import threading
from pathlib import Path
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ...core.jobs import shared_registry
from ...core.limits import register_cap
from .failures import record_failure

_log = logging.getLogger(__name__)

#: Secret for parked-job scope labels: HMAC, not a bare
#: hash of a low-entropy phone/chat id (dictionary
#: reversible in job snapshots). Default process-random
#: (labels need only in-process equality). When a notice
#: store is configured (NM_CORE_JOBS_NOTICE_STORE), the
#: secret must survive restart or persisted scoped-notice
#: keys would never match a post-restart harvest: then
#: NM_CORE_JOBS_SCOPE_SECRET wins, else a 0600 sidecar
#: beside the store is created once and reused. The
#: secret value is never logged or rendered.
_SCOPE_SECRET_CACHE: dict = {}
_NOTICE_STORE_LOADED: set = set()
_NOTICE_STORE_CURRENT: list = []
_SCOPE_SECRET_LOCK = threading.Lock()
#: Expired legacy/unscoped parked-job notices awaiting the
#: console operator (metadata only, never result/args).
#: Process-local and capped: if no console turn ever drains
#: them the oldest fall off (named, honest) rather than
#: growing without bound.
_EXPIRED_NOTICES: list[dict[str, Any]] = []
_EXPIRED_NOTICES_LOCK = threading.Lock()
_EXPIRED_NOTICES_CAP = 32
_EXPIRED_NOTICES_DROPPED = 0
#: Scoped expiry notices keyed by (chat_scope, sender_scope,
#: actor_scope) HMAC labels — drained only by that exact
#: chat+sender harvest, never by console or another chat.
#: Per-scope cap + scope-count cap bound growth; overflow
#: is named in a marker to the owning scope.
_SCOPED_NOTICES: dict[tuple, list[dict[str, Any]]] = {}
_SCOPED_NOTICES_DROPPED: dict[tuple, int] = {}
_SCOPED_NOTICES_SCOPES_CAP = 256
#: Host-stamped person_id shape (gateway identity store).
#: Anything else is not a person scope: fall back to the
#: sender scope rather than minting scope from garbage.
_PERSON_ID_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.:-]{2,127}\Z")

#: Shared/anonymous sender ids are never a person (ux_host).
_SHARED_SENDER_IDS = frozenset({"1087968824", "136817688"})


def _notice_store_path() -> str:
    raw = str(os.environ.get(
        "NM_CORE_JOBS_NOTICE_STORE") or "").strip()
    if not raw:
        return ""
    try:
        return str(Path(raw).expanduser().resolve())
    except OSError:
        return raw


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _fsync_dir(path: str) -> None:
    try:
        fd = os.open(str(Path(path).parent), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


class _StoreLock:
    """Cross-process flock for notice store RMW sections."""

    def __init__(self, store: str):
        self.store = store
        self.fd = None

    def __enter__(self):
        if self.store:
            try:
                Path(self.store).parent.mkdir(
                    parents=True, exist_ok=True)
                self.fd = os.open(
                    self.store + ".lock",
                    os.O_WRONLY | os.O_CREAT, 0o600)
                fcntl.flock(self.fd, fcntl.LOCK_EX)
            except OSError as e:
                record_failure("tool_loop.notice_lock", e)
                if self.fd is not None:
                    os.close(self.fd)
                    self.fd = None
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
        return False


def _scope_secret() -> bytes:
    store = _notice_store_path()
    env_secret = str(os.environ.get(
        "NM_CORE_JOBS_SCOPE_SECRET") or "")
    cache_key = (store, hashlib.sha256(
        env_secret.encode()).hexdigest() if env_secret
        else "")
    with _SCOPE_SECRET_LOCK:
        cached = _SCOPE_SECRET_CACHE.get(cache_key)
        if cached is not None:
            return cached
        if env_secret:
            if len(env_secret) < 16:
                record_failure(
                    "tool_loop.scope_secret",
                    ValueError(
                        "NM_CORE_JOBS_SCOPE_SECRET short; "
                        "entropy is operator's to supply"))
            secret = hashlib.sha256(
                ("parked-scope-secret:" + env_secret)
                .encode()).digest()
        elif store:
            secret = _load_or_create_scope_secret(store)
        else:
            secret = _secrets_mod.token_bytes(32)
        _SCOPE_SECRET_CACHE[cache_key] = secret
        return secret


def _read_sidecar(sidecar: str) -> bytes | None:
    try:
        fd = os.open(sidecar, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if st.st_mode & 0o077:
            os.fchmod(fd, 0o600)
        raw = os.read(fd, 128)
    finally:
        os.close(fd)
    return raw if len(raw) >= 32 else None


def _load_or_create_scope_secret(store: str) -> bytes:
    sidecar = store + ".scope-secret"
    existing = _read_sidecar(sidecar)
    if existing is not None:
        return existing[:64]
    # Empty/short/symlink sidecar: quarantine (never
    # follow, never silently keep minting fresh secrets
    # each restart) then create under flock.
    with _StoreLock(store):
        existing = _read_sidecar(sidecar)
        if existing is not None:
            return existing[:64]
        try:
            if os.path.lexists(sidecar):
                os.rename(sidecar, sidecar + ".bad-"
                          + uuid.uuid4().hex[:8])
        except OSError as e:
            record_failure("tool_loop.scope_secret", e)
            return _secrets_mod.token_bytes(32)
        secret = _secrets_mod.token_bytes(32)
        try:
            Path(store).parent.mkdir(
                parents=True, exist_ok=True)
            fd = os.open(sidecar,
                         os.O_WRONLY | os.O_CREAT
                         | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                _write_all(fd, secret)
                os.fsync(fd)
            finally:
                os.close(fd)
            _fsync_dir(sidecar)
            return secret
        except OSError as e:
            record_failure("tool_loop.scope_secret", e)
            # Another creator may have won outside the
            # lock: wait briefly for its write to land
            # rather than diverging with our own secret.
            for _ in range(50):
                existing = _read_sidecar(sidecar)
                if existing is not None:
                    return existing[:64]
                time.sleep(0.02)
            return secret


def _clean_notice(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    age = raw.get("age_s")
    if age is not None and (not isinstance(age, (int, float))
                            or age != age
                            or abs(age) == float("inf")
                            or age < 0):
        return None
    return {"id": str(raw.get("id") or "")[:128],
            "tool": str(raw.get("tool") or "")[:128],
            "status": str(raw.get("status") or "")[:64],
            "age_s": age,
            "outcome_unknown": bool(
                raw.get("outcome_unknown"))}


def _load_notice_store(force: bool = False) -> None:
    """Load persisted notices for the configured store.

    Caller holds _EXPIRED_NOTICES_LOCK. Switching store
    path isolates queues (previous store's notices never
    merge into or drain under the new store). Corrupt
    store is preserved aside and queues start empty
    with the failure named; a failed quarantine leaves
    the file and the next persist refuses to overwrite
    it (see _persist_notice_store). Entries are
    re-validated and re-capped, cap losses counted into
    dropped markers, dropped-only markers preserved.
    """
    global _EXPIRED_NOTICES_DROPPED
    store = _notice_store_path()
    if not store:
        return
    if _NOTICE_STORE_CURRENT != [store]:
        _EXPIRED_NOTICES.clear()
        _SCOPED_NOTICES.clear()
        _SCOPED_NOTICES_DROPPED.clear()
        _EXPIRED_NOTICES_DROPPED = 0
        _NOTICE_STORE_CURRENT[:] = [store]
        _NOTICE_STORE_LOADED.discard(store)
    if store in _NOTICE_STORE_LOADED and not force:
        return
    _NOTICE_STORE_LOADED.add(store)
    try:
        fd = os.open(store, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    except OSError as e:
        record_failure("tool_loop.notice_store_load", e)
        _NOTICE_STORE_LOADED.discard(store)
        return
    try:
        st = os.fstat(fd)
        if st.st_size > 1_000_000:
            raise ValueError("notice store oversize")
        raw = b""
        while len(raw) <= 1_000_000:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            raw += chunk
    except Exception as e:
        record_failure("tool_loop.notice_store_load", e)
        _NOTICE_STORE_LOADED.discard(store)
        return
    finally:
        os.close(fd)
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) \
                or data.get("schema") != 1:
            raise ValueError("notice store schema")
        legacy_raw = data.get("legacy") or []
        scoped_raw = data.get("scoped") or {}
        dropped_raw = data.get("scoped_dropped") or {}
        if not isinstance(legacy_raw, list) \
                or not isinstance(scoped_raw, dict) \
                or not isinstance(dropped_raw, dict) \
                or any(not isinstance(v, list)
                       for v in scoped_raw.values()):
            raise ValueError("notice store shape")
        legacy = [n for n in (_clean_notice(x)
                              for x in legacy_raw) if n]
        scoped = {}
        for key_str, queue_raw in scoped_raw.items():
            parts = str(key_str).split(".")
            if len(parts) != 3 or any(
                    not re.fullmatch(r"[0-9a-f]{64}", part)
                    for part in parts):
                continue
            scoped[tuple(parts)] = [
                n for n in (_clean_notice(x)
                            for x in queue_raw) if n]
    except Exception as e:
        record_failure("tool_loop.notice_store_corrupt", e)
        try:
            os.rename(store, store + ".corrupt-"
                      + uuid.uuid4().hex[:8])
            _fsync_dir(store)
        except OSError:
            # Corrupt file still in place: persist must
            # not overwrite it silently.
            _NOTICE_STORE_LOADED.discard(store)
            _NOTICE_STORE_CURRENT[:] = [store + ":corrupt"]
        return
    if force:
        # Disk is authoritative under the store lock
        # (multi-process drain/enqueue sync).
        _EXPIRED_NOTICES.clear()
        _SCOPED_NOTICES.clear()
        _SCOPED_NOTICES_DROPPED.clear()
        _EXPIRED_NOTICES_DROPPED = 0
    seen = {n["id"] for n in _EXPIRED_NOTICES}
    merged = list(_EXPIRED_NOTICES) + [
        n for n in legacy if n["id"] not in seen]
    overflow = len(merged) - _EXPIRED_NOTICES_CAP
    if overflow > 0:
        _EXPIRED_NOTICES_DROPPED += overflow
        merged = merged[overflow:]
    _EXPIRED_NOTICES[:] = merged
    dropped = data.get("legacy_dropped")
    if isinstance(dropped, int) and dropped > 0 \
            and not force:
        _EXPIRED_NOTICES_DROPPED += dropped
    elif isinstance(dropped, int) and dropped > 0:
        _EXPIRED_NOTICES_DROPPED = dropped
    for key, queue in scoped.items():
        if key not in _SCOPED_NOTICES and len(
                _SCOPED_NOTICES) >= _SCOPED_NOTICES_SCOPES_CAP:
            record_failure(
                "tool_loop.notice_store_load",
                RuntimeError(
                    "scoped notice scope cap on load; "
                    f"{len(queue)} notice(s) dropped"))
            continue
        existing_q = _SCOPED_NOTICES.setdefault(key, [])
        qseen = {n["id"] for n in existing_q}
        merged_q = existing_q + [
            n for n in queue if n["id"] not in qseen]
        qoverflow = len(merged_q) - _EXPIRED_NOTICES_CAP
        if qoverflow > 0:
            _SCOPED_NOTICES_DROPPED[key] = (
                _SCOPED_NOTICES_DROPPED.get(key, 0)
                + qoverflow)
            merged_q = merged_q[qoverflow:]
        _SCOPED_NOTICES[key] = merged_q
        d = dropped_raw.get(".".join(key))
        if isinstance(d, int) and d > 0:
            _SCOPED_NOTICES_DROPPED[key] = (
                d if force else
                _SCOPED_NOTICES_DROPPED.get(key, 0) + d)
    # Dropped-only markers survive load.
    for key_str, d in dropped_raw.items():
        parts = str(key_str).split(".")
        if len(parts) == 3 and isinstance(d, int) and d > 0 \
                and all(re.fullmatch(r"[0-9a-f]{64}", part)
                        for part in parts):
            key = tuple(parts)
            if key not in _SCOPED_NOTICES and len(
                    _SCOPED_NOTICES) < _SCOPED_NOTICES_SCOPES_CAP:
                _SCOPED_NOTICES[key] = []
                _SCOPED_NOTICES_DROPPED[key] = d


def _persist_notice_store() -> bool:
    """Atomically persist notice queues (0600).

    Caller holds _EXPIRED_NOTICES_LOCK. No store
    configured = process-local queues (named default,
    no surprise writes). Persist failure is named and
    the in-memory queues stay authoritative this run.
    """
    store = _notice_store_path()
    if not store:
        return True
    if _NOTICE_STORE_CURRENT == [store + ":corrupt"]:
        record_failure(
            "tool_loop.notice_store_persist",
            RuntimeError(
                "corrupt notice store not quarantined; "
                "refusing to overwrite"))
        return False
    data = {
        "schema": 1,
        "legacy": list(_EXPIRED_NOTICES),
        "legacy_dropped": _EXPIRED_NOTICES_DROPPED,
        "scoped": {".".join(k): list(v)
                   for k, v in _SCOPED_NOTICES.items()},
        "scoped_dropped": {".".join(k): v for k, v in
                           _SCOPED_NOTICES_DROPPED.items()},
    }
    tmp = store + ".tmp-" + uuid.uuid4().hex[:8]
    try:
        Path(store).parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT
                     | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            _write_all(fd, json.dumps(data).encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, store)
        _fsync_dir(store)
        return True
    except OSError as e:
        record_failure("tool_loop.notice_store_persist", e)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


@dataclass
class _ExpiredNotice:
    """Job-shaped expiry notice (metadata only). Rendered
    by _harvest_message's non-done branch via ``error``."""
    id: str
    tool: str
    error: str
    status: str = "expired"
    labels: dict = field(default_factory=dict)
    result: Any = None

#: Default max characters of a tool result shown to the model in one
#: observation (partner.tool_loop_observation_chars; 0 = no truncation).
#: Registered cap (slice 23); the renderer already treats 0 as
#: unlimited (``_limit <= 0`` returns the value whole).
_OBSERVATION_LIMIT = register_cap(
    "NM_AGENTS_TOOL_LOOP_OBSERVATION_LIMIT", 4000, area="agents",
    what="most chars of a tool result shown to the model in one observation (0 = unlimited)",
)
#: Bounded remainder store: full results behind truncated observations.
#: Keyed ``rem-<hex>``; oldest entries evicted past the cap so a long run
#: cannot grow memory without bound.  Registered cap (slice 23);
#: ``store_remainder`` already treats 0 as unlimited (``while limit > 0``).
_REMAINDER_LIMIT = register_cap(
    "NM_AGENTS_TOOL_LOOP_REMAINDER_LIMIT", 64, area="agents",
    what="most full results kept in the remainder store (0 = unlimited)",
)
_REMAINDER_STORE: dict[str, str] = {}
_REMAINDER_LOCK = threading.Lock()

#: A timeout never means "the tool stopped" — the tool may still finish
#: and change the world. Observations and results carry this marker so no
#: caller blind-replays a timed-out call.
OUTCOME_UNKNOWN_MARKER = "outcome_unknown"


def store_remainder(full_text: str, limit: int = _REMAINDER_LIMIT) -> str:
    """Retain a full result behind a truncated observation; returns its key.

    ``limit`` bounds the store (oldest evicted); 0 = unlimited.
    """
    key = f"rem-{uuid.uuid4().hex[:16]}"
    with _REMAINDER_LOCK:
        _REMAINDER_STORE[key] = full_text
        while limit > 0 and len(_REMAINDER_STORE) > limit:
            _REMAINDER_STORE.pop(next(iter(_REMAINDER_STORE)))
    return key


def retrieve_remainder(key: str) -> str | None:
    """Fetch a full result previously stored by :func:`store_remainder`."""
    with _REMAINDER_LOCK:
        return _REMAINDER_STORE.get(key)

#: The model emits tool calls as fenced JSON blocks. One or more per turn.
_TOOL_FENCE_RE = re.compile(
    r"```tool\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
#: Fallback: bare JSON object with a "tool" key. Matched with a
#: balanced-brace scanner (not a regex) so nested args survive.
_BARE_TOOL_START_RE = re.compile(
    r"\{\s*\"tool\"\s*:\s*\"[^\"]+\"\s*,", re.DOTALL)


@dataclass
class ToolCall:
    """One parsed tool invocation from the model."""
    name: str
    args: dict[str, Any]
    raw: str = ""


@dataclass
class ToolLoopTrace:
    """One loop iteration, for audit and debugging."""
    iteration: int
    model_text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    observations: list[str] = field(default_factory=list)
    #: Structured tool returns captured at execution time (never
    #: parsed back out of observation strings, which are prefixed
    #: and trace-truncated). Only card-producer-shaped septorch
    #: results are captured; see _invoke.
    structured_results: list[dict] = field(default_factory=list)
    latency_ms: float = 0.0


@dataclass
class ToolLoopResult:
    """What the loop produced."""
    answer: str
    tools_used: list[str] = field(default_factory=list)
    iterations: int = 0
    trace: list[ToolLoopTrace] = field(default_factory=list)
    #: True when the loop hit a budget or a failure and the answer is partial.
    degraded: bool = False
    degrade_note: str = ""
    model: str = ""
    ok: bool = True
    error: str = ""
    #: Correlation ids joining this turn to its request (Batch 2).
    request_id: str = ""
    run_id: str = ""


@dataclass
class ToolLoopEvent:
    """One lifecycle event, for live UIs and telemetry.

    ``kind`` is one of: ``turn_start``, ``turn_end``, ``tool_start``,
    ``tool_end``, ``stalled``, ``final``. Mirrors OpenAI Agents SDK
    lifecycle hooks / run_streamed(): the loop is observable while it
    runs, not just when it finishes.
    """
    kind: str
    iteration: int = 0
    tool_name: str = ""
    detail: str = ""
    at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "iteration": self.iteration,
                "tool": self.tool_name, "detail": self.detail, "at": self.at}


#: Default: how many times the same (tool, args) may repeat back-to-back
#: before the loop calls it a stall and degrades honestly instead of
#: burning budget (partner.tool_loop_stall_repeats; 0 = never stall-stop).
_STALL_REPEATS = 3


def _call_signature(call: "ToolCall") -> str:
    """Stable hash of (tool name, canonical args) for stall detection."""
    try:
        canon = json.dumps(call.args, sort_keys=True, default=str)
    except Exception as e:
        record_failure("tool_loop._call_signature", e)
        canon = str(call.args)
    return hashlib.sha256(f"{call.name}\n{canon}".encode()).hexdigest()[:16]


def _chat_idempotency_key(loop_ctx: dict[str, Any] | None,
                          call: "ToolCall") -> str:
    """Idempotency key for one tool call made under one inbound message.

    Scope = the chat + the platform message id, so a redelivered (or
    re-driven after a restart) message replays the recorded result of
    an identical call instead of re-applying its effect, while a
    distinct call — different tool or different args, in this message
    or any other — gets a different key and executes. No message id in
    ``loop_ctx`` → ``""`` (unkeyed): a key must never be invented from
    material that could collide two distinct effects. When loop_ctx
    carries no message id, a scope set on the contextvar by the
    runtime's message processing still applies.
    """
    from ...core.idempotency_keys import (
        derive_idempotency_key,
        scoped_idempotency_key,
    )

    if loop_ctx:
        chat_key = str(loop_ctx.get("chat_key") or "")
        message_id = str(loop_ctx.get("message_id") or "")
        if chat_key and message_id:
            return derive_idempotency_key(
                f"chat:{chat_key}:{message_id}", call.name, call.args)
    return scoped_idempotency_key(call.name, call.args)


def _scan_balanced(text: str, start: int) -> int:
    """Index just past the closing brace matching ``text[start] == '{'``.

    String-aware: braces inside "..." (with \\ escapes) don't count.
    Returns -1 when unbalanced.
    """
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return -1


def parse_tool_calls(text: str) -> list[ToolCall]:
    """Extract tool calls from model text. Never raises.

    Accepts fenced ```tool blocks (preferred) and bare {"tool": ...}
    JSON objects (fallback, balanced-brace scanned so nested args
    survive). Malformed JSON is skipped with the text preserved — the
    model sees the parse failure as feedback.
    """
    calls: list[ToolCall] = []
    seen_spans: list[tuple[int, int]] = []

    def _try_block(raw: str, span: tuple[int, int]) -> None:
        # Skip spans already captured by the fence matcher.
        if any(s <= span[0] and span[1] <= e for s, e in seen_spans):
            return
        raw = raw.strip()
        if not raw:
            return
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return
        name = data.get("tool")
        if not isinstance(name, str) or not name.strip():
            return
        args = data.get("args", {})
        if not isinstance(args, dict):
            return
        calls.append(ToolCall(name=name.strip(), args=args, raw=raw))
        seen_spans.append(span)

    text = text or ""
    for m in _TOOL_FENCE_RE.finditer(text):
        _try_block(m.group(1), m.span())
    for m in _BARE_TOOL_START_RE.finditer(text):
        end = _scan_balanced(text, m.start())
        if end == -1:
            continue
        _try_block(text[m.start():end], (m.start(), end))
    return calls


def _strip_tool_blocks(text: str) -> str:
    """Remove tool-call blocks, leaving the model's prose (final answer)."""
    text = _TOOL_FENCE_RE.sub("", text or "")
    # Only strip bare blocks that parsed as tool calls (balanced scan).
    out: list[str] = []
    pos = 0
    for m in _BARE_TOOL_START_RE.finditer(text):
        end = _scan_balanced(text, m.start())
        if end == -1:
            continue
        raw = text[m.start():end]
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and isinstance(data.get("tool"), str):
            out.append(text[pos:m.start()])
            pos = end
    out.append(text[pos:])
    return "".join(out).strip()


_SYSTEM_TEMPLATE = """\
You are Devon, a capable personal AI with real tools at your disposal. You \
understand plain language and use your tools to get things done — you never \
pretend to have done something you haven't, and you never describe a tool \
result you didn't actually get.

You have {n_tools} tools available:

{tool_listing}

How to work:
- Think step by step about what the user wants.
- When you need a tool, emit a fenced block like this:

```tool
{{"tool": "tool_name", "args": {{"param": "value"}}}}
```

- You may emit multiple tool calls in one turn; they run in order.
- After each turn, you receive the tool results as observations. Reflect on \
them, then either call more tools or answer.
- When you are done and have what you need, reply directly to the user in \
your own voice. No tool block means your text IS the final answer.
- If a tool fails, say what failed honestly — never fake success, never \
invent a result.
- Keep args exactly as the schema describes. Unknown tools or bad args \
waste everyone's time.
{persona_extra}\
"""


class ToolCallingLoop:
    """The brain's tool-calling loop. One instance per brain; run() per turn.

    ``llm`` is the Brain (nomorals/llm/brain.py) — anything with a
    ``chat(messages, ...)`` method returning an LLMResponse works.
    ``registry`` is the ToolRegistry.
    """

    def __init__(
        self,
        llm: Any,
        registry: Any,
        *,
        max_iterations: int = 0,
        tool_timeout_s: float = 90.0,
        total_timeout_s: float = 300.0,
        max_tool_calls_per_turn: int = 0,
        on_event: Callable[[ToolLoopEvent], None] | None = None,
        parallel_per_turn: bool = False,
        isolated_tools: Any | None = None,
        park_after_s: float = 5.0,
        listing_limit: int = 40,
        observation_chars: int = _OBSERVATION_LIMIT,
        stall_repeats: int = _STALL_REPEATS,
        model_timeout_s: float = 120.0,
        remainder_limit: int = _REMAINDER_LIMIT,
    ) -> None:
        # Caps are user-configurable with 0 = unlimited (the default
        # for iterations/calls — partner.tool_loop_* settings, wired
        # by the brain). Timeouts keep sane defaults; 0 waits forever.
        self.llm = llm
        self.registry = registry
        self.max_iterations = max(0, int(max_iterations))
        self.tool_timeout_s = max(0.0, float(tool_timeout_s))
        self.total_timeout_s = max(0.0, float(total_timeout_s))
        self.max_tool_calls_per_turn = max(0, int(max_tool_calls_per_turn))
        #: Ranked prompt-listing size; 0 = unlimited.
        self.listing_limit = max(0, int(listing_limit))
        #: Observation truncation; 0 = no truncation.
        self.observation_chars = max(0, int(observation_chars))
        #: Stall detection repeats; 0 = never stall-stop.
        self.stall_repeats = max(0, int(stall_repeats))
        #: Per-iteration model-call timeout cap; 0 = no cap beyond total.
        self.model_timeout_s = max(0.0, float(model_timeout_s))
        #: Bounded remainder store size; 0 = unlimited.
        self.remainder_limit = max(0, int(remainder_limit))
        #: Grace period before a slow tool call parks as a background job.
        #: Fast tools return inline (unchanged behavior); slower ones keep
        #: running with heartbeats while the loop moves on. This is a
        #: latency optimization, not a timeout — nothing is abandoned or
        #: marked failed at this boundary.
        self.park_after_s = max(0.0, float(park_after_s))
        #: Background jobs for tool calls — shared process-wide so parked
        #: jobs stay visible for debugging across loop instances.
        self._jobs = shared_registry()
        #: Lifecycle hook — called with a ToolLoopEvent for turn/tool/final
        #: transitions. Never allowed to break the loop.
        self.on_event = on_event
        #: When True, a turn's tool calls execute concurrently as background
        #: jobs (smolagents ToolCallingAgent style) instead of sequentially.
        self.parallel_per_turn = bool(parallel_per_turn)
        #: Tools that run in an ISOLATED CHILD PROCESS (see
        #: :mod:`nomorals.core.process_isolation`) instead of the
        #: thread pool, so a timeout SIGKILLs them — forcible
        #: termination with a KNOWN outcome (dead), never unknown.
        #: A tool is isolated when its name is here OR its spec
        #: metadata sets ``process_isolated=True``. Thread-based
        #: tools keep cooperative cancellation + unknown-outcome
        #: recording (unchanged).
        self.isolated_tools: frozenset[str] = frozenset(
            isolated_tools or ())
        #: Timed-out calls whose tool may still finish: call signature →
        #: record. :meth:`reconcile_unknown` surfaces late completions so
        #: the loop never blind-replays them.
        self._unknown_outcomes: dict[str, dict[str, Any]] = {}
        self._unknown_lock = threading.Lock()

    def unknown_outcomes(self) -> list[dict[str, Any]]:
        """Timed-out calls still unresolved (outcome unknown)."""
        with self._unknown_lock:
            return [dict(v) for v in self._unknown_outcomes.values()]

    def reconcile_unknown(self) -> list[dict[str, Any]]:
        """Collect late completions of timed-out calls.

        Returns one record per newly finished call (with its result
        text); still-running calls stay in :meth:`unknown_outcomes`.
        """
        done: list[dict[str, Any]] = []
        with self._unknown_lock:
            for sig, rec in list(self._unknown_outcomes.items()):
                fut = rec.get("_future")
                try:
                    finished = bool(fut is not None and fut.done())
                except Exception as e:
                    record_failure("tool_loop.ToolCallingLoop.reconcile_unknown", e)
                    finished = False
                if not finished:
                    continue
                try:
                    rec["result"] = str(fut.result(timeout=0))
                    rec["status"] = "completed_late"
                except Exception as exc:  # noqa: BLE001 - late failure is data
                    rec["result"] = f"[late error] {exc}"
                    rec["status"] = "failed_late"
                rec.pop("_future", None)
                done.append({k: v for k, v in rec.items()
                             if not k.startswith("_")})
                del self._unknown_outcomes[sig]
        return done

    def _harvest_message(self, job) -> str:
        """Surface a harvested background job's result to the model."""
        tag = f"[background job {job.id}]"
        if job.labels.get("run_id"):
            tag += f" (run {job.labels['run_id']})"
        if job.status == "done":
            return f"{tag} tool '{job.tool}' finished:\n{job.result}"
        if job.status == "failed":
            return f"{tag} tool '{job.tool}' failed: {job.error}"
        # presumed-dead: honest UNKNOWN text on job.error;
        # a late finish renders explicitly, never hidden.
        if getattr(job, "late_result", False):
            if job.result is not None:
                return (f"{tag} tool '{job.tool}': {job.error}"
                        f"\nLate result (arrived after the "
                        f"presumed-dead verdict):\n{job.result}")
            return (f"{tag} tool '{job.tool}': {job.error}"
                    " (late finish recorded above)")
        return f"{tag} tool '{job.tool}': {job.error}"

    def _register_unknown(self, call: ToolCall, fut: Any) -> None:
        with self._unknown_lock:
            self._unknown_outcomes[_call_signature(call)] = {
                "tool": call.name,
                "args": dict(call.args),
                "status": OUTCOME_UNKNOWN_MARKER,
                "started_at": time.time(),
                "_future": fut,
            }

    def _unknown_message(self, call: ToolCall) -> str:
        return (
            f"[tool error] '{call.name}' timed out after "
            f"{self.tool_timeout_s:.0f}s. Outcome UNKNOWN "
            f"({OUTCOME_UNKNOWN_MARKER}): "
            f"the tool may still finish — do not retry blindly; "
            f"reconcile via unknown_outcomes() before re-issuing."
        )

    def _emit(self, kind: str, iteration: int = 0, tool_name: str = "",
              detail: str = "") -> None:
        """Fire a lifecycle event. Never raises."""
        if self.on_event is None:
            return
        try:
            self.on_event(ToolLoopEvent(
                kind=kind, iteration=iteration, tool_name=tool_name,
                detail=detail))
        except Exception as e:
            record_failure("tool_loop.ToolCallingLoop._emit", e)
            _log.debug("tool loop event hook failed", exc_info=True)

    def _tool_listing(
        self,
        capabilities: Any = None,
        query: str = "",
    ) -> str:
        """Tool list for the prompt, filtered to what the actor may use.

        Ranked by relevance to the query (top ``listing_limit``,
        default 40; 0 = unlimited) instead of dumping all
        400+ tools — saves ~20k tokens per turn. The full-set view (no
        query, or ranking unavailable/empty) comes from the registry's
        grouped_listing (doc 18 P6; consumed since public-surface
        fix 5): tools grouped by actual state — known down · rejected
        unless authority · requires a resource/lease · available now —
        with each ToolSpec's cancellation mechanism and lease
        declarations on the line, so what a spec declares is what the
        brain sees. Falls back to the flat listing when grouping is
        unavailable.

        A textless turn (a photo/video sent on its own) carries no
        ranking query — and the full grouped listing does NOT fit the
        serving window: 814 tools run to ~315k chars (~78k tokens
        against the 8192-token default window, measured 2026-12-02).
        The fit cannot drop the system prompt ("sacred"), so the
        input_size guardrail blocks the call on iteration 1 — the
        live ``/trendops apply roadster`` + 1s-video failure. An
        empty query therefore ranks the neutral core instead of
        dumping the full set: bounded, core tools always visible,
        and the model asks ``tools_list`` for the rest.
        """
        if self.registry is None:
            # A context built without tools (with_tools=False) is a
            # legitimate no-tools turn, not a crash: the loop still
            # answers, it just has nothing to call. Previously this
            # fell through ranked/grouped (AttributeError, caught) to
            # prompt_listing (unguarded) and killed the whole loop,
            # forcing the brain's single-shot fallback every turn.
            return "(no tools available to you in this context)"
        if not query or not query.strip():
            query = "general"
        if query:
            try:
                ranked = self.registry.ranked_listing(
                    query, capabilities=capabilities,
                    limit=(self.listing_limit or 10 ** 9))
                if ranked.strip():
                    return ranked
            except (AttributeError, TypeError) as e:
                record_failure("tool_loop.ToolCallingLoop._tool_listing", e)
        listing = ""
        try:
            listing = self.registry.grouped_listing(
                capabilities=capabilities)
        except TypeError:
            try:
                listing = self.registry.grouped_listing()
            except Exception:  # noqa: BLE001 - fall to the flat listing
                listing = ""
        except AttributeError as e:
            record_failure("tool_loop.ToolCallingLoop._tool_listing", e)
        if not listing.strip():
            try:
                listing = self.registry.prompt_listing(
                    capabilities=capabilities)
            except TypeError:
                try:
                    listing = self.registry.prompt_listing()
                except Exception:  # noqa: BLE001 - no listing surface
                    listing = ""
            except Exception:  # noqa: BLE001 - no listing surface
                listing = ""
        if not listing.strip():
            return "(no tools available to you in this context)"
        return listing

    def _system_prompt(
        self,
        *,
        capabilities: Any = None,
        persona_extra: str = "",
        query: str = "",
        actor: str = "owner",
        context: Any = None,
    ) -> str:
        listing = self._tool_listing(capabilities, query)
        n = listing.count("\n- ") + (1 if listing.strip() else 0)
        # Embodiment (owner 2026-11-25): the model gets the body —
        # identity, live catalog/tools/organs/state — not a name
        # line. One shared organ renders it for every surface;
        # restricted actors get the public shape only.
        body = ""
        try:
            from ..embodiment import body_block
            body = body_block(context, self.registry, actor=actor)
        except Exception:  # noqa: BLE001 — body never breaks a turn
            body = ""
        extra = "\n\n".join(
            part for part in (body, persona_extra.strip()) if part)
        return _SYSTEM_TEMPLATE.format(
            n_tools=n,
            tool_listing=listing,
            persona_extra=(extra.rstrip() + "\n" if extra else ""),
        )

    def _invoke(
        self,
        call: ToolCall,
        *,
        actor: str,
        capabilities: Any = None,
        loop_ctx: dict[str, Any] | None = None,
        _structured_sink: list | None = None,
    ) -> str:
        """Run one tool call synchronously. Never raises — failures are text.

        This is the job-free core: :meth:`_execute` runs it inside a
        background job, and parallel per-turn mode gives each call its
        own job.
        """
        spec = None
        try:
            spec = self.registry.get(call.name)
        except Exception as e:
            record_failure("tool_loop.ToolCallingLoop._invoke", e)
        if spec is None:
            names = []
            try:
                names = self.registry.names()
            except Exception as e:
                record_failure("tool_loop.ToolCallingLoop._invoke:511", e)
            hint = ""
            # Honest, useful: suggest the closest name when it's a near-miss.
            close = difflib.get_close_matches(call.name, names, n=1, cutoff=0.7)
            if close:
                hint = f" Did you mean '{close[0]}'?"
            return (f"[tool error] unknown tool '{call.name}'.{hint} "
                    f"Use only tools from the list.")

        # Loop context (platform, chat, owner identity) rides a
        # PER-CALL copy of the registry's context, never the shared
        # one (profile-runtime Track B, item 9): mutating
        # ``registry.context`` let concurrent chats overwrite each
        # other's turn context, so a tool reading ``ctx.loop_ctx``
        # could observe another chat's chat_key/sender_id. The copy
        # shares everything else (db, bus, router, grants); only
        # loop_ctx differs, and only for this call.
        call_context = None
        ctx = getattr(self.registry, "context", None)
        if ctx is not None and loop_ctx:
            try:
                import copy
                call_context = copy.copy(ctx)
                call_context.loop_ctx = dict(loop_ctx)
            except Exception as e:
                record_failure("tool_loop.ToolCallingLoop._invoke:527", e)
                call_context = None

        # Social gate: code-enforced, not prompt-only. For non-owner actors,
        # social-adjacent tools go through the grant check BEFORE the
        # registry. The registry's capability enforcement is the second
        # layer; this is the social-specific first layer.
        #
        # Group admins get admin tools in groups where they hold status:
        # the sender's role is resolved per-group (cached 60s), and the
        # grant reflects it. Owner bypass is unchanged.
        if actor != "owner" and (
            call.name.startswith(
                ("social_", "telegram_", "tgbot_", "whatsapp_", "game_",
                 "memory_")
            ) or call.name in ("games",)
        ):
            try:
                from ...partner.group_roles import resolve_group_role
                from ...partner.social_gate import check_tool_call, grant_for
                ctx = loop_ctx or {}
                chat_kind = ctx.get("chat_kind", "dm")
                group_role = "member"
                # Only resolve roles for group chats — DMs don't have roles
                if chat_kind == "group":
                    platform = ctx.get("platform", "")
                    chat_key = ctx.get("chat_key", "")
                    sender_id = ctx.get("sender_id", "")
                    if platform and chat_key and sender_id:
                        try:
                            from ...tools.social import get_gateway
                            gateway = get_gateway()
                            adapter = None
                            if gateway is not None:
                                adapters = getattr(gateway, "adapters", {})
                                adapter = adapters.get(platform)
                            if adapter is not None:
                                group_role = resolve_group_role(
                                    platform, adapter, chat_key, sender_id)
                        except Exception as e:
                            record_failure("tool_loop.ToolCallingLoop._invoke:566", e) # fail closed → member
                grant = grant_for(is_owner=False, chat_kind=chat_kind,
                                  group_role=group_role)
                allowed, reason = check_tool_call(call.name, grant=grant)
                if not allowed:
                    return f"[denied] {reason}"
            except Exception as e:
                record_failure("tool_loop.ToolCallingLoop._invoke:573", e)
                return "[denied] social gate unavailable"

        def _run() -> Any:
            kwargs: dict[str, Any] = {"capabilities": capabilities} \
                if capabilities is not None else {}
            tool_args = dict(call.args)
            key = _chat_idempotency_key(loop_ctx, call)
            if key:
                # Caller-derived key wins over any model-supplied one:
                # the model must not choose the replay identity of its
                # own effects.
                tool_args["idempotency_key"] = key
            if call_context is not None and "context" not in tool_args:
                kwargs["context"] = call_context
            return self.registry.call(
                call.name, actor=actor, **kwargs, **tool_args)

        # Outcome is Ok/Err — unwrap honestly.
        try:
            outcome = _run()
        except Exception as exc:  # noqa: BLE001
            self._note_tool_weakness(call.name, f"crashed: {exc}")
            return f"[tool error] '{call.name}' crashed: {exc}"
        try:
            if hasattr(outcome, "ok") and outcome.ok:
                value = outcome.value if hasattr(outcome, "value") else outcome
                # Structured provenance: capture the raw return
                # before rendering/truncation, but ONLY a real
                # septorch card result: ok, non-internal action,
                # non-empty ux lines, <=8 buttons. Model text and
                # other tools (even identically shaped) never
                # enter the sink. Projection only (action/ok/
                # real_money/ux), size-checked encoded, JSON-pure
                # deep copy. Sealed sink: parked jobs completing
                # after the turn drop capture (named), never
                # mutate a returned trace or another chat.
                if _structured_sink is not None                         and not _structured_sink.get("sealed")                         and call.name == "septorch"                         and isinstance(value, dict)                         and value.get("ok") is True                         and isinstance(value.get("action"), str)                         and value["action"] not in {
                            "ux_plan", "ux_tap_host", "tap",
                            "ux_activate", "ux_deactivate",
                            "link_begin", "link_redeem",
                            "link_status", "link_unlink",
                            "link_restamp"}                         and isinstance(value.get("ux"), dict)                         and value.get("real_money") is False:
                    _ux = value["ux"]
                    _lines = _ux.get("lines")
                    _btns = _ux.get("buttons") or []
                    if isinstance(_lines, list) and _lines                             and all(isinstance(x, str)
                                    for x in _lines)                             and isinstance(_btns, list)                             and len(_btns) <= 8 and all(
                                isinstance(b, dict)
                                and b.get("id")
                                and isinstance(
                                    b.get("payload"), dict)
                                for b in _btns):
                        try:
                            _proj = {
                                "action": value["action"],
                                "ok": True,
                                "real_money": False,
                                "ux": _ux}
                            _enc = json.dumps(_proj)
                            if len(_enc.encode()) <= 32768:
                                _entries = _structured_sink[
                                    "entries"]
                                _entries.append({
                                    "tool": call.name,
                                    "stamp": dict(
                                        _structured_sink.get(
                                            "stamp") or {}),
                                    "value": json.loads(_enc)})
                                del _entries[:-4]
                        except Exception as e:
                            record_failure(
                                "tool_loop.structured_capture", e)
                text = self._render_value(value, 0, self.observation_chars,
                                          self.remainder_limit)
                return f"[tool ok] '{call.name}' returned:\n{text}"
            err = getattr(outcome, "error", outcome)
            msg = getattr(err, "message", str(err)) if err is not None else "unknown error"
            denied = "denied" in str(msg).lower() or "capability" in str(msg).lower()
            tag = "denied" if denied else "failed"
            if not denied:
                self._note_tool_weakness(call.name, msg)
            return (f"[tool {tag}] '{call.name}': {msg} — "
                    f"{'you lack permission for this tool.' if denied else 'adapt or report honestly.'}")
        except Exception as exc:  # noqa: BLE001
            return f"[tool error] '{call.name}' result unreadable: {exc}"

    @staticmethod
    def _scope_hash(kind: str, value: Any) -> str:
        return _hmac.new(
            _scope_secret(),
            f"parked-scope:{kind}:{value or ''}".encode(),
            hashlib.sha256).hexdigest()

    @staticmethod
    def _norm_sender(value: Any) -> str:
        # WhatsApp forms: bare / phone JID / device-suffixed
        # are one sender (ux_host.actor_for parity).
        return str(value or "").strip().split(
            "@", 1)[0].split(":", 1)[0].strip()

    def _job_labels(self, actor: str = "",
                    loop_ctx: dict[str, Any] | None = None,
                    ) -> dict[str, str]:
        """Labels tying a job to its run AND harvest scope.

        Parked results harvest on a later turn from a
        process-wide registry: owner-only filtering handed
        one chat's result to whichever chat ran next. Scope
        is chat + normalized sender (+platform), HMAC'd.
        Fail closed: partial identity (chat or sender
        missing) or shared/anonymous sender gets an
        unscoped label that harvest never matches — result
        stays listed until legacy expiry, never leaked.

        Console identity: the local/console operator seat
        often carries no sender_id (or a spelling like
        "console"/"owner") and a chat key of ""/"console"/
        "local:console". When the HOST asserts owner
        identity (``owner_identity is True`` — brain-built
        loop_ctx, never a sender claim) on a DM-kind
        local/console seat, those spellings canonicalize
        to one operator scope so a job parked on one
        console turn harvests on the next. Without the
        host assertion, or in a group/channel kind, no
        operator scope is minted. Console scope never
        merges with the owner's WhatsApp/Telegram scope.
        Actor tier flips for the same person, so it never
        scopes a real chat+sender job.

        Person preference: a host-stamped ``person_id``
        (gateway identity store; brain copies it into
        loop_ctx, forged meta is stripped upstream)
        replaces the sender component, so the same person
        keeps one scope when their sender form changes
        (LID vs phone JID) inside the same chat. Chat
        still binds exactly: person scope never harvests
        across chats, and console operator scope is
        unchanged (never merged with a person scope).
        Malformed person_id falls back to sender scope.
        Harvest dual-collects the legacy sender scope so
        jobs parked before person_id existed still land.
        """
        try:
            from ...core.correlation import current_correlation
            run_id = current_correlation().get("run_id", "") or ""
        except Exception as e:
            record_failure("tool_loop.ToolCallingLoop._job_labels", e)
            run_id = ""
        ctx = loop_ctx or {}
        chat = str(ctx.get("chat_key") or "").strip()
        sender = self._norm_sender(ctx.get("sender_id"))
        platform = str(ctx.get("platform") or "").strip().lower()
        kind = str(ctx.get("chat_kind") or "").strip().lower()
        if platform in {"local", "console"}:
            # Kind ALLOWLIST (breaker): brain owner_identity
            # is chat-level; unknown/broadcast/group kinds
            # are outsider audiences, never operator seat.
            # "" is allowed only as the unset-kind console
            # form, and a present private_audience must be
            # True. Shared/anonymous senders never scope.
            if kind not in {"dm", "private", ""}                     or sender in _SHARED_SENDER_IDS                     or ("private_audience" in ctx
                        and ctx.get("private_audience")
                        is not True):
                return {"owner": "loop", "run_id": run_id,
                        "chat_scope": "unscoped",
                        "sender_scope": "unscoped",
                        "actor_scope": "unscoped"}
            if sender.lower() in {"", "console", "owner",
                                    "local", "operator"}:
                if ctx.get("owner_identity") is not True:
                    # Operator spellings without the host
                    # assertion mint no scope at all.
                    return {"owner": "loop",
                            "run_id": run_id,
                            "chat_scope": "unscoped",
                            "sender_scope": "unscoped",
                            "actor_scope": "unscoped"}
                canon_chat = self._canon_console_chat(chat)
                return {"owner": "loop", "run_id": run_id,
                        "chat_scope": self._scope_hash(
                            "chat", f"console:{canon_chat}"),
                        "sender_scope": self._scope_hash(
                            "sender", "console:operator"),
                        "actor_scope": self._scope_hash(
                            "actor", "")}
            # Real sender id on the local seat: normal
            # chat+sender scope below (consistent across
            # turns, never the canonical operator scope).
        if not chat or not sender or sender in _SHARED_SENDER_IDS:
            return {"owner": "loop", "run_id": run_id,
                    "chat_scope": "unscoped",
                    "sender_scope": "unscoped",
                    "actor_scope": "unscoped"}
        person = ctx.get("person_id")
        if isinstance(person, str) \
                and _PERSON_ID_RE.match(person.strip()) \
                and person.strip() not in _SHARED_SENDER_IDS:
            sender_label = f"person:{person.strip()}"
        else:
            sender_label = f"{platform}:{sender}"
        # Audience binds: a job parked in a private
        # context must not harvest into a group audience
        # (kind/private flip or chat_key reuse).
        audience = ctx.get("_audience_label")
        if audience is None:
            private = ctx.get("private_audience")
            audience = (
                f"{kind or 'unknown'}:"
                f"{'private' if private is True else 'shared' if private is False else 'unknown'}")
        chat_label = f"{platform}:{chat}:{audience}" \
            if audience else f"{platform}:{chat}"
        return {"owner": "loop", "run_id": run_id,
                "chat_scope": self._scope_hash(
                    "chat", chat_label),
                "sender_scope": self._scope_hash(
                    "sender", sender_label),
                "actor_scope": self._scope_hash(
                    "actor", "")}

    def _scope_variants(
            self, actor: str = "",
            loop_ctx: dict[str, Any] | None = None,
            ) -> list[dict[str, str]]:
        """Primary scope + legacy sender-scope variant.

        When person preference changed the sender
        component, jobs/notices parked under the plain
        platform:sender scope must still harvest/drain
        on this turn (same chat, same sender — the
        variant is derived from this turn's own sender,
        never from a claim about another person).
        """
        primary = self._job_labels(actor, loop_ctx)
        variants = [primary]
        ctx = dict(loop_ctx or {})
        # Legacy dual-collect only in a private audience:
        # a group turn never collects pre-person-scope
        # jobs/notices (shared/recycled sender guard).
        private = (
            ctx.get("private_audience") is True
            or str(ctx.get("chat_kind") or "").strip()
            .lower() in {"dm", "private"})
        if ctx.get("person_id") and private:
            legacy_ctx = dict(ctx, person_id="")
            legacy = self._job_labels(actor, legacy_ctx)
            if legacy != primary \
                    and legacy["chat_scope"] != "unscoped":
                variants.append(legacy)
        if private:
            # Pre-audience-binding labels (same chat and
            # sender/person, no audience component).
            old_ctx = dict(ctx, _audience_label="")
            old = self._job_labels(actor, old_ctx)
            if old not in variants \
                    and old["chat_scope"] != "unscoped":
                variants.append(old)
            if ctx.get("person_id"):
                old_legacy = self._job_labels(
                    actor, dict(old_ctx, person_id=""))
                if old_legacy not in variants \
                        and old_legacy["chat_scope"] \
                        != "unscoped":
                    variants.append(old_legacy)
        return variants

    @staticmethod
    def _ttl_or_zero(fn_name: str) -> float:
        try:
            from ...core import jobs as _jobs_mod
            ttl = float(getattr(_jobs_mod, fn_name)())
        except Exception as e:
            record_failure(f"tool_loop.{fn_name}", e)
            return 0.0  # fail closed: never expire on error
        if ttl != ttl or abs(ttl) == float("inf") or ttl < 0:
            record_failure(
                f"tool_loop.{fn_name}",
                ValueError(f"invalid ttl {ttl!r}; expiry off"))
            return 0.0
        return ttl

    @staticmethod
    def _legacy_ttl_s() -> float:
        return ToolCallingLoop._ttl_or_zero(
            "terminal_job_ttl_s")

    @staticmethod
    def _scoped_ttl_s() -> float:
        return ToolCallingLoop._ttl_or_zero(
            "scoped_job_ttl_s")

    def _settle_presumed_dead(self) -> None:
        settle = getattr(self._jobs, "settle_presumed_dead",
                         None)
        if settle is None:
            return
        try:
            settle()
        except Exception as e:
            record_failure("tool_loop.settle_presumed", e)

    def _expire_legacy_parked(self) -> list[dict[str, Any]]:
        """Expire terminal parked loop jobs by retention class.

        Legacy/unscoped (can never harvest): terminal TTL,
        metadata notice to the console operator only.
        Scoped uncollected: scoped TTL (default 7d — owner
        may return), metadata notice queued for that exact
        chat+sender scope only. Collected (already surfaced
        once): scoped TTL, silent — no second notice.
        Running and unsettled presumed-dead never expire;
        every call first drives presumed-dead settle so a
        never-finishing worker eventually enters retention
        with outcome UNKNOWN named. Notices carry
        id/tool/status/age only, never result/error/args.
        """
        expire = getattr(self._jobs, "expire_terminal", None)
        if expire is None:
            return []
        legacy_ttl = self._legacy_ttl_s()
        scoped_ttl = self._scoped_ttl_s()
        if legacy_ttl > 0 or scoped_ttl > 0:
            self._settle_presumed_dead()
        notices: list[dict[str, Any]] = []

        def _is_scoped(snap: dict[str, Any]) -> bool:
            labels = snap.get("labels") or {}
            return bool(
                labels.get("chat_scope")
                and labels.get("chat_scope") != "unscoped"
                and labels.get("sender_scope")
                and labels.get("sender_scope") != "unscoped"
                and labels.get("actor_scope")
                == self._scope_hash("actor", ""))

        def _legacy(snap: dict[str, Any]) -> bool:
            labels = snap.get("labels") or {}
            return (labels.get("owner") == "loop"
                    and not snap.get("collected")
                    and not _is_scoped(snap))

        def _scoped(snap: dict[str, Any]) -> bool:
            labels = snap.get("labels") or {}
            return (labels.get("owner") == "loop"
                    and _is_scoped(snap))

        def _collected(snap: dict[str, Any]) -> bool:
            labels = snap.get("labels") or {}
            return (labels.get("owner") == "loop"
                    and bool(snap.get("collected")))

        def _notice(d: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": str(d.get("id") or ""),
                "tool": str(d.get("tool") or ""),
                "status": str(d.get("status") or ""),
                "age_s": d.get("age_s"),
                "outcome_unknown": bool(
                    d.get("outcome_unknown")
                    or d.get("status") == "presumed-dead"),
                "chat_scope": d.get("chat_scope"),
                "sender_scope": d.get("sender_scope"),
                "actor_scope": d.get("actor_scope"),
            }

        try:
            if legacy_ttl > 0:
                dropped = expire(ttl_s=legacy_ttl,
                                 predicate=_legacy)
                legacy_notices = []
                for d in dropped:
                    _n = _notice(d)
                    for _h in ("chat_scope", "sender_scope",
                               "actor_scope"):
                        _n.pop(_h, None)
                    legacy_notices.append(_n)
                notices.extend(legacy_notices)
                if legacy_notices:
                    global _EXPIRED_NOTICES_DROPPED
                    with _EXPIRED_NOTICES_LOCK:
                        _load_notice_store()
                        _EXPIRED_NOTICES.extend(legacy_notices)
                        overflow = (len(_EXPIRED_NOTICES)
                                    - _EXPIRED_NOTICES_CAP)
                        if overflow > 0:
                            _EXPIRED_NOTICES_DROPPED += overflow
                            del _EXPIRED_NOTICES[:overflow]
                        _persist_notice_store()
            if scoped_ttl > 0:
                dropped = expire(ttl_s=scoped_ttl,
                                 predicate=_scoped,
                                 route_scopes=True)
                for d in dropped:
                    if d.get("collected"):
                        continue  # already surfaced once
                    n = _notice(d)
                    notices.append(n)
                    key = (n["chat_scope"], n["sender_scope"],
                           n["actor_scope"])
                    for _h in ("chat_scope", "sender_scope",
                               "actor_scope"):
                        n.pop(_h, None)
                    with _EXPIRED_NOTICES_LOCK:
                        _load_notice_store()
                        if (key not in _SCOPED_NOTICES
                                and len(_SCOPED_NOTICES)
                                >= _SCOPED_NOTICES_SCOPES_CAP):
                            # Bound scope growth: oldest scope
                            # queue falls off (named in report;
                            # its owner gets no marker — the
                            # queue itself is gone).
                            _oldest = next(
                                iter(_SCOPED_NOTICES))
                            record_failure(
                                "tool_loop.scoped_notices",
                                RuntimeError(
                                    "scoped notice scope cap; "
                                    f"{len(_SCOPED_NOTICES[_oldest])}"
                                    " notice(s) evicted"))
                            _SCOPED_NOTICES.pop(_oldest)
                            _SCOPED_NOTICES_DROPPED.pop(
                                _oldest, None)
                        queue = _SCOPED_NOTICES.setdefault(
                            key, [])
                        queue.append(n)
                        overflow = (len(queue)
                                    - _EXPIRED_NOTICES_CAP)
                        if overflow > 0:
                            _SCOPED_NOTICES_DROPPED[key] = (
                                _SCOPED_NOTICES_DROPPED.get(
                                    key, 0) + overflow)
                            del queue[:overflow]
                        _persist_notice_store()
            # Collected legacy/unscoped: silent retention
            # at the scoped horizon (already surfaced),
            # independent of the scoped TTL switch.
            expire(ttl_s=scoped_ttl or 7 * 86400.0,
                   predicate=lambda snap: (
                       _collected(snap)
                       and not _is_scoped(snap)))
        except Exception as e:
            record_failure("tool_loop.expire_legacy", e)
            return notices
        return notices

    @staticmethod
    def _canon_console_chat(chat: str) -> str:
        canon = chat
        for _pfx in ("local:", "console:"):
            if canon.lower().startswith(_pfx):
                canon = canon[len(_pfx):]
                break
        if canon.lower() in {"", "console", "owner",
                              "local"}:
            return "console"
        return canon

    @classmethod
    def _is_console_seat(
            cls, loop_ctx: dict[str, Any] | None) -> bool:
        """Canonical operator seat only (breaker): notice
        drain is bound to this chat, not any local chat."""
        ctx = loop_ctx or {}
        platform = str(ctx.get("platform") or "").strip().lower()
        kind = str(ctx.get("chat_kind") or "").strip().lower()
        sender = cls._norm_sender(ctx.get("sender_id"))
        return (platform in {"local", "console"}
                and ctx.get("owner_identity") is True
                and kind in {"dm", "private", ""}
                and ("private_audience" not in ctx
                     or ctx.get("private_audience") is True)
                and sender.lower() in {"", "console",
                                       "owner", "local",
                                       "operator"}
                and cls._canon_console_chat(
                    str(ctx.get("chat_key") or "").strip())
                == "console")

    def _drain_expired_notices(
            self, scope: dict[str, str] | None = None) -> list:
        """Notice pseudo-jobs exactly once, metadata only.

        Console seat drains legacy/unscoped notices; any
        scoped harvest drains only its own scope queue.
        """
        global _EXPIRED_NOTICES_DROPPED
        store = _notice_store_path()
        with _StoreLock(store), _EXPIRED_NOTICES_LOCK:
            # Disk authoritative when a store is set:
            # another process may have drained/enqueued.
            _load_notice_store(force=bool(store))
            if scope is None:
                notices = list(_EXPIRED_NOTICES)
                _EXPIRED_NOTICES.clear()
                dropped = _EXPIRED_NOTICES_DROPPED
                _EXPIRED_NOTICES_DROPPED = 0
            else:
                key = (scope.get("chat_scope"),
                       scope.get("sender_scope"),
                       scope.get("actor_scope"))
                notices = _SCOPED_NOTICES.pop(key, [])
                dropped = _SCOPED_NOTICES_DROPPED.pop(key, 0)
            if (notices or dropped) and store \
                    and not _persist_notice_store():
                # Withhold delivery: returning notices
                # whose removal did not persist would
                # redeliver them after restart. Requeue
                # in memory; a later drain retries.
                if scope is None:
                    _EXPIRED_NOTICES[:0] = notices
                    _EXPIRED_NOTICES_DROPPED += dropped
                else:
                    _SCOPED_NOTICES.setdefault(
                        key, [])[:0] = notices
                    if dropped:
                        _SCOPED_NOTICES_DROPPED[key] = (
                            _SCOPED_NOTICES_DROPPED.get(
                                key, 0) + dropped)
                return []
        out = []
        if dropped:
            out.append(_ExpiredNotice(
                id="expired-notices-overflow",
                tool="parked-jobs",
                error=(f"{dropped} older expired parked-job"
                       " notice(s) fell off the capped"
                       " queue before the owning turn"
                       " drained them (metadata lost,"
                       " named).")))
        for n in notices:
            unknown = (" Outcome UNKNOWN (presumed-dead):"
                       " it may still have run; check state"
                       " before re-issuing. A later finish"
                       " past retention will not surface."
                       if n["outcome_unknown"] else "")
            out.append(_ExpiredNotice(
                id=n["id"], tool=n["tool"],
                error=(
                    f"expired unharvested after "
                    f"{float(n['age_s'] or 0):.0f}s "
                    f"(status {n['status']}; parked job"
                    f" past its retention window, result"
                    f" not surfaced)."
                    f"{unknown}")))
        return out

    def _harvest_ready(self, actor: str = "",
                       loop_ctx: dict[str, Any] | None = None,
                       ) -> list:
        """Parked jobs for THIS chat+sender only, fail closed.

        Unscoped current identity harvests nothing. Belt
        check re-verifies every scope label post-collect;
        a mismatch is dropped, never surfaced. Every call
        first drives legacy/unscoped expiry; its notices
        surface only to the console operator scope.
        """
        self._expire_legacy_parked()
        variants = self._scope_variants(actor, loop_ctx)
        scope = variants[0]
        if scope["chat_scope"] == "unscoped":
            return []
        out = []
        seen_ids: set = set()
        for variant in variants:
            for job in self._jobs.collect_ready(labels={
                    "owner": "loop",
                    "chat_scope": variant["chat_scope"],
                    "sender_scope": variant["sender_scope"],
                    "actor_scope": variant["actor_scope"]}):
                labels = getattr(job, "labels", {}) or {}
                if any(labels.get(k) != variant[k] for k in (
                        "chat_scope", "sender_scope",
                        "actor_scope")):
                    continue
                job_id = getattr(job, "id", None)
                if job_id in seen_ids:
                    continue
                seen_ids.add(job_id)
                out.append(job)
        # Drain notices only after collect succeeds, so a
        # collect failure cannot eat them (breaker).
        # Scoped notices go to the exact owning scope
        # (person primary + legacy sender variant);
        # legacy notices only to the console seat.
        drained = []
        for scope in variants:
            drained.extend(
                self._drain_expired_notices(scope))
        if self._is_console_seat(loop_ctx):
            drained = self._drain_expired_notices() + drained
        return drained + out

    def _submit_job(self, call: ToolCall, *, actor: str,
                    capabilities: Any = None,
                    loop_ctx: dict[str, Any] | None = None,
                    _structured_sink: list | None = None):
        """Run one tool call as a background job. Returns immediately."""
        def _run() -> str:
            return self._invoke(
                call, actor=actor, capabilities=capabilities,
                loop_ctx=loop_ctx,
                _structured_sink=_structured_sink)

        return self._jobs.submit(
            _run, tool=call.name, args=dict(call.args),
            labels=self._job_labels(actor, loop_ctx))

    def _job_observation(self, call: ToolCall, job) -> str | None:
        """Observation text for a finished job; None when still running."""
        status = job.status
        if status == "done":
            return str(job.result)
        if status == "failed":
            self._note_tool_weakness(call.name, f"crashed: {job.error}")
            return f"[tool error] '{call.name}' crashed: {job.error}"
        if status == "presumed-dead":
            # The dead-man's switch fired: honest UNKNOWN, never a failure.
            self._note_tool_weakness(call.name, "presumed-dead: no heartbeat")
            if getattr(job, "late_result", False) \
                    and job.result is not None:
                return (f"[job {job.id}] '{call.name}': "
                        f"{job.error}\nLate result:\n"
                        f"{job.result}")
            return f"[job {job.id}] '{call.name}': {job.error}"
        return None

    def _parked_message(self, call: ToolCall, job) -> str:
        return (
            f"[job {job.id}] '{call.name}' is still running after "
            f"{self.park_after_s:.0f}s — parked as a background job with "
            f"heartbeats. Move on to other work; its result will arrive "
            f"automatically on a later turn. Do NOT re-issue the call.")

    def _execute(
        self,
        call: ToolCall,
        *,
        actor: str,
        capabilities: Any = None,
        loop_ctx: dict[str, Any] | None = None,
        _structured_sink: list | None = None,
    ) -> str:
        """Run one tool call as a background job. Never raises — failures are text.

        Fast tools return inline (unchanged behavior). A tool slower than
        ``park_after_s`` parks: the call returns a parked message carrying
        the job id, the job keeps running with heartbeats, and its result
        is harvested on a later turn. No blunt timeout: only the
        dead-man's switch (heartbeat silence) marks a job presumed-dead —
        honest UNKNOWN, never a fake failure.

        Process-isolated tools (name in ``isolated_tools`` or spec
        metadata ``process_isolated``) run in a forked child: a
        timeout SIGKILLs the child, so the outcome is KNOWN (dead) —
        no still-running tool.
        """
        if self._is_isolated(call.name):
            # Forked child: structured sink cannot cross back.
            # Isolated tools never produce cards (named, honest).
            return self._execute_isolated(
                call, actor=actor, capabilities=capabilities,
                loop_ctx=loop_ctx)
        job = self._submit_job(
            call, actor=actor, capabilities=capabilities,
            loop_ctx=loop_ctx,
            _structured_sink=_structured_sink)
        finished = self._jobs.collect(job.id, timeout=self.park_after_s)
        if finished is not None:
            obs = self._job_observation(call, finished)
            if obs is not None:
                return obs
        return self._parked_message(call, job)

    def _is_isolated(self, name: str) -> bool:
        """True when this tool runs in a child process (forcible kill)."""
        if name in self.isolated_tools:
            return True
        try:
            spec = self.registry.get(name)
        except Exception as e:
            record_failure("tool_loop.ToolCallingLoop._is_isolated", e)
            return False
        metadata = getattr(spec, "metadata", None) or {}
        return bool(metadata.get("process_isolated"))

    def _execute_isolated(self, call: ToolCall, *, actor: str,
                          capabilities: Any = None,
                          loop_ctx: dict[str, Any] | None = None) -> str:
        """Run one tool call in a forked child process. Never raises."""
        from ...core.process_isolation import run_isolated

        result = run_isolated(
            self._invoke, call, actor=actor, capabilities=capabilities,
            loop_ctx=loop_ctx,
            timeout_s=(self.tool_timeout_s or float('inf')))
        if result.status == "ok":
            return str(result.value)
        if result.status == "error":
            self._note_tool_weakness(call.name, f"crashed: {result.error}")
            return f"[tool error] '{call.name}' crashed: {result.error}"
        if result.status == "timeout-killed":
            self._note_tool_weakness(call.name, "timeout-killed")
            return (f"[tool error] '{call.name}' timed out after "
                    f"{self.tool_timeout_s:.0f}s and its process was "
                    f"KILLED (forcible termination — outcome KNOWN: "
                    f"dead, no side effects after the kill). Do NOT "
                    f"re-issue blindly: check state first.")
        if result.status == "crashed":
            self._note_tool_weakness(call.name, f"crashed: {result.error}")
            return (f"[tool error] '{call.name}' process crashed: "
                    f"{result.error}")
        # not-supported (no fork): fall back to the cooperative thread
        # path — same background-job semantics as any thread tool.
        job = self._submit_job(call, actor=actor,
                               capabilities=capabilities, loop_ctx=loop_ctx)
        finished = self._jobs.collect(job.id, timeout=self.park_after_s)
        if finished is not None:
            obs = self._job_observation(call, finished)
            if obs is not None:
                return obs
        return self._parked_message(call, job)

    def _execute_turn(
        self,
        calls: list[ToolCall],
        *,
        actor: str,
        capabilities: Any = None,
        loop_ctx: dict[str, Any] | None = None,
        iteration: int = 0,
        structured_out: list | None = None,
    ) -> list[str]:
        """Execute one turn's calls, observations in original call order.

        Sequential by default (order preserved, tool B sees tool A's
        result next turn). With ``parallel_per_turn=True`` the calls run
        concurrently in the pool — smolagents ToolCallingAgent style —
        which suits independent lookups.
        """
        _stamp = {
            "chat_key": str((loop_ctx or {}).get(
                "chat_key") or ""),
            "sender_id": str((loop_ctx or {}).get(
                "sender_id") or "")}
        if not self.parallel_per_turn or len(calls) < 2:
            _sink = {"sealed": False, "entries": [],
                     "stamp": _stamp}
            out: list[str] = []
            for call in calls:
                self._emit("tool_start", iteration=iteration,
                           tool_name=call.name)
                obs = self._execute(
                    call, actor=actor, capabilities=capabilities,
                    loop_ctx=loop_ctx,
                    _structured_sink=_sink)
                self._emit("tool_end", iteration=iteration,
                           tool_name=call.name,
                           detail=obs[:120].replace("\n", " "))
                out.append(obs)
            # Seal before return: a parked job completing later
            # drops capture, never mutates this trace/chat.
            _sink["sealed"] = True
            if structured_out is not None:
                structured_out.extend(
                    list(_sink["entries"]))
            return out
        # Parallel: one background job per call (never _execute — that would
        # nest pool submissions and deadlock the 4-worker executor).
        # Per-call indexed sinks: completion order never
        # decides last-wins; flattened in call order, sealed.
        _sinks = [{"sealed": False, "entries": [],
                   "stamp": _stamp} for _ in calls]
        pending = [
            (call, self._submit_job(
                call, actor=actor, capabilities=capabilities,
                loop_ctx=loop_ctx,
                _structured_sink=_sinks[i]))
            for i, call in enumerate(calls)
        ]
        for call, _ in pending:
            self._emit("tool_start", iteration=iteration, tool_name=call.name)
        # ONE absolute deadline for the whole parallel turn — not a fresh
        # wait per job, which could consume N × grace overall. Past the
        # deadline a job parks (keeps running with heartbeats) instead of
        # timing out.
        deadline = (time.monotonic() + self.tool_timeout_s
                    if self.tool_timeout_s > 0 else None)
        out = []
        for call, job in pending:
            remaining = (None if deadline is None
                         else max(0.0, deadline - time.monotonic()))
            finished = self._jobs.collect(job.id, timeout=remaining)
            obs = (self._job_observation(call, finished)
                   if finished is not None else None)
            if obs is None:
                obs = self._parked_message(call, job)
            self._emit("tool_end", iteration=iteration, tool_name=call.name,
                       detail=str(obs)[:120].replace("\n", " "))
            out.append(obs)
        for _s in _sinks:
            _s["sealed"] = True
            if structured_out is not None:
                structured_out.extend(list(_s["entries"]))
        return out

    def _note_tool_weakness(self, tool_name: str, error: str) -> None:
        """Feed tool failures into weakness detection. Never breaks the loop.

        The ledger lives in the app database (the registry context's db),
        not a sidecar — a tool that keeps failing is exactly what the
        weakness system clusters on.
        """
        try:
            import time as _t

            from ...autonomy.weakness import report_weakness
            db = getattr(getattr(self.registry, "context", None),
                         "db", None)
            if db is None:
                return
            report_weakness(db, "tool_failure", tool_name,
                            {"error": str(error)[:300], "ts": _t.time()})
        except Exception as e:
            record_failure("tool_loop.ToolCallingLoop._note_tool_weakness", e)

    @staticmethod
    def _render_value(value: Any, _depth: int = 0,
                      _limit: int = _OBSERVATION_LIMIT,
                      _remainder_limit: int = _REMAINDER_LIMIT) -> str:
        """Render a tool result for the model. Bounded, never raises.

        Truncation is NEVER silent and NEVER produces fragmentary JSON:

        * dicts over the limit become a valid-JSON envelope with
          ``_complete: false``, the key list, a per-key preview, and a
          ``_remainder`` handle whose full text
          :func:`retrieve_remainder` returns;
        * strings over the limit keep their head plus an explicit
          ``[…truncated …]`` marker naming the remainder handle;
        * lists keep the ``… (N more)`` tail they already had.
        """
        if _depth > 3:
            return "…"
        if value is None:
            return "(no output)"
        if isinstance(value, str):
            if _limit <= 0 or len(value) <= _limit:
                return value or "(empty)"
            key = store_remainder(value, _remainder_limit)
            return (
                f"{value[:_limit]}\n"
                f"[…truncated: showing {_limit:,} of "
                f"{len(value):,} chars — complete=false — "
                f"retrieve remainder {key} for the full result]"
            )
        if isinstance(value, (int, float, bool)):
            return str(value)
        if isinstance(value, dict):
            try:
                text = json.dumps(value, indent=1, default=str,
                                  ensure_ascii=False)
            except Exception as e:
                record_failure("tool_loop.ToolCallingLoop._render_value", e)
                return ToolCallingLoop._render_value(
                    str(value), _depth + 1, _limit, _remainder_limit)
            if _limit <= 0 or len(text) <= _limit:
                return text
            key = store_remainder(text, _remainder_limit)
            preview: dict[str, Any] = {}
            for k, v in value.items():
                rendered = ToolCallingLoop._render_value(v, _depth + 1, _limit, _remainder_limit)
                preview[str(k)] = (
                    rendered[:200] + "…" if len(rendered) > 200
                    else rendered)
                if len(json.dumps(preview, default=str,
                                  ensure_ascii=False)) > 1500:
                    break
            envelope = {
                "_complete": False,
                "_truncated": True,
                "_total_chars": len(text),
                "_remainder": key,
                "_keys": sorted(str(k) for k in value),
                "_preview": preview,
            }
            return json.dumps(envelope, indent=1, default=str,
                              ensure_ascii=False)
        if isinstance(value, (list, tuple)):
            items = [ToolCallingLoop._render_value(v, _depth + 1, _limit, _remainder_limit)
                     for v in list(value)[:20]]
            tail = f"\n… ({len(value) - 20} more)" if len(value) > 20 else ""
            return "\n".join(items) + tail
        try:
            return ToolCallingLoop._render_value(str(value), _depth + 1, _limit, _remainder_limit)
        except Exception as e:
            record_failure("tool_loop.ToolCallingLoop._render_value:877", e)
            return "(unprintable result)"

    @staticmethod
    def retrieve_remainder(key: str) -> str | None:
        """Fetch a full result stored behind a truncated observation."""
        return retrieve_remainder(key)

    def run(
        self,
        goal: str,
        *,
        context_lines: Sequence[str] = (),
        actor: str = "owner",
        capabilities: Any = None,
        persona_extra: str = "",
        loop_ctx: dict[str, Any] | None = None,
        history: Sequence[Any] = (),
        request_id: str = "",
        run_id: str = "",
        route: dict[str, Any] | None = None,
    ) -> ToolLoopResult:
        """Run the loop until the model answers or budgets run out.

        ``goal`` is the user's message. ``context_lines`` is background
        (memories, chat profile, continuity). ``actor`` is "owner" or
        "outsider" — enforced at execution. ``loop_ctx`` carries platform,
        chat key, and owner identity to tools that read it.
        ``request_id`` / ``run_id`` join this turn to the caller's
        request (correlation); generated when omitted.
        ``route`` is the per-call router route (e.g. the active
        profile's provider ``prefer`` list) — threaded to every model
        call this run makes, never applied to the shared chain.
        """
        from ...core.correlation import (
            correlation_context,
            new_request_id,
            new_run_id,
        )

        request_id = request_id or new_request_id()
        run_id = run_id or new_run_id()
        with correlation_context(request_id=request_id, run_id=run_id):
            return self._run_inner(
                goal, context_lines=context_lines, actor=actor,
                capabilities=capabilities, persona_extra=persona_extra,
                loop_ctx=loop_ctx, history=history,
                request_id=request_id, run_id=run_id, route=route)

    def _run_inner(
        self,
        goal: str,
        *,
        context_lines: Sequence[str] = (),
        actor: str = "owner",
        capabilities: Any = None,
        persona_extra: str = "",
        loop_ctx: dict[str, Any] | None = None,
        history: Sequence[Any] = (),
        request_id: str = "",
        run_id: str = "",
        route: dict[str, Any] | None = None,
    ) -> ToolLoopResult:
        from ...llm.base import Message

        started = time.monotonic()
        trace: list[ToolLoopTrace] = []
        tools_used: list[str] = []

        system = self._system_prompt(
            capabilities=capabilities, persona_extra=persona_extra,
            query=goal, actor=actor,
            context=getattr(self.registry, "context", None))

        user_block = goal
        if context_lines:
            user_block = ("Context:\n" + "\n".join(context_lines)
                          + "\n\n" + goal)

        messages: list[Any] = [Message.system(system)]
        for h in history:
            messages.append(h)
        messages.append(Message.user(user_block))

        degraded = False
        degrade_note = ""
        model_name = ""
        #: Stall detection: the same (tool, args) repeated back-to-back means
        #: the model is stuck. Durable-agent practice: stop burning budget
        #: and degrade honestly instead.
        recent_sigs: list[str] = []

        iteration = 0
        while self.max_iterations <= 0 or iteration < self.max_iterations:
            iteration += 1
            elapsed = time.monotonic() - started
            if self.total_timeout_s > 0 and elapsed >= self.total_timeout_s:
                degraded, degrade_note = True, (
                    f"total budget ({self.total_timeout_s:.0f}s) exhausted "
                    f"after {iteration - 1} iterations")
                break

            # Background harvest: jobs parked on earlier turns (or earlier
            # runs) that finished since. Each job is harvested exactly once;
            # the model gets the result on this turn and can act on it.
            for _job in self._harvest_ready(actor, loop_ctx):
                messages.append(Message.system(self._harvest_message(_job)))

            self._emit("turn_start", iteration=iteration)
            step_started = time.perf_counter()
            try:
                _caps = [c for c in (self.model_timeout_s,
                                     (self.total_timeout_s - elapsed
                                      if self.total_timeout_s > 0 else 0.0))
                         if c > 0]
                _chat_kw: dict[str, Any] = {
                    "task_kind": "tool_loop",
                    "timeout_s": (min(_caps) if _caps else None)}
                if route is not None:
                    # Only passed when a profile names an override —
                    # an llm double without a route knob keeps working.
                    _chat_kw["route"] = route
                resp = self.llm.chat(messages, **_chat_kw)
            except Exception as exc:  # noqa: BLE001
                return ToolLoopResult(
                    answer="", ok=False,
                    error=f"model call failed on iteration {iteration}: {exc}",
                    iterations=iteration - 1, trace=trace,
                    tools_used=tools_used, request_id=request_id, run_id=run_id)

            model_name = getattr(resp, "model", "") or model_name
            if not getattr(resp, "ok", False):
                err = getattr(resp, "error", "unknown model error")
                # One honest retry on transient-looking failures happens
                # inside the router; here we surface it.
                return ToolLoopResult(
                    answer="", ok=False,
                    error=f"model failed on iteration {iteration}: {err}",
                    iterations=iteration - 1, trace=trace,
                    tools_used=tools_used, degraded=True,
                    degrade_note=f"model error: {err}",
                    request_id=request_id, run_id=run_id)

            text = getattr(resp, "text", "") or ""
            all_calls = parse_tool_calls(text)
            calls = (all_calls[:self.max_tool_calls_per_turn]
                     if self.max_tool_calls_per_turn > 0 else all_calls)
            dropped = len(all_calls) - len(calls)

            step = ToolLoopTrace(
                iteration=iteration, model_text=text[:2000],
                tool_calls=calls,
                latency_ms=(time.perf_counter() - step_started) * 1000.0)

            if not calls:
                # No tool calls: the model's text IS the final answer.
                trace.append(step)
                # Channel separation: the answer is the completion's
                # final-answer channel only — reasoning inlined into
                # the text (think spans) is split out before the
                # tool-block strip, never shipped as the answer.
                from ...llm.base import split_reasoning

                answer = _strip_tool_blocks(
                    split_reasoning(text)[0]).strip()
                result = ToolLoopResult(
                    answer=answer or "(empty response)",
                    tools_used=tools_used, iterations=iteration,
                    trace=trace, degraded=degraded,
                    degrade_note=degrade_note, model=model_name)
                self._emit("final", iteration=iteration,
                           detail=f"answer, {len(answer)} chars")
                return result

            # Stall detection: identical calls back-to-back = stuck model.
            sigs = [_call_signature(c) for c in calls]
            if self.stall_repeats > 0:
                recent_sigs = (recent_sigs + sigs)[-self.stall_repeats:]
            if (self.stall_repeats > 0
                    and len(recent_sigs) == self.stall_repeats
                    and len(set(recent_sigs)) == 1):
                stall = calls[-1]
                self._emit("stalled", iteration=iteration,
                          tool_name=stall.name,
                          detail=f"same call repeated {self.stall_repeats}x")
                trace.append(step)
                result = ToolLoopResult(
                    answer=("I got stuck repeating the same tool call "
                            f"('{stall.name}') — stopping instead of "
                            "burning more budget."),
                    tools_used=tools_used, iterations=iteration,
                    trace=trace, degraded=True,
                    degrade_note=(f"stall: '{stall.name}' repeated "
                                  f"{self.stall_repeats}x consecutively"),
                    model=model_name, ok=False,
                    error="stall: repeated identical tool call",
                    request_id=request_id, run_id=run_id)
                self._emit("final", iteration=iteration, detail="stalled")
                return result

            # Execute tools, feed observations back.
            messages.append(Message.assistant(text))
            _structured: list[dict] = []
            observations = self._execute_turn(
                calls, actor=actor, capabilities=capabilities,
                loop_ctx=loop_ctx, iteration=iteration,
                structured_out=_structured)
            step.structured_results = _structured
            for call, obs in zip(calls, observations):
                tools_used.append(call.name)
                step.observations.append(obs[:500])
            self._emit("turn_end", iteration=iteration,
                       detail=f"{len(calls)} tool(s)")
            trace.append(step)

            obs_block = "\n\n".join(
                f"Observation {i + 1}:\n{o}"
                for i, o in enumerate(observations))
            if dropped > 0:
                obs_block += (
                    f"\n\nNote: {dropped} tool call(s) were dropped "
                    f"(limit {self.max_tool_calls_per_turn} per turn) — "
                    f"re-emit the important ones next turn if still needed.")
            messages.append(Message.user(
                f"Tool observations (reflect, then continue or answer):\n\n"
                f"{obs_block}"))

        # Budget exhausted without a final answer.
        result = ToolLoopResult(
            answer="(ran out of iterations before finishing)",
            tools_used=tools_used, iterations=iteration,
            trace=trace, degraded=True,
            degrade_note=degrade_note or (
                f"iteration budget ({self.max_iterations}) exhausted; "
                f"used: {', '.join(tools_used) or 'none'}"),
            model=model_name, ok=False,
            error="iteration budget exhausted",
            request_id=request_id, run_id=run_id)
        self._emit("final", iteration=iteration,
                   detail="budget exhausted")
        return result

    def audit_reachability(
        self, capabilities: Any = None,
    ) -> dict[str, Any]:
        """Every registered tool must be reachable from the loop.

        Returns {total, listed, missing[]} — missing tools are reported,
        never silently dropped.
        """
        try:
            names = set(self.registry.names())
        except Exception as exc:
            return {"total": 0, "listed": 0, "missing": [],
                    "error": f"registry unreadable: {exc}"}
        try:
            schemas = self.registry.schemas(capabilities=capabilities)
            listed = {s.get("name", "") for s in schemas}
        except TypeError:
            try:
                schemas = self.registry.schemas()
            except Exception as exc:
                return {"total": len(names), "listed": 0,
                        "missing": sorted(names),
                        "error": f"schemas unreadable: {exc}"}
            listed = {s.get("name", "") for s in schemas}
        except Exception as exc:
            return {"total": len(names), "listed": 0, "missing": sorted(names),
                    "error": f"schemas unreadable: {exc}"}
        missing = sorted(names - listed)
        return {"total": len(names), "listed": len(listed),
                "missing": missing}


def render_transcript(result: ToolLoopResult, *, max_obs_chars: int = 300) -> str:
    """Render a run's trace as human-readable markdown.

    The model's thinking is the narrative; tool calls are compact lines
    with truncated observations. Designed for chat display — this is what
    the user sees when they ask "what did you do?".
    """
    from ..render import ICONS, banner, kv, truncate

    lines = [banner("Tool loop", ICONS["tool"])]
    head = {
        "iterations": result.iterations,
        "tools used": ", ".join(result.tools_used) or "none",
        "model": result.model or "—",
        "status": ("degraded — " + result.degrade_note) if result.degraded
                  else ("failed — " + result.error if not result.ok else "ok"),
    }
    lines.append(kv(head.items()))
    for step in result.trace:
        lines.append("")
        lines.append(f"**Turn {step.iteration}** "
                     f"({step.latency_ms:.0f} ms)")
        thought = _strip_tool_blocks(step.model_text).strip()
        if thought:
            lines.append(truncate(thought, 500))
        for call in step.tool_calls:
            arg_preview = truncate(
                ", ".join(f"{k}={truncate(str(v), 40)}"
                          for k, v in call.args.items()), 90)
            lines.append(f"`{call.name}`({arg_preview})")
        for obs in step.observations:
            icon = (ICONS["fail"] if "[tool error]" in obs
                    or "[tool failed]" in obs else ICONS["ok"])
            lines.append(f"{icon} {truncate(obs, max_obs_chars)}")
    lines.append("")
    lines.append(f"**Answer:** {truncate(result.answer, 800)}")
    return "\n".join(lines)
