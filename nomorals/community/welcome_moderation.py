"""Welcome / goodbye flows + group moderation + captcha-gated joins.

Three pieces that make a group feel run instead of abandoned:

**Welcome / goodbye** — a join is a pipeline, not a ping:
``rules → intro → role``. The new member sees the rules first,
then an intro prompt (who are you, what do you bring), and only then
gets their starting role. Leaving gets a goodbye, not silence.
Templates use ``{member}`` / ``{group}`` / ``{rules}`` placeholders.

**Moderation** — deterministic, appealable, cross-group:
* flood: > N messages inside a sliding window;
* links: any URL whose domain is not on the per-group allowlist;
* repeated: the same normalised text K times in a row / window;
* cross-group bans: a :class:`BanList` shared across groups, so a
  spammer banned in one group does not get a clean slate in the next.
Every action is logged; every ban carries an :class:`Appeal` path —
a banned member can file an appeal, a moderator reviews it, and an
approved appeal lifts the ban. No silent permanent bans.

**Captcha gate on join** — joins pass through a pluggable
:class:`CaptchaChecker` (protocol: ``check(user_id, answer) -> bool``).
The real checker can be the captcha pipeline; tests inject a fake.
Identity boundary (hard, enforced in code): trial / community
identities are **self-generated only — never the owner's real email
or phone**. :const:`ENFORCE_SELF_GENERATED_IDENTITIES` is ``True``
and cannot be switched off at runtime; :func:`validate_identity`
rejects any identity that carries owner-real contact details or
claims to be the owner.

**Roster intelligence** — from join/leave/message events, the roster
classifies members as ``active`` (messaged in the last 7 days),
``silent`` (joined > 14 days ago, never messaged), ``new`` (joined
in the last 7 days), ``left``, or ``answering`` (replied to a
question). No owner data: members are platform ids / display names
that arrived with the chat message itself.

Isolation: stdlib + ``nomorals.core`` only. No memory, accounts,
vaults, or connectors — the community isolation test is the gate.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ..core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)

__all__ = [
    "ENFORCE_SELF_GENERATED_IDENTITIES",
    "WelcomeConfig",
    "CaptchaChecker",
    "CaptchaGate",
    "ModerationConfig",
    "ModerationAction",
    "Ban",
    "Appeal",
    "BanList",
    "BanListStoreError",
    "Moderator",
    "Roster",
    "render_welcome",
    "render_goodbye",
    "welcome_flow",
    "validate_identity",
    "IdentityError",
    "link_domains",
    "moderation_truth_lines",
]


#: Hard identity boundary — self-generated identities only, never the
#: owner's real email/phone. Deliberately a module constant, not a
#: setting: there is no supported way to turn this off.
ENFORCE_SELF_GENERATED_IDENTITIES = True

_ACTIVE_WINDOW_S = 7 * 86400
_SILENT_AFTER_S = 14 * 86400


class IdentityError(ValueError):
    """Raised when an identity violates the self-generated-only boundary."""


# ── welcome / goodbye ──────────────────────────────────────────────────

@dataclass
class WelcomeConfig:
    """Per-group welcome configuration."""

    group_name: str = ""
    rules: list[str] = field(default_factory=list)
    intro_prompt: str = (
        "👋 Welcome {member} to {group}! Introduce yourself: "
        "who are you, and what do you bring?"
    )
    welcome_template: str = (
        "Welcome {member} to {group}! 🎉\n{rules}\n{intro}"
    )
    goodbye_template: str = "👋 {member} left {group}. Thanks for stopping by!"
    default_role: str = "member"
    # role granted after the member completes the intro step
    role_after_intro: str = "member"
    dm_welcome: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WelcomeConfig":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})


def _rules_block(rules: list[str]) -> str:
    # No default rules. Rules are owner-configured only — empty means
    # no rules, not a fallback boilerplate set.
    if not rules:
        return ""
    return "📜 Rules:\n" + "\n".join(f"  {i}. {r}" for i, r in enumerate(rules, 1))


def _safe_format(template: str, **values: str) -> str:
    """Substitute known ``{placeholders}`` only.

    Admin-authored welcome text is data, not a format program: an
    unknown placeholder (``{name}``), a stray brace, or a format
    spec must render literally, never crash the join path (the
    surface feeds the group's custom ``welcome_text`` straight in
    as the template)."""
    out = str(template or "")
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    return out


def render_welcome(member: str, config: WelcomeConfig) -> str:
    intro = _safe_format(config.intro_prompt, member=member,
                         group=config.group_name)
    return _safe_format(
        config.welcome_template, member=member,
        group=config.group_name,
        rules=_rules_block(config.rules), intro=intro,
    )


def render_goodbye(member: str, config: WelcomeConfig) -> str:
    return _safe_format(config.goodbye_template, member=member,
                        group=config.group_name)


def welcome_flow(member: str, config: WelcomeConfig) -> list[dict[str, Any]]:
    """Join pipeline: rules → intro → role. Ordered steps, each with text."""
    intro = _safe_format(config.intro_prompt, member=member,
                         group=config.group_name)
    return [
        {
            "step": "rules",
            "order": 1,
            "text": _rules_block(config.rules),
            "requires_ack": True,
        },
        {"step": "intro", "order": 2, "text": intro, "requires_reply": True},
        {
            "step": "role",
            "order": 3,
            "text": f"You are now a {config.default_role} in {config.group_name}.",
            "role": config.default_role,
        },
    ]


# ── identity boundary ──────────────────────────────────────────────────

_OWNER_REAL_KEYS = (
    "owner_real_email", "owner_real_phone", "owner_email", "owner_phone",
    "real_email", "real_phone", "owner_contact",
)


def validate_identity(identity: dict[str, Any] | None) -> dict[str, Any]:
    """Enforce self-generated-identities-only.

    Rejects any identity that carries the owner's real contact
    details, claims to *be* the owner, or asks to disable the
    boundary. Returns the identity unchanged on success.
    """
    if not ENFORCE_SELF_GENERATED_IDENTITIES:
        # Unreachable by construction — the constant is not a setting.
        raise IdentityError("identity boundary disabled (unsupported)")
    ident = dict(identity or {})
    if ident.get("is_owner") or ident.get("claims_owner"):
        raise IdentityError("community identity must not claim to be the owner")
    if ident.get("use_owner_real_contact") or ident.get("disable_identity_check"):
        raise IdentityError(
            "owner real contact is never used for community identities"
        )
    for key in _OWNER_REAL_KEYS:
        if ident.get(key):
            raise IdentityError(
                f"identity carries owner-real contact ({key}) — "
                "use a self-generated identity instead"
            )
    return ident


# ── captcha gate ───────────────────────────────────────────────────────

@runtime_checkable
class CaptchaChecker(Protocol):
    """Pluggable captcha checker: ``check(user_id, answer) -> bool``."""

    def check(self, user_id: str, answer: str) -> bool: ...


class _AlwaysFailChecker:
    def check(self, user_id: str, answer: str) -> bool:
        return False


class CaptchaGate:
    """Join gate: pending → captcha verified → admitted.

    ``checker`` is injected (real captcha pipeline in production, a
    stub in tests). Attempts are capped; a member who fails too often
    stays pending until a moderator intervenes.
    """

    def __init__(
        self,
        checker: CaptchaChecker | None = None,
        *,
        max_attempts: int = 3,
        enabled: bool = True,
        pending: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.checker = checker or _AlwaysFailChecker()
        self.max_attempts = max_attempts
        self.enabled = enabled
        # A shared pending dict: the group surface passes its own
        # persisted per-group captcha records in, so the gate, the
        # queue and the surface all read one source of truth and a
        # hold survives a restart.  Defaults to a private dict
        # for the standalone shape.
        self._pending: dict[str, dict[str, Any]] = (
            pending if pending is not None else {})
        self._admitted: set[str] = set()

    def request_join(
        self, user_id: str, *, identity: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Start a join. Identity boundary enforced before any captcha."""
        validate_identity(identity)
        if not self.enabled:
            self._admitted.add(user_id)
            return {"user_id": user_id, "state": "admitted", "captcha_required": False}
        if user_id in self._admitted:
            return {"user_id": user_id, "state": "admitted", "captcha_required": False}
        # Merge, don't replace: a surface sharing its record dict
        # keeps its own fields (mode, challenge, expected, the
        # member's facts) on the hold.  A re-request while a hold
        # is open must NOT reset the attempt count — that was a
        # cap bypass: fail to blocked, re-request, try again
        # forever.  Only a fresh hold starts at zero; a moderator
        # release (or admission) is the way out of blocked.
        rec = self._pending.setdefault(user_id, {})
        if "attempts" not in rec:
            rec.update({"attempts": 0, "created": time.time()})
        state = ("blocked" if int(rec.get("attempts") or 0) > self.max_attempts
                 else "pending_captcha")
        return {"user_id": user_id, "state": state, "captcha_required": True}

    def status(self, user_id: str) -> dict[str, Any]:
        """admitted / pending_captcha / blocked / unknown for one
        member.  Blocked is a hold whose attempts ran out — the
        record stays pending, only a moderator releases them."""
        if user_id in self._admitted:
            return {"state": "admitted"}
        entry = self._pending.get(user_id)
        if entry is None:
            return {"state": "unknown"}
        attempts = int(entry.get("attempts") or 0)
        if attempts > self.max_attempts:
            return {"state": "blocked", "attempts": attempts}
        return {"state": "pending_captcha", "attempts": attempts,
                "remaining": self.max_attempts - attempts}

    def release(self, user_id: str) -> dict[str, Any]:
        """A moderator's release: drop the hold, mark admitted.
        Returns whether a hold was open."""
        had = self._pending.pop(user_id, None) is not None
        # Only a real hold admits: releasing an unknown user used
        # to mark them admitted, so a later request_join waved
        # them past the captcha they never faced.
        if had:
            self._admitted.add(user_id)
        return {"released": had}

    def verify(self, user_id: str, answer: str) -> dict[str, Any]:
        entry = self._pending.get(user_id)
        if entry is None:
            if user_id in self._admitted:
                return {"user_id": user_id, "state": "admitted", "captcha_required": False}
            return {"user_id": user_id, "state": "unknown", "captcha_required": True}
        entry["attempts"] += 1
        if entry["attempts"] > self.max_attempts:
            return {
                "user_id": user_id, "state": "blocked",
                "reason": "too many captcha attempts — ask a moderator",
            }
        if self.checker.check(user_id, answer):
            del self._pending[user_id]
            self._admitted.add(user_id)
            return {"user_id": user_id, "state": "admitted", "captcha_required": False}
        return {
            "user_id": user_id, "state": "pending_captcha",
            "attempts": entry["attempts"],
            "remaining": self.max_attempts - entry["attempts"],
        }

    def is_admitted(self, user_id: str) -> bool:
        return user_id in self._admitted

    def pending(self) -> list[str]:
        return sorted(self._pending)


# ── moderation ─────────────────────────────────────────────────────────

@dataclass
class ModerationConfig:
    flood_window_s: float = 30.0
    flood_max: int = 8  # > N messages inside the window → flood
    # Flood mode (Rose build 3): what a flood earns — mute (the
    # shipped default), ban, kick, tban or tmute.  tban/tmute use
    # flood_action_seconds.  Unknown values degrade to mute, never
    # to a crash and never to a stronger action than asked.
    flood_action: str = "mute"
    flood_action_seconds: int = 3600
    link_allowlist: list[str] = field(default_factory=list)  # domains
    repeat_threshold: int = 3  # same text this many times → repeated
    repeat_window_s: float = 300.0
    warn_before_mute: bool = True
    # Word filters (group build §4 — was the named GAP): per-group
    # entries, plain text = case-insensitive substring, /…/ =
    # regex.  filter_action is what a match earns.
    word_filters: list[str] = field(default_factory=list)
    filter_action: str = "delete"  # delete | warn | mute


def moderation_truth_lines(config: ModerationConfig) -> list[str]:
    """What the enforcer actually does, in member words.

    The single rendering /rules (and any settings card) should
    show: every line names a stage ``Moderator.check_message``
    really runs, with the group's own numbers — including the
    stages that are OFF (links open, no word filters), because
    silence about a stage reads as protection that is not there.
    Free-text rules are NOT in here: prose rules are displayed,
    never machine-enforced, and the render must not imply
    otherwise."""
    lines = [
        f"Flood: more than {config.flood_max} messages in "
        f"{config.flood_window_s:.0f}s earns a {config.flood_action}"
        + (f" for {config.flood_action_seconds}s"
           if config.flood_action in ("tban", "tmute") else "")
        + ".",
        f"Repeats: the same message ×{config.repeat_threshold} "
        f"in {config.repeat_window_s:.0f}s is "
        + ("warned, then removed." if config.warn_before_mute
           else "removed."),
    ]
    if config.link_allowlist:
        lines.append(
            "Links: only these domains are permitted — "
            + ", ".join(sorted(config.link_allowlist))
            + " (bare domains count, not just https:// links).")
    else:
        lines.append("Links: open — no link allowlist is set.")
    if config.word_filters:
        lines.append(
            f"Word filters: {len(config.word_filters)} configured; "
            f"a match earns a {config.filter_action}.")
    else:
        lines.append("Word filters: none configured.")
    return lines


@dataclass
class ModerationAction:
    kind: str  # "allow" | "warn" | "delete" | "mute" | "ban"
    reason: str = ""
    rule: str = ""
    user_id: str = ""
    group_id: str = ""
    # Temp actions (Rose build 3): the length in seconds for a
    # "tban" / "tmute" action; 0 for every other kind.
    seconds: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Ban:
    id: str = ""
    user_id: str = ""
    group_id: str = ""  # "" = global (cross-group)
    scope: str = "group"  # "group" | "global"
    reason: str = ""
    banned_by: str = ""
    created_at: float = 0.0
    lifted_at: float | None = None
    lifted_by: str = ""
    appeal_id: str = ""
    # Temp-ban (Rose build 3): unix time the ban lifts itself, or
    # None for a permanent ban.  Fed bans (Rose build 3): the fed
    # id that owns this ban, or "" for the owner's own global ban.
    expires_at: float | None = None
    fed_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def active(self) -> bool:
        # An expired temp-ban reads as inactive everywhere — the
        # record stays for the audit trail until the sweep lifts
        # it (lifted_at/lifted_by = "expiry").
        if self.lifted_at is not None:
            return False
        return self.expires_at is None \
            or self.expires_at > time.time()

    @property
    def expired(self) -> bool:
        return self.lifted_at is None \
            and self.expires_at is not None \
            and self.expires_at <= time.time()


@dataclass
class Appeal:
    id: str = ""
    ban_id: str = ""
    user_id: str = ""
    group_id: str = ""
    reason: str = ""
    created_at: float = 0.0
    status: str = "open"  # "open" | "approved" | "rejected"
    reviewed_by: str = ""
    review_note: str = ""
    reviewed_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_URL_RE = re.compile(r"https?://([A-Za-z0-9.-]+)(?::\d+)?(?:[/?#]|$)", re.I)

#: Bare-domain links (no scheme): ``t.me/abc``, ``www.evil.example``,
#: ``evil.example/path``.  A link allowlist that only sees
#: ``https://`` URLs is decoration — every spammer posts bare
#: domains.  A bare host counts when it carries a path/query, a
#: ``www.`` prefix, or a well-known link TLD; plain dotted words
#: (``e.g.``, ``file.txt``, a sentence's ``end.Start``) and email
#: addresses do not.
_BARE_LINK_RE = re.compile(
    r"(?<![\w@.\-])((?:www\.)?(?:[A-Za-z0-9-]+\.)+"
    r"(?:com|net|org|io|me|co|gg|xyz|top|site|online|link|"
    r"click|info|biz|app|dev|tv|cc|ru|su|vip|live|pro|fun|"
    r"shop|store|club|work|life|world|today|monster|quest|"
    r"bet|casino|loan|win|bid|trade|webcam|science|party|"
    r"gdn|review|date|faith|accountant|cricket|download|"
    r"racing|host|press|website|space|tech|one|icu|buzz|"
    r"best|lol|run|pw|tk|ml|ga|cf|gq|ng|za|ke|gh|in|pk|bd|"
    r"lk|np|mm|kh|vn|id|ph|sg|my|th|ae|sa|qa|kw|eg|ma|dz|"
    r"tn|ly|sd|et|tz|ug|ao|mz|zm|zw|bw|na|sn|ci|cm|"
    r"uk|de|fr|es|it|nl|be|ch|at|se|no|dk|fi|pl|cz|hu|ro|"
    r"bg|gr|pt|ie|nz|au|ca|us|br|mx|ar|cl|pe|ve|co|"
    r"jp|kr|cn|tw|hk|tr|il|ir|iq|af|uz|kz|ua|by|md|ge|am|az))"
    r"(?::\d+)?(?:[/?#][^\s]*)?",
    re.I)
_BARE_PATH_RE = re.compile(
    r"(?<![\w@.\-])((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})"
    r"(?::\d+)?(?:/[^\s]*)", re.I)


def link_domains(text: str) -> list[str]:
    """Every link host in ``text``: scheme URLs AND bare domains,
    normalised (lowercase, ``www.`` stripped), order-preserved."""
    seen: list[str] = []
    for pattern in (_URL_RE, _BARE_LINK_RE, _BARE_PATH_RE):
        for domain in pattern.findall(text or ""):
            host = domain.lower().removeprefix("www.").rstrip(".")
            if host and host not in seen:
                seen.append(host)
    return seen


def _filter_hit(filters: list[str], text: str) -> str | None:
    """The filter entry that matches ``text``, or None."""
    lowered = text.lower()
    for entry in filters:
        entry = str(entry or "").strip()
        if not entry:
            continue
        if len(entry) > 2 and entry.startswith("/") \
                and entry.endswith("/"):
            try:
                if re.search(entry[1:-1], text, re.I):
                    return entry
                continue
            except re.error as exc:
                record_failure("welcome_moderation._filter_hit", exc)
                # A broken regex degrades to a literal match on
                # its body — searching for the slashed form
                # ("/[/") would never match anything, silently
                # disabling the filter the admin configured.
                if entry[1:-1].lower() in lowered:
                    return entry
                continue
        if entry.lower() in lowered:
            return entry
    return None


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


class BanListStoreError(RuntimeError):
    """The bans file is unreadable — quarantined, never silently reset."""


def _dataclass_from(raw: dict[str, Any], cls: Any) -> Any:
    """Rebuild a dataclass from a stored dict, ignoring unknown keys
    (forward-compatible with fields added after the row was written)."""
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in (raw or {}).items() if k in known})


class BanList:
    """Cross-group ban list. One list, shared across groups.

    A ``global`` ban applies everywhere; a ``group`` ban applies to
    one group. Appeals live here too so the appeal path is never
    lost when a moderator rotates.

    Durable when constructed with a ``path``: bans + appeals live in
    one JSON file beside the group store (``bans.json``), saved on
    every mutation, loaded at construction. A corrupt file is
    quarantined and construction raises — bans are enforcement
    state, never silently reset (the ReputationBook's rule).
    """

    def __init__(self, path: str | Path | None = None) -> None:
        # Parallel groups share one BanList: every public method
        # runs under this lock so seq/id allocation, dict mutation
        # and iteration can never race across groups.  RLock
        # because review_appeal -> lift -> save nest.
        self._lock = threading.RLock()
        self._bans: dict[str, Ban] = {}
        self._appeals: dict[str, Appeal] = {}
        self._seq = 0
        #: The sanction ledger (bans.json v2 additive key) and any
        #: other top-level keys a newer writer stored: preserved
        #: verbatim across load/save so an old reader never eats a
        #: new writer's state.  ModerationStore owns the ledger's
        #: semantics; the BanList only carries it.
        self.sanctions: dict[str, dict[str, Any]] = {}
        self.extras: dict[str, Any] = {}
        self._base: dict[str, Any] | None = None
        self.path = Path(path) if path is not None else None
        if self.path is not None:
            self.load()

    # ── persistence ────────────────────────────────────────────────

    def load(self) -> None:
        with self._lock:
            if self.path is None or not self.path.exists():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) \
                        or not isinstance(raw.get("bans"), dict) \
                        or not isinstance(raw.get("appeals"), dict):
                    raise ValueError("ban list shape is wrong")
                self._bans = {
                    k: _dataclass_from(v, Ban)
                    for k, v in raw["bans"].items()}
                self._appeals = {
                    k: _dataclass_from(v, Appeal)
                    for k, v in raw["appeals"].items()}
                self._seq = int(raw.get("seq") or 0)
                sanctions = raw.get("sanctions")
                self.sanctions = (
                    {str(k): dict(v) for k, v in sanctions.items()
                     if isinstance(v, dict)}
                    if isinstance(sanctions, dict) else {})
                self.extras = {
                    k: v for k, v in raw.items()
                    if k not in ("seq", "bans", "appeals", "sanctions")}
                import copy as _copy
                self._base = _copy.deepcopy(raw)
            except (OSError, ValueError) as exc:
                stamp = int(time.time())
                aside = self.path.with_suffix(f".corrupt-{stamp}")
                try:
                    self.path.replace(aside)
                except OSError:
                    aside = self.path
                raise BanListStoreError(
                    f"ban list at {self.path} is unreadable "
                    f"({exc}); quarantined to {aside}, NOT reset — "
                    f"restore or adjudicate it by hand") from exc

    def save(self) -> None:
        with self._lock:
            if self.path is None:
                return
            # Lock + reload-merge (moderation unification): the bot
            # and the userbot share bans.json; a whole-file save from
            # a stale snapshot used to clobber the sibling's bans,
            # appeals and sanctions.  save_json_merged three-way
            # merges against the loaded snapshot under a lockfile,
            # and the merged result is adopted back so this instance
            # also SEES the sibling's rows.  (WinError 32 discipline
            # lives in the atomic writer underneath, as before.)
            from ..social.chat.moderation_store import save_json_merged

            payload = dict(self.extras)
            payload.update({
                "seq": self._seq,
                "bans": {k: v.to_dict() for k, v in self._bans.items()},
                "appeals": {k: v.to_dict()
                            for k, v in self._appeals.items()},
                "sanctions": {k: dict(v)
                              for k, v in self.sanctions.items()},
            })
            merged = save_json_merged(self.path, payload, self._base)
            self._base = merged
            # Adopt sibling rows the merge brought in (never drop a
            # local object identity a caller may hold: only add /
            # refresh rows whose stored form differs).
            for key, raw in (merged.get("bans") or {}).items():
                if key not in self._bans or \
                        self._bans[key].to_dict() != raw:
                    self._bans[key] = _dataclass_from(raw, Ban)
            for key, raw in (merged.get("appeals") or {}).items():
                if key not in self._appeals or \
                        self._appeals[key].to_dict() != raw:
                    self._appeals[key] = _dataclass_from(raw, Appeal)
            sanctions = merged.get("sanctions")
            if isinstance(sanctions, dict):
                self.sanctions = {str(k): dict(v)
                                  for k, v in sanctions.items()
                                  if isinstance(v, dict)}
            self._seq = max(self._seq, int(merged.get("seq") or 0))
            self.extras = {
                k: v for k, v in merged.items()
                if k not in ("seq", "bans", "appeals", "sanctions")}

    def _persist(self) -> None:
        self.save()

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:06d}"

    def ban(
        self, user_id: str, *, reason: str, group_id: str = "",
        scope: str = "group", banned_by: str = "",
        expires_at: float | None = None, fed_id: str = "",
    ) -> Ban:
        with self._lock:
            return self._ban_locked(user_id, reason=reason,
                                    group_id=group_id, scope=scope,
                                    banned_by=banned_by,
                                    expires_at=expires_at,
                                    fed_id=fed_id)

    def _ban_locked(
        self, user_id: str, *, reason: str, group_id: str = "",
        scope: str = "group", banned_by: str = "",
        expires_at: float | None = None, fed_id: str = "",
    ) -> Ban:
        if scope not in ("group", "global"):
            raise ValueError(f"scope must be group|global, got {scope!r}")
        # One active record per (user, scope, group, fed): a
        # second /ban used to stack a duplicate, and lifting one
        # record left the duplicate active — the member stayed
        # banned after a successful unban.  Re-banning returns
        # the live record, extending its expiry when the new
        # sentence is longer (permanent beats temp).
        want_group = "" if scope == "global" else group_id
        for existing in self._bans.values():
            if (existing.active and existing.user_id == user_id
                    and existing.scope == scope
                    and existing.group_id == want_group
                    and existing.fed_id == str(fed_id or "")):
                if expires_at is None and \
                        existing.expires_at is not None:
                    existing.expires_at = None
                    self._persist()
                elif expires_at is not None and \
                        existing.expires_at is not None and \
                        expires_at > existing.expires_at:
                    existing.expires_at = expires_at
                    self._persist()
                return existing
        ban = Ban(
            id=self._next_id("ban"), user_id=user_id,
            group_id="" if scope == "global" else group_id,
            scope=scope, reason=reason, banned_by=banned_by,
            created_at=time.time(), expires_at=expires_at,
            fed_id=str(fed_id or ""),
        )
        self._bans[ban.id] = ban
        self._persist()
        return ban

    def is_banned(self, user_id: str, group_id: str = "",
                  fed_ids: Any = ()) -> Ban | None:
        with self._lock:
            """The active ban on this user that reaches this group:
            a group ban for this group; a global ban with no fed
            (the owner's own scope — everywhere); a fed ban only
            when this group subscribes to that fed.  ``fed_ids`` is
            the set of fed ids the group subscribes to.  Slice 3:
            when both a group ban and a global ban reach the group,
            the GLOBAL one wins — a plain /ban writes both records
            (group + fed), and the group record used to shadow the
            fed one in dict order, so the join gate read a
            fed-banned member as merely group-banned and let them
            through in the very group the ban started in."""
            wanted = {str(f) for f in (fed_ids or ())}
            group_match: Ban | None = None
            for ban in self._bans.values():
                if not ban.active or ban.user_id != user_id:
                    continue
                if ban.scope == "global":
                    if not ban.fed_id or ban.fed_id in wanted:
                        return ban
                    continue
                if group_id and ban.group_id == group_id \
                        and group_match is None:
                    group_match = ban
            return group_match

    def sweep_expired(self, now: float | None = None
                      ) -> list[Ban]:
        with self._lock:
            """Lift every temp-ban whose time is up.  The lift is
            recorded (lifted_by "expiry") so the audit trail shows
            the ban ended on its own clock, never by an admin's
            hand.  Returns the bans lifted, oldest first."""
            when = now if now is not None else time.time()
            lifted = [b for b in sorted(
                self._bans.values(), key=lambda b: b.created_at)
                if b.lifted_at is None and b.expires_at is not None
                and b.expires_at <= when]
            for ban in lifted:
                ban.lifted_at = when
                ban.lifted_by = "expiry"
            if lifted:
                self._persist()
            return lifted

    def lift(self, ban_id: str, *, by: str = "") -> Ban | None:
        with self._lock:
            ban = self._bans.get(ban_id)
            if ban and ban.active:
                ban.lifted_at = time.time()
                ban.lifted_by = by
                self._persist()
            return ban

    def bans_for(self, user_id: str) -> list[Ban]:
        with self._lock:
            return [b for b in self._bans.values() if b.user_id == user_id]

    def bans_for_fed(self, fed_id: str) -> list[Ban]:
        with self._lock:
            """Every ban this federation wrote (active or lifted) —
            the record a fed's delete or /fedinfo reads."""
            return [b for b in self._bans.values()
                    if b.fed_id == str(fed_id or "")]

    # ── appeals ────────────────────────────────────────────────────

    def file_appeal(self, user_id: str, ban_id: str, reason: str) -> Appeal:
        with self._lock:
            ban = self._bans.get(ban_id)
            if ban is None or ban.user_id != user_id:
                raise ValueError("no such ban for this user — cannot appeal")
            if ban.expired:
                raise ValueError("that ban already expired — nothing to appeal")
            if not ban.active:
                raise ValueError("ban already lifted — nothing to appeal")
            for other in self._appeals.values():
                if other.ban_id == ban_id and other.status == "open":
                    raise ValueError(
                        f"that ban already has an open appeal "
                        f"({other.id}) — one appeal at a time")
            appeal = Appeal(
                id=self._next_id("appeal"), ban_id=ban_id, user_id=user_id,
                group_id=ban.group_id, reason=reason, created_at=time.time(),
            )
            self._appeals[appeal.id] = appeal
            ban.appeal_id = appeal.id
            self._persist()
            return appeal

    def review_appeal(
        self, appeal_id: str, *, approve: bool, reviewer: str = "", note: str = ""
    ) -> Appeal:
        with self._lock:
            appeal = self._appeals.get(appeal_id)
            if appeal is None:
                raise ValueError(f"unknown appeal {appeal_id!r}")
            if appeal.status != "open":
                raise ValueError(f"appeal {appeal_id!r} already {appeal.status}")
            appeal.status = "approved" if approve else "rejected"
            appeal.reviewed_by = reviewer
            appeal.review_note = note
            appeal.reviewed_at = time.time()
            if approve:
                self.lift(appeal.ban_id, by=reviewer)
            self._persist()
            return appeal

    def appeals(self, *, status: str | None = None) -> list[Appeal]:
        with self._lock:
            rows = list(self._appeals.values())
            if status:
                rows = [a for a in rows if a.status == status]
            return sorted(rows, key=lambda a: a.created_at)

    def get_appeal(self, appeal_id: str) -> Appeal | None:
        with self._lock:
            return self._appeals.get(appeal_id)


class Moderator:
    """Deterministic per-group moderation over a shared BanList."""

    def __init__(
        self,
        ban_list: BanList | None = None,
        config: ModerationConfig | None = None,
    ) -> None:
        self.bans = ban_list or BanList()
        self.config = config or ModerationConfig()
        self._recent: dict[tuple[str, str], deque] = defaultdict(deque)
        self._recent_text: dict[tuple[str, str], deque] = defaultdict(deque)
        # (group, user) -> warned-at ts: a repeat warning expires
        # with its window instead of branding the member forever.
        self._warned: dict[tuple[str, str], float] = {}
        self.log: list[dict[str, Any]] = []
        # Parallel groups share one Moderator: window state is
        # guarded per (group, user) — same sender serial (window
        # correctness), different groups/users fully parallel.
        # The guard lock only creates/looks up key locks; the log
        # has its own brief lock.
        self._locks_guard = threading.Lock()
        self._key_locks: dict[tuple[str, str], threading.Lock] = {}
        self._log_lock = threading.Lock()

    def _key_lock(self, key: tuple[str, str]) -> threading.Lock:
        with self._locks_guard:
            lock = self._key_locks.get(key)
            if lock is None:
                lock = self._key_locks[key] = threading.Lock()
            return lock

    #: The in-memory action log is a ring, not an archive: the
    #: durable audit lives in the surface's held log / bans.json.
    #: Unbounded, a busy public group grew this list forever.
    LOG_RING = 1000

    def _log(self, action: ModerationAction) -> None:
        with self._log_lock:
            self.log.append({**action.to_dict(), "ts": time.time()})
            del self.log[:-self.LOG_RING]

    # ── window persistence (survive restart) ───────────────────
    def snapshot_windows(self, group_id: str, *,
                         now: float | None = None
                         ) -> dict[str, dict[str, Any]]:
        """This group's live flood/repeat/warned windows in the
        extras shape moderation_store persists.  Pruned to the
        configured windows; a warned mark whose repeat window
        has emptied is dropped, never carried."""
        when = now if now is not None else time.time()
        cfg = self.config
        # Snapshot the key set first (parallel groups mutate the
        # dicts), then read each window under its key lock.
        with self._locks_guard:
            recent = [(k, v) for k, v in self._recent.items()
                      if k[0] == group_id]
            recent_text = [(k, v) for k, v in
                           self._recent_text.items()
                           if k[0] == group_id]
            warned_items = [(k, v) for k, v in self._warned.items()
                            if k[0] == group_id]
        flood: dict[str, Any] = {}
        for (gid, uid), window in recent:
            with self._key_lock((gid, uid)):
                stamps = [float(t) for t in list(window)
                          if when - float(t) <= cfg.flood_window_s]
            if stamps:
                flood[uid] = stamps
        repeat: dict[str, Any] = {}
        for (gid, uid), bucket in recent_text:
            with self._key_lock((gid, uid)):
                rows = [[float(t), str(txt)] for t, txt in list(bucket)
                        if when - float(t) <= cfg.repeat_window_s]
            if rows:
                repeat[uid] = rows
        warned = {uid: float(ts)
                  for (gid, uid), ts in warned_items
                  if when - float(ts) <= cfg.repeat_window_s
                  and repeat.get(uid)}
        return {"flood_windows": flood, "repeat_windows": repeat,
                "repeat_warned_at": warned}

    def restore_windows(self, group_id: str,
                        extras: dict[str, Any] | None, *,
                        now: float | None = None) -> None:
        """Seed the windows from persisted extras (restart /
        settings refresh).  Stale stamps prune on the way in, so
        a long-dead episode never resurrects."""
        when = now if now is not None else time.time()
        cfg = self.config
        extras = extras or {}
        for uid, stamps in (extras.get("flood_windows")
                            or {}).items():
            live = [float(t) for t in (stamps or [])
                    if isinstance(t, (int, float))
                    and when - float(t) <= cfg.flood_window_s]
            if live:
                with self._key_lock((group_id, str(uid))):
                    self._recent[(group_id, str(uid))] = deque(live)
        for uid, rows in (extras.get("repeat_windows")
                          or {}).items():
            live_rows = [(float(r[0]), str(r[1]))
                         for r in (rows or [])
                         if isinstance(r, (list, tuple))
                         and len(r) >= 2
                         and when - float(r[0])
                         <= cfg.repeat_window_s]
            if live_rows:
                with self._key_lock((group_id, str(uid))):
                    self._recent_text[(group_id, str(uid))] = \
                        deque(live_rows)
        for uid, ts in (extras.get("repeat_warned_at")
                        or {}).items():
            if isinstance(ts, (int, float)) \
                    and when - float(ts) <= cfg.repeat_window_s \
                    and self._recent_text.get((group_id, str(uid))):
                with self._key_lock((group_id, str(uid))):
                    self._warned[(group_id, str(uid))] = float(ts)

    def check_message(
        self, group_id: str, user_id: str, text: str, ts: float | None = None,
        *, exempt: bool = False, uncounted: bool = False,
        fed_ids: Any = (), owner: bool = False,
    ) -> list[ModerationAction]:
        """Evaluate one message (thread-safe; see _check_message).

        ``owner`` — the owner themselves, as judged by the calling
        surface: owner sovereignty always wins.  No automated
        stage runs and no ban record — group, fed or global —
        is enforced against the owner by this organ; lifting or
        keeping such a record is the owner's own decision through
        the ban tools, never a gate on the owner here.
        """
        if owner:
            return []
        with self._key_lock((group_id, user_id)):
            return self._check_message(
                group_id, user_id, text, ts, exempt=exempt,
                uncounted=uncounted, fed_ids=fed_ids)

    def _check_message(
        self, group_id: str, user_id: str, text: str, ts: float | None = None,
        *, exempt: bool = False, uncounted: bool = False,
        fed_ids: Any = (),
    ) -> list[ModerationAction]:
        """Evaluate one message. Returns actions (empty = allow).

        ``exempt`` — a privileged sender (owner / operator /
        group admin, as judged by the calling surface): the
        automated stages never run for them — no counting, no
        warn/delete/mute from flood, links, word filters or
        repeats.  Only the ban check above stands: it enforces a
        manual decision, it is not an automated stage.  (The
        anticrash organ is a separate pipeline and keeps its own
        rules for staff payloads.)

        ``uncounted`` — the message is solicited input to
        something the bot itself is running (a seated player's
        move in a live game room, as judged by the caller from
        real room state): the counting stages (flood, repeats)
        neither count it nor act on it — playing a game REQUIRES
        repeated short inputs, and they are interaction, not
        spam.  The content stages (links, word filters) still
        evaluate it.  Both flags default off, so every other
        caller keeps the historical behaviour byte-for-byte.
        """
        now = ts if ts is not None else time.time()
        cfg = self.config
        actions: list[ModerationAction] = []
        banned = self.bans.is_banned(user_id, group_id,
                                     fed_ids=fed_ids)
        if banned:
            act = ModerationAction(
                kind="ban", reason=f"already banned: {banned.reason}",
                rule="banned", user_id=user_id, group_id=group_id,
            )
            actions.append(act)
            self._log(act)
            return actions
        if exempt:
            return actions
        # Flood: sliding window per (group, user).  The action is
        # the group's flood MODE (Rose build 3) — mute by default,
        # ban / kick / tban / tmute when the admins chose one; an
        # unknown mode degrades to mute, never to a stronger act.
        key = (group_id, user_id)
        if not uncounted:
            window = self._recent[key]
            window.append(now)
            while window and window[0] < now - cfg.flood_window_s:
                window.popleft()
            if len(window) > cfg.flood_max:
                mode = str(getattr(cfg, "flood_action", "mute")
                           or "mute").lower()
                if mode not in ("mute", "ban", "kick", "tban",
                                "tmute"):
                    mode = "mute"
                seconds = 0
                if mode in ("tban", "tmute"):
                    seconds = max(
                        1, int(getattr(cfg, "flood_action_seconds",
                                       3600) or 3600))
                act = ModerationAction(
                    kind=mode,
                    reason=f"flood: {len(window)} msgs in {cfg.flood_window_s:.0f}s",
                    rule="flood", user_id=user_id, group_id=group_id,
                    seconds=seconds,
                )
                actions.append(act)
                self._log(act)
                return actions
        # Links: any link whose domain is not allowlisted —
        # scheme URLs and bare domains alike (link_domains;
        # removeprefix, not lstrip("www."): lstrip strips a
        # character SET, so ww.example.com / wwwexample.com
        # used to mangle into example.com and pass the
        # allowlist — a link-filter bypass).
        for domain in link_domains(text or ""):
            allowed = any(
                domain == allow.lower().removeprefix("www.")
                or domain.endswith(
                    "." + allow.lower().removeprefix("www."))
                for allow in cfg.link_allowlist
            )
            if cfg.link_allowlist and not allowed:
                act = ModerationAction(
                    kind="delete", reason=f"link to non-allowlisted domain {domain}",
                    rule="link_allowlist", user_id=user_id, group_id=group_id,
                )
                actions.append(act)
                self._log(act)
                return actions
        # Word filters: per-group list; /…/ entries are regex,
        # anything else a case-insensitive substring.  A broken
        # regex degrades to a literal match, never to a crash and
        # never to silently not filtering.
        if cfg.word_filters and text:
            hit = _filter_hit(cfg.word_filters, text)
            if hit is not None:
                kind = cfg.filter_action \
                    if cfg.filter_action in ("delete", "warn", "mute") \
                    else "delete"
                act = ModerationAction(
                    kind=kind,
                    reason=f"filtered word: {hit}",
                    rule="word_filter", user_id=user_id,
                    group_id=group_id)
                actions.append(act)
                self._log(act)
                return actions
        # Repeated: same normalised text threshold times in window.
        # The rule key is "repeat" — the canonical key the warning
        # phrases and the §32 flag-proposal map are keyed on.
        norm = _normalise(text)
        if norm and not uncounted:
            bucket = self._recent_text[key]
            bucket.append((now, norm))
            while bucket and bucket[0][0] < now - cfg.repeat_window_s:
                bucket.popleft()
            same = sum(1 for _, t in bucket if t == norm)
            if same >= cfg.repeat_threshold:
                warned_at = self._warned.get(key)
                if warned_at is not None and \
                        now - warned_at > cfg.repeat_window_s:
                    del self._warned[key]
                    warned_at = None
                if cfg.warn_before_mute and warned_at is None:
                    self._warned[key] = now
                    act = ModerationAction(
                        kind="warn", reason=f"repeated message ×{same}",
                        rule="repeat", user_id=user_id, group_id=group_id,
                    )
                else:
                    act = ModerationAction(
                        kind="delete", reason=f"repeated message ×{same}",
                        rule="repeat", user_id=user_id, group_id=group_id,
                    )
                actions.append(act)
                self._log(act)
                return actions
        return actions

    def ban_member(
        self, group_id: str, user_id: str, *, reason: str,
        scope: str = "group", banned_by: str = "",
    ) -> Ban:
        ban = self.bans.ban(
            user_id, reason=reason, group_id=group_id, scope=scope, banned_by=banned_by,
        )
        self._log(ModerationAction(
            kind="ban", reason=reason, rule="manual",
            user_id=user_id, group_id=group_id,
        ))
        return ban

    def appeal(self, user_id: str, ban_id: str, reason: str) -> Appeal:
        """Appeal path: every ban can be appealed, always."""
        return self.bans.file_appeal(user_id, ban_id, reason)


# ── roster intelligence ────────────────────────────────────────────────

class Roster:
    """Member buckets from join/leave/message events. Deterministic."""

    def __init__(self) -> None:
        self._joined: dict[str, float] = {}
        self._left: dict[str, float] = {}
        self._last_msg: dict[str, float] = {}
        self._msg_count: dict[str, int] = defaultdict(int)
        self._replies_to_questions: dict[str, int] = defaultdict(int)
        self._names: dict[str, str] = {}
        self._lock = threading.RLock()

    def record_join(self, user_id: str, *, name: str = "", ts: float | None = None) -> None:
        with self._lock:
            self._joined[user_id] = ts if ts is not None else time.time()
            self._left.pop(user_id, None)
            if name:
                self._names[user_id] = name

    def record_leave(self, user_id: str, *, ts: float | None = None) -> None:
        with self._lock:
            self._left[user_id] = ts if ts is not None else time.time()

    def record_message(
        self, user_id: str, *, ts: float | None = None,
        name: str = "", reply_to_question: bool = False,
    ) -> None:
        now = ts if ts is not None else time.time()
        with self._lock:
            self._last_msg[user_id] = now
            self._msg_count[user_id] += 1
            if reply_to_question:
                self._replies_to_questions[user_id] += 1
            if name:
                self._names[user_id] = name
            self._joined.setdefault(user_id, now)
            # A message at/after the leave stamp means the member
            # is present again (rejoined without a join event the
            # surface saw) — never bucket an active speaker "left".
            left_at = self._left.get(user_id)
            if left_at is not None and now >= left_at:
                self._left.pop(user_id, None)

    def buckets(self, now: float | None = None) -> dict[str, list[str]]:
        with self._lock:
            now = now if now is not None else time.time()
            out: dict[str, list[str]] = {
                "active": [], "silent": [], "new": [], "left": [], "answering": [],
            }
            for uid in sorted(self._joined):
                if uid in self._left:
                    out["left"].append(uid)
                    continue
                last = self._last_msg.get(uid)
                joined = self._joined[uid]
                if last is not None and now - last <= _ACTIVE_WINDOW_S:
                    out["active"].append(uid)
                elif now - joined <= _ACTIVE_WINDOW_S:
                    out["new"].append(uid)
                elif now - joined > _SILENT_AFTER_S and last is None:
                    out["silent"].append(uid)
                elif last is not None and now - last > _ACTIVE_WINDOW_S:
                    out["silent"].append(uid)
                else:
                    out["new"].append(uid)
                if self._replies_to_questions.get(uid):
                    out["answering"].append(uid)
            return out

    def report(self, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            b = self.buckets(now)
            top_answerers = sorted(
                self._replies_to_questions.items(), key=lambda kv: (-kv[1], kv[0])
            )[:5]
            return {
                "counts": {k: len(v) for k, v in b.items()},
                "buckets": b,
                "names": {uid: self._names.get(uid, uid) for uid in b["active"]},
                "top_answerers": [
                    {"user_id": uid, "answers": n} for uid, n in top_answerers
                ],
                "total_members": len(self._joined) - len(b["left"]),
            }
