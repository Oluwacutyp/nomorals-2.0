"""RuntimeVoiceMixin: PartnerRuntime command group (voice)."""

from __future__ import annotations

import os
from typing import Any

from ...core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)


class RuntimeVoiceMixin:
    """RuntimeVoiceMixin for :class:`PartnerRuntime`."""


    # ── voice: /tts /stt ─────────────────────────────────────────────────────
    def _control_tts(self, tail: str, *, chat_key: str) -> str:
        """Speak text: synthesize with the best available engine, send a voice note.

        TTS output goes out as a VOICE NOTE (OGG/Opus, voice-note bubble),
        not as a WAV file attachment — a WAV file shows up as a document
        on WhatsApp/Telegram, not a playable voice note.

        Options (leading key=value): speed=0.25-4.0, pace=tight|natural|slow,
        gap=<ms> (espeak-ng word gap), auto=on|off (auto-apply
        engine-appropriate tags from plain-text cues — ON by default),
        file=on|off (file=on sends the raw file instead of a voice note).
        Tags: [pause] / [pause:MS] insert real silence; [laugh] [cough] etc.
        are dropped (these engines cannot laugh — use /speak for real
        laughs); emotion tags are stripped; unknown [bracket text] is kept.
        Explicit tags are always preserved, never duplicated by auto-tagging.
        `/tts engines` reports which engine is in use on this machine and
        what tags it supports.
        """
        import re as _re

        rest = (tail or "").strip()
        if rest.lower() == "engines":
            return self._tts_engines_report()
        speed, pace, gap_ms, auto_tags = 1.0, "natural", 0, True
        file_mode = False
        while True:
            m = _re.match(r"(speed|pace|gap|auto|file)=(?:\"([^\"]+)\"|(\S+))\s+", rest)
            if not m:
                break
            val = m.group(2) or m.group(3)
            if m.group(1) == "speed":
                try:
                    speed = float(val)
                except ValueError:
                    return "usage: /tts [speed=0.25-4.0] [pace=tight|natural|slow] [gap=<ms>] [auto=on|off] [file=on|off] text"
            elif m.group(1) == "gap":
                try:
                    gap_ms = int(val)
                except ValueError:
                    return "usage: /tts [speed=0.25-4.0] [pace=tight|natural|slow] [gap=<ms>] [auto=on|off] [file=on|off] text"
            elif m.group(1) == "auto":
                if val.lower() in ("on", "true", "1", "yes"):
                    auto_tags = True
                elif val.lower() in ("off", "false", "0", "no"):
                    auto_tags = False
                else:
                    return "usage: /tts [speed=0.25-4.0] [pace=tight|natural|slow] [gap=<ms>] [auto=on|off] [file=on|off] text"
            elif m.group(1) == "file":
                if val.lower() in ("on", "true", "1", "yes"):
                    file_mode = True
                elif val.lower() in ("off", "false", "0", "no"):
                    file_mode = False
                else:
                    return "usage: /tts [speed=0.25-4.0] [pace=tight|natural|slow] [gap=<ms>] [auto=on|off] [file=on|off] text"
            else:
                pace = val.lower()
            rest = rest[m.end():]
        text = rest.strip()
        if not text:
            return ("usage: /tts [speed=1.0] [pace=natural] [gap=0] [auto=on] [file=off] <text to speak>\n"
                    "tags: [pause] / [pause:300] = silence; [laugh] etc. dropped "
                    "(use /speak for real laughs) — /tts engines shows what works where\n"
                    "auto-tagging is ON by default (auto=off to disable): hesitation pauses, "
                    "laughter/sentence/comma pauses where the engine renders them\n"
                    "sends as a voice note by default (file=on sends the raw file instead)")
        outcome = self.context.tools.call("speak", text=text[:4000],
                                          speed=speed, pace=pace, gap_ms=gap_ms,
                                          auto_tags=auto_tags)
        if not outcome.ok:
            return f"tts failed: {getattr(outcome.error, 'message', outcome.error)}"
        info = outcome.value
        # No meta-narration (owner rule, 2026-11-01): when the voice
        # note lands, it IS the reply — no "voice note sent" receipt
        # after it. Text comes back only for what went wrong:
        # synthesis degradations (sounds/pauses the engine could not
        # render) and delivery failures, plainly, once. Success
        # narration (auto-tags applied, pause timings, byte counts)
        # is not reported at all.
        warns: list[str] = []
        if info.get("dropped_sounds"):
            warns.append("[" + "] [".join(info["dropped_sounds"]) +
                         "] dropped (this engine can't laugh; "
                         "/speak for real laughs)")
        if info.get("pauses_dropped"):
            warns.append("pauses dropped (endpoint rejected wav format)")
        if info.get("gap_ignored"):
            warns.append(f"gap ignored ({info.get('engine')} has no "
                         "word-gap control)")
        chat = self._ref_from_key(chat_key)
        # Voice-note path (default): OGG/Opus + voice-note type, so it
        # lands as a playable bubble, not a document. file=on skips it.
        if not file_mode:
            delivery = self._send_tts_voice_note(chat, info["path"])
            if delivery.ok and delivery.voice_note:
                return "\n".join(warns)
            if delivery.ok and delivery.degraded:
                # The transport already delivered the artifact as a
                # file — say so, with the reason, never as a voice note.
                return "\n".join(
                    [f"⚠️ DEGRADED: sent as a file, not a voice note "
                     f"({delivery.reason})", *warns])
            # Total delivery failure — try the plain file route below,
            # labelled honestly as a file, never as a voice note.
            warns.append(f"voice-note send failed ({delivery.reason}); "
                         "sent as file instead")
        try:
            result = self.gateway.send_file(chat.platform, chat, info["path"],
                                            caption=f"[{info.get('engine')}]")
            if getattr(result, "ok", False):
                return "\n".join(warns)
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_tts", e)
        return "\n".join(
            [f"couldn't send it — saved at {info.get('path')}", *warns])

    def _send_tts_voice_note(self, chat: Any, audio_path: str):
        """Send TTS audio as a voice note via the surface's own transport.

        Returns a ``VoiceDelivery`` (social.chat.voice_transport): the
        transport converts to OGG/Opus and sends with the voice-note
        type native to the chat's surface (Bot API ``sendVoice`` /
        MTProto ``send_file(voice_note=True)`` / WhatsApp ``ptt``).
        ``voice_note`` is True only when a real bubble landed;
        ``degraded`` (with ``reason``) when the artifact went out as a
        labelled file instead; ``ok`` False when nothing was sent.
        """
        from ...social.chat.voice_transport import VoiceDelivery, send_voice_note

        try:
            adapter = self.gateway._adapter_for(chat.platform)
        except Exception as exc:  # noqa: BLE001 - no adapter, fall back
            return VoiceDelivery(ok=False, reason=f"no adapter: {exc}")
        if adapter is None:
            return VoiceDelivery(
                ok=False, reason=f"no adapter for {chat.platform!r}")
        return send_voice_note(adapter, chat, audio_path)

    def _tts_engines_report(self) -> str:
        """Which /tts engine is in use here, and what tags it supports."""
        from ...tools.audio import TTS_ENGINE_TAG_SUPPORT, detect_tts_engines

        found = detect_tts_engines()
        active = found[0] if found else "openai_compat (API endpoint, if configured)"
        lines = ["🎙️ /tts engines — auto-detected on this machine:"]
        for name in TTS_ENGINE_TAG_SUPPORT:
            mark = "● ACTIVE" if name == (found[0] if found else "openai_compat") else "○"
            have = "detected" if name in found else ("API" if name == "openai_compat" else "not installed")
            lines.append(f"  {mark} {name} ({have})")
        lines.append(f"\nauto picks: {active}")
        lines.append("\ntags per engine (pause = [pause]/[pause:MS] → real silence):")
        for name, caps in TTS_ENGINE_TAG_SUPPORT.items():
            lines.append(
                f"  {name}: pause → {caps['pause']}; sound → {caps['sound']}; "
                f"emotion → {caps['emotion']}; speed → {caps['speed']}; "
                f"gap → {caps['gap']}")
        lines.append("\nreal laughs ([laugh] etc.) need Chatterbox/Bark — "
                     "use /speak, not /tts.")
        lines.append("\nauto-tagging: ON by default for /tts "
                     "(/tts auto=off text disables it) — hesitation pauses "
                     "everywhere, laughter/sentence/comma pauses where the "
                     "engine renders them. Explicit tags are always preserved.")
        return "\n".join(lines)

    def _control_g2p(self, tail: str, chat_key: str,
                     message: Any = None) -> str:
        """Pronounce English words in Arpabet.

        /g2p <word> [word ...]  phonemes per word, source named
                                (lexicon / learned / rules)
        /g2p status             learned-rung availability +
                                lexicon stats
        /g2p tiers              the lexicon tiers in precedence
                                order — per-tier counts + files
        /g2p load <path>        layer a CMUdict-format file into
                                the user tier
        /g2p override <path>    layer a CMUdict-format file into
                                the overrides tier (highest)
        """
        from ...media.g2p_en import (
            g2p_en,
            learned_status,
            lexicon_stats,
            load_cmudict,
            load_overrides,
        )

        parts = (tail or "").split()
        if not parts:
            return self._control_g2p_help()
        if parts[0].lower() == "status":
            learned = learned_status()
            stats = lexicon_stats()
            lines = ["g2p status:"]
            lines.append("  learned: "
                         + ("available" if learned["available"]
                            else "unavailable ("
                            + str(learned["reason"]) + ")"))
            lines.append(f"  lexicon: {stats['bundled']} bundled + "
                         f"{stats['user']} user + "
                         f"{stats['override']} override")
            return "\n".join(lines)
        if parts[0].lower() == "tiers":
            stats = lexicon_stats()
            tiers = stats["tiers"]
            lines = ["g2p tiers (highest first):"]
            for name in ("override", "user", "core"):
                lines.append(f"  {name}: {tiers.get(name, 0)} words")
            if stats["user_files"]:
                lines.append("  user files: "
                             + ", ".join(stats["user_files"]))
            if stats["override_files"]:
                lines.append("  override files: "
                             + ", ".join(stats["override_files"]))
            return "\n".join(lines)
        if parts[0].lower() in ("load", "override"):
            if len(parts) < 2:
                return (f"usage: /g2p {parts[0].lower()} "
                        "<cmudict file path>")
            path = parts[1]
            try:
                if parts[0].lower() == "load":
                    added = load_cmudict(path)
                    tier = "user"
                else:
                    added = load_overrides(path)
                    tier = "override"
            except (OSError, ValueError) as exc:
                return f"g2p {parts[0].lower()} failed: {exc}"
            return (f"g2p {parts[0].lower()}: loaded {path} into "
                    f"the {tier} tier (+{added} new words)")
        try:
            lines = []
            for word in parts:
                result = g2p_en(word)
                phones = " ".join(result.phonemes) or "(unpronounceable)"
                lines.append(f"{result.word} → {phones} "
                             f"({result.source})")
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_voice.RuntimeVoiceMixin._control_g2p", exc)
            return f"g2p failed: {exc}"

    def _control_g2p_help(self) -> str:
        return ("/g2p <word> [word ...] | status | tiers | "
                "load <path> | override <path>")

    def _control_sentence(self, tail: str, chat_key: str,
                          message: Any = None) -> str:
        """Split text into sentences, or show its token stream.

        /sentence <text>          sentences, numbered, with the
                                  ambiguous flag where the split
                                  was a judgement call
        /sentence tokens <text>   the token stream the segmenter
                                  decided on
        """
        from ...media.sentence import segment, tokenize

        parts = (tail or "").split(None, 1)
        if not parts:
            return self._control_sentence_help()
        try:
            if parts[0].lower() == "tokens":
                if len(parts) < 2:
                    return "usage: /sentence tokens <text>"
                tokens = tokenize(parts[1])
                if not tokens:
                    return "sentence tokens: (no tokens)"
                return "\n".join(
                    f"{t.kind}: {t.text!r}" for t in tokens)
            sentences = segment(tail)
            if not sentences:
                return "sentence: (no sentences)"
            lines = []
            for n, s in enumerate(sentences, 1):
                lines.append(f"{n}. {s.text}"
                             + ("  (ambiguous)" if s.ambiguous else ""))
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001 - chat never dies
            record_failure(
                "runtime_voice.RuntimeVoiceMixin._control_sentence", exc)
            return f"sentence failed: {exc}"

    def _control_sentence_help(self) -> str:
        return "/sentence <text> | tokens <text>"

    def _control_stt(self, tail: str, message=None) -> str:  # type: ignore[no-untyped-def]
        """Transcribe audio with the best available STT backend.

        A path tail transcribes that file; no tail transcribes
        the replied voice note / audio (the peer-bot ``vn2text``
        door resolves here) via the same replied-media resolver
        /ocr and /steal use — own attachment first, then the
        replied bytes the surface downloaded at inbound. A
        replied photo/sticker is named as not-audio, never fed
        to the transcriber as a guess.
        """
        path = (tail or "").strip()
        if not path and message is not None:
            found = self._replied_media_local(message)
            if found and found[0]:
                kind = str(found[1] or "").lower()
                suffix = str(found[0]).rsplit(".", 1)[-1].lower() \
                    if "." in str(found[0]) else ""
                if kind in ("audio", "voice", "ptt", "video", "") \
                        or suffix in ("ogg", "opus", "mp3", "m4a",
                                      "wav", "aac", "flac", "mp4",
                                      "webm", "amr"):
                    path = str(found[0])
                else:
                    return ("that's not audio — reply to a voice "
                            "note with /stt (or vn2text) and I'll "
                            "write out what it says.")
        if not path:
            return ("usage: reply to a voice note with /stt "
                    "(or vn2text), or /stt <audio file path>")
        outcome = self.context.tools.call("transcribe", path=path)
        if not outcome.ok:
            return f"stt failed: {getattr(outcome.error, 'message', outcome.error)}"
        value = outcome.value
        text = value.get("text") or "(no speech detected)"
        return f"🎧 [{value.get('provider')}, {value.get('seconds')}s]\n{text[:1500]}"

    # ── voice: /sing /say (god-tier) ─────────────────────────────────────

    def _control_sing(self, tail: str, *, chat_key: str) -> str:
        """Sing a melody: /sing C4:0.5:hello D4:0.5:world"""
        melody = (tail or "").strip()
        if not melody:
            return "usage: /sing melody — e.g. /sing C4:0.5:la E4:0.5:la G4:1:laaa"
        outcome = self.context.tools.call("voice_sing", melody=melody)
        if not outcome.ok:
            return f"singing failed: {getattr(outcome.error, 'message', outcome.error)}"
        info = outcome.value
        chat = self._ref_from_key(chat_key)
        try:
            result = self.gateway.send_file(chat.platform, chat, info["path"],
                                            caption="🎤", kind="audio")
            if getattr(result, "ok", False):
                return f"🎤 sung ({info.get('notes', '?')} notes)"
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_sing", e)
        return f"🎤 sung — saved at {info.get('path')}"

    def _control_say(self, tail: str, *, chat_key: str) -> str:
        """Rich voice: /say [said angrily] text | /say accent=british … text"""
        import re
        rest = (tail or "").strip()
        if not rest:
            return ("usage: /say [direction] [accent=X] [ambient=Y] [room=Z] text\n"
                    "e.g. /say [whispers fearfully] don't go in there")
        kwargs: dict[str, str] = {}
        # Pull leading key=value options
        while True:
            m = re.match(r"(\w+)=(?:\"([^\"]+)\"|(\S+))\s+", rest)
            if not m:
                break
            kwargs[m.group(1).lower()] = m.group(2) or m.group(3)
            rest = rest[m.end():]
        # Leading [direction] tag
        direction = ""
        m = re.match(r"\[[^\]]+\]\s*", rest)
        if m:
            direction = m.group(0).strip()
            rest = rest[m.end():]
        if not rest:
            return "usage: /say [direction] [options] text to say"
        outcome = self.context.tools.call(
            "voice_rich", text=rest[:4000],
            direction=direction,
            accent=kwargs.get("accent", ""),
            ambient=kwargs.get("ambient", ""),
            room=kwargs.get("room", ""))
        if not outcome.ok:
            return f"say failed: {getattr(outcome.error, 'message', outcome.error)}"
        info = outcome.value
        chat = self._ref_from_key(chat_key)
        try:
            result = self.gateway.send_file(chat.platform, chat, info["path"],
                                            caption="🔊", kind="audio")
            if getattr(result, "ok", False):
                post = ", ".join(info.get("post", []))
                return f"🔊 said ({post or info.get('tier', '?')})"
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_say", e)
        return f"🔊 said — saved at {info.get('path')}"

    # ── vision: /look (screen reader) ────────────────────────────────────────
    def _control_look(self, tail: str, *, chat_key: str) -> str:
        """Screen-reader analysis of a screenshot (path or URL)."""
        parts = (tail or "").strip().split(None, 1)
        if not parts:
            return "usage: /look <path or url> [what to focus on]"
        target = parts[0]
        focus = parts[1] if len(parts) > 1 else ""
        kwargs = {"url": target} if target.startswith(("http://", "https://")) else {"path": target}
        outcome = self.context.tools.call("vision_screen", focus=focus, **kwargs)
        if not outcome.ok:
            return f"vision failed: {getattr(outcome.error, 'message', outcome.error)}"
        value = outcome.value
        description = value.get("description") or "(vision model unavailable — metadata only)"
        ocr_text = str(value.get("ocr_text") or "").strip()
        text = (f"👁 screen read ({value.get('format', '?')}, {value.get('width', '?')}x{value.get('height', '?')}) "
                f"[{value.get('provider') or 'no provider'}]\n{description}")
        if ocr_text:
            text += f"\n\n— verbatim text from the pixels (OCR) —\n{ocr_text[:2000]}"
        chat = self._ref_from_key(chat_key)
        # Format sweep phase 3: the screen read bypasses the funnel,
        # so it wears the frame here ("look" — the same head the
        # funnel uses for the short path).
        return self._send_long_checked(
            chat.platform, chat, text[:6000],
            title="look", frame_title="look")

    def _control_speak(self, tail: str, chat_key: str,
                       message: Any = None) -> str:
        """`/speak text` — I say it: neural TTS voice note sent back here."""
        text = (tail or "").strip()
        if not text:
            return ("usage: /speak text — I'll say it as a voice note "
                    "(tags like [happy] [whisper] [laughs] [pause:300] work)")
        # bridge the current mood into the voice, best-effort
        mood, mood_level = "", 5
        mood_box = self.context.extras.get("mood")
        if mood_box is not None:
            mood = str(getattr(mood_box, "mood", "") or
                       (mood_box.get("mood") if isinstance(mood_box, dict) else "") or "")
            try:
                mood_level = int(getattr(mood_box, "level", 5) or 5)
            except (TypeError, ValueError):
                mood_level = 5
        outcome = self.context.tools.call(
            "tts_say", text=text, mood=mood, mood_level=str(mood_level))
        if not outcome.ok:
            return f"speak failed: {getattr(outcome.error, 'message', outcome.error)}"
        v = outcome.value
        backend = v.get("backend", "?")
        return self._deliver_voice_note(chat_key, v["path"], text, backend,
                                        size_kb=v["bytes"] // 1024,
                                        message=message)

    def _deliver_voice_note(self, chat_key: str, path: str, text: str,
                            backend: str, size_kb: int = 0, *,
                            message: Any = None) -> str:
        """Send a wav back into the chat as a voice note; reply text.

        Delivery goes through the surface's voice transport (conversion
        + native voice send). The reply only claims "voice note" when a
        real bubble landed; a degraded file delivery is labelled as a
        file, with the reason.

        ``message`` is the command that asked for the voice (the
        dispatch passes it): in a group, the long-transcript
        follow-up tags the requester through the shared renderer,
        so the room sees whose words they are.  A DM, or a caller
        that does not know the message, sends untagged, as before.
        """
        ref = self._ref_from_key(chat_key)
        gateway = self.context.extras.get("gateway")
        delivery = None
        if gateway is not None and ref.platform in getattr(gateway, "adapters", {}):
            try:
                from ...social.chat.voice_transport import send_voice_note
                adapter = gateway._adapter_for(ref.platform)
                if adapter is not None:
                    # Caption ceiling is ~1024 chars on the platforms;
                    # the full transcript rides beside the voice note
                    # so it's readable and searchable in chat.
                    delivery = send_voice_note(adapter, ref, path,
                                               caption=text[:1024])
            except Exception as e:  # noqa: don't crash
                record_failure("runtime_voice.RuntimeVoiceMixin._deliver_voice_note", e)
                delivery = None
            if delivery is not None and delivery.ok and len(text) > 1024:
                try:
                    # The transcript follow-up tags its requester
                    # (groups only): the requester is the message's
                    # sender, folded the same way the play owner
                    # key is.  The ref carries no kind — the group
                    # check reads the message's own chat.
                    body = str(text)
                    pings: list[str] | None = None
                    mode = ""
                    if message is not None and str(getattr(
                            getattr(message, "chat", None), "kind",
                            "") or "") == "group":
                        from ...social.chat.mentions import render_mention, tag_text
                        from .runtime import _pick_owner_key

                        requester = _pick_owner_key(message)
                        username = str(getattr(
                            message, "sender_username", "") or "")
                        display_name = str(getattr(
                            message, "sender", "") or "")
                        mention = render_mention(
                            ref.platform, requester,
                            username=username,
                            display_name=display_name)
                        if mention.text.startswith("<a "):
                            # The anchor needs HTML parse mode, and
                            # the transcript is user text — escape
                            # it so a raw "<" cannot break the send
                            # (tag_text does not escape the body).
                            # quote=False: Telegram's HTML parser
                            # does NOT decode &#x27; (owner
                            # screenshot 2026-12-07); only <>&
                            # need escaping in content.
                            import html as _html

                            body = _html.escape(body, quote=False)
                            mode = "HTML"
                        body, pings, _real = tag_text(
                            ref.platform, body, requester,
                            username=username,
                            display_name=display_name)
                    gateway.send(ref.platform, ref, body,
                                 mentions=pings or None,
                                 parse_mode=mode)
                except Exception as e:
                    record_failure("runtime_voice.RuntimeVoiceMixin._deliver_voice_note:324", e)
                    _log.debug("voice-note transcript send failed",
                               exc_info=True)
        if not size_kb and os.path.exists(path):
            size_kb = os.path.getsize(path) // 1024
        if delivery is not None and delivery.ok and delivery.voice_note:
            # The voice note IS the reply (no meta-narration, owner
            # rule 2026-11-01) — no "said it" receipt after it.
            return ""
        if delivery is not None and delivery.ok and delivery.degraded:
            return (f"🎙️ said it ({backend}, {size_kb} KB) — ⚠️ DEGRADED: "
                    f"sent as a file, not a voice note ({delivery.reason})")
        if delivery is not None and not delivery.ok and gateway is not None:
            # No voice bubble was possible (e.g. no ffmpeg): the
            # artifact still goes out as a file, labelled as one.
            try:
                result = gateway.send_file(ref.platform, ref, path,
                                           caption=text[:1024])
                if getattr(result, "ok", False):
                    return (f"🎙️ said it ({backend}, {size_kb} KB) — "
                            f"⚠️ DEGRADED: sent as file instead, not a "
                            f"voice note ({delivery.reason})")
            except Exception as e:
                record_failure("runtime_voice.RuntimeVoiceMixin._deliver_voice_note:344", e)
        return (f"🎙️ voice note ready ({backend}, {size_kb} KB): {path}")

    # ── voice catalogue: /voice (Telegram / WhatsApp / console) ─────────────
    def _control_voice(self, tail: str, chat_key: str,
                       message: Any = None) -> str:
        """The voice catalogue, live from any chat.

        /voice list                              catalogue + active voice
        /voice use <name>                        switch this chat's voice now
        /voice say [voice] text                speak as the chat's voice,
                                                 or one-shot in [voice]
        /voice clone <name> [path]               clone a voice note / file
        /voice match <path>                    which voice sounds like this clip?
        /voice transcript <name> text          set a clone's prompt text
        /voice describe <name> text            describe a catalogue voice
        /voice backend <name> <backend>          change a voice's backend
        /voice design <name> <description>       design a voice from words
        /voice morph <name> <a> <b> [ratio]      blend two voices
        /voice talk on|off                       voice conversation mode
        /voice verify enroll                     enroll your voice (biometric)
        /voice convert <path>                    convert a voice note / file
        /voice convert status                    conversion rung readiness
        /voice cache stats | clear               cached conversions +
                                                 loaded models, with
                                                 hit/miss accounting
        /voice rm <name>                         drop a catalogue voice
        /voice service list | health <slug> | status
                                                 model services (TorchScript)
        /voice model list | inspect <path> | register <path>
                                                 voice-model bundles (.dvmodel)
        """
        from ...voice.catalogue import default_catalogue

        cat = default_catalogue()
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        # Unified voice pipeline (#108) subcommands — the architecture under
        # all of Phase 24. Kept under /voice so the chat surface stays one.
        if verb in ("status", "backends", "caps"):
            from ...voice.standalone import format_status
            return format_status()
        if verb in ("pipeline", "engines", "keyterms"):
            from ...audio.pipeline import control_voice as _pipeline_control
            return _pipeline_control(tail or "", context=self.context,
                                     chat=chat_key)

        # Model services (storyteller-ml §3B.11): list / health / status.
        # Serve takes tensor JSON, which no one types in chat — health is
        # the serve demonstration here (it runs the declared probe).
        if verb == "service":
            from ...voice.services import control_service as _service_control
            return _service_control(rest)

        # Voice-model bundles (fakeyou-recast §3B.13): list / inspect /
        # register. Chat never carries a secret, so these only read the
        # plaintext header — the sealed parts stay sealed.
        if verb == "model":
            from ...voice.model_bundle import control_model_bundle as _model_control
            return _model_control(rest)

        if verb in ("list", "ls"):
            voices = cat.list()
            if not voices:
                return ("no voices in the catalogue yet — clone one:\n"
                        "/voice clone <name> (attach a voice note to the "
                        "command message, or give a file path)")
            lines = ["voices:"]
            for v in voices:
                mark = "●" if v["active"] else "○"
                chat_mark = (" [this chat]"
                             if cat.chat_overrides.get(chat_key) == v["name"]
                             else "")
                desc = f" — {v['description']}" if v["description"] else ""
                prof = f" (profile: {v['profile']})" if v["profile"] else ""
                lines.append(f"  {mark} {v['name']} [{v['backend']}]"
                             f"{prof}{chat_mark}{desc}")
            return "\n".join(lines)

        if verb == "use":
            name = rest.strip()
            if not name:
                return "usage: /voice use <name>"
            try:
                cat.set_chat_voice(chat_key, name)
            except KeyError:
                return f"unknown voice {name!r} — /voice list"
            return f"🎙️ this chat now speaks as '{name}'"

        if verb == "say":
            text = rest.strip()
            if not text:
                return "usage: /voice say [voice] text"
            mood = self._voice_mood()
            # optional one-shot voice override: /voice say <voicename> text
            first, _, remainder = text.partition(" ")
            voice_name = ""
            if remainder.strip() and cat.get(first) is not None:
                voice_name, text = first, remainder.strip()
                if not text:
                    return "usage: /voice say [voice] text"
            try:
                if voice_name:
                    out = cat.speak_as(text, voice_name)
                else:
                    out = cat.speak(text, chat_key=chat_key,
                                    mood=mood or "neutral")
            except KeyError:
                return f"unknown voice {voice_name!r} — /voices"
            except Exception as exc:  # noqa: BLE001
                return f"voice say failed: {exc}"
            return self._deliver_voice_note(chat_key, out["path"], text,
                                            out.get("backend", "?"),
                                            message=message)

        if verb == "clone":
            cparts = rest.strip().split(None, 1)
            # No name given: hold the audio, ask for a name. The next
            # message in this chat names the voice (see _process hook).
            if not cparts:
                path = ""
                if message is not None:
                    for media in getattr(message, "media", None) or []:
                        if getattr(media, "kind", "") in ("audio", "voice"):
                            path = getattr(media, "path", "") or ""
                            break
                if not path or not os.path.exists(path):
                    return ("attach a voice note to /voice clone and I'll "
                            "clone it — then tell me what to call it")
                pending = getattr(self, "_pending_voice_clones", None)
                if pending is None:
                    pending = self._pending_voice_clones = {}
                pending[chat_key] = {"path": path, "ts": __import__("time").time()}
                return ("🎙️ got the audio — what should I call this voice? "
                        "Just reply with a name.")
            name, path = cparts[0], (cparts[1] if len(cparts) > 1 else "")
            if not path and message is not None:
                for media in getattr(message, "media", None) or []:
                    if getattr(media, "kind", "") in ("audio", "voice"):
                        path = getattr(media, "path", "")
                        break
            if not path or not os.path.exists(path):
                return ("no audio found — attach a voice note to the /voice "
                        "clone message or pass a file path")
            transcript = ""
            try:
                outcome = self.context.tools.call("transcribe", path=path)
                if outcome.ok and outcome.value:
                    transcript = outcome.value.get("text", "") or ""
            except Exception as e:
                record_failure("runtime_voice.RuntimeVoiceMixin._control_voice", e)
                transcript = ""
            try:
                voice = cat.clone(name, path, transcript=transcript,
                                  description="cloned by owner via /voice clone")
            except Exception as exc:  # noqa: BLE001
                return f"clone failed: {exc}"
            note = (f" (transcript: {transcript[:80]}…)"
                    if transcript else " (no transcript — set one with "
                    "/voice transcript <name> text)")
            verdict = ""
            try:
                prof = cat.library.get(voice.profile or voice.name)
                vp = ((prof.voice_print or {}) if prof else {})
                if vp.get("verdict"):
                    verdict = f"\n🔬 clip quality: {vp['verdict']}"
                    warns = [w for w in vp.get("warnings", [])][:2]
                    if warns:
                        verdict += f" — {'; '.join(warns)}"
            except Exception as e:
                record_failure("runtime_voice.RuntimeVoiceMixin._control_voice:488", e)
            return (f"🎙️ cloned '{voice.name}' from your voice note{note}"
                    f"{verdict}\n"
                    f"say something: /voice say hello there")

        if verb == "match":
            clip = rest.strip()
            if not clip and message is not None:
                for media in getattr(message, "media", None) or []:
                    if getattr(media, "kind", "") in ("audio", "voice"):
                        clip = getattr(media, "path", "") or ""
                        break
            if not clip or not os.path.exists(clip):
                return ("usage: /voice match <audio path> — attach a voice "
                        "note to the message or pass a file path")
            res = cat.library.match_voice(clip)
            if not res.get("ok"):
                return f"🎙️ {res.get('reason', 'no match')}"
            return (f"🎙️ that sounds most like '{res['name']}' "
                    f"(distance {res.get('distance')}, "
                    f"{res.get('verdict', '')})\n"
                    f"say something in it: /voice say {res['name']} hello")

        if verb == "transcript":
            tparts = rest.strip().split(None, 1)
            if len(tparts) < 2:
                return "usage: /voice transcript <name> text"
            name, text = tparts
            profile = cat.library.get(name)
            if profile is None:
                return f"unknown voice {name!r} — /voice list"
            profile.prompt_text = text.strip()
            cat.library._save_index()
            return f"transcript set for '{name}' ({len(text)} chars)"

        if verb == "describe":
            dparts = rest.strip().split(None, 1)
            if len(dparts) < 2:
                return "usage: /voice describe <name> text"
            voice = cat.get(dparts[0])
            if voice is None:
                return f"unknown voice {dparts[0]!r} — /voice list"
            voice.description = dparts[1].strip()
            cat._save()
            return f"description set for '{voice.name}'"

        if verb == "backend":
            bparts = rest.strip().split(None, 1)
            if len(bparts) < 2:
                return "usage: /voice backend <name> <backend>"
            voice = cat.get(bparts[0])
            if voice is None:
                return f"unknown voice {bparts[0]!r} — /voice list"
            voice.backend = bparts[1].strip()
            cat._save()
            return f"'{voice.name}' now prefers backend '{voice.backend}'"

        if verb in ("rm", "remove", "delete"):
            name = rest.strip()
            if not name:
                return "usage: /voice rm <name>"
            if not cat.remove(name):
                return f"unknown voice {name!r} — /voice list"
            return f"removed '{name}' from the catalogue"

        if verb == "design":
            dparts = rest.strip().split(None, 1)
            if len(dparts) < 2:
                return ("usage: /voice design <name> <description> — e.g. "
                        "/voice design narrator \"deep warm storyteller\"")
            from ...voice.design import design_voice
            res = design_voice(dparts[0], dparts[1])
            if not res.get("ok"):
                return f"design failed: {res.get('reason')}"
            return (f"🎭 designed '{res['voice']}' from {res['from']}: "
                    f"{', '.join(res['design']['matched'][:3])}\n"
                    f"try it: /voice say {res['voice']} hello there")

        if verb == "morph":
            mparts = rest.strip().split()
            if len(mparts) < 3:
                return ("usage: /voice morph <name> <voice_a> <voice_b> "
                        "[ratio] — e.g. /voice morph blend zara kilo 0.5")
            from ...voice.design import morph_voices
            try:
                ratio = float(mparts[3]) if len(mparts) > 3 else 0.5
            except ValueError:
                ratio = 0.5
            res = morph_voices(mparts[0], mparts[1], mparts[2], ratio=ratio)
            if not res.get("ok"):
                return f"morph failed: {res.get('reason')}"
            return (f"🎭 morphed '{res['voice']}' "
                    f"({res['shift_semitones']:+.1f} semitones)\n"
                    f"try it: /voice say {res['voice']} hello there")

        if verb in ("talk", "conversation", "voicechat"):
            from ...voice.conversation import list_voice_chats, set_voice_mode, voice_mode_on
            cparts = rest.strip().split(None, 1)
            action = (cparts[0] if cparts else "status").lower()
            if action == "on":
                set_voice_mode(chat_key, True)
                return ("🎙️ voice conversation ON — send voice notes and "
                        "I'll answer in voice")
            if action == "off":
                set_voice_mode(chat_key, False)
                return "🎙️ voice conversation off — back to text"
            if action == "list":
                chats = list_voice_chats()
                return ("voice chats: " + ", ".join(chats)
                        if chats else "no chats in voice mode")
            on = voice_mode_on(chat_key)
            return (f"voice conversation is {'ON' if on else 'off'} here — "
                    f"/voice talk on | off")

        if verb == "verify":
            from ...voice import biometrics as _bio
            vparts = rest.strip().split(None, 1)
            action = (vparts[0] if vparts else "status").lower()
            if action == "enroll":
                path = ""
                if message is not None:
                    for media in getattr(message, "media", None) or []:
                        if getattr(media, "kind", "") in ("audio", "voice"):
                            path = getattr(media, "path", "") or ""
                            break
                if not path:
                    return ("attach a voice note to /voice verify enroll "
                            "to register your voice")
                res = _bio.register_owner_voice(path)
                if not res.get("ok"):
                    return f"enroll failed: {res.get('reason')}"
                return "🔐 your voice is enrolled — I'll recognize you by it"
            if action == "status":
                return ("owner voice: "
                        f"{'enrolled' if _bio.owner_enrolled() else 'not enrolled'}"
                        " — /voice verify enroll (attach a voice note)")
            # verify a clip
            path = vparts[1] if len(vparts) > 1 else ""
            if not path and message is not None:
                for media in getattr(message, "media", None) or []:
                    if getattr(media, "kind", "") in ("audio", "voice"):
                        path = getattr(media, "path", "") or ""
                        break
            if not path:
                return "attach a voice note to /voice verify to check it"
            res = _bio.verify_voice(path)
            if not res.get("ok"):
                return f"verify failed: {res.get('reason')}"
            return (f"🔐 {res['verdict']} "
                    f"(confidence {res.get('confidence', 0):.0%})")

        if verb == "cache":
            from ...voice.cache import (
                ConversionCache,
                cache_status_text,
                shared_model_cache,
            )
            cparts = rest.strip().split()
            action = (cparts[0] if cparts else "stats").lower()
            cache = ConversionCache()
            if action == "clear":
                count = cache.clear()
                return (f"voice cache cleared — {count} cached "
                        "conversion(s) dropped (loaded models stay "
                        "loaded until evicted)")
            if action == "stats":
                return cache_status_text(
                    cache.status(), shared_model_cache().status())
            return ("usage: /voice cache stats | clear — "
                    "cached conversions + loaded models")

        if verb == "convert":
            from ...voice import realtime as _rt
            try:
                data_dir = str(
                    self.context.settings.audio.voice_data_dir
                    or "voice_data")
            except Exception:  # noqa: BLE001 — settings shape varies in tests
                data_dir = ""
            result = _rt.control_convert(rest, message=message,
                                         data_dir=data_dir)
            if not result.get("ok") or not result.get("path"):
                return result.get("text", "conversion failed")
            return self._deliver_voice_note(
                chat_key, result["path"], result["text"], "realtime",
                message=message)

        return ("usage: /voice list | use <name> | say [voice] text | "
                "clone <name> [path] | match <path> | "
                "transcript <name> text | "
                "describe <name> text | backend <name> <backend> | "
                "design <name> <description> | morph <name> <a> <b> [ratio] | "
                "talk on|off | verify enroll | convert <path> | cache stats|clear | rm <name>")

    # ── /clonevoice <name> — zero-shot voice cloning, top-level ──────────
    def _control_clonevoice(self, tail: str, chat_key: str,
                            message: Any = None) -> str:
        """Clone a voice from a voice note into the catalogue.

        /clonevoice <name> — attach a voice note / audio to the message.
        Persists via the voice catalogue (survives restarts).
        """
        from ...voice.catalogue import VoiceCatalogue, default_catalogue

        parts = (tail or "").strip().split(None, 1)
        name = parts[0] if parts else ""
        if not name:
            return ("usage: /clonevoice <name> — attach a voice note or "
                    "audio file to the command message")
        # validate the name before touching any audio — fail fast
        try:
            name = VoiceCatalogue._check_name(name)
        except ValueError as exc:
            return f"clone failed: {exc}"
        path = ""
        if message is not None:
            for media in getattr(message, "media", None) or []:
                if getattr(media, "kind", "") in ("audio", "voice"):
                    path = getattr(media, "path", "")
                    break
        if not path:
            if getattr(message, "reply_to", ""):
                return ("I can see you replied to a message, but I can't pull "
                        "audio from the replied message — attach the voice "
                        "note directly to your /clonevoice message instead.")
            return ("no audio found — attach a voice note or audio file to "
                    "your /clonevoice message")
        if not os.path.exists(path):
            return "couldn't read that audio file — try attaching it again"
        cat = default_catalogue()
        # transcript is a bonus for zero-shot backends that need it
        transcript = ""
        try:
            outcome = self.context.tools.call("transcribe", path=path)
            if outcome.ok and outcome.value:
                transcript = outcome.value.get("text", "") or ""
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_clonevoice", e)
            transcript = ""
        try:
            voice = cat.clone(name, path, transcript=transcript,
                              description="cloned by owner via /clonevoice")
        except (ValueError, KeyError) as exc:
            return f"clone failed: {exc}"
        except Exception as exc:  # noqa: BLE001
            return f"clone failed: {exc}"
        return (f"🎙️ cloned '{voice.name}' — say something in it:\n"
                f"/voice say {voice.name} hello there")

    def _control_say_tts(self, voice_name: str, text: str,
                         chat_key: str, message: Any = None) -> str:
        """TTS path for /say: /say voice text speaks as a voice note.

        Never raises — unknown voices and engine failures return text.
        """
        from ...voice.catalogue import default_catalogue

        cat = default_catalogue()
        if cat.get(voice_name) is None:
            return (f"unknown voice {voice_name!r} — /voices to list\n"
                    f"usage: /say voice text")
        try:
            out = cat.speak_as(text, voice_name)
        except Exception as exc:  # noqa: BLE001
            return f"say failed: {exc}"
        path = out.get("path", "")
        if not path:
            return "say failed: no audio produced"
        return self._deliver_voice_note(chat_key, path, text,
                                        out.get("backend", "?"),
                                        message=message)

    def _finish_voice_clone(self, chat_key: str, chat, name: str,
                            audio_path: str) -> str:
        """Complete a pending /voice clone once the user supplies a name."""
        import os

        from ...voice.catalogue import default_catalogue
        if not os.path.exists(audio_path):
            return "🎙️ the audio's gone — send it again with /voice clone"
        try:
            cat = default_catalogue()
        except Exception as exc:  # noqa: BLE001
            return f"🎙️ voice system failed: {exc}"
        transcript = ""
        try:
            outcome = self.context.tools.call("transcribe", path=audio_path)
            if outcome.ok and outcome.value:
                transcript = outcome.value.get("text", "") or ""
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._finish_voice_clone", e)
        try:
            voice = cat.clone(name, audio_path, transcript=transcript,
                              description="cloned by owner via /voice clone")
        except Exception as exc:  # noqa: BLE001
            return f"🎙️ clone failed: {exc}"
        return (f"🎙️ '{voice.name}' saved — say something in it:\n"
                f"/voice say {voice.name} hello there")

    def _control_voices(self, tail: str, chat_key: str = "") -> str:
        """`/voices` — unified voice picker across all TTS backends.

        Lists every usable voice: system (espeak), Piper downloads,
        and the voice catalogue. Use `/voice use <name>` to switch,
        `/voice say text` to speak.
        """
        lines = ["🎙️ voices — every backend, one list:"]

        # 1. System backend (espeak / say / powershell)
        try:
            from ...voice.tts import SystemTTSBackend
            kind, exe = SystemTTSBackend.detect()
            if kind:
                lines.append(f"\n🖥️ system [{kind}] — {exe}")
                lines.append("   `system` — the OS voice, always available")
            else:
                lines.append("\n🖥️ system — not detected")
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_voices", e)
            lines.append("\n🖥️ system — detection failed")

        # 2. Piper downloaded voices (.onnx files on disk)
        try:
            from ...voice.tts import PiperBackend
            piper_voices: list[str] = []
            for d in PiperBackend._search_dirs():
                try:
                    for entry in sorted(os.listdir(d)):
                        if (entry.endswith(".onnx")
                                and not entry.endswith(".onnx.json")):
                            piper_voices.append(entry[:-5])  # strip .onnx
                except OSError as e:
                    record_failure("runtime_voice.RuntimeVoiceMixin._control_voices:781", e)
            if piper_voices:
                lines.append(f"\n🔊 piper ({len(piper_voices)} downloaded):")
                for v in piper_voices[:12]:
                    lines.append(f"   `{v}`")
                if len(piper_voices) > 12:
                    lines.append(f"   … +{len(piper_voices) - 12} more")
            else:
                lines.append("\n🔊 piper — no voices downloaded")
                lines.append("   fetch one: `nm voice fetch --backend piper "
                             "--voice en_US-lessac-medium`")
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_voices:793", e)
            lines.append("\n🔊 piper — unavailable")

        # 3. Voice catalogue (clones, presets, per-chat voices)
        try:
            from ...voice.catalogue import default_catalogue
            cat = default_catalogue()
            voices = cat.list()
            if voices:
                lines.append(f"\n📚 catalogue ({len(voices)}):")
                for v in voices[:15]:
                    mark = "●" if v.get("active") else "○"
                    chat_mark = (" [this chat]"
                                 if cat.chat_overrides.get(chat_key)
                                 == v.get("name") else "")
                    tags = v.get("tags", []) or []
                    kind_mark = " 🧬" if "cloned" in tags else ""
                    lines.append(f"   {mark} `{v['name']}` "
                                 f"[{v.get('backend', '?')}]"
                                 f"{kind_mark}{chat_mark}")
                if len(voices) > 15:
                    lines.append(f"   … +{len(voices) - 15} more")
            else:
                lines.append("\n📚 catalogue — empty")
                lines.append("   clone one: `/voice clone <name>` "
                             "(attach a voice note)")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"\n📚 catalogue — error: {exc}")

        # 4. Other backends (availability only)
        try:
            from ...voice.tts import available_backends
            backends = available_backends()
            # Filter out the ones already covered above.
            others = [b for b in backends
                      if b not in ("system", "piper")]
            if others:
                lines.append(f"\n⚙️ other backends: {', '.join(others)}")
                lines.append("   (via `/voice backend <name> <backend>`)")
        except Exception as e:
            record_failure("runtime_voice.RuntimeVoiceMixin._control_voices:832", e)

        lines.append("\nswitch: `/voice use <name>` · speak: `/voice say text`")
        return "\n".join(lines)

    def _voice_mood(self) -> str:
        """Best-effort current mood label for voice performances."""
        mood_box = self.context.extras.get("mood")
        if mood_box is None:
            return ""
        return str(getattr(mood_box, "mood", "") or
                   (mood_box.get("mood") if isinstance(mood_box, dict)
                    else "") or "")
