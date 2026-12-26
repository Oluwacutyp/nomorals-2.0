"""Making music — the AI-assisted creation department.

Three doors, one room:

* **Compose locally** — the house composer (:class:`MusicCreator`):
  lyrics + structure + real MIDI, no network, always available.
* **Text → MIDI** — :func:`text_to_midi` turns words into a playable
  MIDI file through :mod:`nomorals.core.midi` (the text2midi shape:
  text in, notes out).
* **Suno-compatible generation** — :class:`SunoClient` speaks the
  unofficial Suno API shape (``POST /generate`` → poll ``/…/status``
  → download audio) against a configurable base URL.  It is
  **unconfigured by default**: no base URL and no key means an honest
  "not configured" instead of a fake song.  The HTTP transport is
  injectable so tests run offline.

Nothing here pretends a render is a recording: a generated song is
labelled with which door made it, and the local composer is the
fallback when no AI door is open.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

__all__ = ["SunoClient", "GeneratedSong", "text_to_midi", "compose_song"]


@dataclass
class GeneratedSong:
    """A song made by an AI door."""

    title: str
    audio_path: str = ""
    audio_url: str = ""
    lyrics: str = ""
    style: str = ""
    made_by: str = ""
    job_id: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.audio_path or self.audio_url)


def text_to_midi(text: str, out: str | os.PathLike[str], *,
                 key: str = "C", tempo: int = 100,
                 style: str = "pop") -> dict[str, Any]:
    """Turn ``text`` into a playable MIDI file (the text2midi shape).

    Words set the phrase lengths; the house melody generator writes a
    motif-based lead over the style's progression, with bass and a
    drum kit.  Returns ``{"ok", "path", "notes", "reason"}``.
    """
    from ..core.midi import (
        MidiBuilder,
        generate_bass_line,
        generate_drums,
        generate_melody,
    )
    from ..media.music import STYLES

    words = [w for w in (text or "").split() if w]
    if not words:
        return {"ok": False, "path": "", "notes": 0,
                "reason": "no text to turn into music"}
    spec = STYLES.get(style) or STYLES.get("pop")
    if spec is None:  # pragma: no cover - STYLES always has pop
        return {"ok": False, "path": "", "notes": 0,
                "reason": f"unknown style {style!r}"}
    bars = max(4, min(32, (len(words) + 3) // 4))
    progression = spec.progressions[0]
    builder = MidiBuilder(tempo=tempo, time_signature=(4, 4))
    melody = generate_melody(key, spec.mode, bars=bars, beats=4)
    reps = max(1, math.ceil(bars / len(progression)))
    bass = generate_bass_line(
        key, spec.mode, list(progression) * reps,
        style=spec.bass_pattern, bars_per_chord=1, beats=4)
    drums = generate_drums(spec.drum_pattern or "", bars=bars)
    builder.add_notes(builder.melody, melody)
    bass_tr = builder.new_track("bass")
    builder.add_notes(bass_tr, bass)
    drum_tr = builder.new_track("drums")
    builder.add_notes(drum_tr, drums)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    builder.write(str(out_path))
    total = len(melody) + len(bass) + len(drums)
    return {"ok": True, "path": str(out_path), "notes": total, "reason": ""}


def compose_song(topic: str, *, style: str = "pop", context: Any = None,
                 title: str = "", key: str = "",
                 with_midi: bool = True) -> Any:
    """Compose a song with the house composer (lyrics + MIDI)."""
    from ..media.music import MusicCreator

    creator = MusicCreator(context)
    return creator.compose(topic, style=style, title=title, key=key,
                           with_midi=with_midi)


class SunoClient:
    """A Suno-compatible AI music client (unofficial-API shape).

    Configure with a base URL + API key (``NM_MUSIC_SUNO_API_BASE`` /
    ``NM_MUSIC_SUNO_API_KEY`` or the constructor).  Unconfigured, every
    call fails honestly with ``"Suno is not configured"`` — the
    system never pretends to have generated a song it did not.

    The wire shape follows the common unofficial Suno API: ``POST
    {base}/generate`` with ``{prompt, style, title, make_instrumental}``
    returns a job id; ``GET {base}/generate/{id}`` polls until the job
    is ``complete`` (or ``failed``); the audio URL in the completed
    job is downloaded to ``out_dir``.  ``http`` is an injectable
    ``(method, url, json) -> (status, payload)`` transport for tests.
    """

    def __init__(self, *, base_url: str = "", api_key: str = "",
                 out_dir: str | os.PathLike[str] | None = None,
                 http: Callable[..., tuple[int, Any]] | None = None,
                 poll_interval_s: float = 5.0,
                 timeout_s: float = 600.0) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.out_dir = Path(out_dir) if out_dir else Path("music")
        self._http = http or self._default_http
        self.poll_interval_s = poll_interval_s
        self.timeout_s = timeout_s

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    def _require_configured(self) -> None:
        if not self.configured:
            raise ValueError(
                "Suno is not configured — set NM_MUSIC_SUNO_API_BASE and "
                "NM_MUSIC_SUNO_API_KEY (the unofficial Suno API endpoint "
                "and key), or use the local composer instead")

    def _default_http(self, method: str, url: str,
                      payload: dict[str, Any] | None = None
                      ) -> tuple[int, Any]:
        import json as _json
        import urllib.request

        req = urllib.request.Request(
            url, method=method.upper(),
            data=_json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, _json.loads(resp.read() or b"{}")
        except Exception as exc:  # noqa: BLE001 - transport errors
            import urllib.error
            if isinstance(exc, urllib.error.HTTPError):
                try:
                    return exc.code, _json.loads(exc.read() or b"{}")
                except Exception:
                    return exc.code, {}
            raise

    def generate(self, prompt: str, *, style: str = "pop",
                 title: str = "", instrumental: bool = False,
                 wait: bool = True) -> GeneratedSong:
        """Generate a song from ``prompt``; poll until done when ``wait``."""
        self._require_configured()
        status, payload = self._http(
            "POST", f"{self.base_url}/generate",
            {"prompt": prompt, "style": style, "title": title,
             "make_instrumental": instrumental})
        if status >= 400 or not isinstance(payload, dict):
            raise ValueError(
                f"Suno generate failed (HTTP {status}): {payload}")
        job_id = str(payload.get("id") or payload.get("job_id") or "")
        if not job_id:
            raise ValueError(f"Suno generate returned no job id: {payload}")
        song = GeneratedSong(title=title or prompt[:60], style=style,
                             made_by="suno", job_id=job_id)
        if not wait:
            return song
        return self.wait(job_id, song)

    def wait(self, job_id: str, song: GeneratedSong | None = None,
             *, poll_interval_s: float | None = None) -> GeneratedSong:
        """Poll a Suno job until it completes, fails, or times out."""
        self._require_configured()
        song = song or GeneratedSong(title=job_id, made_by="suno",
                                     job_id=job_id)
        deadline = time.monotonic() + self.timeout_s
        interval = poll_interval_s or self.poll_interval_s
        while True:
            status, payload = self._http(
                "GET", f"{self.base_url}/generate/{job_id}", None)
            if status >= 400 or not isinstance(payload, dict):
                raise ValueError(
                    f"Suno status failed (HTTP {status}): {payload}")
            state = str(payload.get("status") or payload.get("state") or "")
            if state in ("complete", "completed", "success"):
                audio_url = str(payload.get("audio_url")
                                or payload.get("audioUrl") or "")
                song.audio_url = audio_url
                song.lyrics = str(payload.get("lyric") or
                                  payload.get("lyrics") or "")
                if audio_url:
                    song.audio_path = self._download(audio_url, song)
                return song
            if state in ("failed", "error"):
                raise ValueError(
                    f"Suno job {job_id} failed: "
                    f"{payload.get('error') or payload}")
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"Suno job {job_id} did not finish in "
                    f"{self.timeout_s:.0f}s (last state: {state or '?'})")
            time.sleep(max(0.5, interval))

    def _download(self, url: str, song: GeneratedSong) -> str:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in " -_" else "_"
                       for c in song.title)[:80] or "suno-song"
        dest = self.out_dir / f"{safe}.mp3"
        import urllib.request
        req = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(req, timeout=120) as resp, \
                open(dest, "wb") as fh:
            fh.write(resp.read())
        return str(dest)
