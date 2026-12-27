"""StickerDepartment facade: save/list/delete/react + command handling.

Wires store + sequence engine + payload builder + injected transport.
The tenant principal is derived from the surface: a user's own
collection in DM/business, the group's shared collection in a group,
the channel's collection in a channel -- public-first multi-tenant,
never owner-only.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .commands import Intent, parse_command
from .identity import IdentityMap, Target, parse_target, resolve_sender
from .models import (
    Actor,
    Principal,
    PrincipalKind,
    SourceAnnotation,
    Sticker,
    StickerConfig,
    StickerError,
    SurfaceKind,
)
from .payload import build_emoji_reaction_payload, build_sticker_reaction_payload
from .sequence import Clock, SequenceEngine, SequenceResult
from .store import StickerStore
from .transport import StickerTransport


class StickerDepartment:
    def __init__(self, home: Path | str | None = None,
                 config: StickerConfig | None = None,
                 transport: StickerTransport | None = None,
                 clock: Clock | None = None,
                 identity: IdentityMap | None = None,
                 channel_codes: Mapping[str, str] | None = None,
                 self_ids: Iterable[str] = ()) -> None:
        self.config = config or StickerConfig()
        self.store = StickerStore(home, self.config)
        self.engine = SequenceEngine(home, self.config, clock=clock,
                                     audit=self.store.audit)
        self.transport = transport
        self.identity = identity or IdentityMap()
        self.channel_codes = dict(channel_codes or {})
        self.self_ids = tuple(self_ids)

    # -- tenancy ------------------------------------------------------
    def principal_for(self, surface: SurfaceKind, remote_jid: str | None,
                      actor: Actor) -> Principal:
        if surface is SurfaceKind.GROUP and remote_jid:
            return Principal(PrincipalKind.GROUP, remote_jid)
        if surface is SurfaceKind.CHANNEL and remote_jid:
            return Principal(PrincipalKind.CHANNEL, remote_jid)
        return Principal(PrincipalKind.USER, actor.id)

    def _context_principal(self, actor: Actor,
                           key: Mapping[str, Any] | None,
                           context: Mapping[str, Any] | None
                           ) -> tuple[Principal, SourceAnnotation]:
        if not key:
            return (Principal(PrincipalKind.USER, actor.id),
                    SourceAnnotation())
        resolved = resolve_sender(key, self_ids=self.self_ids,
                                  identity=self.identity, context=context)
        principal = self.principal_for(resolved.surface,
                                       resolved.remote_jid, actor)
        return principal, resolved.annotation

    # -- CRUD -----------------------------------------------------------
    def save(self, actor: Actor, data: bytes, *, name: str = "",
             pack: str | None = None, tags: Iterable[str] | None = None,
             principal: Principal | None = None,
             key: Mapping[str, Any] | None = None,
             context: Mapping[str, Any] | None = None) -> Sticker:
        derived, annotation = self._context_principal(actor, key, context)
        return self.store.save(principal or derived, actor, data, name=name,
                               pack=pack, tags=tags, source=annotation)

    def list(self, actor: Actor, *, principal: Principal | None = None,
             key: Mapping[str, Any] | None = None,
             context: Mapping[str, Any] | None = None,
             pack: str | None = None, query: str | None = None,
             tag: str | None = None,
             animated: bool | None = None) -> list[Sticker]:
        derived, _ = self._context_principal(actor, key, context)
        return self.store.list(principal or derived, actor, pack=pack,
                               query=query, tag=tag, animated=animated)

    def delete(self, actor: Actor, ref: str, *,
               principal: Principal | None = None,
               key: Mapping[str, Any] | None = None,
               context: Mapping[str, Any] | None = None) -> Sticker:
        derived, _ = self._context_principal(actor, key, context)
        return self.store.delete(principal or derived, actor, ref)

    # -- react ------------------------------------------------------------
    def _require_transport(self) -> StickerTransport:
        if self.transport is None:
            raise StickerError(
                "no transport injected; department cannot send reactions")
        return self.transport

    def react(self, actor: Actor, target_value: Any, *,
              principal: Principal | None = None,
              pack: str | None = None, name: str | None = None,
              emojis: Sequence[str] | None = None, count: int = 1,
              idempotency_key: str | None = None,
              context: Mapping[str, Any] | None = None) -> SequenceResult:
        """React to a target (quoted key / channel URL / JID#msg) with a
        cycling sticker or emoji sequence.  Cap enforced by the engine
        on this direct path exactly as on the command path."""
        transport = self._require_transport()
        target = parse_target(target_value, identity=self.identity,
                              channel_codes=self.channel_codes,
                              context=context)
        if isinstance(count, bool) or not isinstance(count, int) \
                or count < 1:
            raise StickerError("sequence count must be >= 1")
        if emojis is not None and (isinstance(emojis, (str, bytes))
                or any(not isinstance(e, str) or not e.strip()
                       for e in emojis)):
            raise StickerError("emojis must be a list of non-empty strings")
        for label, value in (("pack", pack), ("name", name)):
            if value is not None and not isinstance(value, str):
                raise StickerError(f"{label} must be a string")
        if not target.resolved:
            raise StickerError(
                "channel code is not mapped to a newsletter JID; "
                "cannot react without guessing")
        tenant = principal or self.principal_for(
            target.surface, target.remote_jid, actor)
        if emojis:
            selection: list[Any] = [{"kind": "emoji", "emoji": e}
                                    for e in emojis]
        else:
            stickers = self.store.list(tenant, actor, pack=pack)
            if name:
                stickers = [self.store.find(tenant, name)]
            if not stickers:
                raise StickerError(
                    "no stickers in this collection; save one first "
                    "(setsticker)")
            selection = [{"kind": "sticker", "sticker_id": s.id}
                         for s in stickers]

        def sender(tgt: Target, item: Any, idem_key: str) -> dict[str, Any]:
            if item["kind"] == "emoji":
                payload = build_emoji_reaction_payload(tgt, item["emoji"])
                return transport.send_emoji_reaction(
                    tgt, payload, idempotency_key=idem_key)
            sticker = self.store.get(tenant, item["sticker_id"])
            data = self.store.read_blob(sticker.sha256)
            payload = build_sticker_reaction_payload(tgt, sticker, data)
            return transport.send_sticker_reaction(
                tgt, payload, data, idempotency_key=idem_key)

        created = self.engine.create(
            target, selection, count, actor=actor.id, scope=tenant.scope,
            idempotency_key=idempotency_key)
        if created.status == "completed":
            return created  # idempotent replay of a finished sequence
        result = self.engine.run(created.sequence_id, target, sender,
                                 actor=actor.id)
        result.capped = created.capped
        result.requested = count
        self.store.audit.record(
            "sticker_react", scope=tenant.scope, actor=actor.id,
            sequence_id=result.sequence_id, status=result.status,
            sent=result.sent, total=result.total,
            surface=target.surface.value,
            channel_jid=target.annotation.channel_jid)
        return result

    def cancel_sequence(self, sequence_id: str,
                        actor: Actor | None = None) -> SequenceResult:
        return self.engine.cancel(sequence_id,
                                  actor=actor.id if actor else None)

    # -- commands -----------------------------------------------------------
    def handle_command(self, text: str, actor: Actor, *,
                       quoted_key: Mapping[str, Any] | None = None,
                       quoted_media: bytes | None = None,
                       context: Mapping[str, Any] | None = None
                       ) -> dict[str, Any]:
        """Parse + execute one command.  Returns {ok, reply, ...};
        only declared actions can execute."""
        if quoted_media is not None and not isinstance(
                quoted_media, (bytes, bytearray)):
            return {"ok": False, "intent": None,
                    "reply": "⛔ quoted media must be bytes"}
        if quoted_key is not None and not isinstance(quoted_key, Mapping):
            return {"ok": False, "intent": None,
                    "reply": "⛔ quoted key must be an object"}
        parsed = parse_command(text, self.config)
        if not parsed.ok or parsed.intent is None:
            return {"ok": False, "reply": parsed.reply, "intent": None}
        intent: Intent = parsed.intent
        try:
            if intent.action == "save_sticker":
                if not quoted_media:
                    return {"ok": False, "intent": intent.action,
                            "reply": "quote a sticker to save it"
                            if intent.lang == "en" else
                            "responda a uma figurinha para salvá-la"}
                sticker = self.save(
                    actor, quoted_media, name=intent.params["name"],
                    pack=intent.params["pack"], tags=intent.params["tags"],
                    key=quoted_key, context=context)
                verb = "already saved" if sticker.deduped else "saved"
                return {"ok": True, "intent": intent.action,
                        "sticker": sticker.to_dict(),
                        "reply": f"✅ {verb}: {sticker.name} "
                                 f"({sticker.pack}, {sticker.meta.format}"
                                 f"{', animated' if sticker.meta.animated else ''})"}
            if intent.action == "list_stickers":
                stickers = self.list(
                    actor, key=quoted_key, context=context,
                    pack=intent.params["pack"], query=intent.params["query"])
                if not stickers:
                    return {"ok": True, "intent": intent.action,
                            "stickers": [], "reply": "no stickers saved yet"}
                lines = [f"• {s.name} [{s.pack}] {s.meta.format}"
                         f"{' 🎞' if s.meta.animated else ''}"
                         + (f" #{' #'.join(s.tags)}" if s.tags else "")
                         for s in stickers]
                return {"ok": True, "intent": intent.action,
                        "stickers": [s.to_dict() for s in stickers],
                        "reply": "\n".join(lines)}
            if intent.action == "delete_sticker":
                sticker = self.delete(actor, intent.params["ref"],
                                      key=quoted_key, context=context)
                return {"ok": True, "intent": intent.action,
                        "sticker": sticker.to_dict(),
                        "reply": f"🗑 deleted {sticker.name}"}
            if intent.action in ("sticker_react_sequence",
                                 "emoji_react_sequence"):
                if not quoted_key:
                    return {"ok": False, "intent": intent.action,
                            "reply": "quote the message to react to"}
                result = self.react(
                    actor, quoted_key,
                    pack=intent.params.get("pack"),
                    name=intent.params.get("name"),
                    emojis=intent.params.get("emojis"),
                    count=intent.params["count"], context=context)
                return {"ok": result.status == "completed",
                        "intent": intent.action,
                        "sequence_id": result.sequence_id,
                        "sent": result.sent, "total": result.total,
                        "capped": result.capped,
                        "reply": f"✅ reacted {result.sent}/{result.total}"
                        if result.status == "completed" else
                        f"⚠ sequence {result.status}: "
                        f"{result.sent}/{result.total} sent"}
        except StickerError as exc:
            return {"ok": False, "intent": intent.action,
                    "reply": f"⛔ {exc}"}
        return {"ok": False, "intent": intent.action,
                "reply": "unhandled declared action"}  # unreachable guard

    def close(self) -> None:
        self.engine.close()
        self.store.close()
