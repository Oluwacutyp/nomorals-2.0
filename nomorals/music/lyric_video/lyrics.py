"""Lyric video — the production-team pipeline.

Lyrics department — resolve the lyrics: fetched first,
written when no source has the song.
"""

from __future__ import annotations

import re

from .common import JobContext, LyricScript, TimedWord


class LyricsDept:
    """Resolve the lyrics: fetched first, written when no source has it."""

    @staticmethod
    def resolve(job: JobContext) -> LyricScript:
        from ...media.lyrics import fetch_lyrics, synced_words
        from ..lyrics_write import write_lyrics

        if (job.lyrics_text or "").strip():
            raw_lines = [ln.rstrip() for ln in
                         job.lyrics_text.splitlines() if ln.strip()]
            script = LyricScript(
                title=job.title, artist=job.artist,
                lines=[ln for ln in raw_lines
                       if not ln.lstrip().startswith("[")],
                source="supplied", language=job.language or "",
                timing="estimated")
            # LRC supplied? "[mm:ss.xx] line" → synced words through
            # the same synced_words path fetched lyrics use.
            lrc: list[tuple[float, str]] = []
            for ln in raw_lines:
                m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)", ln.strip())
                if m and m.group(3).strip():
                    lrc.append((int(m.group(1)) * 60 + float(m.group(2)),
                                m.group(3).strip()))
            if lrc:
                words = synced_words(lrc)
                if words:
                    script.words = [
                        TimedWord(str(w["text"]), float(w["start"]),
                                  float(w["end"])) for w in words]
                    script.lines = [text for _t, text in lrc]
                    script.timing = "supplied-synced"
            if not script.lines:
                raise ValueError("supplied lyrics_text has no lyric lines")
            return script

        # Fetched first: one fetch, synced words included when the
        # source has them.  Written only when no source has the song.
        try:
            result = fetch_lyrics(job.title, job.artist)
        except Exception as exc:  # noqa: BLE001 - fetch failure = write
            result = None
            fetch_err = str(exc)
        else:
            fetch_err = result.reason if not result.ok else ""
        if result is not None and result.ok:
            if result.instrumental:
                raise ValueError(f"{job.title!r} is instrumental — "
                                 "no lyrics to render")
            lines = [ln for ln in result.plain_lines if ln.strip()]
            script = LyricScript(
                title=job.title, artist=job.artist, lines=lines,
                source=result.source,
                language=job.language or "")
            if result.synced:
                words = synced_words(result.synced_lines,
                                     duration=result.duration)
                # synced_words returns dicts — attribute access here
                # crashed every render whose lyrics came back synced.
                script.words = [
                    TimedWord(str(w["text"]), float(w["start"]),
                              float(w["end"])) for w in words]
                script.timing = "lrclib-synced"
            return script
        if not job.allow_write:
            raise ValueError(f"no lyrics for {job.title!r}"
                             + (f" by {job.artist!r}" if job.artist else "")
                             + f" — {fetch_err or 'no source has this song'}")
        written = write_lyrics(job.title, job.artist,
                               language=job.language or "English",
                               context=job.context, brain=job.brain)
        lines = [ln for ln in written.text.splitlines() if ln.strip()]
        return LyricScript(title=job.title, artist=job.artist,
                           lines=lines, source="devon-written",
                           language=written.language,
                           timing="written-estimated", written=True)
