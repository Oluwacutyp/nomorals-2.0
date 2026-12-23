"""Context scope isolation: whose room may this prompt read?

The rule (owner's model, enforced in the brain/group runtime and
now owned here as the context department's canonical gate):

* **Own-room only** for every group, channel, gated surface, and
  stranger DM — a restricted scope sees only records tagged with
  its own ``chat_key`` and never ``owner_private`` records.
* **Owner-private + cross-chat** context enters ONLY an owner DM
  on an ungated surface.
* The owner's explicit per-turn override wins — sovereignty, not
  a leak — and is always labelled ``owner_override`` so audits
  can tell it apart from an accidental widening.

Records are dicts tagged ``chat_key`` (their room) and optionally
``owner_private``.  Untagged records are *not* assumed safe: a
restricted scope drops them (the brain's ``scoped_lines``
semantics).  Sections are different: untagged sections are shared
infrastructure (system, tools) and stay; a section whose ``meta``
carries ``chat_key`` / ``owner_private`` / ``scope`` tags is gated
by exactly the record rule.

This module is pure and dependency-free so every assembly path —
engine, department snapshot builder, snapshot store — applies the
one gate instead of re-deriving it (one system, no parallel
truth).  Callers in agents/partner still compute scope from live
chat objects; they can delegate the filtering here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Sequence

__all__ = [
    "ContextScope",
    "context_scope",
    "filter_sections",
    "leakage_audit",
    "record_visible",
    "scoped_lines",
    "scoped_records",
    "section_visible",
    "tag_record",
]

#: Surfaces gated for everyone on them, owner included (the public
#: bot).  Callers may pass their own set; the default mirrors the
#: partner gating taxonomy names.
DEFAULT_GATED_SURFACES = frozenset({"gated", "public", "public_bot"})


@dataclass(frozen=True)
class ContextScope:
    """What context one turn may read.  Immutable: widening a scope
    is a new scope (owner override), never a mutation other turns
    could observe mid-build."""

    chat_key: str = ""
    platform: str = ""
    kind: str = ""
    sender_id: str = ""
    restricted: bool = True
    allow_owner_private: bool = False
    allow_cross_chat: bool = False
    owner_override: bool = False

    @classmethod
    def owner_room(cls, chat_key: str = "", *, platform: str = "",
                   sender_id: str = "") -> "ContextScope":
        """The one unrestricted room: owner DM, ungated surface."""
        return cls(chat_key=chat_key, platform=platform, kind="dm",
                   sender_id=sender_id, restricted=False,
                   allow_owner_private=True, allow_cross_chat=True)

    @classmethod
    def restricted_room(cls, chat_key: str, *, platform: str = "",
                        kind: str = "group",
                        sender_id: str = "") -> "ContextScope":
        """Own-room-only scope for a group/channel/gated/stranger."""
        return cls(chat_key=chat_key, platform=platform, kind=kind,
                   sender_id=sender_id, restricted=True,
                   allow_owner_private=False, allow_cross_chat=False)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> "ContextScope":
        """Rebuild from a brain/group-runtime scope dict (or meta).

        Unknown/missing fields fail *closed*: a scope dict that
        does not explicitly allow owner-private/cross-chat is
        restricted.  ``restricted`` is derived from the allow
        flags when absent so a hand-built dict cannot claim
        unrestricted while denying both allowances inconsistently
        in the unsafe direction.
        """
        data = dict(raw or {})
        allow_private = bool(data.get("allow_owner_private"))
        allow_cross = bool(data.get("allow_cross_chat"))
        restricted = data.get("restricted")
        if restricted is None:
            restricted = not (allow_private and allow_cross)
        return cls(
            chat_key=str(data.get("chat_key", "") or ""),
            platform=str(data.get("platform", "") or ""),
            kind=str(data.get("kind", "") or ""),
            sender_id=str(data.get("sender_id", "") or ""),
            restricted=bool(restricted),
            allow_owner_private=allow_private,
            allow_cross_chat=allow_cross,
            owner_override=bool(data.get("owner_override")),
        )

    def with_owner_override(self) -> "ContextScope":
        """The owner's explicit widening, labelled as such."""
        return ContextScope(
            chat_key=self.chat_key, platform=self.platform,
            kind=self.kind, sender_id=self.sender_id,
            restricted=False, allow_owner_private=True,
            allow_cross_chat=True, owner_override=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chat_key": self.chat_key, "platform": self.platform,
            "kind": self.kind, "sender_id": self.sender_id,
            "restricted": self.restricted,
            "allow_owner_private": self.allow_owner_private,
            "allow_cross_chat": self.allow_cross_chat,
            "owner_override": self.owner_override,
        }


def _coerce(scope: ContextScope | Mapping[str, Any] | None
            ) -> ContextScope:
    if isinstance(scope, ContextScope):
        return scope
    return ContextScope.from_dict(scope)


def context_scope(*, chat_key: str = "", platform: str = "",
                  kind: str = "", sender_id: str = "",
                  is_owner_chat: bool = False,
                  gated_surfaces: Iterable[str] | None = None,
                  owner_override: bool = False) -> ContextScope:
    """Compute a turn's scope from chat facts.

    Owner-private/cross-chat only for an owner DM on an ungated
    surface.  An owner speaking in a group keeps owner treatment
    elsewhere, but the group's prompt still holds only the
    group's context.  ``owner_override`` is honoured only when
    ``is_owner_chat`` — a stranger cannot widen their own scope
    by asking.
    """
    gated = (DEFAULT_GATED_SURFACES if gated_surfaces is None
             else frozenset(str(g).strip().lower()
                            for g in gated_surfaces))
    owner_room = bool(is_owner_chat and kind == "dm"
                      and platform.strip().lower() not in gated)
    scope = ContextScope(
        chat_key=str(chat_key or ""), platform=str(platform or ""),
        kind=str(kind or ""), sender_id=str(sender_id or ""),
        restricted=not owner_room,
        allow_owner_private=owner_room,
        allow_cross_chat=owner_room)
    if owner_override and is_owner_chat and not owner_room:
        scope = scope.with_owner_override()
    return scope


def tag_record(text: str, chat_key: str, *,
               owner_private: bool = False) -> dict[str, Any]:
    """Tag one context line with its room (the record shape)."""
    return {"text": str(text), "chat_key": str(chat_key or ""),
            "owner_private": bool(owner_private)}


def record_visible(record: Mapping[str, Any],
                   scope: ContextScope | Mapping[str, Any] | None
                   ) -> bool:
    """True when ``scope`` may see this tagged record.

    Fail-closed: owner-private needs ``allow_owner_private``;
    cross-room (including untagged) needs ``allow_cross_chat``.
    """
    sc = _coerce(scope)
    if record.get("owner_private") and not sc.allow_owner_private:
        return False
    if sc.allow_cross_chat:
        return True
    return str(record.get("chat_key", "") or "") == sc.chat_key \
        and bool(sc.chat_key)


def scoped_records(records: Iterable[Mapping[str, Any]],
                   scope: ContextScope | Mapping[str, Any] | None
                   ) -> list[dict[str, Any]]:
    """The records ``scope`` may see, order preserved."""
    sc = _coerce(scope)
    return [dict(r) for r in records if record_visible(r, sc)]


def scoped_lines(records: Iterable[Mapping[str, Any]],
                 scope: ContextScope | Mapping[str, Any] | None
                 ) -> list[str]:
    """Visible record texts (the prompt-assembly gate)."""
    return [str(r.get("text", "")) for r in scoped_records(records, scope)
            if str(r.get("text", ""))]


def section_visible(section: Any,
                    scope: ContextScope | Mapping[str, Any] | None
                    ) -> bool:
    """True when ``scope`` may see this section.

    Untagged sections are shared infrastructure and stay.  A
    section tagged via ``meta`` (``chat_key`` / ``owner_private``
    / ``scope``) is gated by the record rule — a memory section
    built for room A cannot ride into room B's prompt.
    """
    meta = getattr(section, "meta", None) or {}
    if not isinstance(meta, Mapping):
        return True
    tagged = ("chat_key" in meta or "owner_private" in meta
              or "scope" in meta)
    if not tagged:
        return True
    record: dict[str, Any] = {
        "chat_key": meta.get("chat_key", ""),
        "owner_private": bool(meta.get("owner_private")),
    }
    inner = meta.get("scope")
    if isinstance(inner, Mapping):
        record.setdefault("chat_key", inner.get("chat_key", ""))
        if not record["chat_key"]:
            record["chat_key"] = inner.get("chat_key", "")
        record["owner_private"] = record["owner_private"] or bool(
            inner.get("owner_private"))
    elif isinstance(inner, ContextScope):
        record["chat_key"] = record["chat_key"] or inner.chat_key
    return record_visible(record, scope)


def filter_sections(sections: Sequence[Any],
                    scope: ContextScope | Mapping[str, Any] | None
                    ) -> tuple[list[Any], list[str]]:
    """Split sections into (visible, dropped_names) for ``scope``."""
    sc = _coerce(scope)
    visible: list[Any] = []
    dropped: list[str] = []
    for section in sections:
        if section_visible(section, sc):
            visible.append(section)
        else:
            dropped.append(str(getattr(section, "name", "?")))
    return visible, dropped


def leakage_audit(text: str,
                  records: Iterable[Mapping[str, Any]],
                  scope: ContextScope | Mapping[str, Any] | None
                  ) -> dict[str, Any]:
    """Prove no out-of-scope record text reached ``text``.

    Every record the scope may not see is checked verbatim
    against the assembled prompt.  Returns ``ok`` plus the
    offending records' rooms (never their full text in reports
    destined for logs — a short prefix only).
    """
    sc = _coerce(scope)
    leaks: list[dict[str, Any]] = []
    checked = 0
    for record in records:
        if record_visible(record, sc):
            continue
        body = str(record.get("text", "") or "")
        if not body:
            continue
        checked += 1
        if body in text:
            leaks.append({
                "chat_key": str(record.get("chat_key", "") or ""),
                "owner_private": bool(record.get("owner_private")),
                "prefix": body[:40],
            })
    return {"ok": not leaks, "leaks": leaks,
            "checked_out_of_scope": checked,
            "scope": sc.to_dict()}
