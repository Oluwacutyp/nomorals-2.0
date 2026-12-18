"""The Media system — playback, music creation, and video finding.

Three engines, one façade:

* :class:`.playback.PlaybackEngine` — durable queue + detached-player
  transport (mpv IPC when available; graceful console fallback), with
  shuffle/repeat/reorder and rich now-playing.
* :class:`.library.MusicLibrary` — named playlists, play history with
  play counts, favorites, search, and library stats; audio metadata via
  mutagen → ffprobe → filename fallback.
* :class:`.music.MusicCreator` — style-aware lyrics + structure + chord
  plan + real playable MIDI (pure-Python SMF writer).
* :class:`.video.VideoFinder` — cross-web video search, ranked + enriched
  (oEmbed/yt-dlp), with download through the media pipeline.

    from nomorals.media import MediaHub
    m = MediaHub(context)
    m.add("workspace/song.mp3"); m.play(); m.volume(60); m.pause()
    song = m.make_song("city lights at 2am", style="afrobeats")
    hits = m.find_video("amapiano tutorials", max_results=5)

Every capability is also registered as its own tool (``player``,
``music_library``, ``music_writer``, ``video_finder``) so the main AI and
sub-agents can call them directly.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, Callable

from ..core.errors import ToolError
from ..core.policy import Capability
from .music import STYLES, MusicCreator, Song, StyleSpec
from .library import MusicLibrary, read_metadata
from .playback import Backend, PlaybackEngine, detect_backend
from .video import VideoFinder

__all__ = [
    "MediaHub", "MusicCreator", "Song", "StyleSpec", "STYLES",
    "PlaybackEngine", "Backend", "detect_backend",
    "MusicLibrary", "read_metadata",
    "VideoFinder",
    "SUBPACKAGES", "engine", "media_status",
]


def __getattr__(name: str) -> Any:
    """Lazy subpackage access: ``media.imggen``, ``media.videogen``…

    The façade historically exported only 4 engines while ~35
    sub-engines sat behind it.  Any subpackage (or top-level module)
    is now reachable through the façade without paying its import
    cost until touched.
    """
    import importlib

    from .standalone import SUBPACKAGES as _SUBS

    if name in _SUBS or (_MEDIA_MODULES and name in _MEDIA_MODULES):
        return importlib.import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    from .standalone import SUBPACKAGES as _SUBS

    return sorted(set(globals()) | set(_SUBS) | set(_MEDIA_MODULES))


import os as _os

_MEDIA_MODULES = frozenset(
    f[:-3] for f in _os.listdir(_os.path.dirname(__file__))
    if f.endswith(".py") and not f.startswith("_"))


def engine(name: str) -> Any:
    """Import and return a media sub-engine by name (lazy)."""
    import importlib

    from .standalone import SUBPACKAGES as _SUBS

    if name not in _SUBS and name not in _MEDIA_MODULES:
        raise ToolError(
            f"unknown media engine {name!r}; engines: "
            + ", ".join(_SUBS))
    return importlib.import_module(f".{name}", __name__)


def media_status() -> dict[str, Any]:
    """Honest standalone status: engines, backends, caps."""
    from .standalone import status

    return status()


from .standalone import SUBPACKAGES  # noqa: E402


class MediaHub:
    """One object over the whole media stack."""

    def __init__(self, context: Any) -> None:
        self.context = context
        self.playback = PlaybackEngine(context)
        self.library = MusicLibrary(context)
        self.music = MusicCreator(context)
        self.video = VideoFinder(context)

    def engine(self, name: str) -> Any:
        """Any sub-engine by name, lazily imported (imggen, film…)."""
        return engine(name)

    def standalone_status(self) -> dict[str, Any]:
        return media_status()

    # ── playback ──────────────────────────────────────────────────────────
    def add(self, *targets: str, title: str = "") -> dict[str, Any]:
        return self.playback.add(*targets, title=title)

    def play(self, index: int | None = None) -> dict[str, Any]:
        return self.playback.play(index)

    def pause(self) -> dict[str, Any]:
        return self.playback.pause()

    def resume(self) -> dict[str, Any]:
        return self.playback.resume()

    def stop(self) -> dict[str, Any]:
        return self.playback.stop()

    def seek(self, seconds: float) -> dict[str, Any]:
        return self.playback.seek(seconds)

    def volume(self, level: int | float) -> dict[str, Any]:
        return self.playback.volume(level)

    def next(self) -> dict[str, Any]:
        return self.playback.next()

    def prev(self) -> dict[str, Any]:
        return self.playback.prev()

    def queue(self) -> list[dict[str, Any]]:
        return self.playback.queue()

    def remove(self, index: int) -> dict[str, Any]:
        return self.playback.remove(index)

    def move(self, index: int, to: int) -> dict[str, Any]:
        return self.playback.move(index, to)

    def shuffle(self, on: bool | None = None) -> dict[str, Any]:
        return self.playback.shuffle(on)

    def repeat(self, mode: str | None = None) -> dict[str, Any]:
        return self.playback.repeat(mode)

    def now(self) -> dict[str, Any]:
        return self.playback.now()

    def load_playlist(self, name: str, *, autoplay: bool = True
                      ) -> dict[str, Any]:
        return self.playback.load_playlist(name, autoplay=autoplay)

    def save_playlist(self, name: str) -> dict[str, Any]:
        return self.playback.save_playlist(name)

    def clear(self) -> dict[str, Any]:
        return self.playback.clear()

    def status(self) -> dict[str, Any]:
        return self.playback.status()

    # ── music creation ────────────────────────────────────────────────────
    def make_song(self, topic: str, *, style: str = "pop", title: str = "",
                  key: str = "", seed: int | None = None,
                  with_midi: bool = True) -> Song:
        return self.music.compose(topic, style=style, title=title, key=key,
                                  seed=seed, with_midi=with_midi)

    def styles(self) -> dict[str, dict[str, Any]]:
        return {k: {"label": v.label, "tempo": list(v.tempo), "mode": v.mode,
                    "energy": v.energy} for k, v in STYLES.items()}

    # ── video finding ─────────────────────────────────────────────────────
    def find_video(self, query: str, *, max_results: int = 10,
                   platform: str = "", freshness: str = "") -> dict[str, Any]:
        return self.video.find(query, max_results=max_results,
                               platform=platform, freshness=freshness)

    def download_media(self, url: str, *, audio_only: bool = False) -> dict[str, Any]:
        return self.video.download(url, audio_only=audio_only)

    # ── sweep verbs: the new cross-module one-calls ───────────────────────
    def highlight_reel(self, src: str, *, target_s: float = 60.0,
                       **kw: Any) -> dict[str, Any]:
        """Detect excitement events in ``src`` and assemble a budgeted
        highlight reel plan (with a styled report)."""
        from .scene_intel.score import assemble_highlight_reel, reel_report
        if not os.path.isfile(src):
            raise ToolError(
                f"highlight_reel: no such file: {src}")
        reel = assemble_highlight_reel(src, target_s=target_s, **kw)
        out = reel.to_dict()
        out["report"] = reel_report(reel)
        return out

    def montage(self, clips: list[str], audio: str, *,
                out: str | None = None, **kw: Any) -> dict[str, Any]:
        """Beat-cut montage from ``clips`` over ``audio``."""
        from .motion_studio.studio import quick_montage
        path = quick_montage(clips, audio, out=out, **kw)
        return {"output": path, "clips": len(clips), "audio": audio}

    def harmonic_journey(self, tracks: list[dict[str, Any]], *,
                         curve: str = "late_peak", seed: int | None = None,
                         quality_floor: float = 0.0) -> dict[str, Any]:
        """Order track dicts (title/bpm/key/mode/energy/…) along an
        energy curve with harmonic sanity — returns the styled set plan
        plus the ordered tracks and any quality-floor drops."""
        from .dj_engine import (TrackAnalysis, plan_energy_arc, arc_report,
                                camelot_code)
        analyses = []
        for t in tracks:
            a = TrackAnalysis(
                title=str(t.get("title", "")), bpm=t.get("bpm"),
                key=str(t.get("key", "")), mode=str(t.get("mode", "")),
                energy=float(t.get("energy", 0.5)),
                duration_s=float(t.get("duration_s", 180.0)),
                path=str(t.get("path", "")))
            a.camelot = camelot_code(a.key, a.mode)
            analyses.append(a)
        ordered = plan_energy_arc(analyses, seed=seed, curve=curve,
                                  quality_floor=quality_floor)
        dropped = getattr(plan_energy_arc, "last_dropped", [])
        return {"report": arc_report(ordered, curve=curve),
                "ordered": [t.to_dict() for t in ordered],
                "dropped": [t.to_dict() for t in dropped],
                "curve": curve}

    def dj_journey_map(self, from_key: str, to_key: str) -> dict[str, Any]:
        """Shortest harmonic path between two Camelot codes (or key names)
        for routing a set between distant keys."""
        from .dj_engine import (harmonic_path, path_harmonic_score,
                                camelot_code)
        from .style import journey_map as _jm

        def _code(k: str) -> str:
            k = (k or "").strip()
            if len(k) >= 2 and k[-1].upper() in ("A", "B") \
                    and k[:-1].isdigit():
                return k.upper()
            # try "Am" / "C major" style
            m = __import__("re").match(r"^([A-G][#b]?)\s*(m|min)?",
                                       k, __import__("re").I)
            if m:
                return camelot_code(m.group(1),
                                    "minor" if m.group(2) else "major")
            return k.upper()

        a, b = _code(from_key), _code(to_key)
        path = harmonic_path(a, b)
        return {"from": a, "to": b, "path": path,
                "smoothness": path_harmonic_score(path),
                "map": _jm(path)}

    def refine_image(self, prompt: str, *, checkpoint: str = "",
                     strength: float = 0.45, upscale: float = 0.0,
                     seed: int | None = None, **kw: Any) -> dict[str, Any]:
        """One-call artist chain: text-to-image → img2img refine →
        optional upscale. Needs torch + a native checkpoint."""
        from .imggen.pipeline import (PipelineConfig,
                                      load_native_checkpoint)
        cfg = PipelineConfig(seed=seed, **kw)
        pipe = load_native_checkpoint(checkpoint) if checkpoint else None
        if pipe is None:
            from .imggen.pipeline import list_native_checkpoints
            ckpts = list_native_checkpoints()
            if not ckpts:
                return {"ok": False,
                        "error": "no native checkpoints on disk — "
                                 "train one with imggen/train.py first"}
            pipe = load_native_checkpoint(ckpts[0]["path"])
        res = pipe.chain(prompt, cfg, refine_strength=strength,
                         upscale=upscale)
        out_p = kw.get("out", "")
        final_path = ""
        if out_p:
            res["final"].save(out_p)
            final_path = str(out_p)
        return {"ok": True, "prompt": prompt, "seed": cfg.seed,
                "stages": [s["stage"] for s in res["stages"]],
                "final_path": final_path,
                "n_stages": len(res["stages"])}

    # ── the run() orchestrator: one call, whole pipeline ──────────────────
    def run(self, mode: str = "song", *, topic: str = "", query: str = "",
            style: str = "pop", platform: str = "", seed: int | None = None,
            play: bool = True, send_transcript: bool | None = None,
            send_to: tuple[str, str] = ("", ""),
            max_results: int = 5,
            progress: Callable[[str], None] | None = None,
            cancel: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Compose-or-find → (download → transcribe) → queue → play.

        mode:
          * ``song``    — compose a song on ``topic``, queue its MIDI, play
          * ``video``   — find a video for ``query``, download it, queue, play
          * ``podcast`` — find, download audio, transcribe (STT when a
            backend exists), summarize into chapters, save transcript, and
            — by default (send_transcript=None) — deliver the transcript
            file to your newest live chat on any connected platform
            (send_transcript=False keeps it local)

        ``progress`` (slice 37) gets a note at each stage; ``cancel``
        is polled between stages — a stop returns the partial result
        with ``cancelled: True`` and ``stopped_after`` naming the
        stage reached, so the caller can report what actually
        happened instead of a complete-looking result.
        """
        mode = (mode or "song").strip().lower()
        want = topic or query
        if not want.strip():
            raise ToolError("media_hub.run needs topic= (song) or query= "
                            "(video/podcast)")

        def _note(note: str) -> None:
            if progress is not None:
                try:
                    progress(note)
                except Exception:  # noqa: BLE001 - progress never breaks a run
                    pass

        def _stopped(out: dict[str, Any], stage: str) -> dict[str, Any]:
            out["cancelled"] = True
            out["stopped_after"] = stage
            return out

        if mode == "song":
            _note(f"hub: composing a {style} song on '{want[:40]}'…")
            song = self.make_song(want, style=style, seed=seed)
            out: dict[str, Any] = {"mode": "song", "song": song.to_dict()}
            if cancel is not None and cancel():
                return _stopped(out, "compose")
            target = song.midi_path
            if target and play:
                try:
                    self.playback.add(target)
                    out["playback"] = self.playback.play()
                except ToolError as exc:
                    out["playback"] = {"status": "error", "error": str(exc)}
            elif play:
                out["playback"] = {"status": "skipped",
                                   "reason": "no MIDI file was produced"}
            return out
        if mode in ("video", "podcast"):
            _note(f"hub: searching for '{(query or want)[:60]}'…")
            found = self.find_video(query or want, max_results=max_results,
                                    platform=platform)
            results = found.get("results") or []
            if not results:
                return {"mode": mode, "found": found,
                        "error": "no video results — pipeline stopped"}
            pick = results[0]
            out = {"mode": mode, "pick": pick, "found_count": found.get("count")}
            if cancel is not None and cancel():
                return _stopped(out, "search")
            _note(f"hub: downloading "
                  f"'{(pick.get('title') or pick.get('url') or '')[:50]}'…")
            dl = self.download_media(pick["url"],
                                     audio_only=(mode == "podcast"))
            out["download"] = dl
            path = dl.get("path", "")
            if cancel is not None and cancel():
                return _stopped(out, "download")
            if mode == "podcast":
                out.update(self._podcast_transcribe(
                    path, query or want,
                    send_transcript=send_transcript,
                    send_to=send_to, progress=progress, cancel=cancel))
                return out
            if path and play:
                try:
                    self.playback.add(path)
                    out["playback"] = self.playback.play()
                except ToolError as exc:
                    out["playback"] = {"status": "error", "error": str(exc)}
            return out
        raise ToolError(f"unknown media_hub mode {mode!r} "
                        "(song|video|podcast)")

    # ── transcript delivery: newest live chat on an online platform ──────
    def auto_send_target(self) -> tuple[str, str]:
        """(platform, chat_id) of the best live delivery target.

        Walks the chat gateway's status, keeps the CONNECTED platforms,
        then picks the most recently active chat on one of them from the
        chat registry (owner chats first).  Returns ("", "") when
        nothing is online — callers treat that as "no target"."""
        gw = getattr(self.context, "gateway", None)
        if gw is None:
            return "", ""
        try:
            st = gw.status()
        except Exception:  # noqa: BLE001
            return "", ""
        online = [n for n, h in st.items()
                  if n != "_stats" and isinstance(h, dict)
                  and h.get("connected")]
        if not online:
            return "", ""
        db = getattr(self.context, "db", None)
        if db is not None:
            try:
                marks = ",".join("?" * len(online))
                row = db.query_one(
                    f"SELECT platform, chat_id FROM chats "
                    f"WHERE platform IN ({marks}) "
                    f"ORDER BY is_owner DESC, last_active DESC LIMIT 1",
                    tuple(online))
                if row:
                    return (row["platform"], row["chat_id"])
            except Exception:  # noqa: BLE001
                pass
        return online[0], ""

    # ── podcast: download → transcribe → summarize → chapters ────────────
    def podcast(self, query: str, *, platform: str = "",
                max_results: int = 5, send_transcript: bool | None = None,
                send_to: tuple[str, str] = ("", ""),
                play: bool = False,
                progress: Callable[[str], None] | None = None,
                cancel: Callable[[], bool] | None = None) -> dict[str, Any]:
        return self.run("podcast", query=query, platform=platform,
                        max_results=max_results,
                        send_transcript=send_transcript, send_to=send_to,
                        play=play, progress=progress, cancel=cancel)

    def _podcast_transcribe(self, audio_path: str, title: str, *,
                            send_transcript: bool | None = None,
                            send_to: tuple[str, str] = ("", ""),
                            progress: Callable[[str], None] | None = None,
                            cancel: Callable[[], bool] | None = None,
                            ) -> dict[str, Any]:
        """Transcribe → summarize/chapters → save → (auto-)send.

        ``progress``/``cancel`` (slice 37) are the hub-run hooks: a
        stop between stages returns the partial result with
        ``cancelled: True`` and ``stopped_after`` naming the stage.
        """
        out: dict[str, Any] = {"transcript": None, "chapters": [],
                               "summary": "", "transcript_path": ""}
        if not audio_path:
            out["error"] = "no audio file to transcribe"
            return out

        def _note(note: str) -> None:
            if progress is not None:
                try:
                    progress(note)
                except Exception:  # noqa: BLE001 - progress never breaks a run
                    pass

        def _stopped(stage: str) -> dict[str, Any]:
            out["cancelled"] = True
            out["stopped_after"] = stage
            return out

        _note("hub: transcribing the audio…")
        try:
            from ..tools.audio import stt as _stt

            audio_s = getattr(getattr(self.context, "settings", None),
                              "audio", None)
            llm_s = getattr(getattr(self.context, "settings", None),
                            "llm", None)
            base = (getattr(audio_s, "stt_base_url", "")
                    or os.environ.get("NM_AUDIO_STT_BASE_URL", "")
                    or getattr(llm_s, "base_url", "") or "")
            key = (getattr(audio_s, "stt_api_key", "")
                   or os.environ.get("NM_AUDIO_STT_API_KEY", "")
                   or getattr(llm_s, "api_key", "") or "")
            model = getattr(audio_s, "stt_model", "") or "whisper-1"
            res = _stt(audio_path, base_url=base, api_key=key, model=model)
            text = (res.get("text") or "").strip()
            out["transcript"] = text
            out["stt_provider"] = res.get("provider", "")
        except ToolError as exc:
            out["stt_error"] = str(exc)
            out["note"] = ("transcription needs an STT backend — "
                           "NM_AUDIO_STT_BASE_URL + NM_AUDIO_STT_API_KEY "
                           "(OpenAI-compatible) or whisper.cpp; the audio "
                           "file is saved for later")
            return out
        except Exception as exc:  # noqa: BLE001
            out["stt_error"] = str(exc)
            return out
        if not text:
            out["note"] = "transcript came back empty"
            return out
        if cancel is not None and cancel():
            return _stopped("transcribe")

        # save transcript + chapters
        _note("hub: summarizing into chapters…")
        try:
            from ..tools.filesystem import safe_path
            import re

            slug = re.sub(r"[^a-z0-9]+", "-", (title or "podcast").lower())
            slug = slug.strip("-")[:48] or "podcast"
            stamp = time.strftime("%Y%m%d-%H%M%S")
            base = safe_path(self.context, f"podcasts/{slug}-{stamp}.txt",
                             must_exist=False)
            base.parent.mkdir(parents=True, exist_ok=True)
            summary = _summarize(text,
                                  router=getattr(self.context, "router", None))
            chapters = _chapters(text, max_chapters=8)
            blob = [f"Podcast: {title}",
                    f"source: {audio_path}",
                    f"summary: {summary}", "", "chapters:"]
            for ch in chapters:
                blob.append(f"  [{ch['start']}-{ch['end']}] {ch['title']}")
            blob += ["", "transcript:", text]
            base.write_text("\n".join(blob), encoding="utf-8")
            out["transcript_path"] = str(base)
            out["chapters"] = chapters
            out["summary"] = summary
        except Exception as exc:  # noqa: BLE001
            out["save_error"] = str(exc)
        if cancel is not None and cancel():
            return _stopped("save")
        # deliver: explicit ask, or AUTO — newest live chat on any
        # connected platform (the default once a platform is online)
        want_send = send_transcript is not False
        if want_send and out.get("transcript_path"):
            _note("hub: sending the transcript…")
            gateway = getattr(self.context, "gateway", None)
            plat, chat = send_to
            if not plat:
                plat, chat = self.auto_send_target()
            if gateway is None or not plat:
                out["send"] = (("transcript saved (no platform online — "
                                "auto-send skipped)")
                               if send_transcript is None else
                               ("transcript saved but no send target — "
                                "pass send_to=(platform, chat)"))
                return out
            try:
                res = gateway.send_file(plat, chat, out["transcript_path"],
                                        caption=f"podcast transcript: {title}")
                out["send"] = {"ok": bool(res.ok),
                               "platform": plat, "chat": chat,
                               "error": getattr(res, "error", "")}
            except Exception as exc:  # noqa: BLE001
                out["send_error"] = str(exc)
        return out


def _summarize(text: str, router: Any = None,
               max_sentences: int = 8) -> str:
    """Model summarization when a router is available; extractive otherwise.

    ``router`` may be a raw provider router or a Brain — a Brain is used
    as-is.
    """
    sentences = [s_.strip() for s_ in re.split(r"(?<=[.!?])\s+", text)
                 if len(s_.strip()) > 20]
    if not sentences:
        return text[:300]
    if router is not None:
        try:
            from ..llm.base import Message, SamplingParams
            from ..llm.brain import Brain

            brain = router if isinstance(router, Brain) else Brain(router=router)
            resp = brain.chat(
                [Message.system(
                    "Summarize this transcript in at most 8 tight sentences. "
                    "Plain text only, no preamble."),
                 Message.user(text[:24000])],
                SamplingParams(temperature=0.2, max_tokens=700),
                task_kind="summarize")
            if resp.ok and (resp.text or "").strip():
                return resp.text.strip()
        except Exception:  # noqa: BLE001 — fall through to extractive
            pass
    freq: dict[str, int] = {}
    for s_ in sentences:
        for w in re.findall(r"[a-z']{4,}", s_.lower()):
            freq[w] = freq.get(w, 0) + 1
    scored = []
    for i, s_ in enumerate(sentences):
        words = re.findall(r"[a-z']{4,}", s_.lower())
        score = sum(freq.get(w, 0) for w in words) / max(1, len(words))
        scored.append((score, i, s_))
    scored.sort(key=lambda t: (-t[0], t[1]))
    picked = sorted(t[1] for t in scored[:max_sentences])
    return " ".join(sentences[i] for i in picked)


def _chapters(text: str, max_chapters: int = 8) -> list[dict[str, Any]]:
    """Split a transcript into titled chapters (~2-4 min each at 150 wpm)."""
    words = text.split()
    if not words:
        return []
    per = max(1, len(words) // max_chapters)
    minutes_total = max(1, round(len(words) / 2.5))  # ~150 wpm
    chapters = []
    for i in range(0, len(words), per):
        chunk = words[i:i + per]
        start_min = round(i / 2.5)
        end_min = round((i + len(chunk)) / 2.5)
        title_words = " ".join(chunk[:8]).strip(" .,;:")
        chapters.append({
            "title": title_words[:60] or f"part {len(chapters) + 1}",
            "start": f"{start_min}m",
            "end": f"{min(end_min, minutes_total)}m",
        })
    return chapters[:max_chapters + 1]


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "media_hub",
        description=(
            "The Media system's one-call orchestrator. action=run (mode="
            "song|video|podcast, topic/query, style, platform, play) | "
            "podcast (query, platform) | status. song: compose→queue→play. "
            "video: find→download→queue→play. podcast: find→download audio→"
            "transcribe (STT when a backend is configured)→summarize→chapters"
            "+transcript saved under podcasts/ and — by default — sent to "
            "your newest live chat on any connected platform "
            "(send_transcript=no keeps it local; send_platform/send_chat "
            "force the target)."
        ),
        capability=Capability.FS_WRITE,
    )
    def media_hub(action: str = "run", mode: str = "song", topic: str = "",
                  query: str = "", style: str = "pop", platform: str = "",
                  seed: int = 0, play: bool = True,
                  send_transcript: str = "auto", send_platform: str = "",
                  send_chat: str = "", max_results: int = 5) -> dict[str, Any]:
        hub = MediaHub(context)
        if action == "status":
            return {"playback": hub.status(),
                    "standalone": media_status()}
        send_to = (send_platform, send_chat)
        t = str(send_transcript or "auto").strip().lower()
        st = None if t in ("", "auto") else (t not in ("no", "false",
                                                       "0", "off"))
        if action == "podcast":
            return hub.podcast(query or topic, platform=platform,
                               max_results=max_results,
                               send_transcript=st, send_to=send_to)
        if action != "run":
            raise ToolError(f"unknown media_hub action {action!r}")
        return hub.run(mode, topic=topic, query=query, style=style,
                       platform=platform, seed=seed or None, play=play,
                       send_transcript=st, send_to=send_to,
                       max_results=max_results)

# GROUPS Tier 1 — /mix surface + delivery (shareable, reproducible mixes).
from .mix_surface import MixDescriptor, MixTrack, deliver, render_mix, render_plan

__all__ += ["MixDescriptor", "MixTrack", "deliver", "render_mix", "render_plan"]

# GROUPS Tier 3: long-form DJ (dj_long) — stems, drops, live DJ.
__all__ += ["dj_long"]
