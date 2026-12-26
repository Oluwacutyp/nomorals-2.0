"""Capability policy.

"You own the model" does not mean "nothing is gated". An autonomous agent tree
with 64 sub-agents and shell access will eventually do something you did not
intend — not out of malice, out of a misparsed glob. Gating destructive actions
costs legitimate workflows nothing and makes the system safe to leave running
unattended, which is the entire point of an autonomous system.

Model
-----
* A **capability** is a dotted string: ``fs.write``, ``exec.shell``, ``net.out``,
  ``social.post``, ``db.write``, ``train.gpu`` …
* An **actor** (agent, mission, tool call) holds a :class:`CapabilitySet`.
* A tool declares the capabilities it needs. The policy intersects the actor's
  grant with what the tool asks for and returns a :class:`PolicyDecision`.
* Sub-agents inherit ``parent ∩ role_requirement`` — privilege narrows down the
  tree, never widens.
* **Confirmable** capabilities additionally require a one-time confirmation token
  issued by the operator out of band. This is the gate on ``rm -rf``, ``DROP
  TABLE``, bulk DM, and bulk follow.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .clock import Clock, FakeClock, SystemClock
from .failures import record_failure
from .limits import env_limit, tail, trim_inplace
from .logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "AUDIT_BIOMETRIC",
    "AUDIT_DENY",
    "AUDIT_GRANT",
    "AUDIT_OBSERVE",
    "AUDIT_PROPOSE",
    "AUDIT_REVOKE",
    "GRADIENT_ACT_SILENT",
    "GRADIENT_ACT_WITH_APPROVAL",
    "GRADIENT_OBSERVE",
    "GRADIENT_PROPOSE",
    "Capability",
    "CapabilitySet",
    "LEGACY_CAPABILITY_ALIASES",
    "canonical_capability",
    "canonical_capability_patterns",
    "Clock",
    "ExplicitOverride",
    "FakeClock",
    "MemoryPolicyStore",
    "PROGRESSION_GRANTABLE",
    "PermissionGradient",
    "Policy",
    "PolicyAuditLog",
    "PolicyDecision",
    "RoutineGrant",
    "ROUTINE_CONFIRM_MODES",
    "DEFAULT_ROUTINE_ALLOWLIST",
    "PolicyStore",
    "SystemClock",
    "TimedGrant",
    "approve_with_biometric",
    "ensure_policy_audit_schema",
    "is_explicit_instruction",
    "mask_error_body",
    "match_explicit_phrase",
    "narrow_grant",
    "redact_text",
    "redact_url",
]


class Capability:
    """The capability namespace. Strings, not an enum, so tools can extend it."""

    # Filesystem
    FS_READ = "fs.read"
    FS_WRITE = "fs.write"
    FS_DELETE = "fs.delete"
    # Shell / code execution
    EXEC_SHELL = "exec.shell"
    EXEC_CODE = "exec.code"
    EXEC_INSTALL = "exec.install"
    # Network
    NET_OUT = "net.out"
    NET_DOWNLOAD = "net.download"
    NET_BROWSER = "net.browser"
    # Model plane
    MODEL_CALL = "model.call"
    MODEL_DOWNLOAD = "model.download"
    TRAIN_RUN = "train.run"
    TRAIN_GPU = "train.gpu"
    # Memory / data
    MEM_READ = "mem.read"
    MEM_WRITE = "mem.write"
    DB_READ = "db.read"
    DB_WRITE = "db.write"
    DB_ADMIN = "db.admin"
    # Agents
    AGENT_SPAWN = "agent.spawn"
    AGENT_PLAN = "agent.plan"
    AGENT_SUBAGENTS = "agent.subagents"
    MISSION_START = "mission.start"
    # Media
    MEDIA = "media.gen"
    # Social
    SOCIAL_POST = "social.post"
    SOCIAL_READ = "social.read"
    SOCIAL_DM = "social.dm"
    SOCIAL_BULK = "social.bulk"
    SOCIAL_PLAY = "social.play"  # public game playing — outsiders may play
    # System
    SYS_CONFIG = "sys.config"
    SYS_BACKUP = "sys.backup"
    SYS_SHUTDOWN = "sys.shutdown"
    # Research (advanced tools earned via progression unlocks)
    RESEARCH_ADVANCED = "research.advanced"
    # Scheduling (Devon's own jobs/reminders)
    SCHED_READ = "sched.read"
    SCHED_WRITE = "sched.write"
    # Domain capabilities (adjudicated 2026-12-25 from the registry
    # census's 25 unregistered extensions: these are real, narrower
    # than any core capability above, and were only missing from
    # ALL — so the owner/orchestrator enumerated grant silently
    # denied them while wildcard grants allowed them. Registering
    # them here is the re-audit ROLE_PRESETS requires; no non-owner
    # preset is widened by this. Aliases found in the same audit
    # (network, shell, media, memory, memory.read, memory.write,
    # code.bisect) were migrated to the core names instead.)
    ANIME_LOOKUP = "anime.lookup"
    BUILDERS_PROXY = "builders.proxy"
    CHARACTERS_MANAGE = "characters.manage"
    COMMUNITY_MINIAPP = "community.miniapp"
    # community.fun never reached the census: its tools are adopted
    # wholesale from the community registry, bypassing register().
    # It is the same closed allowlist as community.miniapp
    # (nomorals/community/policy.py), so it registers with it.
    COMMUNITY_FUN = "community.fun"
    FINANCE = "finance"
    # Owner health timeline reads (personal_health brain door).
    # Narrower than db.read/db.write: no non-owner preset holds
    # it, so health reads never widen past owner/orchestrator.
    HEALTH_READ = "health.read"
    LOCATION_MANAGE = "location.manage"
    PUBLICFACE_MANAGE = "publicface.manage"
    PULSES_MANAGE = "pulses.manage"
    SHOPPING_DEALS = "shopping.deals"
    SHOWS_MANAGE = "shows.manage"
    STREAM_READ = "stream.read"
    TRAINING_EXPORT = "training.export"
    TRAVEL_MANAGE = "travel.manage"
    TRAVEL_WHITELABEL = "travel.whitelabel"
    VERIFY_RUN = "verify.run"

    ALL: tuple[str, ...] = (
        FS_READ, FS_WRITE, FS_DELETE,
        EXEC_SHELL, EXEC_CODE, EXEC_INSTALL,
        NET_OUT, NET_DOWNLOAD, NET_BROWSER,
        MODEL_CALL, MODEL_DOWNLOAD, TRAIN_RUN, TRAIN_GPU,
        MEM_READ, MEM_WRITE, DB_READ, DB_WRITE, DB_ADMIN,
        AGENT_SPAWN, AGENT_PLAN, AGENT_SUBAGENTS, MISSION_START,
        SOCIAL_POST, SOCIAL_READ, SOCIAL_DM, SOCIAL_BULK, SOCIAL_PLAY,
        SYS_CONFIG, SYS_BACKUP, SYS_SHUTDOWN,
        SCHED_READ, SCHED_WRITE,
        MEDIA, RESEARCH_ADVANCED,
        ANIME_LOOKUP, BUILDERS_PROXY, CHARACTERS_MANAGE,
        COMMUNITY_MINIAPP, COMMUNITY_FUN, FINANCE, HEALTH_READ,
        LOCATION_MANAGE,
        PUBLICFACE_MANAGE, PULSES_MANAGE, SHOPPING_DEALS,
        SHOWS_MANAGE, STREAM_READ, TRAINING_EXPORT, TRAVEL_MANAGE,
        TRAVEL_WHITELABEL, VERIFY_RUN,
    )

    #: Capabilities that require an explicit operator confirmation token.
    CONFIRMABLE: frozenset[str] = frozenset(
        {FS_DELETE, EXEC_INSTALL, DB_ADMIN, SOCIAL_DM, SOCIAL_BULK, SYS_SHUTDOWN}
    )

    #: Capabilities that require *biometric* (fingerprint) approval on top of
    #: the confirmation token. A subset of the irreversible ones: the token
    #: for these must be minted through the fingerprint prompt
    #: (:func:`approve_with_biometric`), never through the text flow.
    BIOMETRIC: frozenset[str] = frozenset({FS_DELETE, DB_ADMIN, SYS_SHUTDOWN})


#: Legacy capability names migrated at their call sites in the
#: 2026-12-25 adjudication, mapped to the canonical name each one
#: always meant. Persisted grants/denies written before the
#: migration still carry the legacy strings; every policy seam
#: that reads or writes a capability name canonicalizes through
#: :func:`canonical_capability`, so a stored ``network`` grant
#: still grants ``net.out``, a stored ``network`` deny still
#: denies it, and nothing new is ever persisted under a legacy
#: name. Wildcard patterns over a legacy name expand the same
#: way (``memory.*`` means ``mem.read`` + ``mem.write``; a stored
#: ``memory.*`` deny still denies both) via
#: :func:`canonical_capability_patterns`. The aliases are NOT
#: vocabulary: they stay out of ``Capability.ALL`` and no tool
#: may declare one.
LEGACY_CAPABILITY_ALIASES: dict[str, str] = {
    "network": Capability.NET_OUT,
    "shell": Capability.EXEC_SHELL,
    "code.bisect": Capability.EXEC_SHELL,
    "media": Capability.MEDIA,
    "memory": Capability.MEM_WRITE,
    "memory.write": Capability.MEM_WRITE,
    "memory.read": Capability.MEM_READ,
}


def canonical_capability(capability: str) -> str:
    """Return the canonical name for ``capability``.

    Exact legacy aliases (see :data:`LEGACY_CAPABILITY_ALIASES`)
    map to the core capability they always meant; every other
    string — canonical names, wildcard patterns, extension
    capabilities — passes through unchanged. Patterns are NOT
    resolved here (one legacy pattern can mean several canonical
    capabilities); pattern seams use
    :func:`canonical_capability_patterns`.
    """
    if not isinstance(capability, str):
        return capability
    return LEGACY_CAPABILITY_ALIASES.get(capability, capability)


def canonical_capability_patterns(pattern: str) -> tuple[str, ...]:
    """Expand a capability pattern to canonical pattern(s).

    A legacy wildcard pattern meant every legacy name it matched,
    so it expands to those names' canonical capabilities:
    ``memory.*`` and ``memory*`` mean ``mem.read`` + ``mem.write``,
    ``memory.read*`` means ``mem.read``, ``network*`` / ``shell*``
    / ``media*`` / ``code.bisect*`` mean ``net.out`` /
    ``exec.shell`` / ``media.gen`` / ``exec.shell``. Exactly
    ``<alias>.*`` (``network.*``, ``shell.*``, ``media.*``,
    ``code.bisect.*``) also means that alias's canonical
    capability even though it matched no exact legacy name;
    no other dotted suffix does — ``network.foo*``,
    ``shell.foo*`` and ``memory.?`` pass through unchanged.
    Exact aliases expand to their one canonical
    name. Anything else — canonical patterns (``fs.*``, ``net*``,
    ``mem.*``), extension patterns, ``*`` — passes through as
    itself, so canonical grants are never narrowed by the legacy
    table. A pattern is only legacy-rooted when its literal
    prefix is a legacy name or sits under one (``memory.``);
    ``net*`` and ``mem*`` stay canonical.
    """
    if not isinstance(pattern, str):
        return (pattern,)
    exact = LEGACY_CAPABILITY_ALIASES.get(pattern)
    if exact is not None:
        return (exact,)
    if not any(ch in pattern for ch in "*?["):
        return (pattern,)
    literal = pattern
    for ch in "*?[":
        literal = literal.split(ch, 1)[0]
    if not any(literal == alias or literal.startswith(alias + ".")
               for alias in LEGACY_CAPABILITY_ALIASES):
        return (pattern,)
    matched = {canonical for alias, canonical
               in LEGACY_CAPABILITY_ALIASES.items()
               if fnmatch.fnmatchcase(alias, pattern)}
    if matched:
        return tuple(sorted(matched))
    if pattern.endswith(".*"):
        family = LEGACY_CAPABILITY_ALIASES.get(pattern[:-2])
        if family is not None:
            return (family,)
    return (pattern,)


def _rule_matches(rule_capability: str, capability: str) -> bool:
    """True when a rule's capability pattern covers ``capability``
    (already canonical). Rules are expanded to canonical names
    when added/loaded, but a rule object built bypassing those
    seams still bites: a legacy ``memory.*`` deny denies
    ``mem.read`` and ``mem.write`` here too."""
    return any(fnmatch.fnmatchcase(capability, p)
               for p in canonical_capability_patterns(rule_capability))


#: Preset grants. Roles pick one; operators can widen or narrow it.
ROLE_PRESETS: dict[str, tuple[str, ...]] = {
    "research": (
        Capability.NET_OUT,
        Capability.NET_BROWSER,
        Capability.NET_DOWNLOAD,
        Capability.FS_READ,
        Capability.FS_WRITE,
        Capability.MEM_READ,
        Capability.MEM_WRITE,
        Capability.MODEL_CALL,
        Capability.DB_READ,
        Capability.DB_WRITE,
    ),
    "coding": (
        Capability.FS_READ,
        Capability.FS_WRITE,
        Capability.EXEC_CODE,
        Capability.EXEC_SHELL,
        Capability.MEM_READ,
        Capability.MEM_WRITE,
        Capability.MODEL_CALL,
        Capability.DB_READ,
        Capability.DB_WRITE,
    ),
    "vision": (
        Capability.FS_READ,
        Capability.NET_DOWNLOAD,
        Capability.MODEL_CALL,
        Capability.MEM_WRITE,
    ),
    "data_collection": (
        Capability.NET_OUT,
        Capability.NET_DOWNLOAD,
        Capability.FS_READ,
        Capability.FS_WRITE,
        Capability.MODEL_CALL,
        Capability.DB_READ,
        Capability.DB_WRITE,
    ),
    "training": (
        Capability.FS_READ,
        Capability.FS_WRITE,
        Capability.EXEC_SHELL,
        Capability.TRAIN_RUN,
        Capability.TRAIN_GPU,
        Capability.MODEL_DOWNLOAD,
        Capability.DB_READ,
        Capability.DB_WRITE,
    ),
    "social": (
        Capability.SOCIAL_POST,
        Capability.SOCIAL_READ,
        Capability.NET_OUT,
        Capability.FS_READ,
        Capability.MEM_READ,
        Capability.MEM_WRITE,
        Capability.DB_READ,
        Capability.DB_WRITE,
    ),
    "memory": (
        Capability.MEM_READ,
        Capability.MEM_WRITE,
        Capability.DB_READ,
        Capability.DB_WRITE,
        Capability.MODEL_CALL,
    ),
    "execution": (
        Capability.FS_READ,
        Capability.FS_WRITE,
        Capability.EXEC_CODE,
        Capability.EXEC_SHELL,
        Capability.NET_OUT,
        Capability.DB_READ,
        Capability.DB_WRITE,
    ),
    # Enumerated explicitly (M-9): no "*" wildcard. A future extension
    # capability is NOT granted to either role until it is added to
    # Capability.ALL and re-audited here. Owner and orchestrator hold
    # exactly the same enumerated set; they differ in provenance (the
    # owner is the operator; the orchestrator is a delegated role) and
    # in that grant_for_role() may narrow the orchestrator under a
    # default_grant ceiling.
    "orchestrator": tuple(Capability.ALL),
    "owner": tuple(Capability.ALL),
    "critic": (Capability.MEM_READ, Capability.DB_READ, Capability.MODEL_CALL, Capability.SCHED_READ),
    "readonly": (Capability.FS_READ, Capability.MEM_READ, Capability.DB_READ, Capability.SCHED_READ),
}


@dataclass(frozen=True)
class CapabilitySet:
    """An immutable set of capability patterns (``fs.*`` and ``*`` supported)."""

    patterns: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        # A grant is canonical by construction: a persisted legacy
        # alias loaded into a set (policy_grants, grant registry)
        # means its canonical capability, and a set built from a
        # legacy name persists only the canonical name.
        object.__setattr__(
            self, "patterns",
            frozenset(c for p in self.patterns
                      for c in canonical_capability_patterns(p)))

    @classmethod
    def all(cls) -> CapabilitySet:
        return cls(frozenset({"*"}))

    @classmethod
    def none(cls) -> CapabilitySet:
        return cls(frozenset())

    @classmethod
    def of(cls, *caps: str) -> CapabilitySet:
        return cls(frozenset(caps))

    @classmethod
    def role(cls, role: str) -> CapabilitySet:
        if role not in ROLE_PRESETS:
            raise KeyError(f"unknown role preset {role!r}; known: {sorted(ROLE_PRESETS)}")
        return cls(frozenset(ROLE_PRESETS[role]))

    def grants(self, capability: str) -> bool:
        capability = canonical_capability(capability)
        if "*" in self.patterns or capability in self.patterns:
            return True
        return any(fnmatch.fnmatchcase(capability, p) for p in self.patterns)

    def union(self, other: CapabilitySet) -> CapabilitySet:
        return CapabilitySet(self.patterns | other.patterns)

    def intersect(self, other: CapabilitySet) -> CapabilitySet:
        """Narrow to capabilities both sides allow.

        Wildcards are handled conservatively: if either side is unrestricted the
        result is the other side; otherwise the literal intersection.
        """
        if "*" in self.patterns:
            return other
        if "*" in other.patterns:
            return self
        expanded_self = _expand(self.patterns)
        expanded_other = _expand(other.patterns)
        return CapabilitySet(frozenset(expanded_self & expanded_other))

    def minus(self, *caps: str) -> CapabilitySet:
        expanded = _expand(self.patterns)
        # minus("memory.*") removes mem.read and mem.write: the
        # subtrahend expands through the same legacy table.
        for cap in (c for raw in caps
                    for c in canonical_capability_patterns(raw)):
            expanded = {c for c in expanded if not fnmatch.fnmatchcase(c, cap)}
        return CapabilitySet(frozenset(expanded))

    def as_list(self) -> list[str]:
        if "*" in self.patterns:
            return ["*"]
        return sorted(_expand(self.patterns))

    def __len__(self) -> int:
        return len(self.patterns)

    def __contains__(self, capability: str) -> bool:
        return self.grants(capability)


def _expand(patterns: Iterable[str]) -> set[str]:
    """Resolve wildcard patterns against the known capability namespace."""
    out: set[str] = set()
    for pattern in (c for p in patterns
                    for c in canonical_capability_patterns(p)):
        if pattern == "*":
            out.update(Capability.ALL)
        elif "*" in pattern or "?" in pattern:
            out.update(c for c in Capability.ALL if fnmatch.fnmatchcase(c, pattern))
        else:
            out.add(canonical_capability(pattern))
    return out


# --- secret redaction for audit records / error bodies -------------------
# Generic URL + text redaction (M-12). ``nomorals/core/http.py`` owns the
# live HTTP path and should import these (see the return note for the exact
# http.py change); policy applies them to every audit record it stores,
# so a secret that rode in a check's ``context`` never lands in the
# durable audit trail.

#: Query parameters whose value is always a credential, case-insensitive.
_SENSITIVE_PARAMS = frozenset({
    "api_key", "apikey", "api-key", "access_token", "auth", "authorization",
    "key", "secret", "password", "passwd", "token", "session", "sessionid",
    "bearer", "client_secret", "private_key",
})

_URL_CRED_RE = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)"
                          r"(?P<user>[^/@:\s?#]+)(?::[^/@\s?#]*)?@")
_BEARER_RE = re.compile(r"(?i)(authorization\s*:\s*bearer\s+)\S+")
_KEYVAL_RE = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password"
    r"|passwd|secret|token)\b\s*[:=]\s*)([^\s'&,;]+)")


def redact_url(url: str) -> str:
    """Strip credentials from a URL.

    ``user:pass@host`` becomes ``user:***@host`` (user kept, password
    dropped); a bare ``user@host`` is left alone. Known credential query
    parameters (``api_key``, ``token``, ``access_token``, ``secret``,
    ``password``, …) have their values replaced with ``***``.
    Never raises; returns the input unchanged when it is not a string.
    """
    if not isinstance(url, str) or not url:
        return url
    try:
        out = _URL_CRED_RE.sub(lambda m: f"{m.group('scheme')}{m.group('user')}:***@", url)
        if "?" not in out:
            return out
        head, _, query = out.partition("?")
        frag = ""
        if "#" in query:
            query, _, frag = query.partition("#")
            frag = "#" + frag
        parts = []
        for pair in query.split("&"):
            if "=" in pair:
                k, _, v = pair.partition("=")
                if k.strip().lower() in _SENSITIVE_PARAMS:
                    pair = f"{k}=***"
            parts.append(pair)
        return head + "?" + "&".join(parts) + frag
    except Exception:  # noqa: BLE001 - redaction must never raise
        return url


def redact_text(text: str) -> str:
    """Redact credentials inside free text: URLs, bearer tokens, and
    ``key=value`` credential assignments. Never raises."""
    if not isinstance(text, str) or not text:
        return text
    try:
        out = _BEARER_RE.sub(r"\1***", text)
        out = _KEYVAL_RE.sub(r"\1***", out)
        # Redact any URL-shaped substring (scheme://... with @ or ?key=).
        out = re.sub(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s'<>]+",
                     lambda m: redact_url(m.group(0)), out)
        return out
    except Exception:  # noqa: BLE001 - redaction must never raise
        return text


def mask_error_body(body: Any, *, max_len: int = 500) -> str:
    """Mask an error body before logging/returning it: redact secrets,
    then truncate to ``max_len`` characters (with an explicit marker).
    Accepts bytes or str; never raises."""
    if isinstance(body, bytes):
        try:
            body = body.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = repr(body)
    text = redact_text(str(body or ""))
    if len(text) > max_len:
        return text[:max_len] + f"…[truncated, {len(text) - max_len} chars omitted]"
    return text


#: Capabilities a game-achievement progression unlock may grant (M-9).
#: Game-scoped only. Anything in ``fs.*``, ``exec.*``, ``db.admin`` or
#: ``social.bulk`` is NEVER grantable this way, whatever the progression
#: callable returns. The whitelist is deliberately narrow; widen it only
#: by adding an explicitly game-scoped capability here, never by pattern.
PROGRESSION_GRANTABLE: frozenset[str] = frozenset({
    Capability.SOCIAL_PLAY,   # public game playing
    Capability.MEDIA,         # media generation for game rewards
    Capability.MEM_READ,
    Capability.MODEL_CALL,
    # Earned by case_expert / sudoku_hard (games/achievements.py):
    # deeper research tools, no fs/exec/db/social reach.
    Capability.RESEARCH_ADVANCED,
})


AUDIT_ALLOW = "allow"
AUDIT_DENY = "deny"
AUDIT_CONFIRM = "confirm"
AUDIT_BIOMETRIC = "biometric"
AUDIT_OBSERVE = "observe"
AUDIT_PROPOSE = "propose"
AUDIT_GRANT = "grant"
AUDIT_REVOKE = "revoke"


#: Permission-gradient levels (Dots pattern: read-only-proactive →
#: engaged-active). The gradient governs *autonomous* action; explicit
#: owner instructions bypass it (see :func:`is_explicit_instruction`).
GRADIENT_OBSERVE = "observe"
GRADIENT_PROPOSE = "propose"
GRADIENT_ACT_WITH_APPROVAL = "act_with_approval"
GRADIENT_ACT_SILENT = "act_silent"


@dataclass
class PolicyDecision:
    """Result of a policy check."""

    allowed: bool
    reason: str = ""
    capability: str = ""
    actor: str = ""
    needs_confirmation: bool = False
    needs_biometric: bool = False
    needs_proposal: bool = False
    proposal_id: str = ""
    gradient: str = ""
    explicit_override: bool = False
    audit_id: str = ""
    routine_mode: str = ""
    routine_exempt: bool = False
    dry_run: bool = False

    def __bool__(self) -> bool:
        return self.allowed

    def raise_if_denied(self) -> None:
        if not self.allowed:
            from .errors import CapabilityDenied

            raise CapabilityDenied(
                self.reason or "capability denied",
                capability=self.capability,
                actor=self.actor,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "capability": self.capability,
            "actor": self.actor,
            "needs_confirmation": self.needs_confirmation,
            "needs_biometric": self.needs_biometric,
            "needs_proposal": self.needs_proposal,
            "proposal_id": self.proposal_id,
            "gradient": self.gradient,
            "explicit_override": self.explicit_override,
            "audit_id": self.audit_id,
            "routine_mode": self.routine_mode,
            "routine_exempt": self.routine_exempt,
            "dry_run": self.dry_run,
        }

    def explain(self) -> str:
        """A human-readable explanation of this decision.

        One headline line plus the gates that fired — for audit logs,
        denial messages, and "why was I asked to confirm?" answers.
        """
        who = self.actor or "anonymous"
        what = self.capability or "unknown capability"
        if self.allowed:
            head = f"ALLOWED: {who} may use {what}."
        else:
            head = f"DENIED: {who} may not use {what}."
        lines = [head]
        if self.reason:
            lines.append(f"reason: {self.reason}")
        gates = []
        if self.needs_biometric:
            gates.append("biometric (fingerprint) approval required")
        elif self.needs_confirmation:
            gates.append("operator confirmation token required")
        if self.needs_proposal:
            gates.append("proposal required"
                         + (f" (id {self.proposal_id})" if self.proposal_id else ""))
        if self.explicit_override:
            gates.append("explicit owner instruction bypassed confirmation")
        if self.routine_exempt:
            gates.append(f"routine-job exemption applied (mode={self.routine_mode})")
        if self.dry_run:
            gates.append("dry-run simulation: nothing executed, no token consumed")
        if self.gradient:
            gates.append(f"permission gradient: {self.gradient}")
        lines.extend(f"gate: {g}" for g in gates)
        if self.audit_id:
            lines.append(f"audit: {self.audit_id}")
        return "\n".join(lines)


@dataclass(frozen=True)
class ExplicitOverride:
    """Structured explicit-owner-instruction confirmation (H-24).

    Minted by :meth:`Policy.mint_explicit_override` from a REAL operator
    turn — the exact operator message, the phrase it matched, the
    capability it was minted for (``""`` = any), and the ``args_digest``
    of the exact arguments approved (``None`` = unbound; unbound
    overrides cannot bypass confirmable/oversight actions). Single-use
    (the :class:`Policy` records consumed ids) and time-bounded
    (``minted_at + ttl_s``). This object — not a free-text inference,
    not a classifier's guess, not a bare ``True`` — is what authorises
    the confirmation-token bypass in :meth:`Policy.check`.
    """

    override_id: str
    operator_message: str
    matched_phrase: str
    args_digest: str | None = None
    capability: str = ""
    source_turn_id: str = ""
    minted_at: float = 0.0
    ttl_s: float = 300.0

    @property
    def expired_at(self) -> float:
        return self.minted_at + self.ttl_s


#: How a routine (scheduler/system-actor) job satisfies the confirmation
#: gate on a confirmable/biometric capability. ALL modes are built in and
#: user-configurable (settings ``tools.registry_routine_confirm_mode``,
#: per-job payload ``routine_mode``); ``scoped`` is the default.
#:
#: * ``scoped`` (default) — a per-job :class:`RoutineGrant` scoped to
#:   exactly one job + tool + capability (optional path scope, optional
#:   TTL / max-uses; both unlimited by default) satisfies the gate.
#: * ``allowlist`` — only tools on the routine allowlist (fnmatch
#:   patterns; default :data:`DEFAULT_ROUTINE_ALLOWLIST` plus the user's
#:   ``tools.registry_routine_allowlist``) are exempt, and only when a
#:   routine grant is presented, with its path scope honoured.
#: * ``token`` — no exemption: the scheduler mints a policy-issued,
#:   single-use, args-bound confirmation token per firing
#:   (:meth:`Policy.mint_job_token`) and presents it like an operator.
#: * ``confirm`` — no exemption and no minted token: the old behaviour,
#:   kept as an explicit opt-in (confirmable routine ticks then fail
#:   honestly, with the reason named).
#: * ``unlimited`` — any presented routine grant exempts any tool.
#:   The user's no-caps option; still requires a grant object, still
#:   subject to deny rules and the capability grant itself.
#:
#: In EVERY mode: deny rules still deny, the actor must still hold the
#: capability grant, and oversight-targeting actions are NEVER exempt.
ROUTINE_CONFIRM_MODES = ("scoped", "allowlist", "token", "confirm", "unlimited")

#: Tools exempt under ``allowlist`` mode out of the box: the
#: scheduler-internal ticks whose capability/confirm declaration made
#: them un-runnable unattended (snapshot prune = fs.delete, dunning =
#: confirm=True). Users extend/replace via config; patterns allowed.
DEFAULT_ROUTINE_ALLOWLIST: tuple[str, ...] = (
    "__snapshot_prune_tick__",
    "__dunning_tick__",
    "__wal_checkpoint__",
    "__storage_housekeeping_tick__",
    "__legal_portfolio_tick__",
    "__legal_regulatory_tick__",
)


@dataclass
class RoutineGrant:
    """A per-job scoped grant for one routine/system-actor firing.

    Minted by the scheduler (or any system actor) for exactly one job,
    tool, and capability. It is the structured proof that this call is
    routine bookkeeping the owner scheduled — not an interactive action
    awaiting a human — which is what satisfies the confirmation gate
    under the ``scoped``/``allowlist``/``unlimited`` modes. ``ttl_s``
    and ``max_uses`` are ``None`` = unlimited by default (no hard caps;
    set them per job/policy when wanted). ``path_scope`` optionally
    binds path-like arguments to those prefixes. Revocable; every use
    is counted and audit-recorded by :meth:`Policy.check`.
    """

    job: str = ""
    tool: str = ""
    capability: str = ""
    path_scope: tuple[str, ...] = ()
    ttl_s: float | None = None
    max_uses: int | None = None
    grant_id: str = ""
    issued_at: float = 0.0
    uses: int = 0
    revoked: bool = False
    # Injected clock (same convention as Policy/TimedGrant: ``clock=``
    # kwarg, SystemClock by default). Excluded from repr/compare so a
    # grant's value/repr is unchanged by which clock object it holds.
    # ``__post_init__``/``expired`` read time from it — never from the
    # wall clock directly (see tests/test_audit_fix_docs.py,
    # TestInjectableClockInventory).
    clock: Any = field(default_factory=SystemClock, repr=False,
                       compare=False)
    _lock: Any = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.path_scope, str):
            self.path_scope = (self.path_scope,)
        self.path_scope = tuple(str(x) for x in (self.path_scope or ()) if str(x))
        if not self.grant_id:
            from .ids import new_short_id

            self.grant_id = new_short_id("rtg_")
        if not self.issued_at:
            self.issued_at = self.clock.now()

    @property
    def expired(self) -> bool:
        return (self.ttl_s is not None
                and self.clock.now() > self.issued_at + float(self.ttl_s))

    @property
    def exhausted(self) -> bool:
        return self.max_uses is not None and self.uses >= int(self.max_uses)

    def revoke(self) -> None:
        with self._lock:
            self.revoked = True

    def _consume_use(self) -> bool:
        with self._lock:
            if self.revoked or self.expired or self.exhausted:
                return False
            self.uses += 1
            return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "grant_id": self.grant_id, "job": self.job, "tool": self.tool,
            "capability": self.capability,
            "path_scope": list(self.path_scope),
            "ttl_s": self.ttl_s, "max_uses": self.max_uses,
            "uses": self.uses, "revoked": self.revoked,
            "expired": self.expired,
        }



def ensure_policy_rules_schema(db: Any) -> None:
    """Create the durable ``policy_rules`` / ``policy_grants`` tables."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS policy_rules ("
        " capability TEXT NOT NULL,"
        " effect TEXT NOT NULL,"
        " note TEXT NOT NULL DEFAULT '',"
        " priority INTEGER NOT NULL DEFAULT 10,"
        " conditional INTEGER NOT NULL DEFAULT 0,"
        " PRIMARY KEY (capability, effect, priority))")
    db.execute(
        "CREATE TABLE IF NOT EXISTS policy_grants ("
        " capability TEXT NOT NULL PRIMARY KEY)")


def ensure_policy_audit_schema(db: Any) -> None:
    """Create the durable, append-only ``policy_audit`` table (H-20).

    One row per decision, hash-chained: each row stores the SHA-256 of
    (previous row hash + canonical row JSON), so deleting or editing a
    row breaks the chain. There is no UPDATE/DELETE path in this module;
    the table is append-only by construction. ``context_json`` is stored
    redacted (see :func:`redact_text`).
    """
    db.execute(
        "CREATE TABLE IF NOT EXISTS policy_audit ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " audit_id TEXT NOT NULL UNIQUE,"
        " ts REAL NOT NULL,"
        " kind TEXT NOT NULL,"
        " capability TEXT NOT NULL,"
        " actor TEXT NOT NULL,"
        " reason TEXT NOT NULL,"
        " context_json TEXT NOT NULL DEFAULT '{}',"
        " prev_hash TEXT NOT NULL DEFAULT '',"
        " hash TEXT NOT NULL)")


class PolicyAuditLog:
    """Hash-chained append-only audit log file (H-20, log-file option).

    Each line is one JSON record with ``prev_hash`` / ``hash`` chaining
    it to the previous line, so tampering with any line breaks
    :meth:`verify_chain`. This is the ``audit_mode="log"`` (or
    ``"both"``) sink for :class:`Policy`; the DB table is the default.
    The file is append-only: this class never rewrites or truncates it.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._prev_hash = ""
        if self.path.exists():
            try:
                last = self._read_last()
                if last is not None:
                    self._prev_hash = str(last.get("hash", ""))
            except Exception:  # noqa: BLE001 - corrupt tail = verify will say so
                self._prev_hash = ""

    def _read_last(self) -> dict[str, Any] | None:
        last = None
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    last = json.loads(line)
        return last

    @staticmethod
    def _chain_hash(prev_hash: str, record: dict[str, Any]) -> str:
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(f"{prev_hash}:{canonical}".encode()).hexdigest()

    def append(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Append ``entry`` (a dict without ``prev_hash``/``hash``) and
        return the chained record actually written. Never raises into
        the caller — a failed append is logged and the entry is returned
        unchained with ``hash`` empty."""
        record = dict(entry)
        record["prev_hash"] = self._prev_hash
        record["hash"] = self._chain_hash(self._prev_hash, record)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, sort_keys=True) + "\n")
            self._prev_hash = record["hash"]
        except Exception:  # noqa: BLE001 - audit must never break the call
            _log.warning("policy audit log append failed for %s",
                         self.path, exc_info=True)
            record["hash"] = ""
        return record

    def verify_chain(self) -> list[str]:
        """Verify the hash chain. Returns a list of problems (empty = ok)."""
        problems: list[str] = []
        prev = ""
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except Exception as exc:  # noqa: BLE001
                        problems.append(f"line {lineno}: unparseable ({exc})")
                        continue
                    if record.get("prev_hash") != prev:
                        problems.append(f"line {lineno}: prev_hash mismatch")
                    stored = record.get("hash", "")
                    check = dict(record)
                    check.pop("hash", None)
                    if self._chain_hash(prev, check) != stored:
                        problems.append(f"line {lineno}: hash mismatch")
                    prev = stored
        except FileNotFoundError:
            return []
        except Exception as exc:  # noqa: BLE001
            problems.append(f"unreadable log: {exc}")
        return problems


@dataclass
class _Rule:
    capability: str
    effect: str  # allow | deny | confirm | biometric
    note: str = ""
    priority: int = 0
    # Optional condition evaluated against the check's ``context`` dict.
    # The rule only applies when ``when(context)`` is truthy; a condition
    # that raises fails CLOSED (the check is denied). Context is no longer
    # just audit metadata — it is how rules get resource-bound, e.g.
    # ``allow("fs.write", when=lambda ctx: ctx["path"].startswith(ws))``.
    when: Callable[[dict[str, Any]], bool] | None = None


class Policy:
    """Evaluates capability requests against rules, grants, and confirmations.

    Evaluation order:
      1. explicit ``deny`` rules
      2. ``biometric`` / ``confirm`` rules → require a valid confirmation token
         (biometric rules additionally require the token to be minted through
         the fingerprint prompt)
      3. explicit ``allow`` rules
      4. the actor's :class:`CapabilitySet` (or :class:`TimedGrant`)
      5. default deny

    Rules may carry a ``when`` condition evaluated against the check's
    ``context`` — the rule only applies when the condition holds, which is
    how rules get resource-bound (e.g. ``fs.write`` allowed only under the
    workspace directory). A condition that raises fails closed: the check
    is denied.
    """

    # Process-wide flag for the missing-audit-sink warning: one Policy
    # per context is constructed at boot, and each warned in turn.
    _audit_sink_warned_global: bool = False

    def __init__(
        self,
        *,
        default_grant: CapabilitySet | None = None,
        enforce: bool = True,
        confirmation_ttl: float = 300.0,
        clock: Any = None,
        progression: Callable[[], set[str]] | None = None,
        audit_db: Any = None,
        audit_log_path: str | Path | None = None,
        audit_mode: str = "db",
        dropped_conditional_mode: str = "deny",
        override_mode: str = "structured",
        routine_confirm_mode: str = "scoped",
        routine_allowlist: Any = None,
        audit_limit: int | None = None,
    ) -> None:
        """Args:
            progression: optional zero-arg callable returning extra granted
                capability strings for the actor (e.g. game-achievement
                unlocks). Consulted alongside the actor's CapabilitySet at
                the grant step. Never raises — failures degrade to no extra
                grants. Kept as a callable so policy.py stays decoupled from
                the games DB. Grants are additionally restricted to
                :data:`PROGRESSION_GRANTABLE` (M-9).
            audit_db: DB handle (``execute``/``query`` interface, e.g.
                ``nomorals.storage.db.Database``) receiving the durable
                append-only ``policy_audit`` table (H-20).
            audit_log_path: path of the hash-chained audit log file
                (:class:`PolicyAuditLog`) — the log-file persistence option.
            audit_mode: which durable audit sink(s) to use — ``"db"``
                (default, safe: the append-only table), ``"log"`` (the
                hash-chained file), ``"both"`` (table AND file), or
                ``"memory"`` (in-memory ring only; NOT durable — opt in
                explicitly, e.g. for throwaway unit tests). The in-memory
                ring is always kept as a cache regardless of mode. When
                the configured mode's sink is not attached, ``_record``
                logs a loud warning once and keeps the ring; the
                decision is still recorded in-memory, never lost
                silently — attach the sink to make it durable.
            dropped_conditional_mode: what :meth:`load_rules` /
                :meth:`rules_from_dict` do when conditional (``when=``)
                rules are dropped on load — ``"deny"`` (default, safe:
                raise, refuse to start with a weakened policy) or
                ``"warn"`` (log loudly, record the count in
                :attr:`conditional_dropped_count`, and continue — the
                operator must re-add the conditional rules in-process).
            override_mode: which explicit-override shapes
                :meth:`check` accepts — ``"structured"`` (default, safe:
                only an :class:`ExplicitOverride` minted from a real
                operator turn, single-use, args-digest-bound) or
                ``"message"`` (also accept ``explicit_override=True``
                together with the exact operator message text, validated
                against the phrase list and logged). Bare
                ``explicit_override=True`` with no message and no
                structured override is refused in BOTH modes.
        """
        self.default_grant = default_grant if default_grant is not None else CapabilitySet.none()
        self.enforce = enforce
        self.confirmation_ttl = confirmation_ttl
        self.progression = progression
        self.audit_mode = audit_mode
        self.dropped_conditional_mode = dropped_conditional_mode
        self.override_mode = override_mode
        _rcm = str(routine_confirm_mode or "scoped").strip().lower()
        self.routine_confirm_mode = (
            _rcm if _rcm in ROUTINE_CONFIRM_MODES else "scoped")
        if routine_allowlist is None:
            self.routine_allowlist: tuple[str, ...] = DEFAULT_ROUTINE_ALLOWLIST
        elif isinstance(routine_allowlist, str):
            self.routine_allowlist = tuple(
                x.strip() for x in routine_allowlist.split(",") if x.strip())
        else:
            self.routine_allowlist = tuple(
                str(x) for x in routine_allowlist if str(x))
        self._audit_db = audit_db
        self._audit_log = PolicyAuditLog(audit_log_path) if audit_log_path else None
        self._audit_sink_warned = False
        self._conditional_dropped = 0
        self._used_overrides: set[str] = set()
        self._rules: list[_Rule] = []
        # token -> (expiry_ts, capability it was minted for, args digest or None)
        self._confirmations: dict[str, tuple[float, str, str | None]] = {}
        self._audit: list[dict[str, Any]] = []
        # In-memory audit ring: default 0 = unlimited (the durable
        # sink is the record; the ring must not silently drop).
        # NM_CORE_POLICY_AUDIT_LIMIT (read at record time unless an
        # explicit audit_limit was given; 0 = unlimited) bounds it.
        self._audit_limit_arg = (
            None if audit_limit is None else max(0, int(audit_limit)))
        self._lock = threading.RLock()
        self._clock = clock if clock is not None else SystemClock()
        self._counts = {
            "allow": 0,
            "deny": 0,
            "confirm": 0,
            "biometric": 0,
            "observe": 0,
            "propose": 0,
        }

    @property
    def clock(self) -> Any:
        """The injected clock this policy reads time from.

        Read-only seam so dry-run paths (e.g. the registry's
        ``explain_call`` simulator) can mint grants on the policy's
        clock instead of the wall clock, without going through
        :meth:`mint_routine_grant` (which audit-records the mint —
        wrong for a dry run).
        """
        return self._clock

    # -- rule management -----------------------------------------------------
    def allow(self, capability: str, *, note: str = "", priority: int = 10,
              when: Callable[[dict[str, Any]], bool] | None = None) -> Policy:
        """Allow ``capability``; with ``when``, only when the condition holds
        for the check's context (resource-bound allow).

        Resource-binding pattern — allow ``fs.write`` ONLY under the
        workspace directory::

            policy.deny("fs.write", note="writes stay in the workspace")
            policy.allow("fs.write", priority=200, note="workspace writes",
                         when=lambda ctx: str(ctx.get("path", "")).startswith(ws))

        The conditional allow outranks the deny (priority); when its
        condition is false the deny fires and the write is refused.
        """
        return self._add(_Rule(capability, "allow", note, priority, when))

    def deny(self, capability: str, *, note: str = "", priority: int = 100,
             when: Callable[[dict[str, Any]], bool] | None = None) -> Policy:
        """Deny ``capability``; with ``when``, only when the condition holds
        for the check's context."""
        return self._add(_Rule(capability, "deny", note, priority, when))

    def confirm(self, capability: str, *, note: str = "", priority: int = 50,
                when: Callable[[dict[str, Any]], bool] | None = None) -> Policy:
        return self._add(_Rule(capability, "confirm", note, priority, when))

    def biometric(self, capability: str, *, note: str = "", priority: int = 60,
                  when: Callable[[dict[str, Any]], bool] | None = None) -> Policy:
        """Gate on fingerprint approval: the confirmation token for this
        capability must be minted through :func:`approve_with_biometric`."""
        return self._add(_Rule(capability, "biometric", note, priority, when))

    def list_rules(self) -> list[dict[str, Any]]:
        """Introspection: every rule with its effect, priority, and whether
        it carries a condition. Powers ``nm policy rules``."""
        with self._lock:
            return [
                {
                    "capability": capability,
                    "effect": r.effect,
                    "note": r.note,
                    "priority": r.priority,
                    "conditional": r.when is not None,
                }
                for r in self._rules
                for capability in canonical_capability_patterns(r.capability)
            ]

    # -- durable rules (scheduled shifts use the SAME policy) --------
    def rules_to_dict(self) -> list[dict[str, Any]]:
        """Serializable rule rows. Conditional rules (``when`` callables)
        are flagged ``conditional: True`` and carry no condition —
        a Python callable cannot be serialized, so a conditional rule
        is in-memory-only and is NOT restored by :meth:`rules_from_dict`.
        """
        with self._lock:
            return [
                {
                    # Writes store canonical names only, even if a
                    # rule object was built bypassing _add(): a
                    # legacy memory.* deny persists as one row per
                    # canonical capability it denies.
                    "capability": capability,
                    "effect": r.effect,
                    "note": r.note,
                    "priority": r.priority,
                    "conditional": r.when is not None,
                }
                for r in self._rules
                for capability in canonical_capability_patterns(r.capability)
            ]

    @property
    def conditional_dropped_count(self) -> int:
        """Conditional rules dropped by the most recent
        :meth:`rules_from_dict` / :meth:`load_rules` call (H-20)."""
        return self._conditional_dropped

    def rules_from_dict(self, rows: list[dict[str, Any]],
                        *, strict: bool | None = None) -> int:
        """Replace this policy's rules with ``rows`` (unconditional only).

        Returns the number of conditional rules skipped (they cannot be
        restored from storage — their ``when`` callable lives only in
        the process that created them). Callers that need conditional
        rules must re-add them in-process after loading.

        ``strict`` defaults to ``dropped_conditional_mode == "deny"``:
        when strict and any conditional rule is dropped, raise
        :class:`RuntimeError` instead of returning — the policy refuses
        to start weakened (H-20). With ``strict=False`` the drop is
        logged loudly and recorded in :attr:`conditional_dropped_count`.
        """
        if strict is None:
            strict = self.dropped_conditional_mode == "deny"
        skipped = 0
        with self._lock:
            self._rules.clear()
            for row in rows or []:
                if row.get("conditional"):
                    skipped += 1
                    continue
                # Persisted read: a legacy alias deny/allow
                # written before the migration bites on the
                # canonical capability it always meant — a stored
                # memory.* deny becomes a deny on mem.read AND
                # mem.write, never a pattern that matches nothing.
                for capability in canonical_capability_patterns(
                        str(row.get("capability", ""))):
                    self._rules.append(_Rule(
                        capability,
                        str(row.get("effect", "allow")),
                        str(row.get("note", "")),
                        int(row.get("priority", 10)), None))
            self._rules.sort(key=lambda r: -r.priority)
            self._conditional_dropped = skipped
        if skipped:
            _log.warning(
                "policy: %d conditional rule(s) dropped on load — "
                "their 'when' conditions cannot be restored from storage; "
                "re-add them in-process or the policy runs weakened",
                skipped)
            if strict:
                raise RuntimeError(
                    f"policy load dropped {skipped} conditional rule(s); "
                    "refusing to start with a weakened policy "
                    "(dropped_conditional_mode='deny'; pass strict=False "
                    "or mode='warn' to load anyway and re-add them)")
        return skipped

    # -- durable grants (the other half of standing authority) ----
    def grant(self, *capabilities: str) -> Policy:
        """Confer capabilities on this policy's default grant.

        A rule alone never grants: ``allow("social.post")`` sets the
        gradient LEVEL (act_silent, no confirmation) while the GRANT
        is what confers the capability (see :meth:`check` — an
        allow-rule without a grant still denies). Standing authority
        is therefore rules + grants, and both persist (see
        :meth:`save_rules`). Returns self for chaining.
        """
        with self._lock:
            self.default_grant = self.default_grant.union(
                CapabilitySet.of(*capabilities))
        return self

    def list_grants(self) -> list[str]:
        """Capability patterns in this policy's default grant."""
        with self._lock:
            return sorted({c for p in self.default_grant.patterns
                           for c in canonical_capability_patterns(p)})

    def save_rules(self, db: Any) -> None:
        """Persist this policy's rules + grants to ``db``.

        Tables: ``policy_rules`` (rules) and ``policy_grants`` (the
        default grant). Scheduled shifts load the same rows, so an
        allow-rule + grant the owner set interactively applies to
        scheduled work too — no weaker default-deny shadow for
        background runs.
        """
        ensure_policy_rules_schema(db)
        db.execute("DELETE FROM policy_rules")
        for row in self.rules_to_dict():
            db.execute(
                "INSERT INTO policy_rules"
                " (capability, effect, note, priority, conditional)"
                " VALUES (?, ?, ?, ?, ?)",
                (row["capability"], row["effect"], row["note"],
                 row["priority"], 1 if row["conditional"] else 0))
        db.execute("DELETE FROM policy_grants")
        for cap in self.list_grants():
            db.execute(
                "INSERT INTO policy_grants (capability) VALUES (?)", (cap,))

    def load_rules(self, db: Any, *, strict: bool | None = None) -> int:
        """Load persisted rules + grants into this policy (replacing
        current rules and the default grant). Returns the number of
        conditional rules skipped. Missing table / empty tables = no
        rules, no grants (default-deny stands).

        ``strict`` defaults to ``dropped_conditional_mode`` (``"deny"``:
        raise when conditional rules were dropped; ``"warn"``: log
        loudly and continue). See :meth:`rules_from_dict`."""
        ensure_policy_rules_schema(db)
        try:
            rows = db.query(
                "SELECT capability, effect, note, priority, conditional"
                " FROM policy_rules ORDER BY priority DESC")
        except Exception as exc:  # noqa: BLE001 - unreadable table = no rules
            _log.warning("policy load_rules: policy_rules unreadable: %s", exc)
            rows = []
        skipped = self.rules_from_dict([dict(r) for r in (rows or [])],
                                       strict=strict)
        try:
            grant_rows = db.query(
                "SELECT capability FROM policy_grants")
        except Exception as exc:  # noqa: BLE001 - unreadable table = no grants
            _log.warning("policy load_rules: policy_grants unreadable: %s", exc)
            grant_rows = []
        with self._lock:
            # CapabilitySet expands legacy patterns on
            # construction (a stored memory.* grant grants
            # mem.read + mem.write).
            self.default_grant = CapabilitySet.of(
                *(str(r.get("capability", ""))
                  for r in (grant_rows or []) if r.get("capability")))
        return skipped

    def _add(self, rule: _Rule) -> Policy:
        # One rule per canonical capability: deny("memory.*")
        # denies mem.read and mem.write, at the same priority,
        # note and condition — deny semantics unchanged.
        expanded = [
            _Rule(capability, rule.effect, rule.note,
                  rule.priority, rule.when)
            for capability in canonical_capability_patterns(rule.capability)
        ]
        with self._lock:
            self._rules.extend(expanded)
            self._rules.sort(key=lambda r: -r.priority)
        return self

    def clear_rules(self) -> None:
        with self._lock:
            self._rules.clear()

    def describe(self) -> dict[str, Any]:
        """A human- and machine-readable summary of this policy.

        Rule counts by effect, the highest-priority rules, enforcement
        state, default-grant size, and lifetime decision counters —
        the "what does this policy actually do?" view for ``/policy``
        output and audits.
        """
        with self._lock:
            rules = list(self._rules)
            counts = dict(self._counts)
            audit_len = len(self._audit)
            enforce = self.enforce
            grant = self.default_grant
            grant_size = len(grant.patterns) if isinstance(
                grant, CapabilitySet) else 0
        by_effect: dict[str, int] = {}
        for r in rules:
            by_effect[r.effect] = by_effect.get(r.effect, 0) + 1
        top = [
            {"capability": r.capability, "effect": r.effect,
             "priority": r.priority, "note": r.note,
             "conditional": r.when is not None}
            for r in rules[:10]
        ]
        summary = (
            f"policy: {'ENFORCING' if enforce else 'DISABLED'}; "
            f"{len(rules)} rule(s) "
            f"({', '.join(f'{n} {e}' for e, n in sorted(by_effect.items()))}); "
            f"default grant covers {grant_size} capabilit(ies); "
            f"{counts.get('allow', 0)} allowed / {counts.get('deny', 0)} denied "
            f"lifetime; {audit_len} audit records"
        )
        return {
            "enforcing": enforce,
            "rules": len(rules),
            "by_effect": by_effect,
            "top_rules": top,
            "default_grant_size": grant_size,
            "counters": counts,
            "routine_confirm_mode": self.routine_confirm_mode,
            "routine_allowlist": list(self.routine_allowlist),
            "audit_records": audit_len,
            "summary": summary,
        }

    # -- confirmations -------------------------------------------------------
    def issue_confirmation(self, capability: str, *, ttl: float | None = None,
                           args_digest: str | None = None) -> str:
        """Mint a single-use token authorising exactly one confirmable action.

        The token is bound to the capability it was minted for, so a token issued
        for ``fs.delete`` cannot be replayed to authorise ``social.bulk``.
        With ``args_digest`` (see :mod:`nomorals.core.oversight`), the token is
        additionally bound to the exact arguments the owner approved: it
        authorises the same capability with the same arguments only, so an
        approval for one file cannot be redirected to another. Unbound
        tokens keep the legacy capability-only behavior for ordinary
        actions; oversight-targeting actions (``context={"oversight": True}``)
        require a bound token.
        """
        from .ids import new_short_id

        token = new_short_id("cfm_") + hashlib.sha256(
            f"{capability}:{args_digest or ''}:{self._clock.now()}".encode()
        ).hexdigest()[:16]
        with self._lock:
            self._confirmations[token] = (
                self._clock.now() + (ttl or self.confirmation_ttl),
                capability,
                args_digest,
            )
        return token

    def _consume_confirmation(self, token: str, capability: str,
                              args_digest: str | None = None,
                              *, require_bound: bool = False) -> bool:
        """Validate and consume a token. Single-use and capability-bound,
        and argument-bound when the token was minted with a digest.

        A token presented with a non-matching digest is NOT consumed:
        the mismatch means the token was not used for the action it
        was minted for, so the owner's original approval stays valid
        for the arguments they actually approved. Likewise a token
        presented where a bound token is required (oversight actions)
        but carrying no binding is left unconsumed for an ordinary
        action. Only a token that authorises *this* call is consumed.
        """
        with self._lock:
            entry = self._confirmations.get(token)
            if entry is None:
                return False
            expiry, bound_capability, bound_digest = entry
            if expiry < self._clock.now():
                del self._confirmations[token]
                return False
            if bound_capability != capability:
                return False
            if bound_digest is not None and bound_digest != args_digest:
                return False
            if require_bound and bound_digest is None:
                return False
            if require_bound and bound_digest != args_digest:
                return False
            del self._confirmations[token]
            return True

    def _peek_confirmation(self, token: str, capability: str,
                           args_digest: str | None = None,
                           *, require_bound: bool = False) -> bool:
        """Would ``_consume_confirmation`` accept this token? No consume
        (dry-run simulation must never burn the owner's approval)."""
        with self._lock:
            entry = self._confirmations.get(token)
            if entry is None:
                return False
            expiry, bound_capability, bound_digest = entry
            if expiry < self._clock.now() or bound_capability != capability:
                return False
            if bound_digest is not None and bound_digest != args_digest:
                return False
            if require_bound and bound_digest != args_digest:
                return False
            return True

    def mint_routine_grant(self, *, job: str = "", tool: str = "",
                           capability: str = "",
                           path_scope: Any = (),
                           ttl_s: float | None = None,
                           max_uses: int | None = None) -> RoutineGrant:
        """Mint a per-job scoped routine grant (see :class:`RoutineGrant`)."""
        grant = RoutineGrant(job=job, tool=tool, capability=capability,
                             path_scope=tuple(path_scope or ()),
                             ttl_s=ttl_s, max_uses=max_uses,
                             clock=self._clock)
        decision = PolicyDecision(
            allowed=True, reason=f"routine grant issued for job {job!r}",
            capability=capability, actor=f"scheduler:{job}" if job else "scheduler")
        self._record(AUDIT_GRANT, decision,
                     {"routine_grant_id": grant.grant_id, "tool": tool,
                      "job": job, "routine_mode": self.routine_confirm_mode})
        return grant

    def mint_job_token(self, capability: str, *,
                       args_digest: str | None = None,
                       ttl: float | None = None) -> str:
        """Policy-issued job token (``token`` routine mode): a single-use,
        capability+args-bound confirmation token minted for one routine
        firing, presented exactly like an operator token."""
        return self.issue_confirmation(capability, ttl=ttl,
                                       args_digest=args_digest)

    def _routine_exemption(self, capability: str, ctx: dict[str, Any],
                           routine_grant: Any, *,
                           dry_run: bool = False) -> tuple[bool, str, str]:
        """(exempt, mode, reason) for a routine/system-actor call.

        Mode resolution: per-call ``ctx["routine_mode"]`` (per-job
        payload override) wins over the policy's configured mode.
        Oversight is never exempt; deny rules and the capability grant
        are evaluated by the caller before/around this and still apply.
        """
        mode = str(ctx.get("routine_mode") or self.routine_confirm_mode
                   or "scoped").strip().lower()
        if mode not in ROUTINE_CONFIRM_MODES:
            mode = "scoped"
        if ctx.get("oversight"):
            return False, mode, "oversight actions are never routine-exempt"
        if mode == "confirm":
            return False, mode, ("routine_confirm_mode=confirm: no exemption "
                                 "(explicit opt-in to the old behaviour)")
        if mode == "token":
            return False, mode, ("routine_confirm_mode=token: a policy-issued "
                                 "job token must be presented")
        if not isinstance(routine_grant, RoutineGrant):
            return False, mode, "no routine grant presented"
        if routine_grant.revoked:
            return False, mode, "routine grant revoked"
        if routine_grant.expired:
            return False, mode, "routine grant expired"
        if routine_grant.exhausted:
            return False, mode, "routine grant uses exhausted"
        tool = str(ctx.get("tool") or "")
        if mode == "scoped":
            if routine_grant.tool and tool and routine_grant.tool != tool:
                return False, mode, (
                    f"routine grant is scoped to tool "
                    f"{routine_grant.tool!r}, not {tool!r}")
            if routine_grant.capability and routine_grant.capability != capability:
                return False, mode, (
                    f"routine grant is scoped to capability "
                    f"{routine_grant.capability!r}, not {capability!r}")
        if mode == "allowlist":
            allow = ctx.get("routine_allowlist")
            if allow is None:
                allow = self.routine_allowlist
            elif isinstance(allow, str):
                allow = tuple(x.strip() for x in allow.split(",") if x.strip())
            if not tool or not any(fnmatch.fnmatchcase(tool, pat)
                                   for pat in allow):
                return False, mode, (
                    f"tool {tool!r} is not on the routine allowlist "
                    f"{list(allow)}")
        # path scope binds path-like arguments in scoped/allowlist modes
        if mode in ("scoped", "allowlist") and routine_grant.path_scope:
            for raw in (ctx.get("paths") or []):
                path = str(raw)
                if not any(path == scope or path.startswith(
                        scope.rstrip("/") + "/")
                        for scope in routine_grant.path_scope):
                    return False, mode, (
                        f"path {path!r} is outside the routine grant's "
                        f"path scope {list(routine_grant.path_scope)}")
        if not dry_run and not routine_grant._consume_use():
            return False, mode, "routine grant no longer usable"
        return True, mode, (
            f"routine job {routine_grant.job!r} exempt under mode={mode} "
            f"(grant {routine_grant.grant_id})")

    def pending_confirmations(self) -> int:
        with self._lock:
            now = self._clock.now()
            self._confirmations = {
                t: e for t, e in self._confirmations.items() if e[0] >= now
            }
            return len(self._confirmations)

    def requires_biometric(self, capability: str) -> bool:
        """True when this capability needs fingerprint approval.

        Mirrors :meth:`check`'s rule evaluation without recording an audit
        entry: the first matching rule decides (``biometric`` → True,
        ``deny`` → False since the action is refused outright); otherwise
        the :attr:`Capability.BIOMETRIC` set applies. Conditional rules are
        invisible here (no context to evaluate them against) — the real
        :meth:`check` with context is authoritative. Never raises.
        """
        capability = canonical_capability(capability)
        try:
            with self._lock:
                for rule in self._rules:
                    if not _rule_matches(rule.capability, capability):
                        continue
                    if rule.effect == "deny":
                        return False
                    if rule.effect == "biometric":
                        return True
                    # confirm/allow: rule settled the level; the BIOMETRIC
                    # set still applies on top, same as in check().
                    break
            return capability in Capability.BIOMETRIC
        except Exception:  # noqa: BLE001 - fail closed on evaluation errors
            return True

    def _progression_grants(self, capability: str) -> bool:
        """True when the progression callable grants this capability.

        Additive-only grant source (game achievement unlocks). Never raises:
        a failing callable degrades to no extra grants.
        """
        prog = self.progression
        if prog is None:
            return False
        # Whitelist first (M-9): a progression unlock can never grant
        # fs.*, exec.*, db.admin or social.bulk — or anything outside
        # PROGRESSION_GRANTABLE — whatever the callable returns.
        capability = canonical_capability(capability)
        if capability not in PROGRESSION_GRANTABLE:
            _log.debug(
                "progression grant refused for %r: not in "
                "PROGRESSION_GRANTABLE", capability)
            return False
        try:
            granted = prog()
        except Exception:  # noqa: BLE001 - fail closed on callable errors
            _log.debug("progression callable failed", exc_info=True)
            return False
        try:
            return capability in {
                c for g in granted
                for c in canonical_capability_patterns(str(g))}
        except Exception:  # noqa: BLE001
            return False

    # -- explicit overrides (H-24 / M-9) -------------------------------------
    def mint_explicit_override(
        self,
        operator_message: str,
        *,
        capability: str = "",
        args_digest: str | None = None,
        source_turn_id: str = "",
    ) -> ExplicitOverride:
        """Mint a structured explicit override from a REAL operator turn.

        ``operator_message`` must be the exact operator message (not
        agent-classified text, not a paraphrase, not tool output): it
        must contain one of the explicit phrases
        (:func:`match_explicit_phrase`), and that phrase is logged.
        Raises :class:`ValueError` when the message carries no explicit
        phrase. The override is single-use, expires after
        ``confirmation_ttl``, and — for confirmable capabilities — must
        carry the ``args_digest`` of the exact arguments approved.
        """
        phrase = match_explicit_phrase(operator_message or "")
        if phrase is None:
            raise ValueError(
                "operator message carries no explicit instruction phrase; "
                "refusing to mint an explicit override")
        from .ids import new_short_id

        override = ExplicitOverride(
            override_id=new_short_id("ovr_"),
            operator_message=operator_message,
            matched_phrase=phrase,
            args_digest=args_digest,
            capability=capability,
            source_turn_id=source_turn_id,
            minted_at=self._clock.now(),
            ttl_s=self.confirmation_ttl,
        )
        _log.info("explicit override minted: phrase=%r capability=%r "
                  "args_digest=%s turn=%s",
                  phrase, capability or "*",
                  bool(args_digest), source_turn_id or "-")
        return override

    def _validate_explicit_override(
        self,
        override: Any,
        capability: str,
        ctx: dict[str, Any],
        *,
        confirmable: bool,
        oversight: bool,
        explicit_override_message: str | None = None,
        dry_run: bool = False,
    ) -> tuple[bool, str | None, str]:
        """Validate an explicit-override claim for this check.

        Returns ``(ok, matched_phrase, denial_reason)``. ``ok`` is False
        for a bare ``True`` with no message and no structured override,
        for an expired/reused override, for a capability/digest
        mismatch, and — for confirmable/oversight actions — for any
        override that is not args-digest-bound.
        """
        if override is None or override is False:
            return False, None, ""
        if isinstance(override, ExplicitOverride):
            with self._lock:
                if override.override_id in self._used_overrides:
                    return False, None, "explicit override already used (single-use)"
            if self._clock.now() > override.minted_at + override.ttl_s:
                return False, None, "explicit override expired"
            if override.capability and override.capability != capability:
                return False, None, (
                    f"explicit override was minted for "
                    f"{override.capability!r}, not {capability!r}")
            if (confirmable or oversight) and override.args_digest is None:
                return False, None, (
                    "confirmable/oversight action requires an explicit "
                    "override bound to the exact arguments (args_digest)")
            if (override.args_digest is not None
                    and ctx.get("args_digest") != override.args_digest):
                return False, None, (
                    "explicit override args_digest does not match the "
                    "arguments of this call")
            if not dry_run:
                with self._lock:
                    self._used_overrides.add(override.override_id)
            _log.info("explicit override accepted: phrase=%r capability=%r",
                      override.matched_phrase, capability)
            return True, override.matched_phrase, ""
        if override is True:
            if self.override_mode != "message":
                return False, None, (
                    "explicit_override=True is refused: override_mode="
                    f"{self.override_mode!r} requires a structured "
                    "ExplicitOverride minted from a real operator turn "
                    "(Policy.mint_explicit_override); bare True never "
                    "bypasses the confirmation gate")
            if not explicit_override_message:
                return False, None, (
                    "explicit_override=True without the exact operator "
                    "message is refused; pass explicit_override_message= "
                    "the operator's own words, or mint an ExplicitOverride")
            phrase = match_explicit_phrase(explicit_override_message)
            if phrase is None:
                return False, None, (
                    "explicit_override_message carries no explicit "
                    "instruction phrase; refusing the bypass")
            if confirmable or oversight:
                return False, None, (
                    "confirmable/oversight action requires a structured "
                    "ExplicitOverride bound to args_digest; an exact "
                    "operator message alone cannot bypass it")
            _log.info("explicit override accepted (message mode): "
                      "phrase=%r capability=%r", phrase, capability)
            return True, phrase, ""
        return False, None, (
            "explicit_override must be an ExplicitOverride or True; "
            f"got {type(override).__name__}")

    # -- evaluation ----------------------------------------------------------
    def check(
        self,
        capability: str,
        *,
        actor: str = "",
        grant: CapabilitySet | None = None,
        confirmation: str | None = None,
        context: dict[str, Any] | None = None,
        explicit_override: Any = False,
        explicit_override_message: str | None = None,
        audit_kind: str | None = None,
        routine_grant: Any = None,
        dry_run: bool = False,
    ) -> PolicyDecision:
        """Evaluate whether ``actor`` may exercise ``capability``.

        ``explicit_override`` (H-24): a structured confirmation, never
        a free-text inference. Two modes, configured by
        ``override_mode`` on the :class:`Policy` (default
        ``"structured"``, the safe one):

        * ``"structured"`` — pass an :class:`ExplicitOverride` minted
          by :meth:`mint_explicit_override` from a real operator turn
          (exact operator message, matched phrase logged, single-use,
          args-digest-bound for confirmable actions). Bare ``True`` is
          refused.
        * ``"message"`` — also accept ``explicit_override=True`` together
          with ``explicit_override_message=`` the exact operator message
          (not agent-classified text); the matched phrase is logged.
          This mode still cannot bypass confirmable/oversight/biometric
          actions — those need a structured, args-bound override.

        Deny rules and grants still apply in both modes, and biometric
        (fingerprint) approval remains mandatory. The bypass does NOT
        apply to oversight-targeting actions:
        ``context={"oversight": True}`` (see
        :mod:`nomorals.core.oversight`) forces the confirmation gate
        even under an explicit override, and the token must be bound
        to ``context["args_digest"]`` — the exact arguments approved.
        ``audit_kind``: optional audit-kind override for the allow record
        (used by the permission gradient's observe level).
        ``routine_grant``: a :class:`RoutineGrant` for a scheduler/system
        actor; under the routine-confirm modes (see
        :data:`ROUTINE_CONFIRM_MODES`) it satisfies the confirmation gate
        for its scoped job/tool/capability. Deny rules, the capability
        grant, and the oversight gate still apply in every mode.
        ``dry_run``: simulate — same verdict, but nothing is audit-
        recorded and no confirmation token / override / routine use is
        consumed (capability simulator / explain-why-denied).
        """
        capability = canonical_capability(capability)
        effective = grant if grant is not None else self.default_grant
        reason = ""
        needs_confirm = False
        needs_biometric = False
        ctx = dict(context or {})
        # Normalise the override claim to a bool for the decision
        # record; the validated phrase (if any) rides in ctx so the
        # audit record names it.
        override_claim = explicit_override
        explicit_override = bool(explicit_override)

        def _rec(kind: str, decision: PolicyDecision) -> None:
            decision.dry_run = dry_run
            if not dry_run:
                self._record(kind, decision, ctx)

        with self._lock:
            for rule in self._rules:
                if not _rule_matches(rule.capability, capability):
                    continue
                if rule.when is not None:
                    try:
                        holds = bool(rule.when(ctx))
                    except Exception:  # noqa: BLE001 - a broken condition fails CLOSED
                        _log.warning(
                            "policy rule condition raised for %s; denying",
                            rule.capability, exc_info=True)
                        holds = False
                        broken = True
                    else:
                        broken = False
                    if broken:
                        decision = PolicyDecision(
                            allowed=False,
                            reason=(f"policy rule condition failed for "
                                    f"{rule.capability!r}; failing closed"),
                            capability=capability,
                            actor=actor,
                            explicit_override=False,
                        )
                        _rec(AUDIT_DENY, decision)
                        return decision
                    if not holds:
                        continue  # condition false: rule does not apply
                if rule.effect == "deny":
                    decision = PolicyDecision(
                        allowed=False,
                        reason=rule.note or f"denied by policy rule: {rule.capability}",
                        capability=capability,
                        actor=actor,
                        explicit_override=False,
                    )
                    _rec(AUDIT_DENY, decision)
                    return decision
                if rule.effect == "biometric":
                    needs_confirm = True
                    needs_biometric = True
                    reason = rule.note or f"requires biometric approval: {rule.capability}"
                    break
                if rule.effect == "confirm":
                    needs_confirm = True
                    reason = rule.note or f"requires confirmation: {rule.capability}"
                    break
                if rule.effect == "allow":
                    break

        granted = effective.grants(capability)
        if not granted:
            # Step 4b: progression unlocks (achievement grants) — additive
            # only, consulted alongside the actor's CapabilitySet.
            granted = self._progression_grants(capability)
        # Oversight-targeting actions always go through the confirmation
        # gate, even for capabilities that are not normally confirmable
        # (e.g. fs.write): a write to the policy file itself is never a
        # routine action. The gate for oversight additionally requires
        # an argument-bound token (see _consume_confirmation).
        oversight = bool(ctx.get("oversight"))
        confirmable = needs_confirm or capability in Capability.CONFIRMABLE or oversight
        biometric_required = needs_biometric or capability in Capability.BIOMETRIC

        if not self.enforce:
            decision = PolicyDecision(
                allowed=True,
                reason="policy enforcement disabled",
                capability=capability,
                actor=actor,
                explicit_override=False,
            )
            _rec(AUDIT_ALLOW, decision)
            return decision

        if not granted:
            decision = PolicyDecision(
                allowed=False,
                reason=f"actor {actor or 'anonymous'!r} lacks capability {capability!r}",
                capability=capability,
                actor=actor,
                explicit_override=False,
            )
            _rec(AUDIT_DENY, decision)
            return decision

        # Validate the explicit-override claim (H-24) BEFORE it can skip
        # any gate. A claim that fails validation is a denial, not a
        # silent fall-through to the token gate.
        override_ok = False
        override_phrase: str | None = None
        if override_claim:
            override_ok, override_phrase, override_reason = (
                self._validate_explicit_override(
                    override_claim, capability, ctx,
                    confirmable=confirmable, oversight=oversight,
                    explicit_override_message=explicit_override_message,
                    dry_run=dry_run))
            if override_ok:
                ctx["explicit_override"] = True
                ctx["explicit_override_phrase"] = override_phrase
                if isinstance(override_claim, ExplicitOverride):
                    ctx["explicit_override_id"] = override_claim.override_id
            else:
                decision = PolicyDecision(
                    allowed=False,
                    reason=override_reason or "explicit override refused",
                    capability=capability,
                    actor=actor,
                    needs_confirmation=confirmable,
                    needs_biometric=biometric_required,
                    explicit_override=False,
                )
                _rec(
                    AUDIT_BIOMETRIC if biometric_required else AUDIT_CONFIRM,
                    decision)
                return decision

        # Explicit owner instructions bypass the confirmation-token gate
        # (execute without reconfirming), but biometric fingerprint approval
        # stays structural — and so does the oversight gate: an explicit
        # override never authorises tampering with the oversight machinery
        # itself, and an oversight action needs a token bound to the exact
        # arguments approved, not a generic capability token.
        skip_confirmation = (
            override_ok and not biometric_required and not oversight
        )
        routine_exempt = False
        routine_mode = str(ctx.get("routine_mode")
                           or self.routine_confirm_mode or "scoped")
        routine_reason = ""
        if (confirmable or ctx.get("spec_confirm")) and not skip_confirmation and routine_grant is not None:
            routine_exempt, routine_mode, routine_reason = \
                self._routine_exemption(capability, ctx, routine_grant,
                                        dry_run=dry_run)
            if routine_exempt:
                skip_confirmation = True
                ctx["routine_exempt"] = True
                ctx["routine_mode"] = routine_mode
                ctx["routine_grant_id"] = getattr(
                    routine_grant, "grant_id", "")
                ctx["routine_job"] = getattr(routine_grant, "job", "")
            elif routine_reason:
                ctx["routine_denied_reason"] = routine_reason
        _token_ok = False
        if confirmable and not skip_confirmation and confirmation:
            if dry_run:
                _token_ok = self._peek_confirmation(
                    confirmation, capability,
                    args_digest=ctx.get("args_digest"),
                    require_bound=oversight)
            else:
                _token_ok = self._consume_confirmation(
                    confirmation, capability,
                    args_digest=ctx.get("args_digest"),
                    require_bound=oversight)
        if confirmable and not skip_confirmation and not _token_ok:
            if oversight:
                reason = (
                    "oversight-targeting action requires an operator "
                    "confirmation token bound to the exact arguments "
                    "approved"
                )
            else:
                reason = reason or (
                    f"capability {capability!r} requires an operator confirmation token"
                )
            if routine_reason and not oversight:
                reason = f"{reason} ({routine_reason})"
            decision = PolicyDecision(
                allowed=False,
                reason=reason,
                capability=capability,
                actor=actor,
                needs_confirmation=True,
                needs_biometric=biometric_required,
                explicit_override=False,
                routine_mode=routine_mode if routine_grant is not None else "",
            )
            _rec(
                AUDIT_BIOMETRIC if biometric_required else AUDIT_CONFIRM,
                decision,
            )
            return decision

        decision = PolicyDecision(
            allowed=True,
            reason=("granted (explicit owner instruction)" if override_ok
                    else f"granted ({routine_reason})" if routine_exempt
                    else "granted"),
            capability=capability,
            actor=actor,
            explicit_override=override_ok,
            routine_mode=routine_mode if routine_grant is not None else "",
            routine_exempt=routine_exempt,
        )
        _rec(audit_kind or AUDIT_ALLOW, decision)
        return decision

    def require(
        self,
        capability: str,
        *,
        actor: str = "",
        grant: CapabilitySet | None = None,
        confirmation: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        """Like :meth:`check` but raises :class:`CapabilityDenied` on denial."""
        decision = self.check(
            capability, actor=actor, grant=grant, confirmation=confirmation, context=context
        )
        decision.raise_if_denied()
        return decision

    # -- durable audit sinks (H-20) ----------------------------------------
    def set_audit_db(self, db: Any) -> None:
        """Attach (or replace) the durable audit DB sink."""
        with self._lock:
            self._audit_db = db
            self._audit_sink_warned = False
            Policy._audit_sink_warned_global = False

    def set_audit_log_path(self, path: str | Path) -> None:
        """Attach (or replace) the hash-chained audit log-file sink."""
        with self._lock:
            self._audit_log = PolicyAuditLog(path)
            self._audit_sink_warned = False
            Policy._audit_sink_warned_global = False

    def _audit_prev_hash(self) -> str:
        if self._audit_db is None:
            return ""
        try:
            rows = self._audit_db.query(
                "SELECT hash FROM policy_audit ORDER BY id DESC LIMIT 1")
            return str(rows[0].get("hash", "")) if rows else ""
        except Exception:  # noqa: BLE001 - unreadable table = fresh chain
            return ""

    def _persist_audit(self, entry: dict[str, Any]) -> None:
        """Write ``entry`` to the configured durable sink(s) (H-20).

        The in-memory ring is only a cache; this is the durable record.
        ``audit_mode`` selects ``"db"`` (append-only table, default),
        ``"log"`` (hash-chained file), ``"both"``, or ``"memory"``
        (explicitly non-durable). A persistence failure is logged loudly
        and recorded via ``record_failure`` — it never breaks the call,
        but it is never silent either.
        """
        mode = self.audit_mode
        if mode == "memory":
            return
        redacted_ctx = {k: redact_text(v) if isinstance(v, str) else v
                        for k, v in (entry.get("context") or {}).items()}
        payload = {
            "audit_id": entry["audit_id"],
            "ts": entry["ts"],
            "kind": entry["kind"],
            "capability": entry["capability"],
            "actor": entry["actor"],
            "reason": redact_text(entry.get("reason", "")),
            "context": redacted_ctx,
        }
        wrote = False
        if mode in ("db", "both") and self._audit_db is not None:
            try:
                ensure_policy_audit_schema(self._audit_db)
                prev = self._audit_prev_hash()
                ctx_json = json.dumps(redacted_ctx, sort_keys=True, default=str)
                canonical = json.dumps({**payload, "context_json": ctx_json,
                                        "prev_hash": prev},
                                       sort_keys=True, separators=(",", ":"))
                digest = hashlib.sha256(
                    f"{prev}:{canonical}".encode()).hexdigest()
                self._audit_db.execute(
                    "INSERT INTO policy_audit"
                    " (audit_id, ts, kind, capability, actor, reason,"
                    " context_json, prev_hash, hash)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (payload["audit_id"], payload["ts"], payload["kind"],
                     payload["capability"], payload["actor"],
                     payload["reason"], ctx_json, prev, digest))
                wrote = True
            except Exception as exc:  # noqa: BLE001 - audit never breaks calls
                _log.warning("policy audit DB persist failed", exc_info=True)
                record_failure("policy.audit_db_persist", exc)
        if mode in ("log", "both") and self._audit_log is not None:
            try:
                self._audit_log.append(payload)
                wrote = True
            except Exception as exc:  # noqa: BLE001
                _log.warning("policy audit log persist failed", exc_info=True)
                record_failure("policy.audit_log_persist", exc)
        if mode in ("db", "log", "both") and not wrote and not self._audit_sink_warned:
            # Once per process, not per Policy instance: build_context
            # (and sub-contexts) each construct a Policy, and the
            # warning repeated on every one in the 2026-12-10 log.
            # The instance flag still gates re-warning after a sink is
            # attached and then replaced.
            if Policy._audit_sink_warned_global:
                return
            Policy._audit_sink_warned_global = True
            self._audit_sink_warned = True
            _log.warning(
                "policy audit_mode=%r but no %s sink is attached — "
                "audit records are in-memory only until a sink is attached "
                "(set_audit_db / set_audit_log_path)",
                mode, "db" if mode == "db" else "log" if mode == "log" else "db/log")

    def verify_audit_chain(self) -> list[str]:
        """Verify the durable audit chain(s). Returns problems (empty = ok).

        Checks the DB table's hash chain and, when attached, the log
        file's chain. An empty list means every durable record verified.
        """
        problems: list[str] = []
        if self._audit_db is not None:
            try:
                rows = self._audit_db.query(
                    "SELECT audit_id, ts, kind, capability, actor, reason,"
                    " context_json, prev_hash, hash FROM policy_audit"
                    " ORDER BY id ASC")
                prev = ""
                for row in rows or []:
                    row = dict(row)
                    if row.get("prev_hash") != prev:
                        problems.append(
                            f"db audit {row.get('audit_id')}: prev_hash mismatch")
                    payload = {
                        "audit_id": row.get("audit_id"), "ts": row.get("ts"),
                        "kind": row.get("kind"),
                        "capability": row.get("capability"),
                        "actor": row.get("actor"),
                        "reason": row.get("reason"),
                        "context": json.loads(row.get("context_json") or "{}"),
                    }
                    canonical = json.dumps(
                        {**payload, "context_json": row.get("context_json"),
                         "prev_hash": prev},
                        sort_keys=True, separators=(",", ":"))
                    digest = hashlib.sha256(
                        f"{prev}:{canonical}".encode()).hexdigest()
                    if digest != row.get("hash"):
                        problems.append(
                            f"db audit {row.get('audit_id')}: hash mismatch")
                    prev = str(row.get("hash", ""))
            except Exception as exc:  # noqa: BLE001
                problems.append(f"db audit unreadable: {exc}")
        if self._audit_log is not None:
            problems.extend(self._audit_log.verify_chain())
        return problems

    # -- audit ---------------------------------------------------------------
    def _record(self, kind: str, decision: PolicyDecision, context: dict[str, Any] | None) -> None:
        from .ids import new_short_id

        entry = {
            "audit_id": new_short_id("aud_"),
            "ts": self._clock.now(),
            "kind": kind,
            "capability": decision.capability,
            "actor": decision.actor,
            "reason": decision.reason,
            "context": dict(context or {}),
        }
        decision.audit_id = entry["audit_id"]
        with self._lock:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            self._audit.append(entry)
            trim_inplace(self._audit, self._audit_limit)
        # Durable write happens outside the ring lock: the ring is the
        # cache, the DB table / hash-chained log is the record (H-20).
        self._persist_audit(entry)

    @property
    def _audit_limit(self) -> int:
        if self._audit_limit_arg is not None:
            return self._audit_limit_arg
        return env_limit("NM_CORE_POLICY_AUDIT_LIMIT", 0)

    def audit_log(self, limit: int = 100, kind: str | None = None) -> list[dict[str, Any]]:
        """Newest ``limit`` audit entries. ``limit <= 0`` = all kept
        (explicitly — not the accidental ``items[-0:]`` slice)."""
        with self._lock:
            items = list(self._audit)
        if kind:
            items = [i for i in items if i["kind"] == kind]
        return tail(items, limit)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "rules": len(self._rules),
                "counts": dict(self._counts),
                "enforce": self.enforce,
                "audit_entries": len(self._audit),
            }

    def verify_decision(self, decision: PolicyDecision) -> bool:
        """Check a decision against the tamper-evident audit trail.

        Every :meth:`check` records its verdict *before* returning, so a
        decision whose ``allowed`` bit disagrees with its audit entry was
        tampered with after evaluation (a flipped grant).  Returns True
        when the decision is consistent with the audit record.
        """
        if not decision.audit_id:
            return False
        with self._lock:
            entry = next(
                (e for e in self._audit if e.get("audit_id") == decision.audit_id),
                None,
            )
        if entry is None and self._audit_db is not None:
            # The ring is only a cache (H-20): a decision older than the
            # 2000-entry ring may still be verifiable from the durable
            # append-only table.
            try:
                rows = self._audit_db.query(
                    "SELECT audit_id, kind FROM policy_audit WHERE audit_id = ?",
                    (decision.audit_id,))
                if rows:
                    entry = {"audit_id": rows[0].get("audit_id"),
                             "kind": rows[0].get("kind")}
            except Exception:  # noqa: BLE001 - unreadable table = unverifiable
                entry = None
        if entry is None:
            return False
        kind = entry.get("kind")
        if kind == AUDIT_ALLOW:
            return bool(decision.allowed)
        if kind == AUDIT_DENY:
            return not decision.allowed
        if kind == AUDIT_OBSERVE:
            return bool(decision.allowed)
        if kind == AUDIT_PROPOSE:
            # A proposal verdict: denied pending owner approval, carrying
            # the proposal id. A flipped bit would claim a grant that was
            # never approved.
            return (not decision.allowed) and bool(decision.proposal_id)
        # AUDIT_CONFIRM / AUDIT_BIOMETRIC: the verdict was "denied pending
        # confirmation"; a flipped bit would claim a grant that was never
        # confirmed.
        if kind in (AUDIT_CONFIRM, AUDIT_BIOMETRIC):
            return not decision.allowed or decision.needs_confirmation
        return False

    # -- helpers -------------------------------------------------------------
    def grant_for_role(self, role: str) -> CapabilitySet:
        """Grant capabilities for a role preset, honoring ``default_grant`` as a ceiling.

        Semantics:

        * Unknown roles raise :exc:`KeyError` via :meth:`CapabilitySet.role`,
          as before.
        * ``owner`` and ``orchestrator`` are enumerated explicitly in
          :data:`ROLE_PRESETS` (M-9) — no ``"*"`` wildcard, so a future
          extension capability is not granted until it is added to
          :attr:`Capability.ALL` and re-audited. With no ceiling
          configured (``default_grant`` empty/unset, the default), the
          preset passes through unchanged. With a non-empty ceiling
          configured, the result is ``preset ∩ default_grant``: the
          ceiling actually narrows the role grant, which is what the
          constructor parameter always promised. (The old ``"*"``
          special case that returned the owner preset unchanged is
          gone with the wildcard itself.)
        """
        preset = CapabilitySet.role(role)
        if not self.default_grant.patterns:
            return preset
        return preset.intersect(self.default_grant)

    # -- timed grants ----------------------------------------------------------
    def issue_grant(
        self,
        *patterns: str,
        ttl_s: float,
        actor: str = "",
        note: str = "",
        source: str = "",
        subject: str = "",
        registry: Any = None,
    ) -> TimedGrant:
        """Mint a time-bounded capability grant.

        The grant is usable as ``grant=`` in :meth:`check` anywhere a
        :class:`CapabilitySet` goes. It stops granting the moment it expires
        or is revoked — a stale capability can never be reused. Issuance is
        audit-recorded.

        Since doc 20 P7 the issuance ALSO lands in the grant
        registry (:mod:`nomorals.core.grant_registry`) — the durable
        record that makes the grant revocable BY ID later (see
        :meth:`revoke_issued_grant`). ``source`` names the issuing
        seam and ``subject`` who/what the grant is for; ``registry``
        injects the record (default: the shared registry).
        Registration is fail-open: a registry failure is logged and
        never breaks the issuance.
        """
        grant = TimedGrant(*patterns, ttl_s=ttl_s, actor=actor, note=note,
                           clock=self._clock)
        decision = PolicyDecision(
            allowed=True,
            reason=note or f"timed grant issued ({ttl_s:g}s)",
            capability=",".join(sorted(grant.patterns)),
            actor=actor,
        )
        self._record(AUDIT_GRANT, decision,
                     {"grant_id": grant.grant_id, "ttl_s": ttl_s})
        try:
            from .grant_registry import default_grant_registry

            target = registry if registry is not None \
                else default_grant_registry()
            target.record_issuance(
                grant, source=source or "policy.issue_grant",
                subject=subject)
        except Exception:  # noqa: BLE001 - the record never breaks
            _log.debug("grant registry issuance record failed",
                       exc_info=True)
        return grant

    def revoke_grant(self, grant: TimedGrant, *, actor: str = "",
                     note: str = "") -> None:
        """Revoke a timed grant immediately. Never raises."""
        try:
            grant.revoke()
            decision = PolicyDecision(
                allowed=True,
                reason=note or "grant revoked",
                capability=",".join(sorted(grant.patterns)),
                actor=actor,
            )
            self._record(AUDIT_REVOKE, decision, {"grant_id": grant.grant_id})
        except Exception:  # noqa: BLE001 - revocation never raises
            _log.debug("revoke_grant failed", exc_info=True)

    def revoke_issued_grant(self, grant_id: str, *, actor: str = "",
                            note: str = "",
                            registry: Any = None) -> dict[str, Any]:
        """Revoke an issued grant BY ID, through the grant registry.

        :meth:`revoke_grant` revokes the grant OBJECT a caller
        holds; this is its identity-based sibling (doc 20 P7): the
        registry resolves the id to its durable record, flips the
        record's state, flips the live object when this process
        holds it, and journals the event. This is the resolution of
        the old awkwardness — the immune police's disarm rung is
        handed an id, and until the registry existed there was no
        honest way to act on one.

        Returns the registry row. Raises
        :class:`~nomorals.core.grant_registry.GrantNotFound` for an
        unknown id — unlike :meth:`revoke_grant` this method does
        NOT swallow its failure, because a revocation that names
        nothing must never be recordable as performed (the police
        receipt machinery turns the raise into a failed effect, in
        words). The AUDIT_REVOKE record lands on this instance
        exactly as :meth:`revoke_grant` records it — in production
        mint/revoke callers build ephemeral Policy instances, so
        the durable journal of record is the registry row + event;
        the audit entry rides along for holders of a live instance.
        """
        from .grant_registry import default_grant_registry

        target = registry if registry is not None \
            else default_grant_registry()
        row = target.revoke(grant_id, actor=actor, note=note)
        decision = PolicyDecision(
            allowed=True,
            reason=note or "grant revoked",
            capability=",".join(row.get("patterns") or []),
            actor=actor,
        )
        self._record(AUDIT_REVOKE, decision,
                     {"grant_id": grant_id, "via": "grant_registry"})
        return row

    def child_grant(self, parent: CapabilitySet | TimedGrant,
                    role: str) -> CapabilitySet | TimedGrant:
        """Derive a sub-agent's grant: ``role preset ∩ parent grant``.

        Nobody grants what they do not hold — the child can never be wider
        than its parent, so privilege narrows down the agent tree by
        construction, never by call-site discipline.
        """
        return narrow_grant(parent, role)


class TimedGrant:
    """A time-bounded, revocable capability grant.

    Drop-in for :class:`CapabilitySet` as the ``grant=`` argument to
    :meth:`Policy.check`. ``grants()`` returns False once the TTL lapses or
    :meth:`revoke` is called. Thread-safe.
    """

    def __init__(self, *patterns: str, ttl_s: float, grant_id: str = "",
                 actor: str = "", note: str = "",
                 clock: Any = None) -> None:
        if ttl_s <= 0:
            raise ValueError("ttl_s must be > 0")
        from .ids import new_short_id

        self.patterns: frozenset[str] = frozenset(
            c for p in patterns
            for c in canonical_capability_patterns(p))
        self.ttl_s = float(ttl_s)
        self.grant_id = grant_id or new_short_id("grt_")
        self.actor = actor
        self.note = note
        self._clock = clock or _DefaultClock()
        self._issued_at = self._clock.now()
        self._revoked = False
        self._lock = threading.Lock()

    @property
    def expires_at(self) -> float:
        return self._issued_at + self.ttl_s

    @property
    def expired(self) -> bool:
        return self._clock.now() >= self.expires_at

    @property
    def revoked(self) -> bool:
        with self._lock:
            return self._revoked

    def remaining_s(self) -> float:
        return max(0.0, self.expires_at - self._clock.now())

    def revoke(self) -> None:
        with self._lock:
            self._revoked = True

    def grants(self, capability: str) -> bool:
        if self.expired or self.revoked:
            return False
        return CapabilitySet(self.patterns).grants(capability)

    def __contains__(self, capability: str) -> bool:
        return self.grants(capability)

    def __len__(self) -> int:
        return len(self.patterns)

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            revoked = self._revoked
        return {
            "grant_id": self.grant_id,
            "patterns": sorted(self.patterns),
            "actor": self.actor,
            "note": self.note,
            "ttl_s": self.ttl_s,
            "expires_at": self.expires_at,
            "remaining_s": round(self.remaining_s(), 3),
            "expired": self.expired,
            "revoked": revoked,
        }


def narrow_grant(parent: CapabilitySet | TimedGrant,
                 role: str) -> CapabilitySet | TimedGrant:
    """Derive a sub-agent's grant from its parent's grant and its role.

    ``role_preset ∩ parent`` — nobody grants what they do not hold. A timed
    parent yields a timed child carrying the parent's *remaining* TTL, so a
    child can never outlive the grant that created it. Unknown roles raise
    :exc:`KeyError` via :meth:`CapabilitySet.role`.
    """
    preset = CapabilitySet.role(role)
    if isinstance(parent, TimedGrant):
        narrowed = preset.intersect(CapabilitySet(parent.patterns))
        return TimedGrant(
            *narrowed.patterns,
            ttl_s=max(1.0, parent.remaining_s()),
            actor=parent.actor,
            note=f"narrowed from {parent.grant_id} for role {role!r}",
        )
    return preset.intersect(CapabilitySet(parent.patterns))


@runtime_checkable
class PolicyStore(Protocol):
    """Persistence for permission-gradient proposals.

    The in-memory default (:class:`MemoryPolicyStore`) keeps today's
    behavior; plug a DB-backed implementation and pending proposals survive
    a process restart instead of dying with it. All methods must be
    thread-safe and never raise into the caller — the gradient treats store
    failures as "proposal not found".
    """

    def save_proposal(self, proposal: Mapping[str, Any]) -> None: ...
    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None: ...
    def pending_proposals(self) -> list[dict[str, Any]]: ...
    def update_proposal(self, proposal_id: str,
                        updates: Mapping[str, Any]) -> bool: ...


class MemoryPolicyStore:
    """In-memory :class:`PolicyStore`. The default; proposals live as long as
    the process does."""

    def __init__(self) -> None:
        self._proposals: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def save_proposal(self, proposal: Mapping[str, Any]) -> None:
        with self._lock:
            self._proposals[str(proposal["proposal_id"])] = dict(proposal)

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            return dict(proposal) if proposal else None

    def pending_proposals(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(p) for p in self._proposals.values()
                    if p.get("status") == "pending"]

    def update_proposal(self, proposal_id: str,
                        updates: Mapping[str, Any]) -> bool:
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                return False
            proposal.update(dict(updates))
            return True


def approve_with_biometric(
    policy: Policy,
    capability: str,
    *,
    title: str = "",
    timeout_s: float = 60.0,
    biometric: tuple[Callable[[], Any], Callable[..., Any]] | None = None,
    args_digest: str | None = None,
) -> str | None:
    """Mint a confirmation token through the fingerprint prompt.

    ``biometric`` is the injected ``(biometric_available,
    request_biometric)`` pair from :mod:`nomorals.native.biometric` —
    the kernel may not import the native layer. None means no biometric
    functions were injected: return None and the caller falls back to
    the text-confirm flow (never raise, never prompt implicitly).

    ``args_digest`` binds the minted token to the exact arguments
    approved (see :meth:`Policy.issue_confirmation`); oversight
    actions require a bound token.

    Returns the capability-bound single-use token when the user
    authenticates, else None (biometric unavailable, prompt denied, or any
    failure — the caller falls back to the text-confirm flow). Never raises
    and never prompts implicitly: callers invoke this explicitly from an
    interactive context only.
    """
    if biometric is None:
        _log.debug("no biometric functions injected for %s", capability)
        return None
    biometric_available, request_biometric = biometric
    try:
        available, reason = biometric_available()
    except Exception:  # noqa: BLE001 - fail closed
        return None
    if not available:
        _log.debug("biometric unavailable (%s); caller keeps the text flow", reason)
        return None
    try:
        approved = request_biometric(title or f"approve {capability}", timeout_s=timeout_s)
    except Exception:  # noqa: BLE001 - any prompt failure is a denial
        return None
    if not approved:
        return None
    try:
        return policy.issue_confirmation(capability, args_digest=args_digest)
    except Exception:  # noqa: BLE001 - fail closed
        return None


# Backwards-compatible alias: the private clock policy.py used to define
# inline now lives in :mod:`nomorals.core.clock` as :class:`SystemClock`.
_DefaultClock = SystemClock


# -- permission gradient (Dots pattern) --------------------------------------


#: Capabilities the agent may exercise autonomously without any approval:
#: read data, gather context, prepare drafts. Everything else the gradient
#: classifies as propose / act_with_approval / act_silent.
_OBSERVE_CAPABILITIES: frozenset[str] = frozenset(
    {
        Capability.FS_READ,
        Capability.MEM_READ,
        Capability.DB_READ,
        Capability.SOCIAL_READ,
        Capability.MODEL_CALL,
        Capability.NET_OUT,
        Capability.NET_BROWSER,
        Capability.NET_DOWNLOAD,
        Capability.SCHED_READ,
    }
)

#: Phrases that mark an explicit owner instruction. Matched case-insensitively
#: on word boundaries; a negation ("don't", "do not", ...) just before the
#: phrase, or a trailing "?", disqualifies the match.
_EXPLICIT_PATTERNS: tuple[str, ...] = (
    "post it",
    "send it",
    "do it now",
    "just do it",
    "go ahead",
    "run it",
    "submit it",
    "apply now",
    "book it",
    "buy it",
    "ship it",
    "publish it",
    "delete it",
    "execute it",
    "yes do it",
    "do it",
    "confirm",
    "confirmed",
    "approved",
    "go for it",
    "proceed",
    "make it so",
)

_NEGATION_RE = re.compile(r"\b(don't|do not|never|stop|not)\b")


def match_explicit_phrase(text: str) -> str | None:
    """Return the explicit-instruction phrase matched in ``text``, or None.

    The phrase list is the same heuristic :func:`is_explicit_instruction`
    uses; the difference is that this function NAMES the phrase, so the
    mint/accept path can log it. A matched phrase is necessary but NOT
    sufficient for a bypass — the phrase must come from the exact
    operator message of a real operator turn (see
    :meth:`Policy.mint_explicit_override`), never from agent-classified
    text, tool output, or a quoted/pasted message. Never raises.
    """
    try:
        t = (text or "").strip().lower()
        if not t or t.endswith("?"):
            return None
        for pattern in _EXPLICIT_PATTERNS:
            match = re.search(r"\b" + re.escape(pattern) + r"\b", t)
            if not match:
                continue
            before = t[max(0, match.start() - 14) : match.start()]
            if _NEGATION_RE.search(before):
                continue
            return pattern
        return None
    except Exception:  # noqa: BLE001 - never raises
        return None


def is_explicit_instruction(text: str) -> bool:
    """True when ``text`` matches an explicit-instruction phrase.

    ("post it", "send it", "do it now", ...). A trailing "?" (asking)
    or a negation ("don't post it") disqualifies the match. Never raises.

    HEURISTIC ONLY (H-24): this function classifies text; it does NOT
    authorise anything. A ``True`` here must never, on its own, bypass
    a confirmation gate — the bypass requires a structured
    :class:`ExplicitOverride` minted from the exact operator message
    (:meth:`Policy.mint_explicit_override`), or, in ``override_mode=
    "message"``, that exact message passed to :meth:`Policy.check`.
    """
    return match_explicit_phrase(text) is not None


class PermissionGradient:
    """Dots-pattern permission gradient for autonomous action.

    Levels, from most to least restrained::

        observe → propose → act_with_approval → act_silent

    * **observe** — read data, gather context, prepare drafts. No approval.
    * **propose** — the agent prepares a draft and records a proposal; the
      action executes only after the owner approves the proposal (which
      mints a confirmation token through the existing flow).
    * **act_with_approval** — needs a confirmation/biometric token (existing
      :class:`Policy` flow).
    * **act_silent** — fully autonomous (explicit allow rules, owner role).

    The gradient governs *autonomous* action. A structured explicit
    owner instruction (see :class:`ExplicitOverride`) bypasses the
    gradient entirely: ``check(..., explicit_override=<override>)``
    executes per the underlying rules, skipping the confirmation-token
    gate. Deny rules and grants still apply, and biometric (fingerprint)
    approval remains mandatory. A bare ``explicit_override=True`` is
    refused by the underlying policy (H-24).
    """

    def __init__(self, policy: Policy | None = None,
                 store: PolicyStore | None = None) -> None:
        self.policy = policy if policy is not None else Policy()
        # Proposals persist through the store: the default keeps them
        # in-memory; a DB-backed store lets pending owner approvals survive
        # a process restart.
        self.store: PolicyStore = store if store is not None else MemoryPolicyStore()
        self._lock = threading.RLock()

    def level_for(self, capability: str) -> str | None:
        """Gradient level for ``capability``.

        Returns one of the ``GRADIENT_*`` constants, or None when a deny
        rule refuses the capability outright. Conditional rules are skipped
        (no context here); :meth:`check` with context is authoritative.
        Never raises (fail closed).
        """
        try:
            capability = canonical_capability(capability)
            with self.policy._lock:
                rules = list(self.policy._rules)
            for rule in rules:
                if not _rule_matches(rule.capability, capability):
                    continue
                if rule.effect == "deny":
                    return None
                if rule.effect in ("biometric", "confirm"):
                    return GRADIENT_ACT_WITH_APPROVAL
                if rule.effect == "allow":
                    return GRADIENT_ACT_SILENT
            if capability in Capability.CONFIRMABLE or capability in Capability.BIOMETRIC:
                return GRADIENT_ACT_WITH_APPROVAL
            if capability in _OBSERVE_CAPABILITIES:
                return GRADIENT_OBSERVE
            return GRADIENT_PROPOSE
        except Exception:  # noqa: BLE001 - fail closed on evaluation errors
            return None

    def check(
        self,
        capability: str,
        *,
        actor: str = "",
        grant: CapabilitySet | None = None,
        autonomous: bool = True,
        explicit_override: Any = False,
        explicit_override_message: str | None = None,
        draft: str = "",
        context: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        """Evaluate ``capability`` under the gradient. Never raises.

        * ``explicit_override=<ExplicitOverride>`` — bypass the gradient,
          execute per the underlying rules (confirmation-token gate
          skipped; deny rules, grants, and biometric approval still
          enforced). In ``override_mode="message"`` also accepts
          ``explicit_override=True`` with ``explicit_override_message=``
          the exact operator message. Bare ``True`` alone is refused,
          and a refused override is returned as the policy denied it
          (denied, with the policy's reason) at the honest gradient
          level — never stamped act_silent or explicit_override.
        * ``autonomous=True`` (default) — the propose level records a
          proposal and returns a denied-pending-approval decision carrying
          its id.
        * ``autonomous=False`` — fall back to a plain policy check (the
          caller is handling a user request, not acting on its own).
        """
        try:
            if explicit_override:
                decision = self.policy.check(
                    capability,
                    actor=actor,
                    grant=grant,
                    context=context,
                    explicit_override=explicit_override,
                    explicit_override_message=explicit_override_message,
                )
                if decision.explicit_override:
                    # The policy accepted the override and granted the
                    # action: it ran silently, bypassing the
                    # confirmation-token gate.
                    decision.gradient = GRADIENT_ACT_SILENT
                else:
                    # Slice 94: the override was refused (H-24 — a bare
                    # True never bypasses, a structured override still
                    # needs its args digest) or the action was stopped
                    # by another gate (biometric/deny). Do not stamp
                    # the decision as an executed silent override:
                    # leave decision.explicit_override exactly as
                    # Policy.check recorded it (False) and report the
                    # honest gradient level instead, so a refused
                    # override can never read as a bypass.
                    level = self.level_for(capability)
                    decision.gradient = level if level is not None else ""
                return decision

            level = self.level_for(capability)
            if level is None:
                decision = self.policy.check(
                    capability, actor=actor, grant=grant, context=context
                )
                decision.gradient = ""
                return decision

            if level == GRADIENT_PROPOSE and autonomous:
                proposal = self.propose(
                    capability,
                    actor=actor,
                    draft=draft or f"autonomous {capability}",
                    context=context,
                )
                decision = PolicyDecision(
                    allowed=False,
                    reason=(
                        "autonomous action requires owner approval "
                        f"(proposal {proposal['proposal_id']})"
                    ),
                    capability=capability,
                    actor=actor,
                    needs_proposal=True,
                    proposal_id=proposal["proposal_id"],
                    gradient=GRADIENT_PROPOSE,
                )
                self.policy._record(AUDIT_PROPOSE, decision, context)
                return decision

            decision = self.policy.check(
                capability,
                actor=actor,
                grant=grant,
                context=context,
                audit_kind=AUDIT_OBSERVE if level == GRADIENT_OBSERVE else None,
            )
            decision.gradient = level
            return decision
        except Exception as exc:  # noqa: BLE001 - never raises, fail closed
            return PolicyDecision(
                allowed=False,
                reason=f"gradient evaluation failed: {exc}",
                capability=str(capability),
                actor=actor,
            )

    # -- proposals -----------------------------------------------------------
    def propose(
        self,
        capability: str,
        *,
        actor: str = "",
        draft: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a proposal for an autonomous action. Returns the proposal."""
        from .ids import new_short_id

        proposal_id = new_short_id("prp_")
        proposal = {
            "proposal_id": proposal_id,
            "capability": capability,
            "actor": actor,
            "draft": draft,
            "status": "pending",
            "ts": self.policy._clock.now(),
            "context": dict(context or {}),
        }
        try:
            self.store.save_proposal(proposal)
        except Exception as exc:  # noqa: BLE001 - never raises
            record_failure("policy.propose_save", exc)
        return dict(proposal)

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        try:
            return self.store.get_proposal(proposal_id)
        except Exception:  # noqa: BLE001 - never raises
            return None

    def pending_proposals(self) -> list[dict[str, Any]]:
        try:
            return self.store.pending_proposals()
        except Exception:  # noqa: BLE001 - never raises
            return []

    def approve_proposal(self, proposal_id: str) -> str | None:
        """Owner approves a proposal → mint the confirmation token.

        The agent then passes the token to :meth:`Policy.check` and the
        action executes through the existing confirmation flow. Returns
        None for unknown/already-resolved proposals. Never raises.
        When the proposal's context carries the argument digest of the
        proposed call, the token is bound to those exact arguments, so
        the approval cannot be redirected to a different target.
        """
        try:
            proposal = self.store.get_proposal(proposal_id)
            if proposal is None or proposal.get("status") != "pending":
                return None
            capability = proposal.get("capability", "")
            if not capability:
                return None
            proposal_ctx = proposal.get("context") or {}
            bound = proposal_ctx.get("args_digest")
            token = self.policy.issue_confirmation(
                capability,
                args_digest=bound if isinstance(bound, str) else None,
            )
            self.store.update_proposal(proposal_id, {"status": "approved",
                                                     "token_issued": True})
            return token
        except Exception:  # noqa: BLE001 - never raises
            return None

    def reject_proposal(self, proposal_id: str, *, note: str = "") -> bool:
        """Owner rejects a proposal. Never raises."""
        try:
            proposal = self.store.get_proposal(proposal_id)
            if proposal is None or proposal.get("status") != "pending":
                return False
            updates: dict[str, Any] = {"status": "rejected"}
            if note:
                updates["reject_note"] = note
            return bool(self.store.update_proposal(proposal_id, updates))
        except Exception:  # noqa: BLE001 - never raises
            return False
