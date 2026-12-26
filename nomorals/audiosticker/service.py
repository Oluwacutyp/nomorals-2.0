"""Orchestration: session + media pipeline + EXIF + proto + transport.

Transport is injected (fake in tests; the real WA route adapter is the
integrator's).  Nothing here opens a socket or touches credentials.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from . import exif as exif_mod
from .commands import IntentKind, parse_command
from .media import MediaPipeline, validate_webp
from .protocol import AudioMedia, AudioStickerMessage, StickerMedia, encode_future_proof
from .session import Principal, Session, SessionState, SessionStore


class Transport(Protocol):
    def send_audio_sticker(self, principal: Principal, proto_bytes: bytes,
                           sticker_webp: bytes, audio_ogg: bytes,
                           session_id: str) -> str:
        """Return a transport message id / result ref."""
        ...


@dataclass
class BuildResult:
    session: Session
    proto_bytes: bytes
    sticker_webp: bytes
    audio_ogg: bytes
    message_ref: str


class AudioStickerService:
    def __init__(self, store: SessionStore, pipeline: MediaPipeline,
                 transport: Transport, workdir: str | Path):
        if not isinstance(workdir, (str, Path)) \
                or not str(workdir).strip():
            raise ValueError("workdir must be a non-empty path")
        self.store = store
        self.pipeline = pipeline
        self.transport = transport
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)

    # -- command surface -----------------------------------------------------
    def handle_command(self, principal: Principal, text: str,
                       has_video_attachment: bool = False,
                       video_ref: str = "") -> str | None:
        if not isinstance(has_video_attachment, bool):
            raise ValueError("has_video_attachment must be a boolean")
        if not isinstance(video_ref, str):
            raise ValueError("video_ref must be a string")
        intent = parse_command(text, has_video_attachment=has_video_attachment)
        if intent is None:
            return None
        if intent.kind is IntentKind.ARM:
            self.store.arm(principal)
            return intent.reply_hint
        if intent.kind is IntentKind.ARM_VIDEO:
            session = self.store.submit_video(principal, video_ref)
            return self.build(session).message_ref
        if intent.kind is IntentKind.CANCEL:
            return "Audio sticker cancelled." if self.store.cancel(principal) \
                else "No active audio-sticker session to cancel."
        if intent.kind is IntentKind.STATUS:
            s = self.store.active(principal)
            return f"Audio sticker: {s.state.value}" if s else \
                "No active audio-sticker session."
        if intent.kind is IntentKind.SET_PACK:
            _, author = self.store.pack_config(principal.tenant_id)
            self.store.set_pack_config(principal.tenant_id, intent.pack_name,
                                       intent.pack_author or author)
            return f"Pack set: {intent.pack_name}"
        return intent.reply_hint

    # -- input events ----------------------------------------------------------
    def on_photo(self, principal: Principal, image_ref: str) -> Session:
        return self.store.submit_photo(principal, image_ref)

    def on_audio(self, principal: Principal, audio_ref: str) -> BuildResult:
        return self.build(self.store.submit_audio(principal, audio_ref))

    def on_video(self, principal: Principal, video_ref: str) -> BuildResult:
        return self.build(self.store.submit_video(principal, video_ref))

    # -- build -----------------------------------------------------------------
    def build(self, session: Session) -> BuildResult:
        if session.state is not SessionState.READY:
            raise ValueError("cannot build session in its current state")
        try:
            sticker_src = session.video_ref or session.image_ref
            audio_src = session.video_ref or session.audio_ref
            animated = bool(session.video_ref)
            webp_path = self.workdir / f"{session.id}.webp"
            ogg_path = self.workdir / f"{session.id}.ogg"
            converted = self.pipeline.convert_sticker(
                sticker_src, webp_path, animated=animated)
            pack_id = hashlib.sha256(
                f"{session.principal.tenant_id}:{session.pack_name}".encode()
            ).hexdigest()[:32]
            webp = exif_mod.write_pack_metadata(converted.data, exif_mod.PackMetadata(
                pack_id=pack_id, pack_name=session.pack_name,
                publisher=session.pack_author))
            chunks = exif_mod.parse_webp(webp)
            check = validate_webp(webp, exif_mod.canvas_size(chunks),
                                  animated_expected=animated,
                                  animated_actual=exif_mod.is_animated(chunks))
            if not check.ok:
                raise ValueError("; ".join(check.problems))
            audio = self.pipeline.convert_audio(audio_src, ogg_path)
            msg = AudioStickerMessage(
                sticker=StickerMedia(
                    file_sha256=hashlib.sha256(webp).digest(),
                    file_length=len(webp), is_animated=animated),
                audio=AudioMedia(
                    file_sha256=hashlib.sha256(audio.data).digest(),
                    file_length=len(audio.data), seconds=audio.seconds,
                    ptt=True, waveform=audio.waveform))
            proto = encode_future_proof(msg)
            ref = self.transport.send_audio_sticker(
                session.principal, proto, webp, audio.data, session.id)
            done = self.store.complete(session.id, ref)
            return BuildResult(done, proto, webp, audio.data, ref)
        except Exception as exc:
            # Record the failure class only: exception text can carry
            # local paths/refs that must not persist into replies.
            self.store.fail(session.id, type(exc).__name__)
            raise
