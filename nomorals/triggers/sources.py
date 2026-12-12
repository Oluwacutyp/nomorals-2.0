"""Trigger source evaluators.

Each source knows how to decide "did it fire?" for one evaluation:

* ``schedule`` — not polled here; wired into the existing scheduler
  (``Scheduler.schedule_cron`` / ``schedule_once``) by the engine, which
  registers a ``__trigger_fire__`` action handler.  This module only
  renders the scheduler call plan.
* ``file`` — hash-baseline polling.  First sight establishes the
  baseline and never fires (same semantics as ``watchers.FileKind``);
  restarts re-baseline rather than firing spuriously.
* ``price`` — keyless quote via ``integrations.market_data`` (the same
  data plane the finance layer uses), evaluated with the watchers'
  tested ``parse_condition``/``evaluate_condition`` engine.
* ``message`` — evaluated by ``TriggerEngine.on_message`` (regex + optional
  chat/sender filters).
* ``webhook`` — evaluated by ``TriggerEngine.fire_webhook``.
* ``entity_state`` — evaluated by ``TriggerEngine.on_entity_state``
  (Home Assistant state_changed).
* ``bus`` — evaluated by ``TriggerEngine.on_bus_event``: any event on
  the shared event bus (glob topic + data subset match).  This is the
  cross-system wiring — a finished scheduler job, a mission terminal
  state, or another trigger's fire can wake a trigger.
* ``url`` — changedetection.io-style website watch: fetch, extract,
  hash-baseline; fires when the extracted content changes (optionally
  only when it matches ``regex``).
"""

from __future__ import annotations

import hashlib
import json as _json
import re as _re
import urllib.request as _urlreq
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..agents.watchers import evaluate_condition, parse_condition
from ..core.logging_setup import get_logger
from ..integrations import market_data
from . import config as _cfg

_log = get_logger(__name__)

#: legacy cap on fetched bytes for url watches; the live knob is
#: ``config.url_max_bytes()`` (env NM_TRIGGER_URL_MAX_BYTES, 0=unlimited,
#: which is now the default).  Kept for import compatibility.
URL_MAX_BYTES = 2 * 1024 * 1024

#: action name the engine registers on the scheduler for schedule triggers
SCHEDULER_ACTION = "__trigger_fire__"


def schedule_plan(condition: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Render a normalized schedule condition into a scheduler call plan.

    Returns ``("cron", {"cron_expr": ...})`` or ``("once", {"run_at": ...})``.
    """
    if "once" in condition:
        return "once", {"run_at": float(condition["once"])}
    return "cron", {"cron_expr": str(condition["cron"])}


def _sha256_file(path: Path, *, max_bytes: int | None = None) -> str:
    """Hash a file; 0 = whole file (default unlimited via
    NM_TRIGGER_FILE_HASH_MAX_BYTES)."""
    if max_bytes is None:
        max_bytes = _cfg.file_hash_max_bytes()
    h = hashlib.sha256()
    with path.open("rb") as fh:
        remaining = max_bytes if max_bytes > 0 else -1  # 0 = unlimited
        while remaining != 0:
            chunk = fh.read(
                65536 if remaining < 0 else min(65536, remaining))
            if not chunk:
                break
            h.update(chunk)
            if remaining > 0:
                remaining -= len(chunk)
    return h.hexdigest()


def evaluate_file(
    trigger: Any, state: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    """Poll a path for change/create/delete. ``state`` is the engine-held
    per-trigger memory (``exists`` / ``digest``); mutated in place."""
    cond = trigger.condition
    path = Path(cond["path"]).expanduser()
    mode = cond.get("on", "change")
    exists = path.is_file()
    prev_exists: bool | None = state.get("exists")

    if not exists:
        state["exists"] = False
        if mode == "delete" and prev_exists:
            return True, {"path": str(path), "event": "deleted"}
        # first sight of a missing path (or still missing): no fire
        note = "path missing" if prev_exists is None else "still missing"
        return False, {"path": str(path), "event": "missing", "note": note}

    digest = _sha256_file(path)
    if prev_exists is None:
        # first sight — establish the baseline, never fire
        state["exists"] = True
        state["digest"] = digest
        return False, {"path": str(path), "event": "baseline",
                       "note": "baseline established"}
    if mode == "create" and not prev_exists:
        state["exists"] = True
        state["digest"] = digest
        return True, {"path": str(path), "event": "created"}
    state["exists"] = True
    if mode == "delete":
        state["digest"] = digest
        return False, {"path": str(path), "event": "present",
                       "note": "watching for deletion"}
    if mode == "create":
        state["digest"] = digest
        return False, {"path": str(path), "event": "present",
                       "note": "watching for creation"}
    # mode == "change"
    old_digest = state.get("digest")
    state["digest"] = digest
    if old_digest != digest:
        return True, {"path": str(path), "event": "changed",
                      "old_digest": (old_digest or "")[:12],
                      "new_digest": digest[:12]}
    return False, {"path": str(path), "event": "unchanged",
                   "digest": digest[:12]}


def evaluate_price(
    trigger: Any, state: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    """Poll a keyless market quote and evaluate the threshold condition.

    Uses ``integrations.market_data.quote`` — the same keyless data plane
    as the finance layer — and the watchers' condition engine, so
    threshold semantics match the rest of the system (``lt``/``gt`` fire
    on the first check when already beyond the threshold; ``changed`` /
    ``changed_by_pct`` first establish a baseline).
    """
    cond = trigger.condition
    symbol = cond["symbol"]
    market = cond.get("market", "crypto")
    quote = market_data.quote(symbol, market=market)
    if not quote or quote.get("price") is None:
        raise RuntimeError(
            f"no quote for {symbol} ({market})")
    price = float(quote["price"])
    parsed = parse_condition(
        {"op": cond.get("op", "lt"), "field": "value",
         "value": cond.get("value")})
    old = state.get("last_price")
    hit, note = evaluate_condition(parsed, old=old, new=price)
    state["last_price"] = price
    evidence: dict[str, Any] = {
        "symbol": symbol, "market": market, "price": price,
        "currency": quote.get("currency"), "source": quote.get("source"),
        "note": note,
    }
    return hit, evidence


def match_message(trigger: Any, text: str, chat_key: str,
                  sender: str = "") -> tuple[bool, dict[str, Any]]:
    """Check one inbound message against a message-source trigger.

    Supports an ``exclude`` negative pattern (match must NOT hit it) and
    ``case_insensitive`` matching.
    """
    cond = trigger.condition
    want_chat = cond.get("chat")
    if want_chat and want_chat != chat_key:
        return False, {"reason": "chat_mismatch", "chat": chat_key}
    want_sender = cond.get("sender")
    if want_sender and want_sender != sender:
        return False, {"reason": "sender_mismatch", "sender": sender}
    flags = _re.IGNORECASE if cond.get("case_insensitive") else 0
    m = _re.search(cond["pattern"], text or "", flags)
    if not m:
        return False, {"reason": "no_match"}
    exclude = cond.get("exclude")
    if exclude and _re.search(exclude, text or "", flags):
        return False, {"reason": "excluded"}
    return True, {"pattern": cond["pattern"], "chat": chat_key,
                  "matched": _cfg.truncate(m.group(0),
                                           _cfg.matched_max_chars())}


def match_bus(trigger: Any, event: Any) -> tuple[bool, dict[str, Any]]:
    """Check one bus event against a bus-source trigger.

    ``event`` is a ``core.events.Event`` (or a duck-typed object with
    ``topic``/``data``/``source``).  The condition's ``topic`` glob must
    match, ``source`` (when set) must equal the event source, and every
    ``match`` key/value must be present and equal in ``event.data``.
    """
    import fnmatch as _fnmatch

    cond = trigger.condition
    topic = str(getattr(event, "topic", "") or "")
    if not _fnmatch.fnmatchcase(topic, str(cond.get("topic") or "")):
        return False, {"reason": "topic_mismatch", "topic": topic}
    want_source = cond.get("source")
    event_source = str(getattr(event, "source", "") or "")
    if want_source and want_source != event_source:
        return False, {"reason": "source_mismatch", "source": event_source}
    data = getattr(event, "data", None) or {}
    if not isinstance(data, dict):
        data = {}
    want_match = cond.get("match") or {}
    for key, expected in want_match.items():
        if data.get(key) != expected:
            return False, {"reason": "data_mismatch", "key": key,
                           "topic": topic}
    evidence = {"topic": topic, "source": event_source,
                "event_id": str(getattr(event, "event_id", "") or "")}
    # carry a compact projection of the event data for the action/history
    try:
        _max_keys = _cfg.bus_data_max_keys()
        _items = list(data.items())
        if _max_keys > 0:
            _items = _items[:_max_keys]
        evidence["data"] = {str(k): v for k, v in _items}
    except Exception:  # noqa: BLE001 - evidence is best-effort
        pass
    return True, evidence


def match_entity_state(trigger: Any, entity_id: str,
                       old_state: Any, new_state: Any,
                       attributes: dict[str, Any] | None = None
                       ) -> tuple[bool, dict[str, Any]]:
    """Check one HA ``state_changed`` event against an entity_state trigger.

    Filters (all ANDed): ``domain`` (entity_id prefix), ``entity_id``
    (exact), ``to`` (new state), ``from`` (old state).  An empty condition
    matches every state change.
    """
    cond = trigger.condition
    entity_id = str(entity_id or "").lower()
    want_domain = cond.get("domain")
    if want_domain:
        domain = entity_id.split(".", 1)[0]
        if domain != want_domain:
            return False, {"reason": "domain_mismatch",
                           "entity_id": entity_id}
    want_entity = cond.get("entity_id")
    if want_entity and want_entity != entity_id:
        return False, {"reason": "entity_mismatch", "entity_id": entity_id}
    want_to = cond.get("to")
    if want_to is not None and str(new_state) != want_to:
        return False, {"reason": "to_mismatch", "new_state": new_state}
    want_from = cond.get("from")
    if want_from is not None and str(old_state) != want_from:
        return False, {"reason": "from_mismatch", "old_state": old_state}
    return True, {"entity_id": entity_id, "old_state": old_state,
                  "new_state": new_state}


# ── url source: website change watching ──────────────────────────────

_TAG_RE = _re.compile(r"<[^>]+>")
_WS_RE = _re.compile(r"\s+")


def _strip_html(text: str) -> str:
    """Best-effort visible-text extraction (no JS rendering)."""
    text = _re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = _TAG_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    return text


def _jsonpath_extract(data: Any, path: str) -> Any:
    """Minimal JSONPath: ``$.a.b[0].c`` — dict keys and list indices."""
    if not path.startswith("$"):
        raise ValueError(f"bad jsonpath {path!r}")
    node: Any = data
    for part in path[1:].split("."):
        if not part:
            continue
        m = _re.fullmatch(r"([^\[\]]+)?((?:\[\d+\])*)", part)
        if not m:
            raise ValueError(f"bad jsonpath segment {part!r}")
        key, indices = m.group(1), m.group(2)
        if key and isinstance(node, dict):
            node = node.get(key)
        elif key:
            return None
        for idx in _re.findall(r"\[(\d+)\]", indices or ""):
            if isinstance(node, (list, tuple)) and int(idx) < len(node):
                node = node[int(idx)]
            else:
                return None
    return node


def _fetch_url(url: str, timeout_s: float) -> tuple[bytes, str]:
    """Fetch a URL with stdlib.  Returns (body, content_type)."""
    req = _urlreq.Request(
        url,
        headers={
            "User-Agent": "DevonTriggerWatch/1.0 (+https://github.com/Oluwacutyp/nomorals-2.0)",
            "Accept": "text/html,application/json,text/*;q=0.9,*/*;q=0.8",
        },
    )
    with _urlreq.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 - owner-configured URL
        ctype = resp.headers.get("Content-Type", "")
        chunks: list[bytes] = []
        _cap = _cfg.url_max_bytes()  # 0 = unlimited (default)
        remaining = _cap if _cap > 0 else -1
        while remaining != 0:
            chunk = resp.read(
                65536 if remaining < 0 else min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            if remaining > 0:
                remaining -= len(chunk)
        return b"".join(chunks), ctype


def evaluate_url(
    trigger: Any, state: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    """Poll a URL for content change.  ``state`` is the engine-held
    per-trigger memory (``digest``); mutated in place.

    First sight establishes the baseline and never fires (same semantics
    as ``evaluate_file``).  ``regex`` gates firing to matching content;
    ``ignore`` is stripped before hashing; ``jsonpath`` extracts a slice
    of JSON responses; ``text_only`` strips HTML.
    """
    cond = trigger.condition
    url = cond["url"]
    timeout_s = float(cond.get("timeout_s") or 20)
    try:
        raw, ctype = _fetch_url(url, timeout_s)
    except Exception as exc:  # noqa: BLE001 - fetch failures are no_match
        _log.warning("url watch %s fetch failed: %s", url, exc)
        return False, {"url": url, "event": "fetch_failed",
                       "note": _cfg.truncate(
                           f"{type(exc).__name__}: {exc}",
                           _cfg.snippet_max_chars())}
    text = raw.decode("utf-8", errors="replace")
    if cond.get("jsonpath"):
        try:
            data = _json.loads(text)
        except ValueError:
            return False, {"url": url, "event": "bad_json",
                           "note": "jsonpath set but body is not JSON"}
        extracted = _jsonpath_extract(data, cond["jsonpath"])
        text = "" if extracted is None else (
            extracted if isinstance(extracted, str)
            else _json.dumps(extracted, sort_keys=True))
    elif cond.get("text_only") or "html" in ctype.lower():
        text = _strip_html(text)
    ignore = cond.get("ignore")
    if ignore:
        text = _re.sub(ignore, "", text)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    prev: str | None = state.get("digest")
    state["digest"] = digest
    state["size"] = len(text)
    evidence = {"url": url, "size": len(text),
                "digest": digest[:12],
                "snippet": _cfg.truncate(text, _cfg.snippet_max_chars())}
    if prev is None:
        return False, {**evidence, "event": "baseline",
                       "note": "baseline established"}
    if prev == digest:
        return False, {**evidence, "event": "unchanged"}
    regex = cond.get("regex")
    if regex and not _re.search(regex, text):
        return False, {**evidence, "event": "changed_no_regex",
                       "note": "content changed but did not match regex"}
    evidence["event"] = "changed"
    evidence["old_digest"] = prev[:12]
    evidence["new_digest"] = digest[:12]
    return True, evidence


# ── CloudEvents 1.0 envelope ─────────────────────────────────────────

def to_cloudevent(event: Any) -> dict[str, Any]:
    """Project a bus event onto a CloudEvents 1.0 envelope.

    ``id`` + ``source`` double as the consumer idempotency key (the
    spec's own dedup contract); ``type`` is the event topic,
    ``subject`` the event's subject/entity when present.
    """
    import uuid as _uuid

    data = getattr(event, "data", None)
    return {
        "specversion": "1.0",
        "id": str(getattr(event, "event_id", "") or _uuid.uuid4().hex),
        "source": str(getattr(event, "source", "") or "devon"),
        "type": str(getattr(event, "topic", "") or "devon.event"),
        "time": datetime.now(timezone.utc).isoformat(),
        "subject": str(getattr(event, "subject", "") or ""),
        "datacontenttype": "application/json",
        "data": data if isinstance(data, dict) else {"value": data},
    }
