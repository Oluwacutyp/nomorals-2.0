"""Speech-to-text (STT) engine - transcribe voice messages.

Compat façade over the canonical engine
:class:`nomorals.voice.stt.UniversalSTT` (AA-09): the whisper,
faster-whisper, Whisper API, and AssemblyAI paths delegate to the
``voice.stt`` backends — one engine, one implementation — and this
module only maps engines, forwards the model + API key, and converts
the dict result back into the :class:`TranscriptionResult` shape this
module has always returned. The public API is unchanged
(``SpeechToText`` / ``TranscriptionResult`` / ``TranscriptionSegment``
/ ``TranscriptionWord`` / ``STTEngine``), so existing callers and tests
keep working.

What stays local here, and why:

* Google Speech Recognition — no canonical backend exists for it.
* Diarization (``transcribe_diarized``) — the whisperx path; the
  canonical ``voice.stt.diarize`` is pyannote-only speaker turns, a
  different shape.
* The faster-whisper device ladder (``_fw_device``) — bridged into the
  canonical backend through its env vars at build time.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..core.logging_setup import get_logger

__all__ = [
    "SpeechToText",
    "TranscriptionResult",
    "TranscriptionSegment",
    "STTEngine",
]

_log = get_logger(__name__)


class STTEngine:
    """Supported STT engines."""

    WHISPER = "whisper"           # Local Whisper model
    FASTER_WHISPER = "faster_whisper"  # faster-whisper (CTranslate2, 4x)
    WHISPER_API = "whisper_api"   # OpenAI Whisper API
    GOOGLE = "google"             # Google Speech Recognition
    ASSEMBLYAI = "assemblyai"     # AssemblyAI API


@dataclass
class TranscriptionWord:
    """One word with timing (word_timestamps=True)."""

    word: str
    start: float
    end: float
    probability: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"word": self.word, "start": self.start, "end": self.end,
                "probability": self.probability}


@dataclass
class TranscriptionSegment:
    """A segment of transcribed audio with timing."""

    start: float  # Start time in seconds
    end: float    # End time in seconds
    text: str
    words: list[TranscriptionWord] = field(default_factory=list)
    speaker: str = ""  # diarization label, e.g. "SPEAKER_00"

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "words": [w.to_dict() for w in self.words],
            "speaker": self.speaker,
        }


@dataclass
class TranscriptionResult:
    """Result of speech-to-text transcription."""
    
    text: str
    language: str = "en"
    duration: float = 0.0
    segments: list[TranscriptionSegment] = field(default_factory=list)
    confidence: float = 0.0
    engine: str = ""
    
    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "language": self.language,
            "duration": self.duration,
            "segments": [s.to_dict() for s in self.segments],
            "confidence": self.confidence,
            "engine": self.engine,
        }

    @staticmethod
    def _fmt_ts(seconds: float) -> str:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        ms = int((seconds % 1) * 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"

    def to_srt(self) -> str:
        """SubRip subtitles from segments."""
        out = []
        for i, seg in enumerate(self.segments, 1):
            out.append(str(i))
            out.append(f"{self._fmt_ts(seg.start)} --> "
                       f"{self._fmt_ts(seg.end)}")
            label = f"[{seg.speaker}] " if seg.speaker else ""
            out.append(f"{label}{seg.text.strip()}")
            out.append("")
        return "\n".join(out)

    def to_vtt(self) -> str:
        """WebVTT subtitles from segments."""
        out = ["WEBVTT", ""]
        for seg in self.segments:
            out.append(f"{self._fmt_ts(seg.start).replace(',', '.')} --> "
                       f"{self._fmt_ts(seg.end).replace(',', '.')}")
            label = f"<v {seg.speaker}>" if seg.speaker else ""
            out.append(f"{label}{seg.text.strip()}")
            out.append("")
        return "\n".join(out)


class SpeechToText:
    """Speech-to-text transcription engine."""
    
    def __init__(
        self,
        engine: str = STTEngine.WHISPER,
        *,
        whisper_model: str = "base",
        api_key: str = "",
        device: str = "auto",
        compute_type: str = "auto",
    ) -> None:
        self.engine = engine
        self.whisper_model = whisper_model
        self.api_key = api_key
        # faster-whisper hardware ladder: cuda→float16, cpu→int8.
        self.device = device
        self.compute_type = compute_type
        self._fw_model: Any = None
        _log.info(f"STT initialized with engine: {engine}")

    def _fw_device(self) -> tuple[str, str]:
        if self.device != "auto":
            dev = self.device
        else:
            try:
                import torch  # type: ignore[import]
                dev = "cuda" if torch.cuda.is_available() else "cpu"
            except ImportError:
                dev = "cpu"
        if self.compute_type != "auto":
            ct = self.compute_type
        else:
            ct = "float16" if dev == "cuda" else "int8"
        return dev, ct
    
    async def transcribe(
        self,
        audio_path: str,
        *,
        language: str = "en",
        prompt: str = "",
    ) -> str:
        """Transcribe audio file to text.
        
        Args:
            audio_path: Path to audio file (ogg, mp3, wav, etc.)
            language: Expected language code
            prompt: Optional prompt to guide transcription
            
        Returns:
            Transcribed text
        """
        result = await self.transcribe_full(
            audio_path,
            language=language,
            prompt=prompt,
        )
        return result.text
    
    async def transcribe_full(
        self,
        audio_path: str,
        *,
        language: str = "en",
        prompt: str = "",
        word_timestamps: bool = False,
        vad_filter: bool = True,
        beam_size: int = 5,
    ) -> TranscriptionResult:
        """Transcribe audio with full metadata.
        
        Args:
            audio_path: Path to audio file
            language: Expected language code (pinned — avoids
                mis-detection on short clips)
            prompt: Optional prompt to guide transcription
            word_timestamps: Per-word timing (faster-whisper)
            vad_filter: Silero VAD — strips silence, kills the
                hallucinated-text-in-silence failure mode
            beam_size: Decoding beam (5 = standard accuracy/speed trade)
            
        Returns:
            TranscriptionResult with segments and timing
        """
        if not Path(audio_path).exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        if self.engine == STTEngine.GOOGLE:
            return await self._transcribe_google(audio_path, language)
        # whisper / faster-whisper / whisper-api / assemblyai all run
        # through the canonical voice.stt backends (one implementation).
        return await self._transcribe_via_canonical(
            audio_path, language, prompt,
            word_timestamps=word_timestamps,
            vad_filter=vad_filter, beam_size=beam_size)

    async def transcribe_diarized(
        self,
        audio_path: str,
        *,
        language: str = "en",
        min_speakers: int = 1,
        max_speakers: int = 4,
        hf_token: str = "",
    ) -> TranscriptionResult:
        """Transcribe + speaker diarization (WhisperX-style).

        Needs ``whisperx`` + a HuggingFace token with access to the
        pyannote diarization model. Raises a clear error when the
        stack isn't installed — never a fake transcript.
        """
        if not Path(audio_path).exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        try:
            import whisperx  # type: ignore[import]
        except ImportError as exc:
            raise RuntimeError(
                "diarization needs the whisperx stack: "
                "pip install whisperx  (plus a HuggingFace token with "
                "pyannote/speaker-diarization access)") from exc
        device, compute_type = self._fw_device()
        model = whisperx.load_model(self.whisper_model, device,
                                    compute_type=compute_type,
                                    language=language)
        audio = whisperx.load_audio(audio_path)
        result = model.transcribe(audio, batch_size=16)
        diarize_model = whisperx.diarize.DiarizationPipeline(
            use_auth_token=hf_token or None, device=device)
        diarize_segments = diarize_model(audio, min_speakers=min_speakers,
                                         max_speakers=max_speakers)
        result = whisperx.assign_word_speakers(diarize_segments, result)
        segments = []
        for seg in result.get("segments", []):
            words = [TranscriptionWord(
                word=w.get("word", ""), start=w.get("start", 0.0),
                end=w.get("end", 0.0))
                for w in seg.get("words", []) or []]
            segments.append(TranscriptionSegment(
                start=seg.get("start", 0.0), end=seg.get("end", 0.0),
                text=seg.get("text", "").strip(), words=words,
                speaker=seg.get("speaker", "")))
        return TranscriptionResult(
            text=" ".join(s.text for s in segments).strip(),
            language=result.get("language", language),
            duration=segments[-1].end if segments else 0.0,
            segments=segments,
            engine="whisperx",
        )
    
    async def _transcribe_via_canonical(
        self,
        audio_path: str,
        language: str,
        prompt: str,
        *,
        word_timestamps: bool = False,
        vad_filter: bool = True,
        beam_size: int = 5,
    ) -> TranscriptionResult:
        """Transcribe through the canonical ``voice.stt`` backends.

        One engine, one implementation: ``voice.stt`` owns the
        faster-whisper / whisper / whisper-api / assemblyai backends.
        This façade only maps the engine name, forwards the model +
        API key, and converts the dict result back into the
        :class:`TranscriptionResult` shape this module has always
        returned.
        """
        import asyncio
        import os

        from ..voice import stt as _canonical

        backend_cls = {
            STTEngine.WHISPER: _canonical.WhisperBackend,
            STTEngine.FASTER_WHISPER: _canonical.FasterWhisperBackend,
            STTEngine.WHISPER_API: _canonical.WhisperAPIBackend,
            STTEngine.ASSEMBLYAI: _canonical.AssemblyAIBackend,
        }.get(self.engine)
        if backend_cls is None:
            raise ValueError(f"Unknown STT engine: {self.engine}")
        if self.engine == STTEngine.WHISPER_API and not (
                self.api_key or os.environ.get("OPENAI_API_KEY", "")):
            raise ValueError("OpenAI API key required for Whisper API")
        if self.engine == STTEngine.ASSEMBLYAI and not (
                self.api_key or os.environ.get("ASSEMBLYAI_API_KEY", "")):
            raise ValueError("AssemblyAI API key required")
        # faster-whisper reads its device ladder from env at build time;
        # bridge this façade's explicit device/compute_type through it.
        env_overrides: dict[str, str] = {}
        if self.engine == STTEngine.FASTER_WHISPER:
            device, compute_type = self._fw_device()
            env_overrides = {"FASTER_WHISPER_DEVICE": device,
                             "FASTER_WHISPER_COMPUTE": compute_type}

        def _build() -> Any:
            saved = {k: os.environ.get(k) for k in env_overrides}
            try:
                for k, v in env_overrides.items():
                    os.environ[k] = v
                backend = backend_cls(self.whisper_model)
            finally:
                for k, old in saved.items():
                    if old is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = old
            if self.api_key and hasattr(backend, "api_key"):
                backend.api_key = self.api_key
            return backend

        if self.engine == STTEngine.FASTER_WHISPER:
            call_kwargs: dict[str, Any] = {
                "word_timestamps": word_timestamps,
                "vad_filter": vad_filter,
                "beam_size": beam_size,
                "initial_prompt": prompt or None,
            }
        elif self.engine == STTEngine.WHISPER_API:
            call_kwargs = {"prompt": prompt or None}
        else:
            call_kwargs = {}

        loop = asyncio.get_running_loop()
        backend = await loop.run_in_executor(None, _build)
        result = await loop.run_in_executor(
            None,
            lambda: backend.transcribe(
                audio_path, language=language, **call_kwargs))
        segments = []
        for seg in result.get("segments", []) or []:
            words = [
                TranscriptionWord(
                    word=str(w.get("word", "")),
                    start=float(w.get("start", 0.0)),
                    end=float(w.get("end", 0.0)),
                    probability=float(
                        w.get("prob", w.get("probability", 0.0)) or 0.0),
                )
                for w in seg.get("words", []) or []
            ]
            segments.append(TranscriptionSegment(
                start=float(seg.get("start", 0.0)),
                end=float(seg.get("end", 0.0)),
                text=str(seg.get("text", "")).strip(),
                words=words,
            ))
        return TranscriptionResult(
            text=str(result.get("text", "")).strip(),
            language=str(result.get("language", language) or language),
            duration=segments[-1].end if segments else 0.0,
            segments=segments,
            confidence=float(result.get("confidence", 0.0) or 0.0),
            engine=self.engine,
        )

    async def _transcribe_google(
        self,
        audio_path: str,
        language: str,
    ) -> TranscriptionResult:
        """Transcribe using Google Speech Recognition."""
        try:
            import speech_recognition as sr
            
            recognizer = sr.Recognizer()
            
            # Convert to WAV if needed
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = tmp.name
            
            # Use ffmpeg to convert if needed
            import subprocess
            subprocess.run(
                ["ffmpeg", "-i", audio_path, "-ar", "16000", "-ac", "1", tmp_path],
                check=True,
                capture_output=True,
            )
            
            # Transcribe
            with sr.AudioFile(tmp_path) as source:
                audio_data = recognizer.record(source)
                text = recognizer.recognize_google(audio_data, language=language)
            
            # Cleanup
            Path(tmp_path).unlink(missing_ok=True)
            
            return TranscriptionResult(
                text=text,
                language=language,
                duration=0,  # Google doesn't provide duration
                segments=[],
                confidence=1.0,
                engine=STTEngine.GOOGLE,
            )
            
        except ImportError:
            _log.error("SpeechRecognition not installed. Run: pip install SpeechRecognition")
            raise
        except Exception as e:
            _log.error(f"Google STT failed: {e}")
            raise
