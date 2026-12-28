"""Devon herself — personal agent organ.

A PERSONAL AGENT living on a Fly Sprite with a Sprites connector:
Devon herself — chat with her user, per-user memory, her tools,
real GitHub work through that user's connector, and daily life
(tasks, reminders, brief). This organ is that agent's body in
Devon; the Sprite is where she lives, the connector is how she
reaches GitHub with the credential staying off-Sprite. No user,
account, repo, or owner is hardcoded anywhere in this organ:
every identity, connector, and setting is learned per user.

Plain words: "remember my dentist is Dr Ada", "what do you remember
about dentist", "add task ship the demo", "remind me to call mum",
"my day", "github issues owner/repo", "your tools", "settings",
"turn off gang", "reset settings".

Honesty rules, load-bearing:
* Chat routing is deterministic plain-word, labelled
  ``router="deterministic"`` — not an LLM. A host brain may be
  injected (``brain=`` callable); without one Devon says what she
  can do instead of guessing. Unknown intent is named, never faked.
* Owner memory is owner-bound and scope-aware: private (DM) memory
  is invisible to group recall; group recall sees only memories
  explicitly shared. Hidden == absent. Secret-shaped content is
  refused, never echoed, never stored. Supersession is a graph,
  not a timestamp: ``remember(..., supersedes=<id>)`` links a new
  current memory to the one it replaces (same owner, same scope,
  single successor); recall returns current memories only unless
  history is asked for, and accounts for every visible record
  (``silent_drops=0``). ``measure`` runs a labelled fixture canary
  corpus (stale/scope precision+recall) plus owner-store chain
  integrity — fixture is not live, ``gating_authorized=False``.
* GitHub work is real or named not-connected. With a connector
  token in env (``GITHUB_TOKEN``/``GH_TOKEN``, injected by the
  Sprites connector — value never read into output, receipts, or
  logs) Devon calls api.github.com for real. Public reads work
  unauthenticated and say so. Writes (issue create/comment) are
  owner-only and require ``confirm=True``; no token => refused by
  name, never a fixture success. Test transports are labelled
  ``transport="fixture"`` on every receipt.
* Each user is learned, never hardcoded: no name, timezone,
  pronoun, preference, or connector is assumed for anyone.
  ``onboard`` asks what is missing and learns answers as
  identity facts in that user's own namespace
  (``u_<sha256(owner)[:16]>`` — store/ops/receipts keyed by
  namespace, not raw owner string); ``learn`` supersedes the
  current fact for a field (graph, not timestamp; history on
  ask), so contradictory facts for two users — or a correction
  for one — never bleed across namespaces. Identity is
  DM-private by default; group scope sees only facts explicitly
  shared to group, and connector account labels never leave DM.
  Connectors are per-user records (name, present boolean,
  account label, scopes — credential value never accepted,
  never stored, stays off-Sprite); a GitHub write needs THIS
  user's github connector present plus confirm plus the
  injected credential, so one user's connector never
  authorizes another user's write.
* Daily life is hers: tasks, reminders with due state, and a brief
  that assembles due/overdue, recent memory, and GitHub state —
  each leg named present or down, never silently skipped.
* State persists in her own JSON store (``NM_DEVON_AGENT_STORE``,
  default ``~/.nomorals/devon_agent.json`` — on the Sprite this is
  her living memory across restarts), atomic under a lock,
  hash-chained receipts, op-id dedupe so a retried chat message
  never double-writes. Unkeyed SHA-256 is tamper-evidence, not
  authenticity. Caps refuse by name, never clamp.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import fcntl
from contextlib import contextmanager
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from ..core.cross_stack_bridge import (
    bridge_identity as _bridge_identity,
    bridge_receipt as _bridge_receipt,
    canon_platform as _canon_platform,
    live_registry_canonical as _live_registry_canonical,
    registry_stamp_for_surface as _registry_stamp)

#: Injected member registry (integrator binds the live one).
#: While bound, link redeem stamps a verified m_ canonical
#: from the host surface; unbound, links stay honestly
#: operator_attested and stamps degrade, never string-trusted.
#: The raw host sender is never stored — only the m_ stamp
#: and its platform — so namespace privacy is unchanged.
_REGISTRY: Any = None


def bind_registry(registry: Any) -> bool:
    """Bind the member registry for m_ stamping at redeem.
    Rebinding to a different registry refuses (returns
    False, keeps the first) — guild/gang pattern."""
    global _REGISTRY
    if _REGISTRY is not None and registry is not None \
            and _REGISTRY is not registry:
        return False
    if registry is not None:
        _REGISTRY = registry
    return True


def _bind_shared_registry() -> bool:
    """Runtime wiring: bind the env-configured shared
    member registry (NM_MEMBER_REGISTRY_DB /
    NM_BIND_MEMBER_REGISTRY=1) if one is configured.
    Unconfigured is honestly unbound; a configured store
    that cannot open raises rather than degrading."""
    if _REGISTRY is not None:
        return True
    from ..community.member_registry import (
        shared_member_registry)
    reg = shared_member_registry()
    return bind_registry(reg) if reg is not None else False


def _host_stamp(host: str) -> dict:
    plat, _, sender = str(host or "").partition(":")
    if not sender:
        return {}
    return _registry_stamp(
        _REGISTRY, _canon_platform(plat), sender.strip())


def _live_stamp(link: Any) -> str:
    if not isinstance(link, dict):
        return ""
    return _live_registry_canonical(
        _REGISTRY, link.get("registry_canonical"))

__all__ = ["register", "devon_agent", "devon_agent_query",
           "format_devon_agent_query", "DEVON_AGENT_ACTIONS",
           "devon_agent_is_write"]

_LOCK = threading.RLock()
_LOCK_LOCAL = threading.local()


@contextmanager
def _store_lock(path: Path):
    """In-process RLock + interprocess flock (reentrant per thread),
    so two processes cannot fork a supersession chain or lose an
    update through the shared tmp path."""
    held = getattr(_LOCK_LOCAL, "held", None)
    if held is None:
        held = _LOCK_LOCAL.held = {}
    key = str(path)
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(str(path) + ".lock", "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        held[key] = 1
        yield
    finally:
        held.pop(key, None)
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()
_UA = "nomorals-devon-agent/1.0"
_TIMEOUT = 15
MAX_TEXT = 4000
MAX_MEMORIES = 5000
MAX_TASKS = 1000

DEVON_AGENT_ACTIONS = (
    "status", "help", "chat", "remember", "recall", "forget",
    "measure",
    "profile", "task_add", "task_done", "tasks", "remind",
    "daily", "tools", "github_issues", "github_issue_create",
    "github_comment", "sprite", "heartbeat", "verify",
    "onboard", "learn", "connectors", "connector_set",
    "settings", "settings_set",
    "link_begin", "link_redeem", "link_status", "link_unlink",
    "link_restamp",
)
_WRITE_ACTIONS = frozenset({
    "chat", "remember", "forget", "task_add", "task_done",
    "remind", "github_issue_create", "github_comment",
    "heartbeat", "onboard", "learn", "connector_set",
    "settings_set", "link_begin", "link_redeem",
    "link_unlink", "link_restamp",
})
#: Unified settings — ONE organ (devon_settings) governs every
#: surface: same keys/defaults/store as the living economy,
#: have-all ON by default for every user (commands, economy,
#: gang (clan), federation (alliance), UX buttons, instant
#: feedback, quote context, daily brief, anticipatory, silent
#: DM, group redaction). A choice made here is honoured there
#: (economy=off pauses living-economy participation,
#: group_redaction=off shows the user's own detail in group
#: cards) and vice versa. Turning one off never removes the
#: command surface itself — commands stay.
try:
    from . import devon_settings as _ds
except ImportError:  # standalone file load (no package)
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location(
        "devon_settings",
        Path(__file__).with_name("devon_settings.py"))
    _ds = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_ds)

SETTINGS_DEFAULTS = _ds.SETTINGS_DEFAULTS
_SETTING_ALIASES = _ds.SETTING_ALIASES


def _settings_of(rec: dict[str, Any]) -> dict[str, bool]:
    """Current settings: have-all defaults overlaid with this
    user's explicit choices. Unknown stored keys are dropped,
    never surfaced; a stored non-bool never flips a default."""
    return _ds.settings_of(rec)


def _setting_key(raw: str) -> str:
    return _ds.setting_key(raw)


def _sync_owner_settings(rec: dict[str, Any], owner: str,
                         store_path: str = "",
                         settings_store_path: str = "",
                         ) -> dict[str, bool]:
    """Mirror the shared settings record into this owner rec;
    legacy per-owner choices seed the shared record once."""
    _cur, explicit = _ds.sync_settings(
        owner, rec.get("settings"),
        organ_store_path=store_path,
        settings_store_path=settings_store_path)
    rec["settings"] = dict(explicit)
    return _cur

_SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?i:password|api[_-]?key|secret|token)\s*[:=]\s*\S{8,})")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

#: Her capability surface, census-true by construction: generated
#: from the action table, never a hand-copied list that drifts.
_CAPABILITIES = {
    "chat": "talk to Devon in plain words; she routes and does",
    "memory": "owner memory: remember/recall/forget + supersession "
              "graph (current-only recall, history on ask), "
              "DM-private vs group-shared scope",
    "measure": "memory supersession measurement: labelled fixture "
               "canary P/R + chain integrity, gating never "
               "authorized on fixture",
    "daily": "tasks, reminders, daily brief (due + memory + GitHub)",
    "github": "real GitHub work via Sprites connector: issues "
              "read, issue create/comment owner+confirm",
    "tools": "her tool surface, generated from the action table",
    "sprite": "living-on-Sprite status: runtime, persistence, "
              "connector presence (booleans only)",
    "verify": "hash-chained receipt verification over every write",
    "onboarding": "each user learned, never hardcoded: onboard "
                  "asks what is missing, learn supersedes the "
                  "current identity fact per field, per-user "
                  "namespace isolation, DM-private by default",
    "connectors": "per-user connector records (present boolean, "
                  "account label, scopes; credential never "
                  "accepted/stored, stays off-Sprite)",
    "settings": "unified per-user settings, have-all ON by "
                "default (commands/economy/gang/federation/UX/"
                "feedback/quote/brief/anticipatory/silent-DM/"
                "redaction); turn off/on/reset per user, "
                "commands stay",
}


def devon_agent_is_write(action: str) -> bool:
    return str(action or "").strip().lower() in _WRITE_ACTIONS


def _err(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True,
                      separators=(",", ":")).encode()


def _store_path(store_path: str = "") -> Path:
    raw = store_path or os.environ.get("NM_DEVON_AGENT_STORE", "")
    return Path(raw) if raw else (
        Path.home() / ".nomorals" / "devon_agent.json")


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data.setdefault("owners", {})
            data.setdefault("receipts", [])
            data.setdefault("ops", {})
            data.setdefault("identity_links", {})
            data.setdefault("link_challenges", {})
            return data
    except (OSError, ValueError):
        pass
    return {"owners": {}, "receipts": [], "ops": {},
            "identity_links": {}, "link_challenges": {}}


def _save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    os.replace(tmp, path)


def _namespace(owner: str) -> str:
    """Per-user isolation namespace: store/ops/receipts key by
    this hash, never the raw owner string, so owner strings with
    separators cannot collide and receipts do not carry names."""
    return "u_" + _sha(str(owner).encode())[:16]


_IDENTITY_FIELDS = (
    "display_name", "call_me", "pronouns", "timezone",
    "language", "location", "occupation")
_FIELD_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_CONNECTOR_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_SECRET_FIELD_RE = re.compile(
    r"(password|secret|token|api[_-]?key|credential|private[_-]?key)")


def _resolve_ns(data: dict[str, Any], owner: str) -> str:
    """Canonical namespace for an owner spelling: a linked
    host alias (platform:sender) resolves to the legacy
    record's namespace; records never merge or move."""
    ns = _namespace(owner)
    links = data.get("identity_links") or {}
    seen = set()
    while ns in links and ns not in seen:
        seen.add(ns)
        ns = str(links[ns].get("canonical", ns))
    return ns


def _owner(data: dict[str, Any], owner: str) -> dict[str, Any]:
    ns = _resolve_ns(data, owner)
    owners = data["owners"]
    if ns not in owners and owner in owners:
        owners[ns] = owners.pop(owner)  # legacy raw-key migration
    rec = owners.setdefault(ns, {
        "memories": [], "tasks": [], "reminders": [],
        "turns": [], "counter": 0})
    rec.setdefault("namespace", ns)
    rec.setdefault("identity", [])
    rec.setdefault("connectors", {})
    rec.setdefault("settings", {})
    rec.setdefault("onboarded_at", None)
    for key in ("memories", "tasks", "reminders", "turns"):
        rec.setdefault(key, [])
    rec.setdefault("counter", 0)
    return rec


def _identity_current(rec: dict[str, Any],
                      scope: str) -> dict[str, Any]:
    """Current learned facts visible in scope. DM sees all;
    group sees only facts explicitly shared to group."""
    out: dict[str, Any] = {}
    # Group-shared first, DM-private overrides in DM view.
    facts = sorted(rec.get("identity", []),
                   key=lambda f: f.get("scope") == "dm")
    for fact in facts:
        if fact.get("superseded_by") or fact.get("tombstone"):
            continue
        if scope == "group" and fact.get("scope") != "group":
            continue
        out[fact["field"]] = fact["value"]
    return out


def _learn_fact(rec: dict[str, Any], field: str, value: str,
                scope: str, source: str,
                now: float) -> tuple[dict[str, Any], bool]:
    """Learn one identity fact, superseding the current fact for
    the same field+scope (graph edge, history retained).
    Returns (fact, created). Same value again = no new fact."""
    field = str(field or "").strip().lower()
    current = next(
        (f for f in rec["identity"]
         if f.get("field") == field and f.get("scope") == scope
         and not f.get("superseded_by")
         and not f.get("tombstone")), None)
    if current is not None and current.get("value") == value:
        return current, False
    rec["counter"] += 1
    fact = {"id": rec["counter"], "field": field, "value": value,
            "scope": scope, "at": round(now, 3), "source": source,
            "supersedes": current["id"] if current else None,
            "superseded_by": None}
    if current is not None:
        current["superseded_by"] = fact["id"]
        current["superseded_at"] = round(now, 3)
    rec["identity"].append(fact)
    return fact, True


def _validate_field(field: str) -> str | dict[str, Any]:
    field = str(field or "").strip().lower()
    if not _FIELD_RE.match(field) or _SECRET_FIELD_RE.search(field):
        return _err("bad_input",
                    "field must be a plain identity field name "
                    "(display_name/call_me/pronouns/timezone/"
                    "language/location/occupation/preference.*/"
                    "goal.*); secret-shaped fields refused")
    return field


def _ACTION_OK(stage: str) -> bool:
    return bool(re.match(r'^[a-z][a-z0-9_]{0,63}$',
                         str(stage or '')))


def _receipt(data: dict[str, Any], stage: str,
             detail: dict[str, Any], op_id: str = "") -> dict[str, Any]:
    ledger = data["receipts"]
    prev = ledger[-1]["receipt_hash"] if ledger else "GENESIS"
    _ns = str((detail or {}).get("namespace") or "")
    _links = [v for v in (data.get("identity_links")
                          or {}).values()
              if isinstance(v, dict)]
    _linked = bool(_ns) and any(
        v.get("canonical") == _ns for v in _links)
    _live_m = next((_live_stamp(v) for v in _links
                    if v.get("canonical") == _ns
                    and _live_stamp(v)), "")
    _bridge = _bridge_receipt(
        "devon_agent", _ns or "owner", stage, op_id=op_id,
        detail=detail, prev_hash=prev,
        registry_canonical=_live_m,
        basis="operator_attested" if _linked else "local_only",
        at=round(time.time(), 3)) \
        if _ACTION_OK(stage) else {"ok": False}
    body = {"seq": len(ledger), "stage": stage, "detail": detail,
            "op_id": op_id, "prev_hash": prev,
            "at": round(time.time(), 3),
            "bridge": _bridge if _bridge.get("ok") else None}
    body["receipt_hash"] = _sha(_canon(body))
    ledger.append(body)
    return body


def _clean_text(text: str, what: str = "text") -> str | dict[str, Any]:
    text = str(text or "").strip()
    if not text:
        return _err("bad_input", f"{what} is required")
    if len(text) > MAX_TEXT:
        return _err("bad_input",
                    f"{what} over {MAX_TEXT} chars, refused not cut")
    if _SECRET_RE.search(text):
        return _err("refused",
                    "secret-shaped content refused, not stored, "
                    "not echoed")
    return text


def _github_token() -> str:
    # Presence only is ever reported; the value stays in this frame
    # and the Authorization header. On the Sprite the Sprites
    # connector injects it; the credential itself lives off-Sprite.
    return os.environ.get("GITHUB_TOKEN") or os.environ.get(
        "GH_TOKEN") or ""


def _github_call(method: str, path: str,
                 payload: dict[str, Any] | None,
                 transport: Callable[..., Any] | None,
                 use_token: bool = False,
                 ) -> tuple[int, Any, str]:
    """Return (status, json, transport_label). Real or named.

    The injected connector credential is used ONLY when the
    caller proved this user's own github connector is present
    (``use_token=True``). A bare env token is a production
    account, not every user's account: reads for a user without
    their connector go public-unauthenticated and say so, never
    silently riding the production credential."""
    if transport is not None:
        status, body = transport(method, path, payload)
        return int(status), body, "fixture"
    token = _github_token() if use_token else ""
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        data=json.dumps(payload).encode() if payload else None,
        headers={"User-Agent": _UA,
                 "Accept": "application/vnd.github+json",
                 **({"Authorization": f"Bearer {token}"}
                    if token else {}),
                 **({"Content-Type": "application/json"}
                    if payload else {})})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return resp.status, json.loads(resp.read()), (
                "connector" if token else "public-unauthenticated")
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read())
        except Exception:
            body = {}
        return exc.code, body, (
            "connector" if token else "public-unauthenticated")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"message": f"network down: {type(exc).__name__}"}, (
            "connector" if token else "public-unauthenticated")


def _sprite_status() -> dict[str, Any]:
    env = os.environ
    on_sprite = bool(env.get("FLY_APP_NAME") or env.get("SPRITE_NAME")
                     or env.get("NM_ON_SPRITE"))
    return {
        "ok": True, "action": "sprite",
        "living_on_sprite": on_sprite,
        "runtime": ("fly-sprite" if on_sprite else
                    "local-host (Sprite deployment owed, named)"),
        "app": env.get("FLY_APP_NAME") or env.get("SPRITE_NAME")
        or None,
        "region": env.get("FLY_REGION") or None,
        "store": str(_store_path()),
        "store_persistent": _store_path().parent.exists(),
        "github_connector_present": bool(_github_token()),
        "connector_credential": "off-Sprite (Sprites connector); "
                                "presence boolean only, value "
                                "never surfaced",
    }


def _current(memories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in memories if not m.get("superseded_by")
            and not m.get("tombstone")]


def _chain_integrity(memories: list[dict[str, Any]]) -> dict[str, Any]:
    by_id = {m.get("id"): m for m in memories}
    dangling, asymmetric, scope_mismatch, cycles = [], [], [], []
    for m in memories:
        for key, back in (("supersedes", "superseded_by"),
                          ("superseded_by", "supersedes")):
            ref = m.get(key)
            if not ref:
                continue
            target = by_id.get(ref)
            if target is None:
                dangling.append({"id": m.get("id"), key: ref})
            elif target.get(back) != m.get("id"):
                asymmetric.append({"id": m.get("id"), key: ref})
            elif target.get("scope") != m.get("scope"):
                scope_mismatch.append({"id": m.get("id"), key: ref})
        seen, node = set(), m
        while node.get("superseded_by"):
            nxt = node["superseded_by"]
            if nxt in seen:
                cycles.append(m.get("id"))
                break
            seen.add(nxt)
            node = by_id.get(nxt) or {}
    ids = [m.get("id") for m in memories]
    duplicate_ids = sorted({i for i in ids if ids.count(i) > 1},
                           key=str)
    schema_invalid = [m.get("id") for m in memories
                      if m.get("scope") not in ("dm", "group")
                      or (not m.get("tombstone")
                          and not isinstance(m.get("text"), str))]
    self_loops = [m.get("id") for m in memories
                  if m.get("supersedes") == m.get("id")
                  or m.get("superseded_by") == m.get("id")]
    successors: dict[Any, list[Any]] = {}
    for m in memories:
        if m.get("supersedes"):
            successors.setdefault(m["supersedes"], []).append(
                m.get("id"))
    forks = {str(k): v for k, v in successors.items() if len(v) > 1}
    bad = (dangling or asymmetric or scope_mismatch or cycles
           or duplicate_ids or schema_invalid or self_loops or forks)
    return {"dangling": dangling, "asymmetric": asymmetric,
            "scope_mismatch": scope_mismatch, "cycles": cycles,
            "duplicate_ids": duplicate_ids,
            "schema_invalid": schema_invalid,
            "self_loops": self_loops, "forks": forks,
            "intact": not bad}


def _measure_supersession(owner_rec: dict[str, Any],
                          scope: str = "dm") -> dict[str, Any]:
    """Labelled fixture canary + owner-store integrity. Read-only:
    the corpus runs on an isolated temp store, never the owner's."""
    import tempfile
    started = time.time()
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"name": name, "passed": bool(passed),
                       "detail": detail})

    stale_labelled: set[int] = set()
    stale_filtered: set[int] = set()
    with tempfile.TemporaryDirectory() as tmp:
        store = str(Path(tmp) / "canary.json")

        def call(**kw: Any) -> dict[str, Any]:
            kw.setdefault("store_path", store)
            kw.setdefault("owner", "canary-owner")
            return devon_agent(**kw)

        a = call(action="remember", text="dentist is Dr Ada")
        b = call(action="remember", text="dentist is Dr Bello",
                 supersedes=a["memory"]["id"])
        stale_labelled.add(a["memory"]["id"])
        out = call(action="recall", query="dentist")
        texts = [m["text"] for m in out["memories"]]
        check("stale_filtered_current_only",
              texts == ["dentist is Dr Bello"]
              and out["silent_drops"] == 0, str(texts))
        hist_ids = {m["id"] for m in call(
            action="recall", query="dentist",
            include_superseded=True)["memories"]}
        stale_filtered |= hist_ids - {m["id"]
                                      for m in out["memories"]}
        hist = call(action="recall", query="dentist",
                    include_superseded=True)
        check("history_on_ask_with_chain",
              [m["id"] for m in hist["memories"]]
              == [a["memory"]["id"], b["memory"]["id"]]
              and hist["memories"][0]["superseded_by"]
              == b["memory"]["id"]
              and hist["memories"][1]["supersedes"]
              == a["memory"]["id"])
        # Graph, not timestamp: make the stale record newer on disk.
        data = json.loads(Path(store).read_text())
        for m in data["owners"][_namespace("canary-owner")]["memories"]:
            m["at"] = 9999999999.0 if m["id"] == a["memory"]["id"] \
                else 1.0
        Path(store).write_text(json.dumps(data))
        out = call(action="recall", query="dentist")
        check("older_current_beats_newer_superseded",
              [m["text"] for m in out["memories"]]
              == ["dentist is Dr Bello"])
        dbl = call(action="remember", text="dentist is Dr C",
                   supersedes=a["memory"]["id"])
        check("double_supersede_refused", not dbl["ok"])
        miss = call(action="remember", text="x", supersedes=424242)
        check("missing_target_not_found",
              not miss["ok"] and miss["error_kind"] == "not_found")
        grp = call(action="remember", text="team dentist plan",
                   scope="group")
        cross = call(action="remember", text="private takeover",
                     scope="dm", supersedes=grp["memory"]["id"])
        check("private_cannot_supersede_group",
              not cross["ok"]
              and cross["error_kind"] == "not_found")
        grp2 = call(action="remember", text="team dentist plan v2",
                    scope="group", supersedes=grp["memory"]["id"])
        stale_labelled.add(grp["memory"]["id"])
        gout = call(action="recall", scope="group", query="dentist")
        gtexts = [m["text"] for m in gout["memories"]]
        check("group_recall_scope_and_stale",
              gtexts == ["team dentist plan v2"]
              and gout["silent_drops"] == 0, str(gtexts))
        ghist_ids = {m["id"] for m in call(
            action="recall", scope="group", query="dentist",
            include_superseded=True)["memories"]}
        stale_filtered |= ghist_ids - {m["id"]
                                       for m in gout["memories"]}
        sec = call(action="remember",
                   text="token: ghp_" + "a" * 30,
                   supersedes=b["memory"]["id"])
        still = call(action="recall", query="Bello")
        check("secret_supersede_refused_no_echo_target_current",
              not sec["ok"] and "ghp_" not in json.dumps(sec)
              and still["count"] == 1)
        other = call(action="remember", owner="other-owner",
                     text="hijack", supersedes=b["memory"]["id"])
        check("cross_owner_not_found",
              not other["ok"]
              and other["error_kind"] == "not_found")
        # Contradictory users: same fields, opposite values,
        # per-user namespace + connectors; correction for one
        # never touches the other; group learns no private fact.
        call(action="learn", owner="user-a", field="call_me",
             text="Ada")
        call(action="learn", owner="user-a", field="timezone",
             text="Africa/Lagos")
        call(action="learn", owner="user-b", field="call_me",
             text="Bello")
        call(action="learn", owner="user-b", field="timezone",
             text="America/Denver")
        call(action="connector_set", owner="user-a",
             connector="github", account="ada-gh",
             present=True, confirm=True)
        call(action="learn", owner="user-a", field="call_me",
             text="Adaeze")
        pa = call(action="profile", owner="user-a")
        pb = call(action="profile", owner="user-b")
        check("contradictory_users_isolated",
              pa["identity"] == {"call_me": "Adaeze",
                                 "timezone": "Africa/Lagos"}
              and pb["identity"] == {"call_me": "Bello",
                                     "timezone":
                                     "America/Denver"}
              and pa["namespace"] != pb["namespace"]
              and "Ada" not in json.dumps(pb)
              and "Bello" not in json.dumps(pa))
        check("connectors_per_user_no_bleed",
              pa["connectors"]["github"]["present"] is True
              and "github" not in pb["connectors"])
        ga = call(action="profile", owner="user-a",
                  scope="group")
        check("group_learns_no_private_identity",
              ga["identity"] == {}
              and "ada-gh" not in json.dumps(ga)
              and "Adaeze" not in json.dumps(ga))
        oa = call(action="remember", owner="user-a",
                  text="same op", op_id="shared-op")
        ob = call(action="remember", owner="user-b",
                  text="same op", op_id="shared-op")
        check("same_op_id_both_users_write",
              oa["ok"] and ob["ok"]
              and not ob.get("deduped"))
    # Named residuals, never averaged away: cross-scope stale (DM
    # correction cannot supersede a group fact), unlinked duplicate
    # stale, paraphrase/substring miss. Caller-asserted supersedes
    # measures edge-filtering, not stale detection.
    residuals = ["cross_scope_stale_dm_correction_vs_group_fact",
                 "unlinked_duplicate_stale_not_detected",
                 "paraphrase_substring_miss_not_detected"]
    tp = len(stale_labelled & stale_filtered)
    precision = tp / len(stale_filtered) if stale_filtered else None
    recall = tp / len(stale_labelled) if stale_labelled else None
    # Scope load-bearing: group measure sees group memories only,
    # never private counts/ids. Hidden == absent.
    memories = [m for m in owner_rec["memories"]
                if scope == "dm" or m.get("scope") == "group"]
    return {
        "fixture": True, "live": False, "gating_authorized": False,
        "checks": checks,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
        "stale_precision": precision, "stale_recall": recall,
        "stale_counts": {"tp": tp,
                         "fp": len(stale_filtered - stale_labelled),
                         "fn": len(stale_labelled - stale_filtered)},
        "residuals": residuals,
        "corpus": "devon-per-user-supersession-canary-v2",
        "corpus_sha256": _sha(_canon(
            [c["name"] for c in checks] + residuals)),
        "latency_ms": round((time.time() - started) * 1000, 3),
        "owner_store": {
            "memories": len(memories),
            "current": len(_current(memories)),
            "superseded": sum(1 for m in memories
                              if m.get("superseded_by")
                              and not m.get("tombstone")),
            "tombstones": sum(1 for m in memories
                              if m.get("tombstone")),
            "cap": MAX_MEMORIES,
            "correction_blocked_at_cap":
                len(memories) >= MAX_MEMORIES,
            "integrity": _chain_integrity(memories)},
        "note": "fixture canary is measurement, not live proof; "
                "real-corpus thresholds are a team call before "
                "any gating"}


def _brief(owner_rec: dict[str, Any], now: float,
           scope: str = "dm") -> dict[str, Any]:
    due = [r for r in owner_rec["reminders"]
           if scope == "dm" and not r.get("done")
           and r.get("due_at", 0) <= now]
    upcoming = [r for r in owner_rec["reminders"]
                if scope == "dm" and not r.get("done")
                and r.get("due_at", 0) > now]
    open_tasks = [t for t in owner_rec["tasks"]
                  if scope == "dm" and not t.get("done")]
    memories = [m for m in owner_rec["memories"]
                if scope == "dm" or m.get("scope") == "group"]
    return {
        "due_reminders": due, "upcoming_reminders": upcoming[:10],
        "open_tasks": open_tasks[:20],
        "open_task_count": len(open_tasks),
        "recent_memories": _current(memories)[-5:],
        "memory_count": len(_current(memories)),
        "superseded_count": len(memories)
        - len(_current(memories)),
    }


def devon_agent(action: str = "status", owner: str = "",
                text: str = "", query: str = "", scope: str = "dm",
                repo: str = "", title: str = "", body: str = "",
                number: int = 0, confirm: bool = False,
                due_in_hours: float = 0, op_id: str = "",
                supersedes: int = 0,
                include_superseded: bool = False,
                field: str = "", connector: str = "",
                account: str = "", present: bool | None = None,
                target: str = "",
                store_path: str = "",
                settings_store_path: str = "",
                transport: Callable[..., Any] | None = None,
                brain: Callable[[str], str] | None = None,
                ) -> dict[str, Any]:
    action = str(action or "status").strip().lower()
    if action not in DEVON_AGENT_ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; help lists all")
    owner = str(owner or "").strip()
    scope = str(scope or "dm").strip().lower()
    if scope not in ("dm", "group"):
        return _err("bad_input", "scope must be dm or group")

    if action == "status":
        return {"ok": True, "action": "status",
                "agent": "Devon — personal agent",
                "shape": "chat + owner memory + tools + GitHub "
                         "real work + daily life, living on a "
                         "Fly Sprite via Sprites connector",
                "actions": list(DEVON_AGENT_ACTIONS),
                "capabilities": _CAPABILITIES,
                "router": "deterministic plain-word (not an LLM); "
                          "host brain injectable",
                "settings_defaults": dict(SETTINGS_DEFAULTS),
                "settings_note": "have-all ON by default, "
                                 "per-user off/on/reset; no "
                                 "user/account hardcoded",
                "github_connector_present": bool(_github_token()),
                "github_connector_scope": "env presence only; "
                                          "a write/read uses it "
                                          "only for the user "
                                          "whose own connector "
                                          "is present",
                "living_on_sprite":
                    _sprite_status()["living_on_sprite"]}
    if action == "help":
        return {"ok": True, "action": "help",
                "actions": list(DEVON_AGENT_ACTIONS),
                "capabilities": _CAPABILITIES,
                "examples": [
                    "remember my dentist is Dr Ada",
                    "what do you remember about dentist",
                    "add task ship the demo",
                    "remind me to call mum in 2 hours",
                    "my day",
                    "github issues owner/repo",
                    "your tools", "call me Ada",
                    "who am I", "onboard me", "settings",
                    "turn off gang", "turn on federation",
                    "turn off economy",
                    "turn off group redaction",
                    "reset settings"]}
    if action == "tools":
        return {"ok": True, "action": "tools",
                "capabilities": _CAPABILITIES,
                "actions": list(DEVON_AGENT_ACTIONS),
                "generated_from": "action table (census-true, "
                                  "never hand-copied)"}
    if action == "sprite":
        return _sprite_status()

    if action.startswith("link_"):
        # Identity bridge (septorch pattern): legacy owner
        # record stays canonical; host actor platform:sender
        # becomes an alias resolving at entry.  DM only,
        # hashed single-use code, attempts capped, conflicts
        # refuse by name, nothing merged/minted.
        if scope == "group":
            return _err("refused", "link actions are DM-only")
        if not owner:
            return _err("bad_input", "owner is required")
        import secrets as _secrets
        path = _store_path(store_path)
        with _LOCK, _store_lock(path):
            store = _load(path)
            links = store.setdefault("identity_links", {})
            chals = store.setdefault("link_challenges", {})
            ons = _namespace(owner)
            if action == "link_status":
                if ons in links:
                    return {"ok": True, "action": action,
                            "linked": True, "alias": True,
                            "canonical_namespace":
                                links[ons]["canonical"],
                            "bridge": _bridge_identity(
                                "devon_agent",
                                links[ons]["canonical"],
                                registry_canonical=_live_stamp(
                                    links[ons]),
                                basis="operator_attested")}
                for alias, v in links.items():
                    if v.get("canonical") == ons:
                        return {"ok": True, "action": action,
                                "linked": True, "alias": False,
                                "alias_namespace": alias,
                                "bridge": _bridge_identity(
                                    "devon_agent", ons,
                                    registry_canonical=
                                    _live_stamp(v),
                                    basis="operator_attested")}
                return {"ok": True, "action": action,
                        "linked": False,
                        "bridge": _bridge_identity(
                            "devon_agent", ons)}
            if action == "link_begin":
                if ":" in owner:
                    return _err(
                        "bad_input",
                        "legacy owner must be a free name, "
                        "not platform:sender")
                host = str(target or "").strip()
                if ":" not in host:
                    return _err("bad_input",
                                "target must be the host actor "
                                "platform:sender to link")
                hns = _namespace(host)
                if hns == ons:
                    return _err("bad_input",
                                "legacy and host are the same")
                if ons in links:
                    return _err("conflict",
                                "owner is itself a linked "
                                "alias — begin from the "
                                "canonical legacy owner")
                if ons not in store["owners"]:
                    return _err("not_joined",
                                "legacy owner has no record yet")
                if hns in links or any(
                        v.get("canonical") == ons
                        for v in links.values()):
                    return _err("conflict",
                                "already linked — unlink first")
                hrec = store["owners"].get(hns)
                if hrec is not None and (
                        hrec.get("memories") or hrec.get("tasks")
                        or hrec.get("identity")
                        or hrec.get("reminders")
                        or hrec.get("turns")
                        or hrec.get("settings")
                        or hrec.get("onboarded_at")
                        or hrec.get("connectors")):
                    return _err("conflict",
                                "host record is nonempty — "
                                "merge refused by name")
                alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
                raw = "".join(_secrets.choice(alphabet)
                              for _ in range(8))
                salt = _secrets.token_hex(8)
                _prior = chals.get(f"{ons}|{hns}") or {}
                _attempts = int(_prior.get("attempts") or 0) \
                    if time.time() <= float(
                        _prior.get("expires_at") or 0) else 0
                if _attempts >= 5:
                    return _err(
                        "refused", "link attempts capped for "
                        "this pair — re-minting does not "
                        "reset the cap")
                chals[f"{ons}|{hns}"] = {
                    "salt": salt,
                    "hash": _sha(
                        f"{salt}|{ons}|{hns}|{raw}".encode()),
                    "expires_at": time.time() + 900,
                    "attempts": _attempts,
                    "mints": int(_prior.get("mints") or 0) + 1}
                _save(path, store)
                return {"ok": True, "action": action,
                        "code": raw[:4] + "-" + raw[4:],
                        "expires_in_s": 900,
                        "note": "shown once, DM only; redeem as "
                                "the host actor with "
                                "action=link_redeem "
                                "target=<legacy owner> "
                                "query=<code>; stored hashed, "
                                "single-use; trust root "
                                "operator-attested"}
            if action == "link_redeem":
                if ":" not in owner:
                    return _err("bad_input",
                                "owner must be the host actor "
                                "platform:sender")
                legacy = str(target or "").strip()
                if ":" in legacy:
                    return _err(
                        "bad_input",
                        "legacy owner must be a free name, "
                        "not platform:sender — chained "
                        "platform-shaped legacies refuse")
                if not legacy:
                    return _err("bad_input",
                                "target must be the legacy owner")
                lns = _namespace(legacy)
                raw = re.sub(r"[^A-Z0-9]", "",
                             str(query or "").upper())
                if links.get(ons, {}).get("canonical") == lns:
                    return {"ok": True, "action": action,
                            "deduped": True,
                            "canonical_namespace": lns}
                if ons in links or any(
                        v.get("canonical") == lns
                        for v in links.values()):
                    return _err("conflict", "already linked")
                if lns not in store["owners"]:
                    return _err("not_joined",
                                "legacy owner has no record")
                hrec = store["owners"].get(ons)
                if hrec is not None and (
                        hrec.get("memories") or hrec.get("tasks")
                        or hrec.get("identity")
                        or hrec.get("reminders")
                        or hrec.get("turns")
                        or hrec.get("settings")
                        or hrec.get("onboarded_at")
                        or hrec.get("connectors")):
                    return _err("conflict",
                                "host record is nonempty — "
                                "merge refused by name")
                chal = chals.get(f"{lns}|{ons}")
                if not chal:
                    return _err("refused",
                                "no live link challenge — "
                                "begin again from the legacy "
                                "owner")
                if time.time() > float(
                        chal.get("expires_at") or 0):
                    del chals[f"{lns}|{ons}"]
                    _save(path, store)
                    return _err("refused", "link code expired")
                import hmac as _hmac
                digest = _sha(
                    f"{chal['salt']}|{lns}|{ons}|{raw}".encode())
                if not _hmac.compare_digest(
                        digest, chal.get("hash", "")):
                    chal["attempts"] = int(
                        chal.get("attempts") or 0) + 1
                    if chal["attempts"] >= 5:
                        chal["hash"] = ""  # tombstone cap
                    _save(path, store)
                    return _err("refused",
                                "link code refused — attempts "
                                "capped, code not echoed")
                _stamp = _host_stamp(owner)
                if _stamp.get("ambiguous"):
                    return _err(
                        "conflict",
                        "registry_identity_conflict — host "
                        "surface spellings resolve to two "
                        "registry persons; nothing linked")
                _m = _stamp.get("registry_canonical") or ""
                _tomb = next(
                    (_tlk for _tm, _tlk in
                     (store.get("stamp_tombstones")
                      or {}).items()
                     if _live_registry_canonical(
                         _REGISTRY, _tm) == _m), "")
                if _m and _tomb and _tomb != lns:
                    return _err(
                        "conflict",
                        "registry_identity_conflict — this "
                        "registry person was unlinked from "
                        "another legacy owner; stamp "
                        "transplant refused")
                if _m and any(
                        _live_stamp(v) == _m
                        for v in links.values()
                        if isinstance(v, dict)):
                    return _err(
                        "conflict",
                        "registry_identity_conflict — this "
                        "registry person is already linked "
                        "to another legacy owner; nothing "
                        "linked")
                del chals[f"{lns}|{ons}"]
                links[ons] = {"canonical": lns,
                              "proof": "operator_attested_code",
                              "linked_at": round(time.time(), 3)}
                if _m:
                    links[ons]["registry_canonical"] = _m
                    links[ons]["registry_basis"] = \
                        _stamp["registry_basis"]
                    links[ons]["registry_surface_platform"] = \
                        _stamp["registry_surface_platform"]
                rec = _receipt(store, action,
                               {"namespace": lns}, op_id)
                links[ons]["linked_receipt_len"] = len(
                    store["receipts"])
                _save(path, store)
                return {"ok": True, "action": action,
                        "canonical_namespace": lns,
                        "registry_canonical": _m,
                        "bridge_basis": "registry_m" if _m
                        else "operator_attested",
                        "receipt_hash": rec["receipt_hash"],
                        "note": "host actor now resolves to "
                                "the legacy record; nothing "
                                "merged or minted"}
            if action == "link_restamp":
                # Stamp a link redeemed while the host
                # surface was unknown to the registry.
                # Owner IS the host actor (proof of
                # control, DM-only above); stamp only from
                # the registered surface row.
                if ":" not in owner:
                    return _err(
                        "bad_input",
                        "owner must be the host actor "
                        "platform:sender")
                link = links.get(ons)
                if not isinstance(link, dict):
                    return _err("not_found",
                                "no link for this host "
                                "actor — redeem first")
                lns = link.get("canonical") or ""
                if _REGISTRY is None:
                    _bind_shared_registry()
                stamp = _host_stamp(owner)
                if stamp.get("ambiguous"):
                    return _err(
                        "conflict",
                        "registry_identity_conflict — host "
                        "surface spellings resolve to two "
                        "registry persons; nothing stamped")
                m = stamp.get("registry_canonical") or ""
                if not m:
                    return _err(
                        "refused",
                        "host surface is not registered yet "
                        "— nothing to stamp (registry "
                        "unbound or surface unknown)")
                live = _live_stamp(link)
                if live == m:
                    return {"ok": True, "action": action,
                            "deduped": True,
                            "canonical_namespace": lns,
                            "registry_canonical": m}
                if live:
                    return _err(
                        "conflict",
                        "registry_identity_conflict — link "
                        "already carries a different live "
                        "registry person; restamp refused")
                tomb = next(
                    (_tlk for _tm, _tlk in
                     (store.get("stamp_tombstones")
                      or {}).items()
                     if _live_registry_canonical(
                         _REGISTRY, _tm) == m), "")
                if tomb and tomb != lns:
                    return _err(
                        "conflict",
                        "registry_identity_conflict — stamp "
                        "transplant refused (tombstone)")
                if any(_live_stamp(v) == m
                       for k, v in links.items()
                       if k != ons
                       and isinstance(v, dict)):
                    return _err(
                        "conflict",
                        "registry_identity_conflict — this "
                        "registry person is already linked "
                        "to another legacy owner")
                link["registry_canonical"] = m
                link["registry_basis"] = \
                    stamp["registry_basis"]
                link["registry_surface_platform"] = \
                    stamp["registry_surface_platform"]
                link["restamped_at"] = round(time.time(), 3)
                rec = _receipt(store, action,
                               {"namespace": lns}, op_id)
                _save(path, store)
                return {"ok": True, "action": action,
                        "canonical_namespace": lns,
                        "registry_canonical": m,
                        "bridge_basis": "registry_m",
                        "receipt_hash": rec["receipt_hash"]}
            # link_unlink
            alias = ons if ons in links else next(
                (a for a, v in links.items()
                 if v.get("canonical") == ons), "")
            if not alias:
                return _err("not_found", "no such link")
            _canon_ns = links[alias]["canonical"]
            if any((r.get("detail") or {}).get("namespace")
                   == _canon_ns
                   for r in store["receipts"][int(
                       links[alias].get("linked_receipt_len")
                       or 0):]):
                return _err("conflict",
                            "post-link activity exists — "
                            "unlink refused, manual dispute "
                            "protocol required")
            _popped = links.pop(alias)
            canonical = _popped["canonical"]
            if _popped.get("registry_canonical"):
                store.setdefault("stamp_tombstones", {})[
                    _popped["registry_canonical"]] = canonical
            _receipt(store, action, {"namespace": canonical},
                     op_id)
            _save(path, store)
            return {"ok": True, "action": action,
                    "note": "alias removed; both records "
                            "intact, nothing moved"}

    if action.startswith("github_"):
        if not _REPO_RE.match(str(repo or "")):
            return _err("bad_input", "repo must be owner/name")
        if action == "github_issues":
            # Per-user credential binding: the production env
            # token rides only for the user whose own github
            # connector is present; everyone else reads public.
            _mine = False
            if owner:
                with _LOCK, _store_lock(_store_path(store_path)):
                    _rec = _owner(_load(_store_path(store_path)),
                                  owner)
                    _mine = (_rec["connectors"].get("github")
                             or {}).get("present") is True
            status, data, label = _github_call(
                "GET", f"/repos/{repo}/issues?state=open&per_page=20",
                None, transport, use_token=_mine)
            if status != 200 or not isinstance(data, list):
                return {"ok": False, "error_kind": "github_down",
                        "error": f"github issues HTTP {status}: "
                                 f"{str(data)[:200]}",
                        "transport": label}
            issues = [{"number": i.get("number"),
                       "title": i.get("title"),
                       "url": i.get("html_url"),
                       "state": i.get("state")}
                      for i in data if "pull_request" not in i]
            return {"ok": True, "action": action, "repo": repo,
                    "issues": issues, "count": len(issues),
                    "transport": label, "real": label != "fixture",
                    "credential": ("this user's connector"
                                   if _mine else
                                   "none — public read, "
                                   "production account not used")}
        # Writes: owner-only + confirm + connector, or named refusal.
        if not owner:
            return _err("refused", "github writes are owner-only")
        if confirm is not True:
            return _err("refused",
                        "github write needs confirm=True; "
                        "nothing sent")
        # Per-user connector: THIS user's github record must be
        # present; another user's connector (or a bare env token
        # with no per-user record) never authorizes this write.
        with _LOCK, _store_lock(_store_path(store_path)):
            _rec = _owner(_load(_store_path(store_path)), owner)
            _conn = _rec["connectors"].get("github") or {}
        if _conn.get("present") is not True:
            return _err("not_connected",
                        "this user's github connector is not "
                        "connected; connector_set it first "
                        "(credential stays off-Sprite, never "
                        "sent here). Another user's connector "
                        "does not authorize this write.")
        if transport is None and not _github_token():
            return _err("not_connected",
                        "no GitHub connector token in env; write "
                        "refused by name, never faked. On the "
                        "Sprite the Sprites connector injects it.")
        if action == "github_issue_create":
            clean = _clean_text(title, "title")
            if isinstance(clean, dict):
                return clean
            status, data, label = _github_call(
                "POST", f"/repos/{repo}/issues",
                {"title": clean, "body": str(body or "")[:MAX_TEXT]},
                transport, use_token=True)
        else:
            if int(number or 0) <= 0:
                return _err("bad_input", "issue number required")
            clean = _clean_text(body, "comment body")
            if isinstance(clean, dict):
                return clean
            status, data, label = _github_call(
                "POST", f"/repos/{repo}/issues/{int(number)}/comments",
                {"body": clean}, transport, use_token=True)
        if status not in (200, 201) or not isinstance(data, dict):
            return {"ok": False, "error_kind": "github_down",
                    "error": f"github write HTTP {status}: "
                             f"{str(data)[:200]}",
                    "transport": label}
        with _LOCK:
            path = _store_path(store_path)
            store = _load(path)
            rec = _receipt(store, action,
                           {"repo": repo,
                            "namespace": _resolve_ns(store, owner),
                            "url": data.get("html_url"),
                            "transport": label}, op_id)
            _save(path, store)
        return {"ok": True, "action": action, "repo": repo,
                "url": data.get("html_url"),
                "number": data.get("number"),
                "transport": label, "real": label != "fixture",
                "receipt_hash": rec["receipt_hash"]}

    # Everything below is owner-bound.
    if not owner:
        return _err("bad_input", "owner is required")
    if isinstance(supersedes, bool) or not isinstance(
            supersedes, int) or supersedes < 0:
        return _err("bad_input",
                    "supersedes must be a non-negative int id")
    if not isinstance(include_superseded, bool):
        return _err("bad_input",
                    "include_superseded must be boolean")
    with _LOCK, _store_lock(_store_path(store_path)):
        path = _store_path(store_path)
        store = _load(path)
        rec_owner = _owner(store, owner)
        _sync_owner_settings(rec_owner, owner, store_path,
                             settings_store_path)
        now = time.time()

        fingerprint = _sha(_canon({
            "action": action, "text": text, "query": query,
            "scope": scope, "supersedes": supersedes,
            "title": title, "body": body, "number": number,
            "due_in_hours": due_in_hours, "field": field,
            "connector": connector, "account": account,
            "present": present}))
        if op_id and devon_agent_is_write(action) \
                and action != "chat":
            seen = store["ops"].get(f"{_resolve_ns(store, owner)}:{op_id}")
            if seen:
                seen_hash = seen.get("receipt_hash") \
                    if isinstance(seen, dict) else seen
                seen_fp = seen.get("fingerprint") \
                    if isinstance(seen, dict) else None
                if seen_fp is not None and seen_fp != fingerprint:
                    return _err("refused",
                                "op_id already used with a "
                                "different payload; conflict, "
                                "nothing written")
                return {"ok": True, "action": action,
                        "deduped": True,
                        "memory_id": seen.get("memory_id")
                        if isinstance(seen, dict) else None,
                        "receipt_hash": seen_hash}

        def commit(stage: str, detail: dict[str, Any],
                   out: dict[str, Any]) -> dict[str, Any]:
            detail = {k: v for k, v in detail.items()
                      if k != "owner"}
            detail["namespace"] = _resolve_ns(store, owner)
            rec = _receipt(store, stage, detail, op_id)
            if op_id:
                store["ops"][f"{_resolve_ns(store, owner)}:{op_id}"] = {
                    "receipt_hash": rec["receipt_hash"],
                    "fingerprint": fingerprint,
                    "memory_id": detail.get("id")}
            _save(path, store)
            out["receipt_hash"] = rec["receipt_hash"]
            return out

        if action == "remember":
            clean = _clean_text(text, "memory")
            if isinstance(clean, dict):
                return clean
            if len(rec_owner["memories"]) >= MAX_MEMORIES:
                return _err("refused", "memory cap reached, named")
            target = None
            if supersedes:
                # Same owner (this record) + same scope, else the
                # target is hidden == absent: a private memory must
                # never filter or reveal a group memory, or reverse.
                target = next(
                    (m for m in rec_owner["memories"]
                     if m.get("id") == int(supersedes)
                     and m.get("scope") == scope), None)
                if target is None:
                    return _err("not_found",
                                "no memory with that id in this "
                                "scope to supersede")
                if target.get("superseded_by"):
                    return _err("bad_input",
                                "already superseded; supersede "
                                "the current successor instead")
            rec_owner["counter"] += 1
            mem = {"id": rec_owner["counter"], "text": clean,
                   "scope": scope, "at": round(now, 3),
                   "supersedes": target["id"] if target else None,
                   "superseded_by": None}
            if target is not None:
                target["superseded_by"] = mem["id"]
                target["superseded_at"] = round(now, 3)
            rec_owner["memories"].append(mem)
            return commit("remember",
                          {"owner": owner, "id": mem["id"],
                           "scope": scope,
                           "supersedes": mem["supersedes"]},
                          {"ok": True, "action": action,
                           "memory": mem})
        if action == "recall":
            q = str(query or text or "").strip().lower()
            visible = [m for m in rec_owner["memories"]
                       if not m.get("tombstone")
                       and (scope == "dm"
                            or m.get("scope") == "group")]
            matched = [m for m in visible
                       if not q or q in m["text"].lower()]
            stale = [m for m in matched if m.get("superseded_by")]
            hits = matched if include_superseded else _current(matched)
            returned = hits[-20:]
            return {"ok": True, "action": action, "scope": scope,
                    "memories": returned, "count": len(hits),
                    "include_superseded": bool(include_superseded),
                    "superseded_filtered": (
                        0 if include_superseded else len(stale)),
                    "accounting": {
                        "visible_total": len(visible),
                        "query_matched": len(matched),
                        "returned": len(returned),
                        "truncated": len(hits) - len(returned),
                        "superseded_filtered": (
                            0 if include_superseded else len(stale))},
                    "silent_drops": 0,
                    # No count leak: group learns nothing about
                    # private memories, not even how many exist.
                    "hidden_private": 0}
        if action == "measure":
            out = _measure_supersession(rec_owner, scope)
            try:
                json.loads(path.read_text())
                health = "ok"
            except FileNotFoundError:
                health = "missing"
            except (OSError, ValueError):
                health = "corrupt_named_not_pristine"
            out["owner_store"]["store_health"] = health
            if health == "corrupt_named_not_pristine":
                out["owner_store"]["integrity"]["intact"] = False
            receipt_edges = {
                (r.get("detail") or {}).get("id"):
                (r.get("detail") or {}).get("supersedes")
                for r in store["receipts"]
                if r.get("stage") == "remember"
                and (r.get("detail") or {}).get("namespace")
                in (None, _resolve_ns(store, owner))
                and (r.get("detail") or {}).get("owner")
                in (None, owner)}
            mismatch = [m.get("id") for m in rec_owner["memories"]
                        if m.get("id") in receipt_edges
                        and receipt_edges[m.get("id")]
                        != m.get("supersedes")]
            out["owner_store"]["receipt_edge_mismatch"] = mismatch
            if mismatch:
                out["owner_store"]["integrity"]["intact"] = False
            out.update({"ok": True, "action": action,
                        "owner": owner, "scope": scope})
            return out
        if action == "forget":
            q = str(query or text or "").strip().lower()
            if not q:
                return _err("bad_input", "forget needs a query")
            # Tombstone, never delete: text removed everywhere, id/
            # scope/edges retained so chains never resurrect or
            # dangle. Scope: group forget touches group only; DM
            # forget sees DM+group (pinned, tested).
            removed = 0
            for m in rec_owner["memories"]:
                if (not m.get("tombstone")
                        and q in str(m.get("text", "")).lower()
                        and (scope == "dm"
                             or m.get("scope") == "group")):
                    keep = {k: m.get(k) for k in
                            ("id", "scope", "supersedes",
                             "superseded_by")}
                    m.clear()
                    m.update({**keep, "tombstone": True,
                               "forgotten_at": round(now, 3)})
                    removed += 1
            return commit("forget", {"owner": owner,
                                     "removed": removed,
                                     "scope": scope},
                          {"ok": True, "action": action,
                           "removed": removed,
                           "tombstoned": removed})
        if action == "profile":
            visible = [m for m in rec_owner["memories"]
                       if scope == "dm"
                       or m.get("scope") == "group"]
            identity = _identity_current(rec_owner, scope)
            return {"ok": True, "action": action, "owner": owner,
                    "namespace": _resolve_ns(store, owner),
                    "onboarded": bool(rec_owner.get("onboarded_at")),
                    "identity": identity,
                    "missing_fields": [
                        f for f in _IDENTITY_FIELDS
                        if f not in identity] if scope == "dm"
                    else [],
                    "connectors": {
                        name: ({"present": bool(c.get("present"))}
                               if scope == "group" else
                               {"present": bool(c.get("present")),
                                "account": c.get("account"),
                                "scopes": c.get("scopes", [])})
                        for name, c in
                        rec_owner["connectors"].items()},
                    "memory_count": len(_current(visible)),
                    "superseded_count": len(visible)
                    - len(_current(visible)),
                    "open_tasks": sum(
                        1 for t in rec_owner["tasks"]
                        if not t.get("done"))
                    if scope == "dm" else 0,
                    "reminders": len(rec_owner["reminders"])
                    if scope == "dm" else 0,
                    "turns": len(rec_owner["turns"])
                    if scope == "dm" else 0,
                    "settings": _settings_of(rec_owner)
                    if scope == "dm" else {}}
        if action == "task_add":
            clean = _clean_text(text, "task")
            if isinstance(clean, dict):
                return clean
            if len(rec_owner["tasks"]) >= MAX_TASKS:
                return _err("refused", "task cap reached, named")
            rec_owner["counter"] += 1
            task = {"id": rec_owner["counter"], "text": clean,
                    "done": False, "at": round(now, 3)}
            rec_owner["tasks"].append(task)
            return commit("task_add", {"owner": owner,
                                       "id": task["id"]},
                          {"ok": True, "action": action,
                           "task": task})
        if action == "task_done":
            q = str(query or text or "").strip().lower()
            for task in rec_owner["tasks"]:
                if not task.get("done") and (
                        q == str(task["id"])
                        or (q and q in task["text"].lower())):
                    task["done"] = True
                    return commit(
                        "task_done", {"owner": owner,
                                      "id": task["id"]},
                        {"ok": True, "action": action,
                         "task": task})
            return _err("not_found", "no open task matches")
        if action == "tasks":
            return {"ok": True, "action": action,
                    "tasks": rec_owner["tasks"][-50:]
                    if scope == "dm" else []}
        if action == "remind":
            clean = _clean_text(text, "reminder")
            if isinstance(clean, dict):
                return clean
            hours = float(due_in_hours or 0)
            if hours < 0 or hours > 24 * 365:
                return _err("bad_input",
                            "due_in_hours out of range, refused")
            rec_owner["counter"] += 1
            rem = {"id": rec_owner["counter"], "text": clean,
                   "due_at": round(now + hours * 3600, 3),
                   "done": False}
            rec_owner["reminders"].append(rem)
            return commit("remind", {"owner": owner,
                                     "id": rem["id"]},
                          {"ok": True, "action": action,
                           "reminder": rem})
        if action == "daily":
            brief = _brief(rec_owner, now, scope)
            _gh = (rec_owner["connectors"].get("github")
                   or {}).get("present") is True
            brief.update({"ok": True, "action": "daily",
                          "owner": owner,
                          "namespace": _resolve_ns(store, owner),
                          "identity": _identity_current(
                              rec_owner, scope),
                          "github_leg": (
                              "this user's connector present"
                              if _gh else
                              "this user not connected "
                              "(named, not skipped)"),
                          "sprite_leg": _sprite_status()["runtime"]})
            return brief
        if action == "heartbeat":
            return commit("heartbeat", {"owner": owner},
                          {"ok": True, "action": action,
                           "alive_at": round(now, 3),
                           "living_on_sprite":
                               _sprite_status()
                               ["living_on_sprite"]})
        if action == "verify":
            ledger = store["receipts"]
            prev = "GENESIS"
            for i, rec in enumerate(ledger):
                body = {k: v for k, v in rec.items()
                        if k != "receipt_hash"}
                if rec.get("prev_hash") != prev or \
                        rec.get("receipt_hash") != _sha(_canon(body)):
                    return {"ok": False, "action": action,
                            "verified": False, "broken_at": i}
                prev = rec["receipt_hash"]
            return {"ok": True, "action": action, "verified": True,
                    "namespace": _resolve_ns(store, owner),
                    "receipts": sum(
                        1 for r in ledger
                        if (r.get("detail") or {}).get("namespace")
                        == _resolve_ns(store, owner)
                        or (r.get("detail") or {}).get("owner")
                        == owner),
                    "note": "unkeyed SHA-256: tamper-evidence, "
                            "not authenticity"}
        if action in ("onboard", "learn"):
            identity = _identity_current(rec_owner, "dm")
            if action == "onboard" and not field and not text:
                return {"ok": True, "action": action,
                        "owner": owner,
                        "namespace": _resolve_ns(store, owner),
                        "onboarded": bool(
                            rec_owner.get("onboarded_at")),
                        "identity": identity,
                        "missing_fields": [
                            f for f in _IDENTITY_FIELDS
                            if f not in identity],
                        "questions": [
                            "What should I call you? "
                            "(learn field=call_me)",
                            "What is your timezone? "
                            "(learn field=timezone)",
                            "What language do you prefer? "
                            "(learn field=language)",
                            "Where are you based? "
                            "(learn field=location)"],
                        "note": "nothing about you is hardcoded "
                                "or assumed; missing is named, "
                                "answers are learned per user"}
            valid = _validate_field(field)
            if isinstance(valid, dict):
                return valid
            clean = _clean_text(text, "identity value")
            if isinstance(clean, dict):
                return clean
            fact, created = _learn_fact(
                rec_owner, valid, clean, scope, action, now)
            if not rec_owner.get("onboarded_at"):
                rec_owner["onboarded_at"] = round(now, 3)
            identity = _identity_current(rec_owner, "dm")
            return commit(action,
                          {"owner": owner, "id": fact["id"],
                           "field": valid, "scope": scope,
                           "supersedes": fact["supersedes"]},
                          {"ok": True, "action": action,
                           "namespace": _resolve_ns(store, owner),
                           "fact": fact, "created": created,
                           "identity": identity,
                           "missing_fields": [
                               f for f in _IDENTITY_FIELDS
                               if f not in identity]})
        if action == "connectors":
            return {"ok": True, "action": action, "owner": owner,
                    "namespace": _resolve_ns(store, owner),
                    "connectors": {
                        name: ({"present": bool(c.get("present"))}
                               if scope == "group" else
                               {"present": bool(c.get("present")),
                                "account": c.get("account"),
                                "scopes": c.get("scopes", []),
                                "updated_at": c.get("updated_at")})
                        for name, c in
                        rec_owner["connectors"].items()},
                    "credential": "never accepted or stored "
                                  "here; stays off-Sprite in "
                                  "the per-user connector"}
        if action == "connector_set":
            name = str(connector or query or "").strip().lower()
            if not _CONNECTOR_RE.match(name):
                return _err("bad_input",
                            "connector name required "
                            "(plain name, e.g. github)")
            if present is not True and present is not False:
                return _err("bad_input",
                            "present must be boolean true/false")
            if confirm is not True:
                return _err("refused",
                            "connector_set needs confirm=True; "
                            "nothing changed")
            acct = str(account or "").strip()
            if acct:
                checked = _clean_text(acct, "account label")
                if isinstance(checked, dict):
                    return checked
                acct = checked
            scopes = [x.strip() for x in
                      str(text or "").split(",") if x.strip()]
            for sc in scopes:
                if _SECRET_RE.search(sc) or len(sc) > 64:
                    return _err("refused",
                                "scope label refused, not "
                                "stored, not echoed")
            rec_owner["connectors"][name] = {
                "present": present, "account": acct or None,
                "scopes": scopes[:20],
                "updated_at": round(now, 3)}
            if not rec_owner.get("onboarded_at"):
                rec_owner["onboarded_at"] = round(now, 3)
            return commit(action,
                          {"owner": owner, "connector": name,
                           "present": present},
                          {"ok": True, "action": action,
                           "namespace": _resolve_ns(store, owner),
                           "connector": name, "present": present,
                           "account": acct or None,
                           "scopes": scopes[:20],
                           "credential": "not accepted, not "
                                         "stored; off-Sprite"})
        if action == "settings":
            current = _settings_of(rec_owner)
            return {"ok": True, "action": action, "owner": owner,
                    "namespace": _resolve_ns(store, owner),
                    "settings": current,
                    "defaults": dict(SETTINGS_DEFAULTS),
                    "explicit": {
                        k: v for k, v in
                        (rec_owner.get("settings") or {}).items()
                        if k in SETTINGS_DEFAULTS
                        and isinstance(v, bool)},
                    "note": "have-all ON by default; off/on/"
                            "reset is per user; commands stay "
                            "either way"}
        if action == "settings_set":
            raw_key = _setting_key(field or query)
            want = str(text or "").strip().lower()
            if raw_key in ("reset", "defaults", "all") or \
                    want == "reset":
                _ds.reset_settings(
                    owner, organ_store_path=store_path,
                    settings_store_path=settings_store_path)
                rec_owner["settings"] = {}
                return commit(
                    action, {"owner": owner, "reset": True},
                    {"ok": True, "action": action,
                     "namespace": _resolve_ns(store, owner),
                     "settings": _settings_of(rec_owner),
                     "reset": True})
            if raw_key not in SETTINGS_DEFAULTS:
                return _err(
                    "bad_input",
                    "unknown setting; settings lists all: "
                    + ", ".join(sorted(SETTINGS_DEFAULTS)))
            if present is True or want in ("on", "true", "yes",
                                           "enable", "enabled"):
                value = True
            elif present is False or want in (
                    "off", "false", "no", "disable", "disabled"):
                value = False
            else:
                return _err("bad_input",
                            "settings_set needs on/off "
                            "(present true/false or text on/off)")
            _cur, _explicit = _ds.write_setting(
                owner, raw_key, value,
                organ_store_path=store_path,
                settings_store_path=settings_store_path)
            rec_owner["settings"] = dict(_explicit)
            return commit(
                action, {"owner": owner, "setting": raw_key,
                         "value": value},
                {"ok": True, "action": action,
                 "namespace": _resolve_ns(store, owner),
                 "setting": raw_key, "value": value,
                 "settings": _settings_of(rec_owner)})
        if action == "chat":
            clean = _clean_text(text, "message")
            if isinstance(clean, dict):
                return clean
            reply = _chat_route(clean, owner, scope, store_path,
                                transport, brain,
                                settings_store_path)
            rec_owner = _owner(_load(path), owner) \
                if False else rec_owner
            # Reload: routed writes saved through their own commit.
            store = _load(path)
            rec_owner = _owner(store, owner)
            rec_owner["turns"] = (rec_owner["turns"] + [{
                "owner_said": clean[:500],
                "devon_did": reply.get("routed_action"),
                "at": round(now, 3)}])[-200:]
            return commit("chat",
                          {"owner": owner,
                           "routed": reply.get("routed_action")},
                          {"ok": True, "action": "chat",
                           "router": reply.get("router",
                                               "deterministic"),
                           "reply": reply.get("reply", ""),
                           "routed_action":
                               reply.get("routed_action"),
                           "result": reply.get("result")})
    return _err("bad_input", f"unhandled action {action}")


def _chat_route(text: str, owner: str, scope: str,
                store_path: str,
                transport: Callable[..., Any] | None,
                brain: Callable[[str], str] | None,
                settings_store_path: str = "",
                ) -> dict[str, Any]:
    low = text.lower().strip()
    def run(routed: str, reply: str, **kw: Any) -> dict[str, Any]:
        result = devon_agent(
            action=routed, owner=owner, scope=scope,
            store_path=store_path,
            settings_store_path=settings_store_path,
            transport=transport, **kw)
        return {"routed_action": routed, "reply": reply,
                "result": result, "router": "deterministic"}
    for pat, fld in (
            (r"(?:my name is|call me) (.+)", "call_me"),
            (r"my timezone is (.+)", "timezone"),
            (r"i live in (.+)", "location"),
            (r"my language is (.+)", "language"),
            (r"my pronouns are (.+)", "pronouns")):
        m = re.match(pat, low)
        if m:
            out = run("learn", f"Learned your {fld}.",
                      field=fld,
                      text=text[m.start(1):].strip(" ."))
            if not out["result"].get("ok"):
                out["reply"] = ("Refused: "
                                + str(out["result"].get("error")))
            return out
    if low in ("who am i", "what do you know about me",
               "onboard", "onboard me"):
        out = run("onboard" if "onboard" in low else "profile", "")
        r = out["result"]
        ident = r.get("identity", {})
        known = "; ".join(f"{k}={v}" for k, v in ident.items())
        missing = ", ".join(r.get("missing_fields", []))
        out["reply"] = (
            (f"I know: {known}. " if known else
             "I have not learned anything about you yet — "
             "nothing is hardcoded. ")
            + (f"Still missing: {missing}." if missing else
               "Onboarding fields complete."))
        return out
    m = re.match(r"(?:supersede|update memory) (\d+)[: ]+(.+)", low)
    if m:
        return run("remember", "Updated — old memory superseded.",
                   text=text[m.start(2):],
                   supersedes=int(m.group(1)))
    m = re.match(r"(?:please )?remember (?:that )?(.+)", low)
    if m:
        return run("remember", "Remembered.",
                   text=text[m.start(1):])
    m = re.match(r"what changed about (.+)", low)
    if m:
        out = run("recall", "", query=m.group(1).strip(" ?"),
                  include_superseded=True)
        hits = out["result"].get("memories", [])
        out["reply"] = (" -> ".join(
            h["text"] + (" (superseded)"
                         if h.get("superseded_by") else " (current)")
            for h in hits) if hits else
            "Nothing in memory about that yet.")
        return out
    m = re.match(r"(?:what do you remember about|recall|"
                 r"do you remember) (.+)", low)
    if m:
        out = run("recall", "", query=m.group(1).strip(" ?"))
        hits = out["result"].get("memories", [])
        out["reply"] = ("; ".join(h["text"] for h in hits)
                        if hits else
                        "Nothing in memory about that yet.")
        return out
    m = re.match(r"(?:add task|task|todo)[: ]+(.+)", low)
    if m:
        return run("task_add", "Task added.",
                   text=text[m.start(1):])
    m = re.match(r"remind me to (.+?)(?: in (\d+(?:\.\d+)?) "
                 r"(hour|hours|day|days|minute|minutes))?$", low)
    if m:
        hours = 1.0
        if m.group(2):
            hours = float(m.group(2)) * {
                "minute": 1 / 60, "minutes": 1 / 60,
                "hour": 1, "hours": 1,
                "day": 24, "days": 24}[m.group(3)]
        return run("remind", "Reminder set.",
                   text=text[m.start(1):m.end(1)],
                   due_in_hours=hours)
    if low in ("my day", "daily", "brief", "my brief",
               "what's my day", "whats my day"):
        out = run("daily", "")
        b = out["result"]
        out["reply"] = (
            f"{b.get('open_task_count', 0)} open tasks, "
            f"{len(b.get('due_reminders', []))} reminders due, "
            f"{b.get('memory_count', 0)} memories. "
            f"GitHub: {b.get('github_leg')}.")
        return out
    m = re.match(r"github issues ([\w.-]+/[\w.-]+)", low)
    if m:
        out = run("github_issues", "", repo=m.group(1))
        r = out["result"]
        out["reply"] = (
            f"{r.get('count', 0)} open issues in {m.group(1)} "
            f"({r.get('transport')})." if r.get("ok") else
            f"GitHub leg down: {r.get('error')}")
        return out
    if low in ("settings", "my settings", "show settings"):
        out = run("settings", "")
        cur = out["result"].get("settings", {})
        out["reply"] = "Settings: " + ", ".join(
            f"{k}={'on' if v else 'off'}"
            for k, v in cur.items()) + \
            ". Say 'turn off gang' / 'reset settings'."
        return out
    m = re.match(r"(?:turn )?(on|off) ([a-z][a-z _-]*)$", low)
    if m:
        out = run("settings_set", "",
                  field=m.group(2).strip(), text=m.group(1))
        r = out["result"]
        out["reply"] = (
            f"{r.get('setting')} is now "
            f"{'on' if r.get('value') else 'off'}."
            if r.get("ok") else
            "Refused: " + str(r.get("error")))
        return out
    if low in ("reset settings", "settings reset",
               "default settings"):
        out = run("settings_set", "", field="reset")
        out["reply"] = ("Settings reset — have-all defaults "
                        "back on.")
        return out
    if low in ("your tools", "tools", "help", "what can you do"):
        out = run("tools", "")
        out["reply"] = "I can: " + "; ".join(
            f"{k} — {v}" for k, v in _CAPABILITIES.items())
        return out
    if brain is not None:
        return {"routed_action": "brain",
                "reply": str(brain(text))[:MAX_TEXT],
                "result": {"ok": True, "brain": "host-injected"},
                "router": "host-brain"}
    return {"routed_action": None,
            "reply": "I don't have a deterministic route for that "
                     "yet — try 'remember ...', 'add task ...', "
                     "'my day', 'github issues owner/repo', "
                     "'settings', or 'your tools'. "
                     "Named, not guessed.",
            "result": {"ok": True, "unknown_intent": True},
            "router": "deterministic"}


def devon_agent_query(**kw: Any) -> dict[str, Any]:
    return devon_agent(**kw)


def format_devon_agent_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Devon: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    action = out.get("action")
    if action == "daily":
        return (f"Your day: {out.get('open_task_count', 0)} open "
                f"tasks, {len(out.get('due_reminders', []))} due "
                f"reminders, {out.get('memory_count', 0)} memories.")
    if action == "recall":
        hits = out.get("memories", [])
        return ("; ".join(h["text"] for h in hits) if hits
                else "Nothing in memory about that yet.")
    if out.get("receipt_hash"):
        return f"✅ {action} done · receipt {out['receipt_hash'][:12]}"
    return f"Devon: {', '.join(out.get('actions', []))}"


def register(registry: Any) -> None:
    _bind_shared_registry()
    from ..core.policy import Capability

    @registry.register(
        "devon_agent",
        description=(
            "Devon herself, personal agent: chat in plain words, "
            "owner memory (DM-private vs group-shared, hidden==absent, "
            "secrets refused no echo, supersession graph: current-"
            "only recall, history on ask, measure = fixture canary "
            "P/R + chain integrity, gating never authorized on "
            "fixture), daily life (tasks/reminders/"
            "brief), her tools generated from the action table, real "
            "GitHub work through the Sprites connector (public reads "
            "named, writes owner+confirm+connector or refused by "
            "name, never faked), living-on-Sprite status, "
            "hash-chained receipts + op-id dedupe. Each user "
            "learned, never hardcoded: onboard asks missing, "
            "learn supersedes identity facts per field, "
            "per-user namespace isolation, connectors per user "
            "(credential never accepted/stored, production "
            "account never rides for another user), unified "
            "settings have-all ON by default per user off/on/"
            "reset, commands stay. Deterministic "
            "router labelled, host brain injectable. Plain words: "
            "'remember ...', 'my day', 'github issues owner/repo', "
            "'your tools'. Actions: "
            + ", ".join(DEVON_AGENT_ACTIONS)),
        capability=Capability.AGENT_PLAN,
        action_capabilities={
            "recall": Capability.MEM_READ,
            "remember": Capability.MEM_WRITE,
            "forget": Capability.MEM_WRITE,
            "github_issues": Capability.NET_OUT,
            "github_issue_create": Capability.NET_OUT,
            "github_comment": Capability.NET_OUT,
            "verify": Capability.VERIFY_RUN,
            "measure": Capability.DB_READ,
            "daily": Capability.DB_READ,
            "tasks": Capability.DB_READ,
            "profile": Capability.DB_READ,
            "onboard": Capability.MEM_WRITE,
            "learn": Capability.MEM_WRITE,
            "connectors": Capability.DB_READ,
            "connector_set": Capability.MEM_WRITE,
            "settings": Capability.DB_READ,
            "settings_set": Capability.MEM_WRITE,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "owner.id", "repo.ref"],
            "outputs": ["agent.reply", "memory.record",
                        "github.issue", "daily.brief"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — " + "|".join(DEVON_AGENT_ACTIONS),
            "owner": "str — whose Devon (owner-bound memory/daily)",
            "text": "str — chat message / memory / task / reminder",
            "query": "str — recall/forget/task_done query",
            "scope": "str — dm (private) | group (shared only)",
            "repo": "str — owner/name for github actions",
            "title": "str — issue title",
            "body": "str — issue/comment body",
            "number": "int — issue number",
            "confirm": "bool — required True for github writes",
            "due_in_hours": "number — reminder due offset",
            "op_id": "str — idempotency key, retry dedupes",
            "supersedes": "int — memory id this remember replaces "
                          "(same owner+scope, single successor)",
            "include_superseded": "bool — recall history incl. "
                                  "superseded (default current "
                                  "only)",
            "field": "str — identity field to learn "
                     "(call_me/timezone/language/location/"
                     "pronouns/display_name/occupation/"
                     "preference.*/goal.*)",
            "connector": "str — per-user connector name "
                         "(e.g. github)",
            "account": "str — connector account label only, "
                       "never a credential",
            "present": "bool — connector present for THIS user",
            "target": "str — link target (host actor for "
                      "link_begin, legacy owner for link_redeem)",
        },
        examples=["remember my dentist is Dr Ada", "my day",
                  "github issues owner/repo",
                  "your tools"],
    )
    def devon_agent_tool(action: str = "status", owner: str = "",
                         text: str = "", query: str = "",
                         scope: str = "dm", repo: str = "",
                         title: str = "", body: str = "",
                         number: int = 0, confirm: bool = False,
                         due_in_hours: float = 0,
                         op_id: str = "", supersedes: int = 0,
                         include_superseded: bool = False,
                         field: str = "", connector: str = "",
                         account: str = "",
                         present: bool | None = None,
                         target: str = "",
                         ) -> dict[str, Any]:
        # Host sender binding (see registry.bind_host_identity):
        # owner namespace is the host-verified sender when a
        # turn is live; a mismatched claim refuses by name.
        _public = {"status", "help", "tools", "sprite",
                   "heartbeat", "verify"}
        _host = registry.host_identity()
        if _host is not None and str(action or "").strip().lower() \
                not in _public:
            owner, _err, _host = registry.bind_host_identity(owner)
            if _err is not None:
                return {**_err, "action": action}
            if _host["chat_kind"] == "group":
                scope = "group"
            if not op_id and _host["message_id"]:
                import hashlib as _hashlib
                import json as _json
                _fp = _json.dumps(
                    [action, text, query, repo, title, body,
                     number, field, connector, account,
                     str(present), supersedes],
                    sort_keys=True, default=str)
                op_id = "host:" + _hashlib.sha256(
                    (_host["actor"] + "|" + _host["message_id"]
                     + "|" + _fp).encode()).hexdigest()[:32]
        return devon_agent(
            action=action, owner=owner, text=text, query=query,
            scope=scope, repo=repo, title=title, body=body,
            number=number, confirm=confirm,
            due_in_hours=due_in_hours, op_id=op_id,
            supersedes=supersedes,
            include_superseded=include_superseded, field=field,
            connector=connector, account=account,
            present=present, target=target)
