"""ThemeDepartment facade: authority -> preflight -> wire -> state.

Order matters: authorize the command actor, run the sender-rights
preflight (preflight.py -- WhatsApp silently discards a group theme
whose sender cannot edit group info), encode, send through the
injected transport, and only then record state/history.  A refused
or failed send changes no theme state (no phantom theme in
.themecheck); every attempt is recorded separately with its outcome.

Receipts are transport acceptance, not proof WhatsApp applied the
theme: the honest post-send state is ``sent-unverified``, or
``sent-unverified/discarded-risk`` when preflight could not confirm
the sender's rights (or a discard-predicted send was forced).
Replies never claim success in either risk case.

Fake transport only in this wave: no sockets, no credentials, no
real traffic.  The integrator wires a real route per routes.py.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .commands import Intent, parse_command
from .media import FakeUploadTransport, UploadTransport, prepare_custom_image
from .models import (Actor, Argb, ChatRef, CustomImage, NotFoundError,
                     PermissionDeniedError, ThemeError, ThemeSetting,
                     TransportError, UnsupportedRouteError,
                     WallpaperKind, authorize, find_preset,
                     preset_names, validate_dim)
from .preflight import (SENT_UNVERIFIED, DiscardPredictedError,
                        PreflightReport, SenderContext, preflight)
from .routes import route_capability
from .store import ThemeStore
from .wire import FIELD_PROVENANCE, encode_message, setting_to_spec


class ThemeTransport(Protocol):
    """Injected send seam: returns a receipt id."""

    def send_theme(self, chat_id: str, wire_bytes: bytes,
                   spec: dict[str, Any]) -> str:
        ...


class FakeThemeTransport:
    """Records sends in memory.  No network, ever."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[dict[str, Any]] = []

    def send_theme(self, chat_id: str, wire_bytes: bytes,
                   spec: dict[str, Any]) -> str:
        from .models import TransportError
        if self.fail:
            raise TransportError("fake transport failed", retryable=True)
        receipt = f"fake-{len(self.sent) + 1}"
        self.sent.append({"chat_id": chat_id, "wire": wire_bytes,
                          "spec": spec, "receipt": receipt})
        return receipt


@dataclass
class ApplyResult:
    setting: ThemeSetting
    receipt: str
    reply: str
    action: str
    # sent-unverified | sent-unverified/discarded-risk -- never a
    # bare "applied": WhatsApp gives no applied-confirmation.
    verification_state: str = SENT_UNVERIFIED
    preflight: PreflightReport | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)


class ThemeDepartment:
    def __init__(self, home: str | Path | None = None, *,
                 transport: ThemeTransport | None = None,
                 upload_transport: UploadTransport | None = None,
                 route: str = "baileys_vendored_fork",
                 sender: SenderContext | None = None) -> None:
        if not isinstance(route, str) or not route.strip():
            raise ThemeError("route must be a non-empty string")
        self.store = ThemeStore(home)
        self.transport = transport or FakeThemeTransport()
        self.upload_transport = upload_transport or FakeUploadTransport()
        self.route = route.strip()
        # Default sender rights; per-call sender= overrides (rights
        # are per-chat, so the integrator should pass them per call
        # from the live roster / group metadata).
        self.sender = sender

    def close(self) -> None:
        self.store.close()

    # -- core apply ---------------------------------------------------
    def preflight(self, chat: ChatRef, actor: Actor | None = None, *,
                  sender: SenderContext | None = None) -> PreflightReport:
        """The permission checklist for a would-be send, no sending."""
        return preflight(chat, self.route,
                         sender=sender or self.sender, actor=actor)

    def apply(self, chat: ChatRef, actor: Actor, setting: ThemeSetting,
              *, action: str = "set",
              sender: SenderContext | None = None,
              allow_discard_risk: bool = False) -> ApplyResult:
        """Authorize, preflight, send, record -- in that order.

        A discard-predicted group send (sender cannot edit group
        info) is refused *before* sending with the exact remedy,
        unless ``allow_discard_risk`` forces a diagnostic send; a
        forced send is labelled discarded-risk and is NOT recorded
        as the current theme.  Unknown sender rights send with a
        warning and the discarded-risk verification state."""
        if not isinstance(allow_discard_risk, bool):
            raise ThemeError("allow_discard_risk must be a boolean")
        sender = sender or self.sender
        report = self.preflight(chat, actor, sender=sender)

        def attempt(outcome: str, detail: str,
                    verification_state: str | None = None) -> None:
            self.store.record_attempt(
                chat, action=action, outcome=outcome,
                verification_state=verification_state, route=self.route,
                actor_id=actor.id,
                sender_id=sender.sender_id if sender else None,
                detail=detail, checklist=report.to_dict())

        try:
            authorize(chat, actor)
        except PermissionDeniedError as exc:
            attempt("refused-actor", str(exc))
            raise
        cap = route_capability(self.route)
        if cap is not None and cap.support == "unsupported":
            attempt("refused-route",
                    f"route {self.route} cannot carry chat themes")
            raise UnsupportedRouteError(
                f"route {self.route} cannot carry chat themes: "
                f"{cap.evidence}")
        if report.blocked:
            attempt("refused-route", report.render())
            raise UnsupportedRouteError(
                "theme send blocked by preflight:\n" + report.render())
        if report.discard_predicted and not allow_discard_risk:
            attempt("refused-discard-predicted",
                    "sender cannot edit group info; WhatsApp would "
                    "silently discard this group theme")
            raise DiscardPredictedError(report)
        wire = encode_message(setting)
        try:
            receipt = self.transport.send_theme(
                chat.chat_id, wire, setting_to_spec(setting))
        except TransportError as exc:
            attempt("transport-failed", str(exc))
            raise
        state = report.verification_state()
        warnings = tuple(
            f"{i.label}: {i.detail}" + (f" Remedy: {i.remedy}"
                                         if i.remedy else "")
            for i in report.items
            if i.status.value in ("fail", "unknown")
            and i.key != "route")
        if report.discard_predicted:
            # Forced diagnostic send: predicted discarded, so it must
            # not become the recorded current theme.
            attempt("sent", "forced send despite predicted discard; "
                    "not recorded as current theme", state)
            reply = (f"⚠️ sent, but WhatsApp is predicted to discard "
                     f"it ({state}): the sender cannot edit group "
                     f"info. {setting.describe()} was NOT recorded "
                     "as the current theme. Remedy: "
                     + " ".join(report.remedies))
            return ApplyResult(setting, receipt, reply, action, state,
                               report, warnings)
        self.store.record(chat, setting, action=action,
                          actor_id=actor.id, receipt=receipt)
        attempt("sent", f"receipt {receipt}", state)
        if report.discard_risk:
            reply = (f"⚠️ {setting.describe()} sent via {self.route} "
                     f"({state}): sender rights could not be "
                     "confirmed, so WhatsApp may silently discard "
                     "it -- not confirmed applied. "
                     + " ".join(report.remedies))
        else:
            reply = (f"🎨 {setting.describe()} (sent via {self.route}, "
                     f"{state}: WhatsApp gives no applied-"
                     "confirmation; check .themecheck)")
        return ApplyResult(setting, receipt, reply, action, state,
                           report, warnings)

    def set_preset(self, chat: ChatRef, actor: Actor, name_or_id: str,
                   *, doodle: bool | None = None, **kw: Any) -> ApplyResult:
        setting = ThemeSetting.preset(name_or_id)
        if doodle is not None:
            setting = ThemeSetting.preset(
                name_or_id, wallpaper_kind=WallpaperKind.DEFAULT,
                doodle_enabled=doodle)
        return self.apply(chat, actor, setting, **kw)

    def set_solid(self, chat: ChatRef, actor: Actor, light: Any,
                  dark: Any = None, *, doodle: bool | None = None,
                  color_scheme_id: str | None = None,
                  **kw: Any) -> ApplyResult:
        return self.apply(chat, actor, ThemeSetting.solid(
            light, dark, doodle=doodle, color_scheme_id=color_scheme_id),
            **kw)

    def set_bubble_color(self, chat: ChatRef, actor: Actor, *,
                         color_scheme_id: str | None = None,
                         argb: Any = None, **kw: Any) -> ApplyResult:
        """Bubble colour = the colour scheme.  A raw ARGB has no
        bubble-only wire field, so it is applied as a solid
        background in that colour with the scheme left untouched --
        and the reply says exactly that instead of pretending."""
        if color_scheme_id:
            return self.set_preset(chat, actor, color_scheme_id, **kw)
        if argb is None:
            raise ThemeError("bubblecolor needs a preset or a colour")
        colour = Argb.parse(argb)
        result = self.set_solid(chat, actor, colour, **kw)
        result.reply = (f"🎨 bubble colour {colour.rgb_hex} sent as "
                        "the solid chat background (WhatsApp has no "
                        "bubble-only colour field; use a preset like "
                        ".bubblecolor emerald for scheme bubbles) "
                        f"[{result.verification_state}]"
                        + (" " + " ".join(result.warnings)
                           if result.warnings else ""))
        return result

    def set_wallpaper_image(self, chat: ChatRef, actor: Actor,
                            image_bytes: bytes, *,
                            dim: float | None = None,
                            media_key: bytes | None = None,
                            **kw: Any) -> ApplyResult:
        authorize(chat, actor)  # before spending an upload
        # Preflight before the upload too: a discard-predicted send
        # must not spend an upload on a theme WhatsApp will drop.
        report = self.preflight(chat, actor, sender=kw.get("sender"))
        if report.discard_predicted and not kw.get("allow_discard_risk"):
            self.store.record_attempt(
                chat, action="set",
                outcome="refused-discard-predicted",
                route=self.route, actor_id=actor.id,
                sender_id=(kw.get("sender") or self.sender).sender_id
                if (kw.get("sender") or self.sender) else None,
                detail="refused before wallpaper upload",
                checklist=report.to_dict())
            raise DiscardPredictedError(report)
        descriptor = prepare_custom_image(
            image_bytes, self.upload_transport,
            media_key=media_key, dim=dim)
        return self.apply(chat, actor, ThemeSetting.custom(descriptor),
                          **kw)

    def set_wallpaper_descriptor(self, chat: ChatRef, actor: Actor,
                                 descriptor: CustomImage,
                                 **kw: Any) -> ApplyResult:
        return self.apply(chat, actor, ThemeSetting.custom(descriptor),
                          **kw)

    def set_stock(self, chat: ChatRef, actor: Actor, stock_id: str,
                  *, dim: float | None = None, **kw: Any) -> ApplyResult:
        return self.apply(chat, actor,
                          ThemeSetting.stock(stock_id, dim=dim), **kw)

    def set_animated(self, chat: ChatRef, actor: Actor, animated_id: str,
                     *, dim: float | None = None, **kw: Any) -> ApplyResult:
        return self.apply(chat, actor,
                          ThemeSetting.animated(animated_id, dim=dim), **kw)

    def set_dim(self, chat: ChatRef, actor: Actor, dim: float,
                **kw: Any) -> ApplyResult:
        """Re-send the current wallpaper with a new dim level."""
        dim = validate_dim(dim)
        current = self.store.current(chat)
        if current is None or current.wallpaper_kind not in (
                WallpaperKind.CUSTOM, WallpaperKind.STOCK,
                WallpaperKind.ANIMATED):
            raise ThemeError(
                "no dimmable wallpaper is set in this chat; set a "
                "wallpaper first (.wallpaper with an image)")
        import copy
        setting = copy.deepcopy(current)
        setting.setting_timestamp_ms = int(time.time() * 1000)
        if setting.wallpaper_kind is WallpaperKind.CUSTOM:
            ci = setting.custom_image
            assert ci is not None
            setting.custom_image = CustomImage(
                ci.direct_path, ci.media_key, ci.file_enc_sha256,
                ci.file_sha256, dim)
        else:
            setting.dim_level = dim
        setting.validate()
        return self.apply(chat, actor, setting, **kw)

    def clear(self, chat: ChatRef, actor: Actor,
              **kw: Any) -> ApplyResult:
        return self.apply(chat, actor, ThemeSetting.clear(),
                          action="clear", **kw)

    def undo(self, chat: ChatRef, actor: Actor,
             **kw: Any) -> ApplyResult:
        authorize(chat, actor)
        previous = self.store.previous(chat)
        # Fresh timestamp: WhatsApp orders settings by it; re-sending
        # the old timestamp could lose to the change being undone.
        import copy
        setting = copy.deepcopy(previous)
        setting.setting_timestamp_ms = int(time.time() * 1000)
        setting.validate()
        result = self.apply(chat, actor, setting, action="undo", **kw)
        if result.verification_state.endswith("discarded-risk"):
            result.reply = (f"⚠️ undo sent [{result.verification_state}]"
                            f" -- may be discarded, not confirmed "
                            f"undone. Target: {setting.describe()}. "
                            + " ".join(result.warnings))
        else:
            result.reply = (f"↩️ undone — back to: "
                            f"{setting.describe()} "
                            f"[{result.verification_state}]")
        return result

    # -- check / diagnostics ------------------------------------------
    def diagnostics(self, chat: ChatRef, actor: Actor | None = None, *,
                    sender: SenderContext | None = None) -> dict[str, Any]:
        """Structured .themecheck: recorded theme, authority
        checklist, last attempt outcome, route, field provenance.
        Recorded state is ours -- WhatsApp has no theme query verb,
        so this never claims to read the live theme."""
        current = self.store.current(chat)
        history = self.store.history(chat, limit=1)
        last = self.store.last_attempt(chat)
        cap = route_capability(self.route)
        report = self.preflight(chat, actor, sender=sender)
        return {
            "chat_id": chat.chat_id, "kind": chat.kind.value,
            "recorded_theme": current.describe() if current else None,
            "recorded_by": history[0].actor_id if history else None,
            "recorded_note": "department-recorded state; WhatsApp "
                             "has no theme query verb, so the live "
                             "theme is not read back",
            "authority_checklist": report.to_dict(),
            "last_attempt": None if last is None else {
                "action": last.action, "outcome": last.outcome,
                "verification_state": last.verification_state,
                "route": last.route, "actor_id": last.actor_id,
                "sender_id": last.sender_id, "detail": last.detail,
                "created_ms": last.created_ms},
            "route": {"name": self.route,
                      "support": cap.support if cap else "unknown",
                      "evidence": cap.evidence if cap else
                      "no declared capability for this route",
                      "plan": cap.plan if cap else None},
            "field_provenance": {
                name: {"field": num, "provenance": note}
                for name, (num, note) in FIELD_PROVENANCE.items()},
        }

    def check(self, chat: ChatRef, actor: Actor | None = None, *,
              sender: SenderContext | None = None) -> str:
        """ .themecheck text: recorded theme + authority checklist +
        last attempt + route + field provenance."""
        d = self.diagnostics(chat, actor, sender=sender)
        route_line = f"route {self.route}: {d['route']['support']}"
        if d["recorded_theme"] is None:
            head = (f"🎨 no shared theme recorded for this chat "
                    f"(WhatsApp default). {route_line}. "
                    "Try .theme list")
        else:
            head = (f"🎨 current: {d['recorded_theme']} "
                    f"(recorded). {route_line}.")
        lines = [head,
                 "recorded state only -- WhatsApp has no theme query "
                 "verb; a sent theme is sent-unverified at best."]
        report = self.preflight(chat, actor, sender=sender)
        lines.append("authority checklist:")
        lines.append(report.render())
        last = d["last_attempt"]
        if last is None:
            lines.append("last attempt: none recorded")
        else:
            lines.append(
                f"last attempt: {last['action']} -> {last['outcome']}"
                + (f" [{last['verification_state']}]"
                   if last["verification_state"] else "")
                + f" via {last['route']}")
        lines.append("field provenance:")
        for name, fp in d["field_provenance"].items():
            lines.append(f"  {name} = {fp['field']}: {fp['provenance']}")
        return "\n".join(lines)

    # -- command entry --------------------------------------------------
    def handle_command(self, chat: ChatRef, actor: Actor, text: str, *,
                       image_bytes: bytes | None = None,
                       sender: SenderContext | None = None,
                       allow_discard_risk: bool = False) -> str:
        """Parse + execute one command; always returns reply text."""
        parsed = parse_command(text)
        if not parsed.ok or parsed.intent is None:
            return parsed.reply
        intent: Intent = parsed.intent
        p = intent.params
        kw = {"sender": sender,
              "allow_discard_risk": allow_discard_risk}
        try:
            if intent.action == "list_presets":
                return parsed.reply
            if intent.action == "check_theme":
                return self.check(chat, actor, sender=sender)
            if intent.action == "set_preset":
                return self.set_preset(
                    chat, actor, p["color_scheme_id"],
                    doodle=p.get("doodle"), **kw).reply
            if intent.action == "set_solid":
                return self.set_solid(chat, actor, p["light"], p["dark"],
                                      doodle=p.get("doodle"), **kw).reply
            if intent.action == "set_bubble_color":
                return self.set_bubble_color(
                    chat, actor,
                    color_scheme_id=p.get("color_scheme_id"),
                    argb=p.get("argb"), **kw).reply
            if intent.action == "set_wallpaper_image":
                if not image_bytes:
                    return ("🖼️ attach or quote an image with .wallpaper "
                            "to set it as the chat wallpaper")
                return self.set_wallpaper_image(
                    chat, actor, image_bytes, dim=p.get("dim"),
                    **kw).reply
            if intent.action == "set_wallpaper_stock":
                return self.set_stock(chat, actor, p["id"],
                                      dim=p.get("dim"), **kw).reply
            if intent.action == "set_wallpaper_animated":
                return self.set_animated(chat, actor, p["id"],
                                         dim=p.get("dim"), **kw).reply
            if intent.action == "set_wallpaper_dim":
                return self.set_dim(chat, actor, p["dim"], **kw).reply
            if intent.action == "clear_theme":
                return self.clear(chat, actor, **kw).reply
            if intent.action == "undo_theme":
                return self.undo(chat, actor, **kw).reply
            return f"⛔ unhandled theme action {intent.action}"
        except (ThemeError, NotFoundError) as exc:
            return f"⛔ {exc}"
