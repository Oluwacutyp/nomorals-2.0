"""Devon as a discoverable A2A peer + authority attenuation (Workshop 4).

Workshop 2 ranked these #3 and #4 after the agent directory (#516) and
the contract-net market (#517): Devon can *call* A2A peers
(``tools/a2a_client.py``) but no peer can discover or call her, and a
sub-delegate's scope/budget is not mechanically a subset of its
parent's.  This slice is the pure substrate both need, stacked on
#517:

* :func:`build_self_card` -- the A2A 1.0 Agent Card Devon would serve
  at ``/.well-known/agent-card.json``, built from her own directory
  descriptor.  Skills are exactly her declared capabilities (requires
  are never advertised as skills), and the peer-facing authority
  ceiling is clamped: ``owner`` is never offered to a peer, whatever
  the descriptor says.
* :func:`parse_peer_card` -- the inverse: a foreign card becomes a
  directory descriptor (kind ``a2a_peer``) so peers join the same
  directory/market as internal agents.  A card is a *claim*, not a
  grant: advertised authority is ignored and the descriptor starts
  ``read_only`` until an operator grants more.  Dropped/duplicate
  skills and legacy card shapes are named in notes, never silent.
* :class:`Grant` + :func:`attenuate` + :func:`verify_chain` --
  authority attenuation chains.  Every delegation hop mints a grant
  that is mechanically narrower-or-equal in *every* dimension
  (authority rank, capabilities, scope, budget, expiry); widening any
  one dimension is refused by name, never silently narrowed.
  Verification is subset-checking over the whole chain, not trust in
  the last hop.
* :func:`inbound_task_gate` -- the decision a peer-facing endpoint
  will make per task: accepted only inside a verified chain whose
  final holder is Devon herself, for a capability she declares and
  the grant carries, at/under the granted authority, scope and
  budget.  Every refusal reason is named.

Pure stdlib, deterministic, caller-clock (``now_s``), no I/O, no
server, no wiring, no census move.  Signing stays with
``identity_trust.sign_card`` -- a caller may pass its identity block
through verbatim; this module never claims a card is verified.

House rules honoured: garbage is a typed refusal (:class:`PeerError`,
code ``bad_input``), semantic refusals are verdicts with named
reasons, never bare ``False``/``[]``/empty success.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from .agent_directory import AgentDescriptor, AgentKind, Authority, Presence

__all__ = [
    "ChainVerdict",
    "GateVerdict",
    "Grant",
    "PeerCardResult",
    "PeerError",
    "attenuate",
    "build_self_card",
    "inbound_task_gate",
    "parse_peer_card",
    "verify_chain",
]

#: Authority a peer may ever be offered.  ``owner`` is the operator's
#: own seat; it is not delegable across the peer boundary.
PEER_AUTHORITY_MAX = Authority.OPERATE


class PeerError(ValueError):
    """Typed refusal.  ``code`` is stable for callers/tests to match on."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _bad(message: str) -> PeerError:
    return PeerError("bad_input", message)


def _clean_name(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise _bad(f"{what} must be a string, got {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        raise _bad(f"{what} must not be empty")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise _bad(f"{what} must not contain whitespace/control chars: {value!r}")
    return cleaned


def _clean_text(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise _bad(f"{what} must be a string, got {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        raise _bad(f"{what} must not be empty")
    if any(ord(ch) < 32 for ch in cleaned):
        raise _bad(f"{what} must not contain control chars")
    return cleaned


def _clean_name_set(value: object, what: str) -> frozenset:
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise _bad(f"{what} must be an iterable of names, not {type(value).__name__}")
    return frozenset(_clean_name(item, f"{what} entry") for item in value)


def _clean_number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{what} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise _bad(f"{what} must be finite and >= 0, got {value!r}")
    return number


def _clean_authority(value: object, what: str) -> Authority:
    if isinstance(value, Authority):
        return value
    if isinstance(value, str):
        try:
            return Authority(value.strip())
        except ValueError:
            pass
    raise _bad(f"{what} must be a known authority, got {value!r}")


def _clean_bool(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise _bad(f"{what} must be a bool, got {type(value).__name__}")
    return value


def _clean_endpoint(value: object, what: str = "endpoint_url") -> str:
    url = _clean_text(value, what)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise _bad(f"{what} must be an http(s) URL with a host, got {value!r}")
    if parts.username or parts.password:
        raise _bad(f"{what} must not embed credentials")
    if parts.fragment:
        raise _bad(f"{what} must not carry a fragment")
    return url


# --------------------------------------------------------------------------
# Authority attenuation grants
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Grant:
    """One hop of delegated authority.

    ``issuer`` minted this grant for ``holder``.  A root grant has
    ``parent_id=None`` and ``depth=0``; every later hop names its
    parent and is narrower-or-equal in authority, capabilities,
    scope, budget and expiry (enforced by :func:`attenuate` at mint
    time and re-checked by :func:`verify_chain` over the whole chain,
    so a hand-assembled chain cannot skip the check).
    """

    grant_id: str
    issuer: str
    holder: str
    authority: Authority
    capabilities: frozenset = frozenset()
    scope: frozenset = frozenset()
    budget: float = 0.0
    expires_s: float = 0.0
    parent_id: Optional[str] = None
    depth: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "grant_id", _clean_name(self.grant_id, "grant_id"))
        object.__setattr__(self, "issuer", _clean_name(self.issuer, "issuer"))
        object.__setattr__(self, "holder", _clean_name(self.holder, "holder"))
        if self.issuer == self.holder:
            raise _bad("issuer and holder must differ (no self-grant hop)")
        object.__setattr__(
            self, "authority", _clean_authority(self.authority, "authority"))
        object.__setattr__(
            self, "capabilities",
            _clean_name_set(self.capabilities, "capabilities"))
        object.__setattr__(self, "scope", _clean_name_set(self.scope, "scope"))
        object.__setattr__(self, "budget", _clean_number(self.budget, "budget"))
        object.__setattr__(
            self, "expires_s", _clean_number(self.expires_s, "expires_s"))
        if self.parent_id is not None:
            object.__setattr__(
                self, "parent_id", _clean_name(self.parent_id, "parent_id"))
        if isinstance(self.depth, bool) or not isinstance(self.depth, int) \
                or self.depth < 0:
            raise _bad(f"depth must be an int >= 0, got {self.depth!r}")
        if (self.parent_id is None) != (self.depth == 0):
            raise _bad("root grant is exactly depth 0 with parent_id None")

    def to_dict(self) -> dict:
        return {
            "grant_id": self.grant_id,
            "issuer": self.issuer,
            "holder": self.holder,
            "authority": self.authority.value,
            "capabilities": sorted(self.capabilities),
            "scope": sorted(self.scope),
            "budget": self.budget,
            "expires_s": self.expires_s,
            "parent_id": self.parent_id,
            "depth": self.depth,
        }


def _widening_reasons(parent: Grant, child: Grant) -> tuple:
    """Every dimension in which ``child`` exceeds ``parent``, named."""
    reasons = []
    if child.authority.rank > parent.authority.rank:
        reasons.append(
            f"authority_widened:{parent.authority.value}->{child.authority.value}")
    extra_caps = sorted(child.capabilities - parent.capabilities)
    if extra_caps:
        reasons.append(f"capabilities_widened:{','.join(extra_caps)}")
    extra_scope = sorted(child.scope - parent.scope)
    if extra_scope:
        reasons.append(f"scope_widened:{','.join(extra_scope)}")
    if child.budget > parent.budget:
        reasons.append(f"budget_widened:{parent.budget}->{child.budget}")
    if child.expires_s > parent.expires_s:
        reasons.append(f"expiry_widened:{parent.expires_s}->{child.expires_s}")
    return tuple(reasons)


def attenuate(parent: Grant, *, grant_id, holder, now_s,
              authority=None, capabilities=None, scope=None,
              budget=None, expires_s=None) -> Grant:
    """Mint the next hop under ``parent``; omitted dimensions inherit.

    Widening any dimension raises :class:`PeerError` naming every
    widened dimension -- it is never silently narrowed to fit, so a
    caller who asked for more than they hold finds out.  An expired
    parent mints nothing.
    """
    if not isinstance(parent, Grant):
        raise _bad(f"parent must be a Grant, got {type(parent).__name__}")
    now = _clean_number(now_s, "now_s")
    if now >= parent.expires_s:
        raise PeerError(
            "grant_expired",
            f"parent grant {parent.grant_id} expired at {parent.expires_s} "
            f"(now {now}); it mints nothing")
    child = Grant(
        grant_id=grant_id,
        issuer=parent.holder,
        holder=holder,
        authority=parent.authority if authority is None else authority,
        capabilities=parent.capabilities if capabilities is None else capabilities,
        scope=parent.scope if scope is None else scope,
        budget=parent.budget if budget is None else budget,
        expires_s=parent.expires_s if expires_s is None else expires_s,
        parent_id=parent.grant_id,
        depth=parent.depth + 1,
    )
    widening = _widening_reasons(parent, child)
    if widening:
        raise PeerError(
            "authority_widening",
            f"hop {parent.grant_id}->{child.grant_id} widens: "
            + "; ".join(widening))
    if now >= child.expires_s:
        raise PeerError(
            "grant_expired",
            f"child grant {child.grant_id} would already be expired at "
            f"{child.expires_s} (now {now})")
    return child


@dataclass(frozen=True)
class ChainVerdict:
    ok: bool
    reasons: tuple = ()
    effective: Optional[Grant] = None  # final grant, only when ok

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "reasons": list(self.reasons),
            "effective": self.effective.to_dict() if self.effective else None,
        }


def verify_chain(grants, *, now_s) -> ChainVerdict:
    """Subset-check a whole delegation chain, root first.

    Semantic failures (broken linkage, issuer mismatch, a holder
    reappearing -- a cycle back to an earlier seat, any widening hop,
    expiry) return ``ok=False`` with every reason named; only garbage
    types raise.  An empty chain is a named refusal, never ok.
    """
    now = _clean_number(now_s, "now_s")
    if isinstance(grants, (str, bytes)) or not isinstance(grants, Sequence):
        raise _bad("grants must be a sequence of Grant, root first")
    chain = list(grants)
    for grant in chain:
        if not isinstance(grant, Grant):
            raise _bad(f"chain entry must be a Grant, got {type(grant).__name__}")
    if not chain:
        return ChainVerdict(ok=False, reasons=("empty_chain",))
    reasons = []
    root = chain[0]
    if root.parent_id is not None or root.depth != 0:
        reasons.append(f"root_not_root:{root.grant_id}")
    seen_holders = {root.issuer}
    seen_ids = set()
    for index, grant in enumerate(chain):
        if grant.grant_id in seen_ids:
            reasons.append(f"duplicate_grant_id:{grant.grant_id}")
        seen_ids.add(grant.grant_id)
        if grant.holder in seen_holders:
            reasons.append(f"holder_cycle:{grant.holder}")
        seen_holders.add(grant.holder)
        if now >= grant.expires_s:
            reasons.append(f"grant_expired:{grant.grant_id}")
        if index == 0:
            continue
        parent = chain[index - 1]
        if grant.parent_id != parent.grant_id:
            reasons.append(
                f"broken_linkage:{grant.grant_id} parent "
                f"{grant.parent_id!r} != {parent.grant_id!r}")
        if grant.issuer != parent.holder:
            reasons.append(
                f"issuer_mismatch:{grant.grant_id} issuer {grant.issuer!r} "
                f"!= parent holder {parent.holder!r}")
        if grant.depth != parent.depth + 1:
            reasons.append(
                f"depth_mismatch:{grant.grant_id} depth {grant.depth} "
                f"!= parent depth + 1 ({parent.depth + 1})")
        reasons.extend(
            f"{grant.grant_id}:{reason}"
            for reason in _widening_reasons(parent, grant))
    if reasons:
        return ChainVerdict(ok=False, reasons=tuple(reasons))
    return ChainVerdict(ok=True, reasons=(), effective=chain[-1])


# --------------------------------------------------------------------------
# Self-card (Devon discoverable) and peer-card parsing
# --------------------------------------------------------------------------

def build_self_card(descriptor: AgentDescriptor, *, name, description,
                    version, endpoint_url, streaming=False,
                    push_notifications=False, peer_authority_ceiling=None,
                    identity=None) -> dict:
    """The A2A 1.0 Agent Card for ``descriptor``, ready to serve.

    Skills are exactly the declared capabilities; ``requires`` travel
    in the ``x-nomorals`` extension, never as skills.  The advertised
    authority ceiling is clamped to :data:`PEER_AUTHORITY_MAX` --
    ``owner`` is never offered across the peer boundary -- and an
    explicit ceiling above the descriptor's own authority, or of
    ``owner``, is refused rather than clamped silently.  ``identity``
    is an ``identity_trust.sign_card`` block passed through verbatim;
    its presence is reported, its validity is not claimed here.
    """
    if not isinstance(descriptor, AgentDescriptor):
        raise _bad(
            f"descriptor must be an AgentDescriptor, "
            f"got {type(descriptor).__name__}")
    endpoint = _clean_endpoint(endpoint_url)
    ceiling = descriptor.authority
    clamped_from = None
    if peer_authority_ceiling is not None:
        ceiling = _clean_authority(
            peer_authority_ceiling, "peer_authority_ceiling")
        if ceiling.rank > descriptor.authority.rank:
            raise PeerError(
                "authority_widening",
                f"peer ceiling {ceiling.value} exceeds descriptor "
                f"authority {descriptor.authority.value}")
        if ceiling is Authority.OWNER:
            raise PeerError(
                "authority_widening",
                "owner authority is never offered to a peer")
    elif ceiling.rank > PEER_AUTHORITY_MAX.rank:
        clamped_from = ceiling.value
        ceiling = PEER_AUTHORITY_MAX
    if identity is not None and not isinstance(identity, Mapping):
        raise _bad(f"identity must be a mapping or None, "
                   f"got {type(identity).__name__}")
    card = {
        "name": _clean_text(name, "name"),
        "description": _clean_text(description, "description"),
        "version": _clean_text(version, "version"),
        "supportedInterfaces": [{
            "url": endpoint,
            "protocolBinding": "JSONRPC",
            "protocolVersion": "1.0",
        }],
        "capabilities": {
            "streaming": _clean_bool(streaming, "streaming"),
            "pushNotifications": _clean_bool(
                push_notifications, "push_notifications"),
        },
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "skills": [{
            "id": capability,
            "name": capability,
            "description": f"Declared capability {capability}",
            "tags": [capability],
        } for capability in sorted(descriptor.capabilities)],
        "x-nomorals": {
            "agent_id": descriptor.agent_id,
            "kind": descriptor.kind.value,
            "authority_ceiling": ceiling.value,
            "authority_clamped_from": clamped_from,
            "requires": sorted(descriptor.requires),
            "transports": sorted(descriptor.transports),
            "identity_block_present": identity is not None,
        },
    }
    if identity is not None:
        card["identity"] = dict(identity)
    return card


@dataclass(frozen=True)
class PeerCardResult:
    descriptor: AgentDescriptor
    endpoint_url: str
    protocol_version: str
    streaming: bool
    push_notifications: bool
    notes: tuple = ()

    def to_dict(self) -> dict:
        return {
            "descriptor": self.descriptor.to_dict(),
            "endpoint_url": self.endpoint_url,
            "protocol_version": self.protocol_version,
            "streaming": self.streaming,
            "push_notifications": self.push_notifications,
            "notes": list(self.notes),
        }


def parse_peer_card(card, *, agent_id, source, last_seen_s=None) -> PeerCardResult:
    """A foreign Agent Card -> directory descriptor (kind ``a2a_peer``).

    The card is a claim, not a grant: any advertised authority is
    ignored (named in notes) and the descriptor starts ``read_only``.
    Skills without an id are dropped and counted; duplicates are
    deduped and named; a card listing interfaces with no JSONRPC
    binding is refused naming the bindings (this system speaks
    JSON-RPC only, matching ``a2a_client``).  Legacy top-level
    ``url``/``protocolVersion`` cards parse with a note.
    """
    if not isinstance(card, Mapping):
        raise _bad(f"card must be a mapping, got {type(card).__name__}")
    name = card.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _bad("card has no name")
    notes = []
    interfaces = card.get("supportedInterfaces") or []
    if not isinstance(interfaces, list):
        raise _bad("supportedInterfaces must be a list")
    interfaces = [i for i in interfaces if isinstance(i, Mapping)]
    endpoint = ""
    protocol_version = ""
    bindings = []
    for iface in interfaces:
        binding = str(iface.get("protocolBinding") or "").upper()
        if binding:
            bindings.append(binding)
        url = iface.get("url")
        if binding == "JSONRPC" and isinstance(url, str) and url.strip() \
                and not endpoint:
            endpoint = url.strip()
            protocol_version = str(iface.get("protocolVersion") or "")
    if interfaces and not endpoint:
        raise PeerError(
            "no_jsonrpc_interface",
            f"card lists no JSONRPC interface (bindings: {bindings})")
    if not endpoint:
        legacy_url = card.get("url")
        if not isinstance(legacy_url, str) or not legacy_url.strip():
            raise _bad("card has no endpoint (no JSONRPC interface, no url)")
        endpoint = legacy_url.strip()
        protocol_version = str(card.get("protocolVersion") or "0.3")
        notes.append("legacy_card_shape:top_level_url")
    endpoint = _clean_endpoint(endpoint)
    if not protocol_version:
        protocol_version = "1.0"
    raw_skills = card.get("skills") or []
    if not isinstance(raw_skills, list):
        raise _bad("skills must be a list")
    capabilities = []
    dropped = 0
    duplicates = []
    for skill in raw_skills:
        skill_id = skill.get("id") if isinstance(skill, Mapping) else None
        if not isinstance(skill_id, str) or not skill_id.strip() \
                or any(ch.isspace() for ch in skill_id.strip()):
            dropped += 1
            continue
        skill_id = skill_id.strip()
        if skill_id in capabilities:
            duplicates.append(skill_id)
            continue
        capabilities.append(skill_id)
    if dropped:
        notes.append(f"skills_dropped_no_id:{dropped}")
    if duplicates:
        notes.append(f"skills_deduped:{','.join(sorted(set(duplicates)))}")
    if not capabilities:
        notes.append("no_skills_declared")
    extension = card.get("x-nomorals")
    if isinstance(extension, Mapping) and extension.get("authority_ceiling"):
        notes.append(
            f"advertised_authority_ignored:"
            f"{extension.get('authority_ceiling')}")
    caps = card.get("capabilities")
    caps = caps if isinstance(caps, Mapping) else {}
    descriptor = AgentDescriptor(
        agent_id=agent_id,
        kind=AgentKind.A2A_PEER,
        capabilities=frozenset(capabilities),
        transports=frozenset({"a2a_jsonrpc"}),
        authority=Authority.READ_ONLY,
        presence=Presence.UNKNOWN,
        last_seen_s=last_seen_s,
        identity_verified=False,
        source=source,
    )
    return PeerCardResult(
        descriptor=descriptor,
        endpoint_url=endpoint,
        protocol_version=protocol_version,
        streaming=caps.get("streaming") is True,
        push_notifications=caps.get("pushNotifications") is True,
        notes=tuple(notes),
    )


# --------------------------------------------------------------------------
# Inbound task gate
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class GateVerdict:
    accepted: bool
    reasons: tuple = ()

    def to_dict(self) -> dict:
        return {"accepted": self.accepted, "reasons": list(self.reasons)}


def inbound_task_gate(descriptor: AgentDescriptor, grants, *,
                      capability, authority, scope=(), cost=0.0,
                      now_s) -> GateVerdict:
    """May a peer task run on Devon, under this delegation chain?

    Accepted only when the chain verifies, its final holder is
    ``descriptor.agent_id`` (the grant was minted *to Devon*, not
    merely shown to her), the capability is both declared by Devon
    and carried by the grant, and authority/scope/cost fit inside
    the grant.  Every failed condition is named; acceptance has no
    reasons.
    """
    if not isinstance(descriptor, AgentDescriptor):
        raise _bad(
            f"descriptor must be an AgentDescriptor, "
            f"got {type(descriptor).__name__}")
    wanted_capability = _clean_name(capability, "capability")
    wanted_authority = _clean_authority(authority, "authority")
    wanted_scope = _clean_name_set(scope, "scope")
    wanted_cost = _clean_number(cost, "cost")
    verdict = verify_chain(grants, now_s=now_s)
    if not verdict.ok:
        return GateVerdict(
            accepted=False,
            reasons=tuple(f"chain_invalid:{r}" for r in verdict.reasons))
    grant = verdict.effective
    reasons = []
    if grant.holder != descriptor.agent_id:
        reasons.append(
            f"grant_holder_mismatch:{grant.holder}!={descriptor.agent_id}")
    if wanted_capability not in descriptor.capabilities:
        reasons.append(f"capability_not_declared:{wanted_capability}")
    if wanted_capability not in grant.capabilities:
        reasons.append(f"capability_not_granted:{wanted_capability}")
    if wanted_authority.rank > grant.authority.rank:
        reasons.append(
            f"authority_exceeds_grant:"
            f"{wanted_authority.value}>{grant.authority.value}")
    extra_scope = sorted(wanted_scope - grant.scope)
    if extra_scope:
        reasons.append(f"scope_exceeds_grant:{','.join(extra_scope)}")
    if wanted_cost > grant.budget:
        reasons.append(f"cost_exceeds_budget:{wanted_cost}>{grant.budget}")
    return GateVerdict(accepted=not reasons, reasons=tuple(reasons))
